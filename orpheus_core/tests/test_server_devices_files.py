"""Tests for device enumeration, project file list/upload, and probe readback."""

from __future__ import annotations

import io
import json
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from editor_client import EditorClient as TestClient

from orpheus_core.server.app import create_app
from orpheus_core.server.bridge_process_session import ProcessBridgeSession

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture()
def client():
    with TestClient(create_app(ROOT)) as c:
        yield c


@pytest.fixture()
def project(client):
    name = f"test_{uuid.uuid4().hex[:8]}"
    resp = client.post("/api/projects", json={"name": name})
    assert resp.status_code == 201, resp.text
    yield name
    client.delete(f"/api/projects/{name}")


@pytest.mark.skipif(
    not (ROOT / "build" / "orpheus_rt_host.exe").exists(), reason="rt_host not built"
)
def test_list_devices(client):
    resp = client.get("/api/devices")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert "playback" in data and "capture" in data
    assert all("name" in d and "default" in d for d in data["playback"])


def test_upload_and_list_files(client, project):
    payload = b"RIFF" + b"\x00" * 100  # fake wav content is fine for storage test
    resp = client.post(
        f"/api/projects/{project}/uploads",
        files={"file": ("tone.wav", io.BytesIO(payload), "audio/wav")},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["path"] == "tone.wav"

    # listed with extension filter
    files = client.get(f"/api/projects/{project}/files", params={"ext": ".wav"}).json()
    assert [f["path"] for f in files] == ["tone.wav"]

    # project.yaml not matched by wav filter, file content served back
    assert client.get(f"/api/projects/{project}/files").json() != []
    resp = client.get(f"/api/projects/{project}/files/tone.wav")
    assert resp.status_code == 200 and resp.content == payload


def test_upload_sanitizes_filename(client, project):
    resp = client.post(
        f"/api/projects/{project}/uploads",
        files={"file": ("../../evil.wav", io.BytesIO(b"x"), "audio/wav")},
    )
    assert resp.status_code == 201
    assert resp.json()["path"] == "evil.wav"
    assert (ROOT / "workspace" / project / "evil.wav").exists()


@pytest.mark.skipif(
    not (ROOT / "build" / "orpheus_rt_host.exe").exists()
    or not (ROOT / "build" / "components").exists(),
    reason="rt_host and components not built",
)
def test_rt_session_lifecycle(client):
    """Start a realtime session, push a parameter, read logs, stop."""
    import time

    name = f"test_{uuid.uuid4().hex[:8]}"
    try:
        resp = client.post("/api/projects", json={"name": name, "from_example": "recycled/legacy-2026-12/device_gain_biquad"})
        assert resp.status_code == 201, resp.text

        # /run auto-dispatches device graphs to a realtime session
        resp = client.post(f"/api/projects/{name}/run")
        assert resp.status_code == 200, resp.text
        assert resp.json()["mode"] == "realtime"

        # wait for the host to come up (or fail on machines without audio devices)
        snap = None
        for _ in range(30):
            snap = client.get(f"/api/projects/{name}/rt/status").json()
            joined = "\n".join(snap["logs"])
            if "LOG rt_host running" in joined or not snap["running"]:
                break
            time.sleep(0.2)
        joined = "\n".join(snap["logs"])
        if "LOG rt_host running" not in joined:
            pytest.skip(f"audio device unavailable on this machine: {joined}")
        assert snap["running"]

        # live parameter push
        resp = client.post(
            f"/api/projects/{name}/rt/param",
            json={"node": "gain", "param": "gain_db", "value": -3.0},
        )
        assert resp.status_code == 200, resp.text
        entries = client.get(f"/api/projects/{name}/rt/map").json()["entries"]
        gain_id = next(entry["id"] for entry in entries
                       if entry["node"] == "gain" and entry["key"] == "gain_db")
        readback = client.post(
            f"/api/projects/{name}/rt/read", json={"id": gain_id},
        )
        assert readback.status_code == 200
        assert readback.json()["value"] == pytest.approx(-3.0)

        # duplicate start rejected
        assert client.post(f"/api/projects/{name}/rt/start").status_code == 409

        resp = client.post(f"/api/projects/{name}/rt/stop")
        assert resp.status_code == 200
        snap = client.get(f"/api/projects/{name}/rt/status").json()
        assert not snap["running"]
    finally:
        client.post(f"/api/projects/{name}/rt/stop")
        client.delete(f"/api/projects/{name}")


@pytest.mark.skipif(
    not (ROOT / "build" / "orpheus_runtime.exe").exists()
    or not (ROOT / "build" / "components").exists(),
    reason="runtime and components not built",
)
def test_generated_run_matches_dynamic_run(client):
    """Design principle: codegen mode and dynamic mode must produce identical audio."""
    name = f"test_{uuid.uuid4().hex[:8]}"
    try:
        resp = client.post("/api/projects", json={"name": name, "from_example": "recycled/legacy-2026-12/wav_gain_biquad"})
        assert resp.status_code == 201, resp.text
        out = ROOT / "workspace" / name / "outputs" / "test_output.wav"

        resp = client.post(f"/api/projects/{name}/run")
        assert resp.status_code == 200 and resp.json()["status"] == "ok", resp.text
        dynamic_bytes = out.read_bytes()

        resp = client.post(f"/api/projects/{name}/run_generated")
        assert resp.status_code == 200, resp.text
        result = resp.json()
        assert result["mode"] == "generated"
        assert result["status"] == "ok", result["stderr"]
        generated_bytes = out.read_bytes()

        assert len(generated_bytes) == len(dynamic_bytes)
        assert generated_bytes == dynamic_bytes, "generated output differs from dynamic run"

        generated_dir = ROOT / "workspace" / name / "generated"
        manifest = json.loads(
            (generated_dir / "orpheus_app_manifest.json").read_text(encoding="utf-8")
        )
        suffix = ".exe" if sys.platform == "win32" else ""
        session = ProcessBridgeSession(
            [str(generated_dir / "build" / f"orpheus_generated_cli{suffix}"),
             "--bridge-stdio"],
            ROOT / "workspace" / name,
            manifest["id_map"],
            expected_graph_hash=int(manifest["graph_hash"], 16), expected_id_map_hash=int(manifest["id_map_hash"], 16),
            log_path=ROOT / "workspace" / name / "logs" / "generated-cli-test.log",
            probe_interval=0.0,
        )
        try:
            assert session.map_page()["total"] == manifest["id_count"]
            gain = next(entry for entry in manifest["id_map"]
                        if entry["node"] == "gain" and entry["key"] == "gain_db")
            session.set_parameter("gain", "gain_db", -9.0)
            assert session.read_id(gain["id"]) == pytest.approx(-9.0)
        finally:
            session.stop()
        assert session.proc.returncode == 0

        mismatched = ProcessBridgeSession(
            [str(generated_dir / "build" / f"orpheus_generated_cli{suffix}"),
             "--bridge-stdio"],
            ROOT / "workspace" / name,
            manifest["id_map"],
            expected_graph_hash=int(manifest["graph_hash"], 16), expected_id_map_hash=int(manifest["id_map_hash"], 16) ^ 1,
            log_path=ROOT / "workspace" / name / "logs" / "generated-cli-mismatch.log",
            probe_interval=0.0,
        )
        try:
            assert not mismatched.identity_verified
            with pytest.raises(RuntimeError, match="hash 不匹配"):
                mismatched.set_parameter("gain", "gain_db", -6.0)
        finally:
            mismatched.stop()
        assert mismatched.proc.returncode == 0
    finally:
        client.delete(f"/api/projects/{name}")


@pytest.mark.parametrize("case", ["local", "linked", "basic_components"])
def test_generated_graph_slots_match_dynamic_output(client, project, case):
    from yaml import safe_load

    example = (ROOT / "examples" / "15_parameter_slots_debug" / "project.yaml" if case == "basic_components"
               else Path(__file__).with_name("fixtures") / "graph_parameter_slots.yaml")
    doc = safe_load(example.read_text(encoding="utf-8"))
    nodes = doc["graph"]["nodes"]
    nodes[0]["params"]["duration_s"] = 0.002
    nodes[-1].update(component="orpheus.builtin.wav_out", params={"channels": 1, "file_path": "outputs/slot.wav"})
    if case == "linked":
        nodes.append({"id": "sample", "component": "orpheus.builtin.audio_sample",
                      "params": {"channels": 1, "frame": 16}})
        doc["graph"]["connections"].insert(0, {"from": "sine:out", "to": "sample:in"})
        doc["graph"]["connections"].append({"from": "sample:out0", "to": "gain:gain"})
    response = client.put(f"/api/projects/{project}", json=doc)
    assert response.status_code == 200, response.text
    path = ROOT / "workspace" / project / "outputs" / "slot.wav"
    response = client.post(f"/api/projects/{project}/run")
    assert response.status_code == 200 and response.json()["status"] == "ok", response.text
    dynamic = path.read_bytes()
    assert len(dynamic) > 44
    path.unlink()
    response = client.post(f"/api/projects/{project}/run_generated")
    assert response.status_code == 200 and response.json()["status"] == "ok", response.text
    path.unlink()
    cwd = ROOT / "workspace" / project
    exe = cwd / "generated" / "build" / ("orpheus_generated_cli.exe" if sys.platform == "win32" else "orpheus_generated_cli")
    result = subprocess.run([str(exe), "3"], cwd=cwd, capture_output=True, encoding="utf-8", timeout=30)
    assert result.returncode == 0, result.stderr
    assert path.read_bytes() == dynamic


@pytest.mark.skipif(
    not (ROOT / "build" / "orpheus_runtime.exe").exists()
    or not (ROOT / "build" / "components").exists(),
    reason="runtime and components not built",
)
def test_generated_run_matches_dynamic_run_with_control_link(client):
    """含控制链路的工程：生成路径（control_tick 注入）与动态路径输出逐字节一致，且控制确实生效。

    control_link_demo：sig → gain（初始 -96dB）→ level_detect → wav_out，
    控制链 lvl:level → g:gain_db 闭环。无链基线增益保持 -96dB（近静默），输出必须不同。
    """
    name = f"test_{uuid.uuid4().hex[:8]}"
    base = f"test_{uuid.uuid4().hex[:8]}"
    try:
        resp = client.post("/api/projects", json={"name": name, "from_example": "recycled/legacy-2026-12/control_link_demo"})
        assert resp.status_code == 201, resp.text
        out = ROOT / "workspace" / name / "outputs" / "test_output.wav"

        # 动态路径
        resp = client.post(f"/api/projects/{name}/run")
        assert resp.status_code == 200 and resp.json()["status"] == "ok", resp.text
        dynamic_bytes = out.read_bytes()

        # 生成路径（静态编译工程，含两相快照 control_tick）
        resp = client.post(f"/api/projects/{name}/run_generated")
        assert resp.status_code == 200, resp.text
        result = resp.json()
        assert result["mode"] == "generated"
        assert result["status"] == "ok", result["stderr"]
        generated_bytes = out.read_bytes()

        assert len(generated_bytes) == len(dynamic_bytes)
        assert generated_bytes == dynamic_bytes, "含控制链的生成路径与动态路径输出不一致"

        # 无链基线：同图去掉 control_connections，增益保持 -96dB → 输出必须不同
        resp = client.post("/api/projects", json={"name": base, "from_example": "recycled/legacy-2026-12/control_link_demo"})
        assert resp.status_code == 201, resp.text
        doc = client.get(f"/api/projects/{base}").json()  # GET 直接返回文档本体
        doc.pop("control_connections", None)
        resp = client.put(f"/api/projects/{base}", json=doc)
        assert resp.status_code == 200, resp.text
        base_out = ROOT / "workspace" / base / "outputs" / "test_output.wav"
        resp = client.post(f"/api/projects/{base}/run")
        assert resp.status_code == 200 and resp.json()["status"] == "ok", resp.text
        assert base_out.read_bytes() != dynamic_bytes, "控制链未生效（与无链基线输出相同）"
    finally:
        client.delete(f"/api/projects/{name}")
        client.delete(f"/api/projects/{base}")


@pytest.mark.skipif(
    not (ROOT / "build" / "orpheus_runtime.exe").exists()
    or not (ROOT / "build" / "components").exists(),
    reason="runtime and components not built",
)
def test_run_returns_probe_readback(client):
    """signal_gen(0.5 sine) -> probe_rms -> wav_out: run response carries RMS value."""
    name = f"test_{uuid.uuid4().hex[:8]}"
    try:
        resp = client.post("/api/projects", json={"name": name, "from_example": "recycled/legacy-2026-12/signal_probe_wav"})
        assert resp.status_code == 201, resp.text
        resp = client.post(f"/api/projects/{name}/run")
        assert resp.status_code == 200, resp.text
        result = resp.json()
        assert result["status"] == "ok", result["stderr"]

        probes = result["probes"]
        rms_entries = [p for p in probes if p["node"] == "rms" and p["param"] == "rms"]
        assert len(rms_entries) == 1, f"missing probe readback: {probes}"
        # 0.5 amplitude sine -> RMS ~ 0.354
        assert 0.3 < rms_entries[0]["value"] < 0.4
    finally:
        client.delete(f"/api/projects/{name}")


@pytest.mark.skipif(not (ROOT / "build" / ("orpheus_rt_host.exe" if sys.platform == "win32" else "orpheus_rt_host")).exists(), reason="rt_host not built")
def test_device_refresh_bypasses_cache_retains_last_success_on_failure(client, monkeypatch):
    calls = []
    replies = iter([
        {"capture": [{"name": "Mic"}], "playback": [{"name": "Speaker"}]},
        None,
        {"capture": [], "playback": [{"name": "New speaker"}]},
    ])
    def run(args, **kwargs):
        assert args[1:] == ["--list-devices"]
        calls.append(args)
        result = next(replies)
        return subprocess.CompletedProcess(args, 0 if result is not None else 1, json.dumps(result), "enumeration failed")
    monkeypatch.setattr(subprocess, "run", run)
    first = client.get("/api/devices")
    assert first.status_code == 200
    assert client.get("/api/devices").json() == first.json() and len(calls) == 1
    assert client.get("/api/devices?refresh=2").status_code == 422 and len(calls) == 1
    assert client.get("/api/devices?refresh=1").status_code == 500 and len(calls) == 2
    assert client.get("/api/devices").json() == first.json() and len(calls) == 2
    changed = client.get("/api/devices?refresh=1")
    assert changed.json()["capture"] == [] and changed.json()["playback"][0]["name"] == "New speaker"
    assert client.get("/api/devices").json() == changed.json() and len(calls) == 3


@pytest.mark.skipif(sys.platform != "win32" or not (ROOT / "build" / "orpheus_rt_host.exe").exists(), reason="Windows rt_host not built")
def test_device_enumeration_reports_windows_loader_failure(client, monkeypatch):
    def run(args, **kwargs):
        assert args[1:] == ["--list-devices"]
        return subprocess.CompletedProcess(args, 0xC0000139, "", "")
    monkeypatch.setattr(subprocess, "run", run)
    response = client.get("/api/devices?refresh=1")
    assert response.status_code == 500
    assert "0xC0000139 STATUS_ENTRYPOINT_NOT_FOUND" in response.json()["detail"]
    assert "DLL dependencies" in response.json()["detail"]
    assert f"Host executable: {ROOT / 'build' / 'orpheus_rt_host.exe'}" in response.json()["detail"]
