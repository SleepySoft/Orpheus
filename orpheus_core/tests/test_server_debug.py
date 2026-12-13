"""ADR-0007 服务边界：真实工程编译及子进程管道，假宿主绝不触碰音频设备。"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from orpheus_core.server import app, debug_session
from orpheus_core.server.edit_lease import EDIT_HEADER
from orpheus_core.server.session_manager import RuntimeSessionManager


ROOT = Path(__file__).resolve().parents[2]
BASE = "/api/projects/demo"
API = BASE + "/debug"
OPEN = {"source": "synthetic", "capture_seconds": 2}

# 只有此子进程是替身；覆盖真实 stdin/stdout、错误收尾、回收及计划隔离。
_FAKE = """
import json, sys, time
from pathlib import Path
log = Path(sys.argv[1])
state, pause = 'READY_PAUSED', 0
for line in sys.stdin:
    q = json.loads(line)
    op = q['op']
    with log.open('a', encoding='utf-8') as f:
        print(op, file=f)
    if op == 'start':
        state, pause = 'PAUSED', 1
    if op == 'step_tick':
        pause += 1
    if op == 'stop':
        state = 'STOPPED'
    if op == 'pause':
        time.sleep(30)
    result = dict(id=q['id'], ok=True, state=state, run_id=1, pause_id=pause,
                  source='synthetic', sample_rate=48000, block_size=32)
    if op == 'history':
        result['history'] = {'run_id': q.get('capture_run_id', 1), 'samples': [0.25, 0.5]}
        if q.get('start_frame') == 99:
            del result['history']['run_id']
    if op == 'step_out':
        result.update(ok=False, error='no parent')
    if op == 'step_over':
        result['id'] += 1
    if op == 'continue':
        state = 'STOPPED'
        result.update(state=state, reason='WORKER_FAILED')
    print(json.dumps(result), flush=True)
    if state == 'STOPPED':
        break
"""


@pytest.fixture
def rig(tmp_path, monkeypatch):
    project = tmp_path / "workspace" / "demo"
    project.mkdir(parents=True)
    builtin = Path("components/orpheus/builtin")
    for cid in ("device_in", "gain", "device_out", "wav_out"):
        shutil.copytree(ROOT / builtin / cid, tmp_path / builtin / cid)
    doc = {
        "version": "0.1.0", "target": "win", "flow_mode": "task_sequence",
        "sample_rate": 48000, "block_size": 32,
        "graph": {
            "nodes": [
                {"id": "src", "component": "orpheus.builtin.device_in", "params": {"channels": 2}},
                {"id": "gain", "component": "orpheus.builtin.gain", "params": {"channels": 2}},
                {"id": "out", "component": "orpheus.builtin.device_out", "params": {"channels": 2}},
            ],
            "connections": [{"from": "src:out", "to": "gain:in"},
                            {"from": "gain:out", "to": "out:in"}],
        },
    }
    path = project / "project.yaml"
    plan = project / "project.plan.json"
    plan.write_text("原有计划", encoding="utf-8")
    path.write_text(json.dumps(doc), encoding="utf-8")
    builds, children = [], []
    log = tmp_path / "received.txt"
    original = subprocess.Popen

    def launch(args, **kwargs):
        temporary = Path(args[1])
        assert temporary.name == "plan.json" and not temporary.is_relative_to(project)
        assert json.loads(temporary.read_text(encoding="utf-8"))["entry_nodes"] == ["src"]
        assert args[2] == str(tmp_path / "build" / "components")
        assert args[3:] == ["--source", "synthetic", "--capture-seconds", "2"]
        proc = original([sys.executable, "-u", "-c", _FAKE, str(log)], **kwargs)
        children.append((proc, temporary.parent))
        return proc

    def build(self, target, output, before_build):
        assert target == "orpheus_debug_host"
        before_build()
        builds.append(output)
        return output

    monkeypatch.setattr(app.ComponentBuilder, "build_runtime_target", build)
    monkeypatch.setattr(app, "component_status", lambda *_: {"build": {"current": True}})
    monkeypatch.setattr(subprocess, "Popen", launch)
    server = app.create_app(tmp_path)
    yield SimpleNamespace(server=server, log=log, builds=builds, children=children, doc=doc, path=path)
    assert plan.read_text(encoding="utf-8") == "原有计划"
    assert not (project / "logs").exists()
    for proc, directory in children:
        assert proc.poll() is not None and not directory.exists()


def acquire(client):
    client.headers[EDIT_HEADER] = client.post("/api/editor/acquire", json={}).json()["token"]


def opened(client):
    acquire(client)
    result = client.post(API + "/open", json=OPEN)
    assert result.status_code == 200, result.text
    assert result.headers["cache-control"] == "no-store"
    status = result.json()
    assert status["state"] == "READY_PAUSED"
    assert [n["id"] for n in status["nodes"]] == ["src", "gain", "out"]
    assert status["nodes"][1]["outputs"] == ["out"]
    return {"session_id": status["session_id"]}


def test_lease_isolation_and_single_writer(rig):
    with TestClient(rig.server, client=("127.0.0.1", 50000)) as c:
        assert c.get(API + "/status").status_code == 409
        assert c.post(API + "/open", json=OPEN).status_code == 409
        key = opened(c)
        assert rig.log.read_text().splitlines() == ["status"]
        assert c.post(API + "/open", json=OPEN).status_code == 409
        for suffix in ("/run", "/run_generated", "/rt/start"):
            assert c.post(BASE + suffix).status_code == 409
        assert c.delete(BASE).status_code == 409
        assert c.get(API + "/status").headers["cache-control"] == "no-store"
        assert c.post(API + "/close", json={"session_id": "旧会话"}).status_code == 409
        assert c.post(API + "/command", json={"op": "start"}).status_code == 409
        assert c.post(API + "/close", json=key).json()["complete"]
        assert c.get(API + "/status").json()["state"] == "closed"
        assert rig.log.read_text().splitlines() == ["status", "status", "stop"]
        new = opened(c)
        assert key != new
        assert c.post(API + "/command", json={**key, "op": "start"}).status_code == 409
    assert rig.log.read_text().splitlines()[-1] == "stop"


def test_commands_are_scoped_validated_and_deduplicated(rig):
    with TestClient(rig.server, client=("127.0.0.1", 50000)) as c:
        key = opened(c)

        def call(op, **kw):
            return c.post(API + "/command", json={**key, "op": op, **kw})

        for args in ({"op": "raw"}, {"op": "start", "path": "x"}, {"op": "stop", "id": 2},
                     {"op": "watch", "node": "other"}, {"op": "watch", "node": "gain", "port": "missing"},
                     {"op": "history", "start_frame": 0, "count": 1025}, {"op": "status", "limit": 129},
                     {"op": "history", "start_frame": 0, "count": 1, "capture_run_id": 0},
                     {"op": "status", "capture_run_id": 1},
                     {"op": "step_tick", "run_id": 1}, {"op": "pause", "command_id": True}):
            assert call(**args).status_code == 400
        assert call("breakpoint", node="gain", kind="PUBLISH", port="out").is_success
        assert call("watch", node="gain", port="in").is_success
        assert call("start").json()["pause_id"] == 1
        assert call("step_out", run_id=1, pause_id=1).status_code == 409
        move = {"run_id": 1, "pause_id": 1, "command_id": 1_800_000_000_123}
        reply = call("step_tick", **move)
        assert reply.json()["pause_id"] == 2
        assert call("step_tick", **move).json() == reply.json()
        assert call("continue", **move).status_code == 409
        assert call("step_tick", run_id=1, pause_id=1).status_code == 409
        assert call("step_tick", run_id=99, pause_id=2).status_code == 409
        assert call("step_tick", run_id=1, pause_id=2, expected_state_revision=0).status_code == 409
        assert call("history", start_frame=0, count=1).json()["history"]["samples"] == [0.25, 0.5]
        assert call("history", start_frame=0, count=1, capture_run_id=1).json()["history"]["run_id"] == 1
        assert call("history", start_frame=99, count=1, capture_run_id=1).status_code == 409
        assert "history" not in c.get(API + "/status").json()
        assert call("stop").json()["state"] == "STOPPED"
        assert c.get(API + "/status").json()["complete"]
        assert call("start").status_code == 409
        assert rig.log.read_text().splitlines().count("step_tick") == 1


def test_unsupported_source_target_and_side_effects_never_build(rig):
    with TestClient(rig.server, client=("127.0.0.1", 50000)) as c:
        acquire(c)
        for bad in ({}, {"source": "remote"}, {**OPEN, "executable": "x"},
                    {**OPEN, "capture_seconds": True}, {**OPEN, "capture_seconds": 11}):
            assert c.post(API + "/open", json=bad).status_code == 400

        def refused(doc):
            rig.path.write_text(json.dumps(doc), encoding="utf-8")
            response = c.post(API + "/open", json=OPEN)
            assert response.status_code == 400, response.text

        refused({**rig.doc, "target": "dsp"})
        refused({**rig.doc, "tasks": [{"id": "a"}, {"id": "b"}]})
        nodes = rig.doc["graph"]["nodes"]
        nodes[0]["params"]["device"] = "named"
        refused(rig.doc)
        del nodes[0]["params"]["device"]
        nodes[0]["params"]["source"] = "loopback"
        refused(rig.doc)
        del nodes[0]["params"]["source"]
        nodes[2]["component"] = "orpheus.builtin.wav_out"
        nodes[2]["params"]["file_path"] = "side-effect.wav"
        refused(rig.doc)
        assert not rig.builds and not rig.children


def test_remote_client_rejected_even_with_editor_lease(rig):
    with TestClient(rig.server, client=("192.0.2.1", 8080)) as c:
        acquire(c)
        assert c.post(API + "/open", json=OPEN).status_code == 403
        assert c.get(API + "/status").status_code == 403
        assert not rig.builds


def test_owner_lost_stops_child_and_hides_samples(rig):
    with TestClient(rig.server, client=("127.0.0.1", 50000)) as c:
        opened(c)
        c.headers[EDIT_HEADER] = c.post("/api/editor/acquire", json={"takeover": True}).json()["token"]
        result = c.get(API + "/status")
        assert result.status_code == 409 or result.json()["state"] == "closed"
        assert rig.children[-1][0].wait(timeout=5) == 0
        assert rig.log.read_text().splitlines() == ["status", "stop"]


@pytest.mark.parametrize("op, expected", [("pause", 504), ("step_over", 503)])
def test_timeout_or_mismatched_reply_kills_only_this_host(rig, monkeypatch, op, expected):
    with TestClient(rig.server, client=("127.0.0.1", 50000)) as c:
        key = opened(c)
        assert c.post(API + "/command", json={**key, "op": "start"}).is_success
        monkeypatch.setattr(debug_session, "_REPLY_SECONDS", .25)
        result = c.post(API + "/command", json={**key, "op": op, "run_id": 1, "pause_id": 1})
        assert result.status_code == expected, result.text
        assert not c.get(API + "/status").json()["complete"]
        assert not rig.children[-1][1].exists()


def test_terminal_reply_preserves_worker_failure(rig):
    with TestClient(rig.server, client=("127.0.0.1", 50000)) as c:
        key = opened(c)
        assert c.post(API + "/command", json={**key, "op": "start"}).is_success
        result = c.post(API + "/command", json={**key, "op": "continue", "run_id": 1, "pause_id": 1})
        assert result.status_code == 200, result.text
        assert result.json()["state"] == "STOPPED" and result.json()["complete"]
        assert not rig.children[-1][1].exists()
        assert c.get(API + "/status").json()["reason"] == "WORKER_FAILED"


def test_source_mismatch_reaps_unstarted_host_and_releases_reservation(rig, monkeypatch):
    with TestClient(rig.server, client=("127.0.0.1", 50000)) as c:
        acquire(c)
        with monkeypatch.context() as m:
            m.setitem(globals(), "_FAKE", _FAKE.replace("source='synthetic'", "source='device'"))
            assert c.post(API + "/open", json=OPEN).status_code == 503
            assert not rig.children[-1][1].exists()
            assert c.get(API + "/status").json()["state"] == "closed"
            assert rig.log.read_text().splitlines() == ["status"]
        opened(c)


def test_admission_rejects_pending_or_running_local_device_only():
    rt = RuntimeSessionManager()
    debug = debug_session.DebugSessionManager(None, None, rt, None)
    with debug.starting("regular", True), pytest.raises(HTTPException, match="409"):
        debug.open("demo", "token", OPEN, None, None)
    rt.adopt("regular", SimpleNamespace(running=True, uses_audio_device=True))
    with pytest.raises(HTTPException, match="409"):
        debug.open("demo", "token", OPEN, None, None)
    debug.opening = "demo"
    with pytest.raises(HTTPException, match="409"), debug.starting("regular", True):
        pass
    with debug.starting("another", False):
        pass
