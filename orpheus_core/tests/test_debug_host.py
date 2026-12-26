"""通过原生宿主 stdin/stdout 跑真实动态 DLL 和同一设备回调；不枚举、不打开声卡。"""
from contextlib import contextmanager
from copy import deepcopy
from dataclasses import asdict
import json
import os
from pathlib import Path
import queue
import struct
import subprocess
import threading
import time

import pytest

from orpheus_core.builder import run_cmake_with_msvc_env
from orpheus_core.compiler import GraphCompiler
from orpheus_core.project import Connection, Graph, Node, PortRef, Project, ProjectLoader
from orpheus_core.registry import Registry

ROOT = Path(__file__).resolve().parents[2]
BUILD = Path(os.environ.get("ORPHEUS_DEBUG_BUILD_DIR", ROOT / "build")).resolve()
HOST = BUILD / ("orpheus_debug_host.exe" if os.name == "nt" else "orpheus_debug_host")


@pytest.fixture(scope="module")
def plan():
    if "ORPHEUS_DEBUG_BUILD_DIR" not in os.environ:
        result = run_cmake_with_msvc_env(
            ["cmake", "--build", str(BUILD), "--target", "orpheus_debug_host",
             "orpheus_builtin_device_in", "orpheus_builtin_delay_line", "orpheus_builtin_device_out",
             "orpheus_builtin_task_source", "orpheus_builtin_host_audio", "orpheus_builtin_channel_selector"],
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
def session(tmp_path, plan, source="synthetic"):
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan), encoding="utf-8")
    with subprocess.Popen(
        [str(HOST), str(path), str(BUILD / "components"), "--source", source,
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


@pytest.fixture(scope="module")
def replay_plan(plan):
    """用实际示例的公开入口编译，不将私有研究工程作为夹具。"""
    registry = Registry([ROOT / "components"])
    registry.scan()
    project = ProjectLoader(registry).load(ROOT / "examples/13_host_replay_debug/project.yaml")
    from orpheus_core.subgraph import flatten_project
    return asdict(GraphCompiler(registry).compile(flatten_project(project, project.registry), target="win", backend="dynamic"))


def _replay_signal(frame, channel):
    return 0.0 if frame < 0 else ((frame + channel * 17) % 1024 - 512) / 1024.0


def _expected_outputs(ticks):
    """独立逐样本求解，按拍、输出节点 ID 和端口交错次序累积小端 f32。"""
    digest = 2166136261
    for tick in range(ticks):
        frames = range(tick * 32, (tick + 1) * 32)
        values = [_replay_signal(i - 17, 2) for i in frames]  # audio_out
        values += [_replay_signal(i, c) for i in frames for c in (0, 1)]  # vehicle_out
        for b in struct.pack("<96f", *values):
            digest = ((digest ^ b) * 16777619) & 0xffffffff
    return digest


def _assert_replay_end(request, j):
    assert j["reason"] == "END" and j["host_replay"]["terminal"]
    assert j["next_source_frame"] == 48000 and j["device"]["ticks"] == 1500
    assert j["device"]["callbacks"] == j["device"]["last_rc"] == 0
    assert j["host_replay"]["completed_ticks"] == 1500
    for op in ("step_tick", "continue", "return_live"):
        rejected = request(op, run_id=1, pause_id=j["pause_id"], reject=True)
        assert rejected["pause_id"] == j["pause_id"] and rejected["next_source_frame"] == 48000
    return j["host_replay"]["output_fnv1a32"]


def test_host_replay_tick_sequence_matches_uninterrupted_and_golden(tmp_path, replay_plan):
    with session(tmp_path, replay_plan, "host-replay") as request:
        ready = request("status")
        assert ready["state"] == "READY_PAUSED" and ready["feed"] == "retained"
        assert ready["source"] == "host-replay" and ready["host_replay"]["synthetic"]
        assert ready["device"]["callbacks"] == 0 and ready["muted"]
        assert ready["host_replay"]["task_id"] == replay_plan["tasks"][0]["id"]
        assert ready["host_replay"]["inputs"] == [
            dict(node="vehicle", port="in", channels=2, channel_offset=0, samples_per_tick=64),
            dict(node="audio_in", port="in", channels=30, channel_offset=2, samples_per_tick=960),
        ]
        assert ready["capture"]["frozen"] and ready["capture"]["sealed"]
        assert ready["capture"]["end_frame"] == ready["capture"]["capacity_frames"] == 48000
        start = request("history", start_frame=0, count=96)["history"]
        assert start["channels"] == 32 and start["samples"] == [
            _replay_signal(i, c) for i in range(96) for c in range(32)]
        request("history", start_frame=47999, count=2, reject=True)
        request("start")
        first = paused(request)
        assert first["current"]["kind"] == "TICK_BEGIN" and first["next_source_frame"] == 32
        request("return_live", run_id=1, pause_id=first["pause_id"], reject=True)
        entered = advance(request, first, "step_into")
        assert entered["current"]["node"] == "program_clock" and entered["current"]["kind"] == "ENTER"
        trigger = advance(request, entered, "step_delivery")
        assert trigger["current"]["node"] == "program_clock" and not trigger["current"]["samples"]
        vehicle = advance(request, trigger, "step_delivery")
        assert vehicle["current"]["node"] == "vehicle" and vehicle["current"]["samples"] == [
            _replay_signal(i, c) for i in range(32) for c in range(2)]
        request("breakpoint", node="audio_in", kind="PUBLISH", port="out")
        audio = advance(request, vehicle, "continue")
        assert audio["device"]["ticks"] == 1 and audio["next_source_frame"] == 32
        assert audio["current"]["truncated"] and audio["current"]["samples"] == [
            _replay_signal(i, c) for i in range(32) for c in range(2, 32)][:128]
        request("breakpoint", node="", kind="")
        j = audio
        for tick in range(4):
            j = advance(request, j, duplicate=True)
            assert j["current"]["kind"] == "TICK_END" and j["current"]["tick"] == tick
            assert j["next_source_frame"] == (tick + 1) * 32 and j["device"]["ticks"] == tick + 1
            assert j["host_replay"]["completed_ticks"] == tick  # 仍在原生栈上，退栈后才读回
            assert j["host_replay"]["output_fnv1a32"] == _expected_outputs(tick)
            request("step_into", run_id=1, pause_id=j["pause_id"], reject=True)
        request("watch", node="model__delay_program", port="out")
        request("breakpoint", node="model__delay_program", port="out", kind="PUBLISH")
        j = advance(request, j, "continue")
        assert j["current"]["frame_index"] == 128 and j["current"]["samples"] == [
            _replay_signal(i - 17, 2) for i in range(128, 160)]
        request("breakpoint", node="", kind="")
        digest = _assert_replay_end(request, advance(request, j, "continue"))
        assert request("history", start_frame=0, count=96)["history"] == start
    with session(tmp_path, replay_plan, "host-replay") as request:
        request("breakpoint", node="", kind="FAULT")
        request("start")
        direct = _assert_replay_end(request, paused(request))
    assert direct == digest == _expected_outputs(1500)


@pytest.mark.parametrize(("node", "access", "reason", "ticks"), [
    ("audio_in", "read", "HOST_SUBMIT_FAILED", 0),
    ("vehicle_out", "write", "HOST_READ_FAILED", 1),
])
def test_host_replay_port_failure_is_terminal(tmp_path, replay_plan, node, access, reason, ticks):
    # 仅在离线计划中给第二个端口收紧权限，真实 Runtime 拒绝读写，不引入可写故障接口。
    broken = deepcopy(replay_plan)
    broken["node_configs"][node]["resource_access"] = {"samples": access}
    with session(tmp_path, broken, "host-replay") as request:
        request("breakpoint", node="", kind="FAULT")
        request("start")
        j = paused(request)
        assert j["reason"] == reason and j["host_replay"]["terminal"] and j["device"]["last_rc"] != 0
        assert j["next_source_frame"] == ticks * 32 and j["device"]["ticks"] == ticks
        assert j["host_replay"]["completed_ticks"] == 0
        assert sum(e["kind"] == "TICK_BEGIN" for e in j["events"]) == ticks
        request("continue", run_id=1, pause_id=j["pause_id"], reject=True)
        assert request("status")["seq"] == j["seq"]


def test_host_replay_rejects_missing_or_unsafe_sources_before_loading(tmp_path, replay_plan):
    path = tmp_path / "invalid.json"
    for field, value in [
        (("call_graph", "program_clock"), replay_plan["call_graph"]["program_clock"][:1]),
        (("call_graph", "program_clock", 1, "node"), "vehicle"),
        (("call_graph", "program_clock", 1, "every"), 2),
        (("node_configs", "audio_in", "host_ports", 0, "connected"), True),
        (("node_configs", "audio_in", "host_ports", 0, "frames"), 31),
        (("node_configs", "audio_in", "host_ports", 0, "sample_format"), "i32"),
        (("node_configs", "model__delay_program", "component"), "orpheus.builtin.device_in"),
        (("node_configs", "model__delay_program", "component"), "orpheus.builtin.wav_out"),
        (("node_configs", "model__delay_program", "frame_origin"), 32),
        (("implementations", "orpheus.builtin.host_audio"), {"kind": "binary", "artifact": "unused"}),
        (("backend",), "generated"), (("target",), "dsp"), (("bridges",), [{}]),
    ]:
        broken = deepcopy(replay_plan)
        target = broken
        for key in field[:-1]:
            target = target[key]
        target[field[-1]] = value
        path.write_text(json.dumps(broken), encoding="utf-8")
        result = subprocess.run(
            [str(HOST), str(path), str(BUILD / "components"), "--source", "host-replay"],
            capture_output=True, input="", text=True, encoding="utf-8", timeout=5,
        )
        assert result.returncode == 1 and not json.loads(result.stdout)["ok"], field
