"""Per-project launch reservations and execution-time editor boundaries."""
import importlib
import shutil
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from fastapi.testclient import TestClient

from editor_client import EditorClient
from orpheus_core.compiler import CompileError, GraphCompiler
from orpheus_core.server.session_manager import RuntimeSessionManager

ROOT = Path(__file__).resolve().parents[2]


class Session:
    def __init__(self, running=True):
        self.running = running
        self.closed = 0
        self.stopped = 0
        self.session_id = "test-session"
        self.bulk_writes = []
    def write_bulk(self, node, key, values):
        self.bulk_writes.append((node, key, values))
    def write_bulk_id(self, data_id, values):
        self.bulk_writes.append((data_id, values))
    def snapshot(self):
        return {"running": self.running, "session_id": self.session_id,
                "logs": ["historical"], "probes": {"old": 1},
                "execution": {"environment": "active"}}
    def close(self):
        self.closed += 1
        self.running = False
    def stop(self):
        self.stopped += 1
        self.running = False


@pytest.fixture
def rig(tmp_path, monkeypatch):
    module = importlib.import_module("orpheus_core.server.app")
    for cname in ("signal_gen", "null_sink"):
        rel = Path("components/orpheus/builtin") / cname
        shutil.copytree(ROOT / rel, tmp_path / rel)
    for name in ("a", "b"):
        folder = tmp_path / "workspace" / name
        folder.mkdir(parents=True)
        (folder / "project.yaml").write_text(yaml.safe_dump({
            "version": "0.1.0", "models": [], "active_environment": "active",
            "sample_rate": 48000, "block_size": 24, "flow_mode": "task_sequence",
            "graph": {"nodes": [
                {"id": "source", "component": "orpheus.builtin.signal_gen",
                 "params": {"channels": 1, "frequency": 100.0, "duration_s": 5}},
                {"id": "sink", "component": "orpheus.builtin.null_sink", "params": {"channels": 1}},
            ], "connections": [{"from": "source:out", "to": "sink:in"}]},
        }), encoding="utf8")
    manager = RuntimeSessionManager()
    monkeypatch.setattr(module, "RuntimeSessionManager", lambda: manager)
    return SimpleNamespace(app=module.create_app(tmp_path), manager=manager, root=tmp_path)


def _saved(client, base):
    response = client.get(base)
    assert response.is_success, response.text
    return response.json(), response.headers["ETag"]


def _put(client, base, doc, revision):
    return client.put(base, headers={"If-Match": revision}, json=doc)


def _blocked_entries(client, base):
    for operation in ("run", "run-generated", "rt-start", "debug-open"):
        result = client.post(base + "/jobs", json={"operation": operation, "pace": True})
        assert result.status_code == 409, (operation, result.text)
    for endpoint, body in (("/run", None), ("/run_generated", None),
                           ("/rt/start", {"target": "local"}), ("/debug/open", {"source": "graph"})):
        r = client.post(base + endpoint, json=body)
        assert r.status_code == 409, (endpoint, r.text)


def _finished(client, job):
    end = time.monotonic() + 5
    while time.monotonic() < end:
        status = client.get("/api/jobs/" + job).json()
        if status["state"] != "running":
            return status
        time.sleep(.02)
    pytest.fail("worker did not finish")


def test_active_native_guard_allows_hot_save_and_other_project(rig, monkeypatch):
    a = Session()
    rig.manager.adopt("a", a)
    calls = []
    def forbidden(*args, **kwargs):
        calls.append("compile")
        raise AssertionError("duplicate launch reached compiler")
    monkeypatch.setattr(GraphCompiler, "compile", forbidden)
    with EditorClient(rig.app, client=("127.0.0.1", 50000)) as client:
        base = "/api/projects/a"
        assert client.get(base + "/rt/status").json()["running"]
        assert TestClient(rig.app).get(base + "/rt/status").is_success  # refresh/read-only client
        _blocked_entries(client, base)
        assert not calls
        doc, rev = _saved(client, base)
        doc["active_environment"] = "different"
        assert _put(client, base, doc, rev).status_code == 409
        assert client.delete(base).status_code == 409
        assert a.running and a.stopped == 0 and a.closed == 0
        doc, rev = _saved(client, base)
        doc["graph"]["nodes"][0]["params"]["frequency"] = 123.0
        assert _put(client, base, doc, rev).is_success  # same-environment live setting persistence
        assert _saved(client,base)[0]["graph"]["nodes"][0]["params"]["frequency"] == 123.0
        # Independent cached project launches are not globally excluded.
        token = rig.manager.reserve("b")
        rig.manager.release("b", token)
        assert client.post(base + "/rt/stop").is_success
        assert a.stopped == 1
        assert client.delete(base).is_success
        assert a.closed == 1
        assert rig.manager.get("a") is None


def test_job_reserved_before_compile_and_released_on_failure(rig, monkeypatch):
    entered, unblock = threading.Event(), threading.Event()
    calls = []
    def compile_blocked(self, *args, **kwargs):
        calls.append("compile")
        entered.set()
        assert unblock.wait(5)
        raise CompileError("intentional test compile failure")
    monkeypatch.setattr(GraphCompiler, "compile", compile_blocked)
    # A stopped previous session is present: refresh must not restore its data.
    rig.manager.adopt("a", Session(running=False))
    with EditorClient(rig.app, client=("127.0.0.1", 50000)) as client:
        base = "/api/projects/a"
        result = client.post(base + "/jobs", json={"operation": "run", "pace": True})
        assert result.is_success, result.text
        job = result.json()["job_id"]
        try:
            assert entered.wait(3)
            starting = client.get(base + "/rt/status").json()
            assert starting == {"running": False, "starting": True, "logs": [], "probes": {}}
            _blocked_entries(client, base)
            assert calls == ["compile"]
            doc, rev = _saved(client, base)
            assert _put(client, base, doc, rev).status_code == 409  # even same env until build starts
            doc["active_environment"] = "different"
            assert _put(client, base, doc, rev).status_code == 409
            assert client.delete(base).status_code == 409
            # A second independent project can reserve while a is pending.
            other = rig.manager.reserve("b")
            rig.manager.release("b", other)
        finally:
            unblock.set()
        finished = _finished(client, job)
        assert finished["state"] == "error"
        assert not rig.manager.is_busy("a")
        assert not client.get(base + "/rt/status").json()["starting"]
        # Direct run compile failure must release too.
        assert client.post(base + "/run", params={"pace": True}).status_code == 400
        assert not rig.manager.is_busy("a")
        doc, rev = _saved(client, base)
        doc["active_environment"] = "changed-after-failure"
        assert _put(client, base, doc, rev).is_success


def test_thread_spawn_failure_releases_reservation(rig, monkeypatch):
    with EditorClient(rig.app, client=("127.0.0.1", 50000), raise_server_exceptions=False) as client:
        original = threading.Thread.start
        def fail_job(thread):
            if thread.name.startswith("orpheus-job-"):
                raise RuntimeError("synthetic thread start failure")
            return original(thread)
        monkeypatch.setattr(threading.Thread, "start", fail_job)
        r = client.post("/api/projects/a/jobs", json={"operation": "run", "pace": True})
        assert r.status_code == 500
        assert not rig.manager.is_busy("a")
        assert not client.get("/api/projects/a/rt/status").json()["starting"]


def test_reservation_tokens_and_still_live_pid_are_safe():
    manager = RuntimeSessionManager()
    old = manager.reserve("a")
    manager.release("a", old)
    newer = manager.reserve("a", runtime=False)
    manager.release("a", old)
    assert manager.is_reserved("a") and not manager.is_starting("a")
    manager.release("a", newer)
    disconnected = Session(running=False)
    process = SimpleNamespace(returncode=None)
    process.poll = lambda: process.returncode
    disconnected.proc = process
    disconnected.uses_audio_device = True
    disconnected.uses_local_component_build = True
    manager.adopt("a", disconnected)
    assert manager.is_busy("a")
    assert manager.has_device_session() and manager.running_names() == ["a"]
    with pytest.raises(RuntimeError):
        manager.reserve("a")
    manager.forget_stopped("a")
    assert manager.get("a") is disconnected and not disconnected.closed
    process.returncode = 0
    assert not manager.has_device_session() and manager.running_names() == []
    manager.forget_stopped("a")
    assert manager.get("a") is None and disconnected.closed == 1

def test_bulk_writes_bind_optional_runtime_session_id(rig):
    session = Session()
    rig.manager.adopt("a", session)
    with EditorClient(rig.app) as client:
        base = "/api/projects/a/rt"
        for route, body in (("/bulk", {"node": "source", "key": "values", "values": [1, 2]}),
                            ("/write_bulk", {"id": 42, "values": [3, 4]})):
            wrong = client.post(base + route, json={**body, "session_id": "old-session"})
            assert wrong.status_code == 409
            good = client.post(base + route, json={**body, "session_id": session.session_id})
            assert good.is_success
            assert client.post(base + route, json=body).is_success  # old SDK compatibility
        assert len(session.bulk_writes) == 4
