"""通过原生宿主 stdin/stdout 跑真实动态 DLL 和同一设备回调；不枚举、不打开声卡。"""
from contextlib import contextmanager
from dataclasses import asdict
import json
import os
from pathlib import Path
import queue
import subprocess
import threading
import time

import pytest

from orpheus_core.builder import run_cmake_with_msvc_env
from orpheus_core.compiler import GraphCompiler
from orpheus_core.project import Connection, Graph, Node, PortRef, Project
from orpheus_core.registry import Registry

ROOT = Path(__file__).resolve().parents[2]
BUILD = Path(os.environ.get("ORPHEUS_DEBUG_BUILD_DIR", ROOT / "build")).resolve()
HOST = BUILD / ("orpheus_debug_host.exe" if os.name == "nt" else "orpheus_debug_host")


@pytest.fixture(scope="module")
def plan():
    if "ORPHEUS_DEBUG_BUILD_DIR" not in os.environ:
        result = run_cmake_with_msvc_env(
            ["cmake", "--build", str(BUILD), "--target", "orpheus_debug_host",
             "orpheus_builtin_device_in", "orpheus_builtin_delay_line", "orpheus_builtin_device_out"],
            ROOT, BUILD,
        )
        assert result.returncode == 0, result.stdout + result.stderr
    assert HOST.is_file()
    registry = Registry([ROOT / "components"])
    registry.scan()
    graph = Graph(nodes={
        "src": Node("src", "orpheus.builtin.device_in", params={"channels": 1}),
        "tap": Node("tap", "orpheus.builtin.delay_line", params={"channels": 1, "delay_samples": 17}),
        "dst": Node("dst", "orpheus.builtin.device_out", params={"channels": 1}),
    }, connections=[
        Connection(PortRef("src", "out"), PortRef("tap", "in")),
        Connection(PortRef("tap", "out"), PortRef("dst", "in")),
    ])
    project = Project(flow_mode="task_sequence", block_size=32, graph=graph)
    return asdict(GraphCompiler(registry).compile(project, target="win"))


@contextmanager
def session(tmp_path, plan):
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan), encoding="utf-8")
    with subprocess.Popen(
        [str(HOST), str(path), str(BUILD / "components"), "--source", "synthetic",
         "--capture-seconds", "1"], cwd=tmp_path, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        text=True, encoding="utf-8",
    ) as proc:
        replies = queue.Queue()
        reader = threading.Thread(target=lambda: _lines(proc.stdout, replies), daemon=True)
        reader.start()
        ticket = 0

        def request(op, *, reject=False, duplicate=False, **fields):
            nonlocal ticket
            ticket += 1
            msg = json.dumps({"id": ticket, "op": op, **fields}) + "\n"
            proc.stdin.write(msg)
            proc.stdin.flush()
            raw = replies.get(timeout=5)
            reply = json.loads(raw)
            assert reply["id"] == ticket and reply["ok"] != reject, reply
            if duplicate:
                proc.stdin.write(msg)
                proc.stdin.flush()
                assert replies.get(timeout=5) == raw
            return reply

        try:
            yield request
            final = request("stop", limit=0)
            assert final["state"] == "STOPPED" and final["muted"]
            assert proc.wait(timeout=5) == 0
        finally:
            if proc.poll() is None:
                proc.kill()
            reader.join(2)


def _lines(stream, responses):
    for line in stream:
        responses.put(line)


def paused(request, after=0, *, sealed=False):
    deadline = time.monotonic() + 6
    while time.monotonic() < deadline:
        j = request("status", limit=32)
        if (j["state"] == "PAUSED" and j["pause_id"] > after and j["capture"]["frozen"]
                and j["mute_confirmed"] and (not sealed or (j["capture"]["sealed"] and j["capture"]["dropped_frames"] > 0))):
            return j
        time.sleep(.01)
    pytest.fail(f"未到预期停点：{j['state']} / {j['reason']} / {j['capture']}")


def advance(request, previous, op="step_tick", **kwargs):
    request(op, run_id=previous["run_id"], pause_id=previous["pause_id"], limit=0, **kwargs)
    time.sleep(.01)
    return paused(request, previous["pause_id"])


def signal(frame):
    return 0.0 if frame < 0 else (frame % 1024 - 512) / 1024.0


def test_pause_and_step_use_next_retained_quantum_not_device_tail(tmp_path, plan):
    with session(tmp_path, plan) as request:
        initial = request("status")
        assert initial["state"] == "READY_PAUSED" and initial["device"]["callbacks"] == 0
        request("watch", node="missing", reject=True)
        request("breakpoint", node="tap", kind="PUBLISH", port="missing", reject=True)
        request("watch", node="tap", port="out")
        request("breakpoint", node="tap", kind="PUBLISH", port="out")
        request("start")
        j = paused(request)
        assert j["current"]["kind"] == "PUBLISH" and j["next_source_frame"] == 32
        assert j["current"]["samples"] == [signal(i - 17) for i in range(32)]
        assert request("history", start_frame=64, count=32)["history"]["samples"] == [
            signal(i) for i in range(64, 96)]
        request("history", start_frame=48000, count=32, reject=True)
        request("breakpoint", node="", kind="")
        j = advance(request, j)
        assert j["current"]["kind"] == "TICK_END" and j["next_source_frame"] == 32
        request("step_into", run_id=1, pause_id=j["pause_id"], reject=True)
        request("step_tick", run_id=1, pause_id=j["pause_id"] - 1, reject=True)
        for start in range(32, 416, 32):
            j = advance(request, j, duplicate=True)
            assert j["next_source_frame"] == start + 32 and j["muted"]
            records = [e for e in j["events"] if e["kind"] == "PUBLISH" and e["node"] == "tap"]
            assert records[-1]["frame_index"] == start
            assert records[-1]["samples"] == [signal(i - 17) for i in range(start, start + 32)]
        request("breakpoint", node="tap", kind="PUBLISH", port="out")
        j = advance(request, j, "continue")
        assert j["current"]["frame_index"] == 416 and j["next_source_frame"] == 448
        request("return_live", run_id=1, pause_id=j["pause_id"])
        fresh = paused(request)
        assert fresh["run_id"] == 2 and fresh["next_source_frame"] == 32
        assert fresh["current"]["samples"] == [signal(i - 17) for i in range(32)]
        previous = request("history", capture_run_id=1, start_frame=64, count=32)
        assert previous["previous_capture"]["sealed"] and previous["history"]["run_id"] == 1
        assert previous["history"]["samples"] == [signal(i) for i in range(64, 96)]
        request("step_tick", run_id=1, pause_id=fresh["pause_id"], reject=True)
        request("return_live", run_id=2, pause_id=fresh["pause_id"])
        newest = paused(request)
        assert newest["run_id"] == 3 and newest["previous_capture"]["run_id"] == 2
        request("history", capture_run_id=1, start_frame=64, count=32, reject=True)


def test_window_seals_and_repeated_end_does_not_advance(tmp_path, plan):
    with session(tmp_path, plan) as request:
        request("breakpoint", node="", kind="TICK_BEGIN")
        request("start")
        j = paused(request, sealed=True)
        assert j["capture"]["end_frame"] == 48000 and j["next_source_frame"] == 32
        request("breakpoint", node="", kind="")
        j = advance(request, j, "continue")
        assert j["reason"] == "END" and j["next_source_frame"] == 48000
        j = advance(request, j)
        assert j["reason"] == "END" and j["next_source_frame"] == 48000
        assert request("history", start_frame=0, count=1)["history"]["samples"] == [-0.5]
        assert j["capture"]["dropped_frames"] > 0 and j["device"]["ticks"] == 1500


def test_incompatible_timing_rejected_before_start(tmp_path, plan):
    path = tmp_path / "bad-plan.json"
    path.write_text(json.dumps({**plan, "block_size": 128}), encoding="utf-8")
    result = subprocess.run(
        [str(HOST), str(path), str(BUILD / "components"), "--source", "synthetic"],
        capture_output=True, input="", text=True, encoding="utf-8", timeout=5,
    )
    assert result.returncode != 0 and not json.loads(result.stdout)["ok"]
