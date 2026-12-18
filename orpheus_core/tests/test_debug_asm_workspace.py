"""原始 ASM 图调试：用独立工程目录和确定性 WAV 验证，不打开设备。"""

import os
from pathlib import Path
import shutil
import struct
import sys
import tempfile
import wave

from fastapi import HTTPException
import pytest

from editor_client import EditorClient
from orpheus_core.project import ProjectLoader
from orpheus_core.registry import Registry
from orpheus_core.server.app import create_app
from orpheus_core.server.debug_session import _compile
from test_debug_workbench_e2e import _body, _until

ROOT = Path(__file__).resolve().parents[2]
MODEL = ROOT / "workspace" / "ExperimentalModel" / "model_asm"
FRAMES, CHANNELS = 24, 47


def _sample(frame, channel):
    # 跟正式 smoke/New-Fixture.ps1 一致；通道与帧编号都参与计算。
    return (frame * 73 + channel * 359) % 30001 - 15000


def _write_wave(path, frames):
    path.parent.mkdir(parents=True, exist_ok=True)
    values = [_sample(f, c) for f in range(frames) for c in range(CHANNELS)]
    with wave.open(str(path), "wb") as stream:
        stream.setparams((CHANNELS, 2, 48000, frames, "NONE", "not compressed"))
        stream.writeframes(struct.pack(f"<{len(values)}h", *values))


@pytest.fixture
def asm_workspace():
    if not (MODEL / "project.yaml").is_file():
        pytest.skip("完整 ASM 研究工程未安装于本仓库 workspace")
    with tempfile.TemporaryDirectory(prefix="asm-debug-test-", dir=ROOT / "workspace") as tmp:
        project = Path(tmp) / "model_asm"
        project.mkdir()
        for name in ("components", "definitions"):
            shutil.copytree(MODEL / name, project / name, ignore=shutil.ignore_patterns("__pycache__", "build"))
        for name in ("project.yaml", "project.layout.yaml", "shared-components.yaml"):
            shutil.copyfile(MODEL / name, project / name)
        yield project


def test_original_asm_graph_plan_preserves_wav_endpoints_and_does_not_write(asm_workspace):
    path = asm_workspace / "project.yaml"
    original = path.read_bytes()
    registry = Registry([ROOT / "components"])
    registry.scan()
    project = ProjectLoader(registry, package_root=ROOT / "workspace").load(path)
    with pytest.raises(HTTPException) as exc:
        _compile(ROOT, project, registry, 10, "graph")
    assert exc.value.status_code == 400
    assert "input.wav" in exc.value.detail and "WAV" in exc.value.detail

    wav = asm_workspace / "smoke" / "assets" / "input.wav"
    _write_wave(wav, FRAMES + 1)  # 尾部不足一块，原生 wav_in 补零后完成。
    plan, _, sources = _compile(ROOT, project, registry, 10, "graph")
    assert plan.entry_nodes == ["input"]
    assert plan.duration_frames == 2 * FRAMES
    assert plan.node_configs["input"]["component"] == "orpheus.builtin.wav_in"
    assert plan.node_configs["input"]["params"]["file_path"] == str(wav.resolve())
    assert plan.node_configs["input"]["output_port_channels"]["out"] == CHANNELS
    assert plan.node_configs["output"]["component"] == "orpheus.builtin.wav_out"
    assert plan.node_configs["output"]["params"]["file_path"] == ""
    assert any(node.startswith("asm__") and len(parts) > 1 for node, parts in sources.items())
    assert any(cfg["frames"] > FRAMES for cfg in plan.node_configs.values())
    assert path.read_bytes() == original and not (asm_workspace / "outputs").exists()


@pytest.mark.skipif(sys.platform != "win32" or os.environ.get("ORPHEUS_TEST_ASM_DEBUG") != "1",
                    reason="显式启用原图原生 E2E（需要 Windows 编译工具链及研究工程）")
def test_actual_asm_steps_across_two_wav_blocks_without_recording_file(asm_workspace):
    name = asm_workspace.relative_to(ROOT / "workspace").as_posix()
    name_segment = name.replace("/", ":")
    url = f"/api/projects/{name_segment}/debug"
    source = asm_workspace / "smoke" / "assets" / "input.wav"
    _write_wave(source, 2 * FRAMES)
    document = (asm_workspace / "project.yaml").read_bytes()
    # EditorClient keeps the edit lease alive while the native build is running.
    with EditorClient(create_app(ROOT), client=("127.0.0.1", 50042)) as client:
        status = _body(client.get(url + "/status"))
        assert status["input_options"]["original_source"] == "graph"
        assert status["input_options"]["graph"]["available"]
        opened = _body(client.post(url + "/open", json={"source": "graph"}))
        sid, run_id = opened["session_id"], opened["run_id"]

        def command(op, **kwargs):
            return _body(client.post(url + "/command", json={
                "op": op, "session_id": sid, "run_id": run_id, **kwargs
            }))

        try:
            command("watch", node="", port="")
            command("breakpoint", node="input", port="out", kind="PUBLISH")
            command("start")
            seen = None
            for first in [0, FRAMES]:
                paused = _until(client, url + "/status", lambda s: s["paused"] and
                                s["pause_id"] != seen and s["current"]["node"] == "input" and
                                s["current"]["kind"] == "PUBLISH", timeout=20)
                seen = paused["pause_id"]
                event = paused["current"]
                point = next(p for p in event["inspection"]["outputs"] if p["port"] == "out")
                full = command("snapshot", snapshot_id=point["snapshot_id"], seq=event["seq"],
                               node="input", port="out", direction="output")["snapshot"]
                assert full["status"] == "ok" and full["channels"] == CHANNELS
                assert full["valid_frames"] == FRAMES
                assert full["samples"] == [
                    _sample(f, c) / 32768.0
                    for f in range(first, first + FRAMES) for c in range(CHANNELS)
                ]
                command("continue", pause_id=seen)
            _until(client, url + "/status", lambda s: bool(s.get("terminal")), timeout=20)
        finally:
            _body(client.post(url + "/close", json={"session_id": sid}))
    assert (asm_workspace / "project.yaml").read_bytes() == document
    assert not (asm_workspace / "outputs" / "model.wav").exists()
