"""端到端验证：真实调试宿主、FastAPI 和有历史的延迟线，不打开物理音频设备。"""

import importlib
import json
import os
import shutil
import sys
import time
from pathlib import Path

import pytest

from editor_client import EditorClient
from orpheus_core.builder import ComponentBuilder
from orpheus_core.server.app import create_app

ROOT = Path(__file__).resolve().parents[2]
NODES = ("device_in", "delay_line", "device_out")

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="首版设备调试支持 Windows")


def _fixture(tmp_path):
    given = os.environ.get("ORPHEUS_DEBUG_BUILD_DIR")
    build = Path(given) if given else ROOT / "build"
    host = build / "orpheus_debug_host.exe"
    if not given and not host.is_file():
        pytest.skip("先构建 orpheus_debug_host，或设置 ORPHEUS_DEBUG_BUILD_DIR")
    assert host.is_file(), host
    root = tmp_path / "or"
    libs = root / "build" / "components"
    libs.mkdir(parents=True)
    shutil.copy2(host, root / "build")
    for component in NODES:
        name = f"liborpheus_builtin_{component}.dll"
        assert (build / "components" / name).is_file(), name
        shutil.copy2(build / "components" / name, libs)
        library = Path("components", "orpheus", "builtin", component)
        shutil.copytree(ROOT / library, root / library)
    project = root / "workspace" / "debug_fixture" / "project.yaml"
    project.parent.mkdir(parents=True)
    # JSON 是 YAML 的子集。使用独立目录，既不覆盖开发者的 plan，也不读取其它项目。
    graph = {
        "version": "0.1.0",
        "flow_mode": "task_sequence",
        "sample_rate": 48000,
        "block_size": 32,
        "graph": {
            "nodes": [
                {"id": "source", "component": "orpheus.builtin.device_in",
                 "params": {"channels": 1, "sample_rate": 48000}},
                {"id": "delay", "component": "orpheus.builtin.delay_line",
                 "params": {"channels": 1, "max_delay_samples": 128, "delay_samples": 17}},
                {"id": "sink", "component": "orpheus.builtin.device_out",
                 "params": {"channels": 1, "sample_rate": 48000}},
            ],
            "connections": [
                {"from": "source:out", "to": "delay:in"},
                {"from": "delay:out", "to": "sink:in"},
            ],
        },
    }
    project.write_text(json.dumps(graph, ensure_ascii=False), encoding="utf-8")
    return root, project


def _body(resp):
    assert resp.is_success, f"{resp.status_code}: {resp.text}"
    data = resp.json()
    assert data.get("ok", True), data
    return data


def _until(client, url, predicate, timeout=6):
    deadline = time.monotonic() + timeout
    while True:
        state = _body(client.get(url, params={"limit": 64}))
        if predicate(state):
            return state
        assert time.monotonic() < deadline, f"调试状态未到达: {state}"
        time.sleep(0.02)


def _input_at(frame):
    return ((frame % 1024) - 512) / 1024


def test_debug_workbench_keeps_contiguous_input_and_delay_history(tmp_path, monkeypatch):
    root, project = _fixture(tmp_path)
    app_module = importlib.import_module("orpheus_core.server.app")

    def prebuilt_target(self, target, output, before_build=None):
        assert target == "orpheus_debug_host"
        assert output.resolve() == (root / "build" / "orpheus_debug_host.exe").resolve()
        assert output.is_file()
        return output

    def prebuilt_component(info, builder):
        assert info.id in {f"orpheus.builtin.{name}" for name in NODES}
        assert builder.find_library(info.id).is_file()
        return {"build": {"current": True}}

    # Reuse the exact DLLs and host already built by CI, not by a new temporary checkout.
    # All project compilation, validation, authorization and native IPC stay real.
    monkeypatch.setattr(ComponentBuilder, "build_runtime_target", prebuilt_target)
    monkeypatch.setattr(app_module, "component_status", prebuilt_component)
    original = project.read_bytes()
    url = "/api/projects/debug_fixture/debug"
    # loopback 测试会话与实际 UI 走同一套编辑租约，底层宿主明确选 synthetic。
    with EditorClient(create_app(root), client=("127.0.0.1", 50040)) as client:
        state = _body(client.post(f"{url}/open", json={"source": "synthetic", "capture_seconds": 1}))
        sid = state["session_id"]
        assert state["state"] == "READY_PAUSED", state
        assert state["source"] == "synthetic"
        assert {"source", "delay", "sink"} == {n["id"] for n in state["nodes"]}
        try:
            command_id = 0

            def command(op, reference=None, **params):
                nonlocal command_id
                command_id += 1
                ref = state if reference is None else reference
                request = {"op": op, "session_id": sid, "command_id": command_id, **params}
                for key in ("run_id", "pause_id"):
                    if ref.get(key) is not None:
                        request[key] = ref[key]
                return _body(client.post(f"{url}/command", json=request))

            command("watch", node="delay", port="out")
            command("breakpoint", node="delay", kind="ENTER")
            command("start")
            paused = _until(client, f"{url}/status",
                            lambda s: s["state"] == "PAUSED" and s.get("current", {}).get("kind") == "ENTER")
            assert paused["current"]["node"] == "delay"
            first = int(paused["current"]["frame_index"])
            assert first == 0, paused  # 首个可执行块就在断点内，不是从下一回调追赶。
            run_id = paused["run_id"]
            command("breakpoint", reference=paused, node="", kind="")
            _until(client, f"{url}/status", lambda s: s["capture"]["end_frame"] >= first + 96)
            frames = []
            last = paused
            for _ in range(3):
                command("step_tick", reference=last)
                old_pause = last["pause_id"]
                last = _until(client, f"{url}/status",
                              lambda s: s["state"] == "PAUSED" and s["pause_id"] != old_pause)
                assert last["run_id"] == run_id and last["muted"], last
                assert last["current"]["kind"] == "TICK_END", last
                frames.append(last["next_source_frame"])
            assert frames == [first + 32, first + 64, first + 96]

            wave = [p for p in last["events"] if
                    (p.get("kind"), p.get("node"), p.get("port")) == ("PUBLISH", "delay", "out")]
            assert [item["frame_index"] for item in wave] == [0, 32, 64], wave
            # 延迟导致第二拍的开头仍来自第一拍；若续拍前 reset 或读了最新输入，此处立即失败。
            for item in wave:
                start = item["frame_index"]
                samples = item["samples"]
                assert len(samples) >= 4, item
                expected = [0.0 if i < 17 else _input_at(i - 17)
                            for i in range(start, start + len(samples))]
                assert samples == pytest.approx(expected, abs=1e-7), item

            command("return_live", reference=last)
            new_run = _until(client, f"{url}/status",
                             lambda s: s["run_id"] != run_id and s["state"] == "RUNNING")
            assert new_run["feed"] == "live"
            assert new_run["previous_capture"]["run_id"] == run_id
            old = command("history", reference=new_run, capture_run_id=run_id, start_frame=0, count=96)
            assert old["run_id"] == new_run["run_id"]
            assert old["history"]["start_frame"] == 0
            assert old["history"]["samples"] == pytest.approx([_input_at(i) for i in range(96)], abs=1e-7)
        finally:
            _body(client.post(f"{url}/close", json={"session_id": sid}))
        assert _body(client.get(f"{url}/status"))["session_id"] is None
    assert project.read_bytes() == original
    assert list(project.parent.glob("*.plan.json")) == []
