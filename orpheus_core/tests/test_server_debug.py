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
import yaml
from fastapi import HTTPException
from fastapi.testclient import TestClient

from orpheus_core.server import app, debug_session
from orpheus_core.server.edit_lease import EDIT_HEADER
from orpheus_core.server.session_manager import RuntimeSessionManager


ROOT = Path(__file__).resolve().parents[2]
BASE = "/api/projects/demo"
API = BASE + "/debug"
OPEN = {"source": "synthetic", "capture_seconds": 2}
REPLAY = {"source": "host_replay", "capture_seconds": 2}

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
    if sys.argv[2] == 'host-replay':
        result.update(source='host-replay', feed='retained', muted=True,
                      capture=dict(start_frame=0, end_frame=96000, capacity_frames=96000,
                                   channels=32, frozen=True, sealed=True),
                      host_replay=dict(task_id='task_program_clock', synthetic=True, inputs=[
                          dict(node='vehicle', port='in', channel_offset=0, channels=2, samples_per_tick=64),
                          dict(node='audio_in', port='in', channel_offset=2, channels=30, samples_per_tick=960),
                      ]))
    if sys.argv[2] == 'graph':
        result.update(source='graph', feed='graph')
    if op == 'history':
        result['history'] = {'run_id': q.get('capture_run_id', 1), 'samples': [0.25, 0.5]}
        if q.get('start_frame') == 99:
            del result['history']['run_id']
    if op in ('watch', 'breakpoint') and q.get('node') == 'src':
        result.update(ok=False, error='rejected')
    if op == 'step_out':
        result.update(ok=False, error='no parent')
    if op == 'step_over':
        result['id'] += 1
    if op == 'continue' and 'host_replay' in result:
        result['host_replay']['terminal'] = True
        result['reason'] = 'END'
    elif op == 'continue':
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
    for cid in ("device_in", "gain", "device_out", "wav_out", "task_source", "host_audio", "host_tone", "signal_gen",
                "null_sink", "delay_line", "channel_selector", "audio_reblock_fifo"):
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
        raw = temporary.read_text(encoding="utf-8")
        assert '"source_path"' not in raw
        entry = json.loads(raw)["entry_nodes"]
        assert entry in (["src"], ["program_clock"], ["test_input"], ["oscillator"])
        if entry == ["test_input"]:
            fixture = json.loads(raw)
            assert fixture["nodes"] == ["test_input", "component_under_test", "test_output"]
            assert fixture["node_configs"]["component_under_test"]["params"]["gain_db"] == -6
            assert fixture["graph_parameter_slots"] == [
                {"node": "component_under_test", "port": "gain_db_slot", "kind": "float", "value": -12},
            ]
        source = ("host-replay" if entry == ["program_clock"] else "graph"
                  if entry in (["test_input"], ["oscillator"]) else "synthetic")
        assert args[2] == str(tmp_path / "build" / "components")
        assert args[3:] == ["--source", source] + ([] if source == "graph" else ["--capture-seconds", "2"])
        proc = original([sys.executable, "-u", "-c", _FAKE, str(log), source], **kwargs)
        children.append((proc, temporary.parent))
        return proc

    def build(self, component_ids, *, runtime_target=None, before_build=None, on_progress=None):
        assert runtime_target is not None
        target, output = runtime_target
        assert target == "orpheus_debug_host"
        assert component_ids
        before_build()
        builds.append(output)
        return []

    monkeypatch.setattr(app.ComponentBuilder, "build_components", build)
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


def test_closed_status_checks_saved_inputs_without_opening_a_session(rig):
    with TestClient(rig.server, client=("127.0.0.1", 50000)) as c:
        acquire(c)
        status = c.get(API + "/status").json()
        assert status["state"] == "closed"
        options = status["input_options"]
        assert options["synthetic"] == {"max_capture_seconds": 10}
        if sys.platform == "win32":
            assert options["device"] == options["synthetic"]
        else:
            assert "Windows" in options["device"]["reason"]
        assert "reason" in options["host_replay"]
        assert not rig.builds and not rig.children


def test_component_fixture_is_in_memory_and_uses_saved_instance_parameters(rig):
    rig.doc["graph"]["nodes"][1]["params"]["gain_db"] = -6
    rig.doc["graph_parameter_slots"] = {"gain:gain_db_slot": -12}
    rig.path.write_text(json.dumps(rig.doc), encoding="utf-8")
    saved = rig.path.read_bytes()
    with TestClient(rig.server, client=("127.0.0.1", 50000)) as c:
        acquire(c)
        assert c.get(API + "/component", params={"node": "src"}).status_code == 400
        preview = c.get(API + "/component", params={"node": "gain"})
        assert preview.status_code == 200, preview.text
        body = preview.json()
        nodes = body["document"]["graph"]["nodes"]
        assert [node["id"] for node in nodes] == ["test_input", "component_under_test", "test_output"]
        assert [node["component"] for node in nodes] == [
            "orpheus.builtin.signal_gen", "orpheus.builtin.gain", "orpheus.builtin.null_sink",
        ]
        assert nodes[1]["params"] == {"channels": 2, "gain_db": -6}
        assert body["document"]["graph_parameter_slots"] == {"component_under_test:gain_db_slot": -12}
        assert not rig.builds and not rig.children
        fixture = {"source": "graph", "component_node": "gain", "project_revision": body["project_revision"]}
        assert c.post(API + "/open", json={**fixture, "source": "device"}).status_code == 400
        assert c.post(API + "/open", json={**fixture, "project_revision": "过期"}).status_code == 409
        assert not rig.builds and not rig.children
        opened = c.post(API + "/open", json=fixture)
        assert opened.status_code == 200, opened.text
        status = opened.json()
        assert status["component_node"] == "gain"
        assert status["source"] == "graph" and not status["capabilities"]["history"]
        assert status["project_revision"] == body["project_revision"]
        assert status["breakpoint"] == {"node": "component_under_test", "kind": "PUBLISH", "port": ""}
        assert c.post(API + "/close", json={"session_id": status["session_id"]}).json()["complete"]
    assert rig.path.read_bytes() == saved


def test_original_sine_source_is_read_without_replacement(rig):
    nodes = rig.doc["graph"]["nodes"]
    nodes[0].update(id="oscillator", component="orpheus.builtin.signal_gen",
                    params={"channels": 2, "frequency": 750, "duration_s": 0.002})
    nodes[-1]["component"] = "orpheus.builtin.null_sink"
    rig.doc["graph"]["connections"][0]["from"] = "oscillator:out"
    rig.path.write_text(json.dumps(rig.doc), encoding="utf-8")
    with TestClient(rig.server, client=("127.0.0.1", 50000)) as c:
        acquire(c)
        options = c.get(API + "/status").json()["input_options"]
        assert options["original_source"] == "graph" and options["graph"] == {"available": True}
        assert not rig.builds and not rig.children
        assert c.post(API + "/open", json=OPEN).status_code == 400
        response = c.post(API + "/open", json={"source": "graph"})
        assert response.status_code == 200, response.text
        ready = response.json()
        assert ready["nodes"][0]["component"] == "orpheus.builtin.signal_gen"
        assert ready["source"] == "graph" and ready["feed"] == "graph"
        assert not ready["capabilities"]["history"] and not ready["capabilities"]["return_live"]
        assert "capture" not in ready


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
        assert call("next_audio", run_id=1, pause_id=0).status_code == 400
        unsupported = call("next_audio", run_id=1, pause_id=1)
        assert unsupported.status_code == 409 and "不支持该操作" in unsupported.json()["detail"]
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


def replay_example():
    path = Path(__file__).with_name("fixtures") / "13_host_replay_debug.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def fifo_example():
    path = Path(__file__).with_name("fixtures") / "14_fifo_step_debug.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def test_fifo_experiment_only_allows_one_final_tick_and_one_real_write(rig):
    with TestClient(rig.server, client=("127.0.0.1", 50000)) as c:
        acquire(c)

        def refused(doc):
            rig.path.write_text(json.dumps(doc), encoding="utf-8")
            result = c.post(API + "/open", json=REPLAY)
            assert result.status_code == 400, result.text

        for key, value in (("capacity_frames", 128), ("input_frames", 24), ("output_frames", 64)):
            doc = fifo_example()
            node = next(n for n in doc["graph"]["nodes"] if n["id"] == "fifo_program")
            node["params"][key] = value
            refused(doc)
        doc = fifo_example()
        for n in doc["graph"]["nodes"]:
            if n["id"] == "select_ch0":
                n["params"].update(channels_out=2, indices="0,1")
            if n["id"] in ("fifo_program", "audio_out"):
                n["params"]["channels"] = 2
        refused(doc)
        for edges in ([0, 1], [0, 2, 1], [0, 1, 2, 2]):
            doc = fifo_example()
            doc["drive_connections"] = [doc["drive_connections"][i] for i in edges]
            refused(doc)
        doc = fifo_example()
        doc["graph"]["connections"] = [e for e in doc["graph"]["connections"] if e["to"] != "fifo_program:in"]
        refused(doc)
        doc = fifo_example()
        extra = next(n for n in doc["graph"]["nodes"] if n["id"] == "fifo_program")
        doc["graph"]["nodes"].append({**extra, "id": "extra_fifo"})
        doc["graph"]["connections"][-1]["to"] = "extra_fifo:in"
        doc["graph"]["connections"].append({"from": "extra_fifo:out", "to": "audio_out:in"})
        doc["drive_connections"].append({"from": "program_clock:out", "to": "extra_fifo:tick"})
        refused(doc)
        doc = fifo_example()
        doc["graph"]["connections"].append({"from": "fifo_program:out", "to": "select_ch0:base"})
        refused(doc)
        assert not rig.builds and not rig.children

        rig.path.write_text(json.dumps(fifo_example()), encoding="utf-8")
        assert c.post(API + "/open", json=OPEN).status_code == 400
        response = c.post(API + "/open", json=REPLAY)
        assert response.is_success, response.text
        fifo = next(n for n in response.json()["nodes"] if n["id"] == "fifo_program")
        assert fifo["state_info"]["level"]["unit"] == fifo["state_info"]["head"]["unit"] == "帧"
        assert fifo["signatures"]["tick"]["type"] == "trigger"
        assert fifo["inputs"] == ["in", "tick"] and fifo["outputs"] == ["out"]


def test_legacy_host_never_receives_next_call_or_snapshot(rig):
    with TestClient(rig.server, client=("127.0.0.1", 50000)) as c:
        key = opened(c)
        start = c.post(API + "/command", json={**key, "op": "start"}).json()
        assert not start["capabilities"]["snapshot"] and not start["capabilities"]["next_call"]
        for command in (
            {"op": "next_call", "pause_id": 1},
            {"op": "snapshot", "snapshot_id": 7, "seq": 8, "node": "gain", "direction": "input", "port": "in"},
        ):
            reply = c.post(API + "/command", json={**key, "run_id": 1, **command})
            assert reply.status_code == 409
        assert rig.log.read_text().splitlines() == ["status", "start"]


def test_next_call_and_read_only_snapshot_have_separate_identities(rig, monkeypatch):
    rig.path.write_text(json.dumps(fifo_example()), encoding="utf-8")
    marker = "    print(json.dumps(result), flush=True)"
    extra = """
    result['inspection_limits'] = dict(snapshot_samples=32768, next_call=True)
    if op == 'next_call':
        assert q['run_id'] == 1 and q['pause_id'] == pause
        pause += 1
        result.update(pause_id=pause)
    if pause:
        result['current'] = dict(kind='ENTER' if pause == 1 else 'TICK_END', seq=12 if pause == 1 else 34)
    if op == 'snapshot':
        assert set(q) == {'id', 'op', 'run_id', 'snapshot_id'}
        number = q['snapshot_id']
        payload = dict(status='ok', snapshot_id=number, run_id=1, seq=12, node='audio_in',
                       direction='input', port='in', kind='ENTER', channels=30, valid_frames=32,
                       format='f32', stride=30, samples=[None] + [0.125]*959, non_finite=1)
        if number == 8:
            payload = dict(status='expired', run_id=1, snapshot_id=number)
        if number == 9:
            payload['run_id'] = 2
        if number == 10:
            payload['snapshot_id'] = 11
        if number == 11:
            payload['direction'] = 'output'
        if number == 12:
            payload['samples'][1] = False
        if number == 13:
            payload['samples'] = [0.125] * 32769
        if number == 14:
            payload['channels'] = 1
        if number == 15:
            payload['non_finite'] = 0
        if number == 16:
            payload.update(valid_frames=0, samples=[], non_finite=0)
        if number == 17:
            payload['kind'] = 'PUBLISH'
        result['snapshot'] = payload
"""
    monkeypatch.setitem(globals(), "_FAKE", _FAKE.replace(marker, extra + marker))
    with TestClient(rig.server, client=("127.0.0.1", 50000)) as c:
        acquire(c)
        initial = c.post(API + "/open", json=REPLAY).json()
        assert initial["capabilities"]["next_call"] and initial["capabilities"]["snapshot"]
        key = {"session_id": initial["session_id"], "run_id": initial["run_id"]}

        def command(**fields):
            return c.post(API + "/command", json={**key, **fields})

        def fetch(**fields):
            request = {"op": "snapshot", "snapshot_id": 7, "node": "audio_in", "port": "in",
                       "seq": 12, "direction": "input"}
            return command(**{**request, **fields})

        assert fetch().status_code == 409  # 尚未暂停
        first = command(op="start").json()
        assert command(op="next_call", pause_id=2).status_code == 409
        move = dict(op="next_call", pause_id=1, command_id=3, expected_state_revision=first["state_revision"])
        last = command(**move).json()
        assert last["pause_id"] == 2 and last["current"]["kind"] == "TICK_END"
        assert command(**move).json() == last
        assert command(op="next_call", pause_id=2).status_code == 409
        assert rig.log.read_text().splitlines().count("next_call") == 1
        for fields in ({"seq": 0}, {"seq": True}, {"run_id": 0}, {"snapshot_id": 1 << 53},
                       {"command_id": 12}, {"pause_id": 1}, {"expected_state_revision": 1},
                       {"port": "tick"}, {"node": "missing"}, {"direction": "output"}, {"port": []}):
            assert fetch(**fields).status_code == 400
        assert fetch(run_id=2).status_code == 409
        assert fetch(session_id="old").status_code == 409
        assert "snapshot" not in rig.log.read_text().splitlines()

        reply = fetch()
        assert reply.is_success and reply.headers["cache-control"] == "no-store"
        body = reply.json()
        assert set(body) == {"ok", "session_id", "run_id", "snapshot"}
        assert body["snapshot"]["samples"] == [None] + [0.125] * 959
        assert fetch().json() == body
        assert fetch(snapshot_id=8).json()["snapshot"] == {"status": "expired", "run_id": 1, "snapshot_id": 8}
        for fields in ({"seq": 34}, {"node": "vehicle"}, {"snapshot_id": 9},
                       {"snapshot_id": 10}, {"snapshot_id": 11}, {"snapshot_id": 17}):
            assert fetch(**fields).status_code == 409
        for number in (12, 13, 14, 15):
            assert fetch(snapshot_id=number).status_code == 502
        empty = fetch(snapshot_id=16).json()["snapshot"]
        assert empty["status"] == "ok" and empty["valid_frames"] == 0 and empty["samples"] == []
        observed = c.get(API + "/status").json()
        assert observed["state_revision"] == last["state_revision"] and observed["current"] == last["current"]
        assert "snapshot" not in observed
        assert command(op="stop", command_id=4, expected_state_revision=last["state_revision"]).is_success
        assert fetch().status_code == 409


def nested_replay():
    """同一二层复合定义使用两次，实例、内部引用、叶子和普通顶层 ID 都可以含有 __。"""
    doc = replay_example()
    graph = doc["graph"]
    leaf = graph["nodes"].pop(-2)
    assert leaf["id"] == "delay_program"
    leaf.update(id="delay__program", position={"x": 200, "y": 160})

    def composite(name, child):
        return {
            "id": name, "name": name,
            "ports": [{"id": p, "direction": direction, "maps_to": child["id"] + ":" + p}
                      for p, direction in [("in", "input"), ("out", "output")]],
            "graph": {"nodes": [child], "connections": []},
        }

    doc["subcomponents"] = [
        composite("inner", leaf),
        composite("outer", {"id": "slot__1", "component": "sub:inner", "position": {"x": 200, "y": 160}}),
    ]
    graph["nodes"][-1].update(id="audio__out", position={"x": 1640, "y": 350})
    graph["nodes"][-1:-1] = [
        {"id": "left__ear", "component": "sub:outer", "position": {"x": 1040, "y": 350}},
        {"id": "right", "component": "sub:outer", "position": {"x": 1340, "y": 350}},
    ]
    graph["connections"][-2:] = [
        {"from": "select_ch0:out", "to": "left__ear:in"},
        {"from": "left__ear:out", "to": "right:in"},
        {"from": "right:out", "to": "audio__out:in"},
    ]
    return doc


def test_nested_sources_are_bound_to_the_compiled_revision(rig):
    doc = nested_replay()
    rig.path.write_text(json.dumps(doc), encoding="utf-8")
    left, right = "left__ear__slot__1__delay__program", "right__slot__1__delay__program"
    with TestClient(rig.server, client=("127.0.0.1", 50000)) as c:
        acquire(c)
        revision = c.get(BASE).headers["ETag"]
        assert revision == c.get(BASE + "/revision").json()["revision"]
        result = c.post(API + "/open", json=REPLAY)
        assert result.status_code == 200, result.text
        first = result.json()
        assert first["project_revision"] == revision
        paths = {node["id"]: node["source_path"] for node in first["nodes"]}
        assert paths[left] == ["left__ear", "slot__1", "delay__program"]
        assert paths[right] == ["right", "slot__1", "delay__program"]
        assert paths["audio__out"] == ["audio__out"]
        assert all("params" not in node for node in first["nodes"])
        assert str(rig.path.parent) not in json.dumps(first, ensure_ascii=False).replace("\\\\", "\\")
        key = {"session_id": first["session_id"]}
        ack = c.post(API + "/command", json={**key, "op": "breakpoint", "node": right, "kind": "ENTER"})
        assert ack.json()["nodes"] == first["nodes"]

        # 把右侧复合实例换成普通节点。同一执行 ID、组件和连线，不再指向原来的子图。
        graph = doc["graph"]
        index = next(i for i, n in enumerate(graph["nodes"]) if n["id"] == "right")
        graph["nodes"][index] = {**doc["subcomponents"][0]["graph"]["nodes"][0], "id": right}
        graph["connections"][-2]["to"] = right + ":in"
        graph["connections"][-1]["from"] = right + ":out"
        saved = c.put(BASE, headers={"If-Match": revision}, json=doc)
        assert saved.is_success, saved.text
        new_revision = saved.json()["revision"]
        assert new_revision != revision and new_revision == c.get(BASE).headers["ETag"]
        old = c.get(API + "/status").json()
        assert old["project_revision"] == revision and old["nodes"] == first["nodes"]
        assert c.post(API + "/close", json=key).is_success
        second = c.post(API + "/open", json=REPLAY).json()
        assert second["project_revision"] == new_revision
        assert {n["id"]: n["source_path"] for n in second["nodes"]} == {**paths, right: [right]}
        assert second["breakpoint"] is None


@pytest.mark.parametrize("first", [False, True])
def test_ambiguous_flattened_id_rejected_before_build(rig, first):
    doc = nested_replay()
    nodes = doc["graph"]["nodes"]
    nodes.insert(0 if first else len(nodes), {
        "id": "right__slot__1__delay__program", "component": "orpheus.builtin.delay_line",
    })
    rig.path.write_text(json.dumps(doc), encoding="utf-8")
    with TestClient(rig.server, client=("127.0.0.1", 50000)) as c:
        acquire(c)
        result = c.post(API + "/open", json=REPLAY)
        assert result.status_code == 400 and "节点 ID 冲突" in result.json()["detail"]
        assert not rig.builds and not rig.children


def test_event_id_too_long_for_native_debugger_has_no_source(rig):
    name = "声" * 85 + "x"  # 256 UTF-8 字节；宿主事件无法无损携带。
    graph = rig.doc["graph"]
    graph["nodes"][1]["id"] = name
    graph["connections"][0]["to"] = name + ":in"
    graph["connections"][1]["from"] = name + ":out"
    rig.path.write_text(json.dumps(rig.doc), encoding="utf-8")
    with TestClient(rig.server, client=("127.0.0.1", 50000)) as c:
        acquire(c)
        result = c.post(API + "/open", json=OPEN)
        assert result.is_success, result.text
        assert {n["id"]: n["source_path"] for n in result.json()["nodes"]} == {
            "src": ["src"], name: None, "out": ["out"],
        }


def test_layout_change_during_build_rejects_old_snapshot(rig, monkeypatch):
    build = app.ComponentBuilder.build_components

    def change_layout(*args, **kwargs):
        result = build(*args, **kwargs)
        # 布局不是组件构建指纹的一部分，但属于当前画布的 ETag。
        path = rig.path.with_suffix(".layout.yaml")
        layout = yaml.safe_load(path.read_text(encoding="utf-8"))
        layout["views"]["main"]["nodes"]["gain"] = {"x": 120, "y": 30}
        path.write_text(yaml.safe_dump(layout), encoding="utf-8")
        return result

    with TestClient(rig.server, client=("127.0.0.1", 50000)) as c:
        acquire(c)
        saved = c.put(BASE, headers={"If-Match": c.get(BASE).headers["ETag"]}, json=rig.doc)
        assert saved.is_success, saved.text
        revision = saved.json()["revision"]
        with monkeypatch.context() as m:
            m.setattr(app.ComponentBuilder, "build_components", change_layout)
            result = c.post(API + "/open", json=OPEN)
            assert result.status_code == 409 and "工程或依赖" in result.json()["detail"], result.text
            assert not rig.children
        assert revision != c.get(BASE + "/revision").json()["revision"]
        opened(c)


def test_status_only_recalls_acknowledged_observers(rig):
    with TestClient(rig.server, client=("127.0.0.1", 50000)) as c:
        key = opened(c)

        def call(op, **kw):
            return c.post(API + "/command", json={**key, "op": op, **kw})

        status = c.get(API + "/status").json()
        assert status["breakpoint"] is status["watch"] is None
        bp = {"node": "gain", "kind": "PUBLISH", "port": "out"}
        watch = {"node": "gain", "port": "in"}
        initial = call("breakpoint", **bp, command_id=10).json()
        assert initial["breakpoint"] == bp and initial["state_revision"] == status["state_revision"] + 1
        acknowledged = call("watch", **watch, command_id=11).json()
        assert acknowledged["watch"] == watch and acknowledged["state_revision"] == initial["state_revision"] + 1
        for op, kw in [("breakpoint", {"kind": "ENTER"}), ("watch", {})]:
            assert call(op, node="src", **kw).status_code == 409  # 宿主拒绝
        status = c.get(API + "/status").json()
        assert status["breakpoint"] == bp and status["watch"] == watch
        assert status["state_revision"] == acknowledged["state_revision"]
        cleared = call("breakpoint", kind="", command_id=12).json()
        assert cleared["breakpoint"] is None
        assert call("breakpoint", **bp, command_id=10).json() == initial  # 只读旧回执
        status = c.get(API + "/status").json()
        assert status["breakpoint"] is None and status["state_revision"] == cleared["state_revision"]
        assert call("watch").json()["watch"] == {"node": "", "port": ""}
        assert call("stop").json()["breakpoint"] is None
        assert c.get(API + "/status").json()["watch"] == {"node": "", "port": ""}


def test_config_projection_excludes_private_values_and_limits_preview():
    parameters = [
        {"id": "pair", "name": "设置", "type": "float", "count": 2},
        {"id": "wide", "type": "float", "count": 9},
        {"id": "internal", "type": "int", "private": True},
        {"id": "secret", "type": "int", "access": "write"},
        {"id": "path", "type": "string"},
        {"id": "blob", "type": "int", "kind": "bulk"},
        {"id": "bad", "type": "float"},
        {"id": "level", "name": "电平", "type": "float", "kind": "probe", "unit": "dB"},
    ]
    cfg = {"component": "example", "params": {
        "pair": [3.0, -1.5], "wide": [1.0] * 9, "internal": 42, "secret": 31, "path": "private.wav",
        "blob": 32, "bad": float("inf"), "level": 0, "unknown": 123,
    }}
    registry = {"example": SimpleNamespace(manifest={"parameters": parameters})}
    view = debug_session._config_snapshot(cfg, registry)
    cfg["params"]["pair"][0] = 25
    assert view == {
        "config": [{"name": "pair", "label": "设置", "value": [3.0, -1.5]}],
        "config_unavailable": [{"name": key, "label": key} for key in ("wide", "path", "bad")],
        "config_truncated": True, "state_info": {"level": {"label": "电平", "unit": "dB"}},
    }


def test_old_host_has_static_config_but_no_invented_capture(rig):
    rig.path.write_text(json.dumps(replay_example()), encoding="utf-8")
    with TestClient(rig.server, client=("127.0.0.1", 50000)) as c:
        acquire(c)
        status = c.post(API + "/open", json=REPLAY).json()
        nodes = {n["id"]: n for n in status["nodes"]}
        assert nodes["program_clock"]["config"] == [
            {"name": "frequency_hz", "label": "驱动频率", "value": 1500, "unit": "Hz"},
        ]
        selector = nodes["select_ch0"]
        assert selector["inputs"] == ["a", "b", "base", "enabled_slot"]
        settings = {p["name"]: p["value"] for p in selector["config"]}
        assert settings["channels_a"] == 30 and settings["enabled"] is True
        assert "indices" not in settings and selector["config_truncated"]
        host = nodes["audio_in"]
        assert host["inputs"] == ["in", "tick"]
        assert host["state_info"]["valid"]["label"] == "已捕获输出块"
        assert "valid" not in {p["name"] for p in host["config"]}
        assert nodes["delay_program"]["state_info"]["write_pos"]["unit"] == "交错样本"
        assert "inspection" not in status.get("current", {})


def test_event_inspection_preserves_call_and_historical_snapshot(rig, monkeypatch):
    rig.path.write_text(json.dumps(replay_example()), encoding="utf-8")
    # 两次调用相同节点，第二次未被观察。不可用最新值、配置或另一调用的快照补齐。
    event = {
        "seq": 17, "tick": 0, "call_id": 6, "parent_call_id": 5, "emit_id": 6, "parent_emit_id": 5,
        "node": "delay_program", "kind": "PUBLISH", "port": "out", "watch_generation": 1,
        "inspection": {
            "watched": True, "driver": {"kind": "delivery", "port": "in"}, "inputs": [],
            "outputs": [{"port": "out", "status": "captured", "format": "f32", "channels": 1,
                         "valid_frames": 32, "frame_index": 0, "epoch": 1, "stride": 1,
                         "samples": [0.125, None], "non_finite": 1, "truncated": True}],
            "state": {"write_pos": 32}, "settings": {"delay_samples": 17},
            "state_reason": "captured", "truncated": True,
        },
    }
    other = {
        **event, "seq": 47, "tick": 1, "call_id": 13, "parent_call_id": 12,
        "emit_id": 13, "parent_emit_id": 12, "watch_generation": 2,
        "inspection": {"watched": False, "state_reason": "not_watched", "state": {}, "settings": {},
                       "inputs": [], "outputs": [{"port": "out", "status": "not_watched", "samples": []}]},
    }
    marker = "    print(json.dumps(result), flush=True)"
    emit = f"""    if pause:
        events = {[event, other]!r}[:pause]
        result.update(current=events[-1], events=events, seq=events[-1]['seq'])
"""
    monkeypatch.setitem(globals(), "_FAKE", _FAKE.replace(marker, emit + marker))
    with TestClient(rig.server, client=("127.0.0.1", 50000)) as c:
        acquire(c)
        status = c.post(API + "/open", json=REPLAY).json()
        key = {"session_id": status["session_id"], "run_id": status["run_id"]}
        start = {**key, "op": "start", "command_id": 41}
        first = c.post(API + "/command", json=start).json()
        assert first["current"] == event
        step = {**key, "op": "step_tick", "command_id": 42, "pause_id": 1}
        next_tick = c.post(API + "/command", json=step).json()
        assert next_tick["current"] == other and next_tick["events"] == [event, other]
        assert c.post(API + "/command", json=start).json() == first
        assert c.get(API + "/status").json()["current"] == other
        assert c.post(API + "/command", json={**key, "op": "stop"}).is_success
        assert c.get(API + "/status").json()["events"] == [event, other]


@pytest.mark.parametrize("size, expected", [(2 * 1024 * 1024 + 1, 200), (4 * 1024 * 1024 + 1, 503)])
def test_rich_event_reply_is_still_bounded(rig, monkeypatch, size, expected):
    # JSON 前置空白模拟大回复，不将巨型样本列表写入测试源码或调试回执。
    marker = "    print(json.dumps(result), flush=True)"
    emit = f"    if q['id'] == 1: sys.stdout.write(' ' * {size})\n"
    monkeypatch.setitem(globals(), "_FAKE", _FAKE.replace(marker, emit + marker))
    with TestClient(rig.server, client=("127.0.0.1", 50000)) as c:
        acquire(c)
        result = c.post(API + "/open", json=OPEN)
        assert result.status_code == expected, result.text
        if expected == 503:
            assert not rig.children[-1][1].exists()
            assert c.get(API + "/status").json()["state"] == "closed"


def test_replay_source_and_order_are_isolated_from_device_debug(rig):
    rig.path.write_text(json.dumps(replay_example()), encoding="utf-8")
    with TestClient(rig.server, client=("127.0.0.1", 50000)) as c:
        acquire(c)
        options = c.get(API + "/status").json()["input_options"]
        assert options["host_replay"] == {"max_capture_seconds": 10}
        wrong = c.post(API + "/open", json=OPEN)
        assert wrong.status_code == 400 and options["synthetic"]["reason"] == wrong.json()["detail"]
        assert not rig.builds and not rig.children
        opened = c.post(API + "/open", json=REPLAY)
        assert opened.status_code == 200, opened.text
        for s in (opened.json(), c.get(API + "/status").json()):
            assert s["state"] == "READY_PAUSED" and s["source"] == "host_replay"
            assert s["capabilities"]["replay"] and not s["capabilities"]["return_live"]
            assert not s["capabilities"]["device"] and s["muted"]
            assert [(b["node"], b["channels"], b["channel_offset"])
                    for b in s["host_replay"]["inputs"]] == [("vehicle", 2, 0), ("audio_in", 30, 2)]
        key = {"session_id": s["session_id"]}
        assert c.post(API + "/command", json={**key, "op": "start"}).json()["source"] == "host_replay"
        rejected = c.post(API + "/command", json={
            **key, "op": "return_live", "run_id": 1, "pause_id": 1,
        })
        assert rejected.status_code == 400
        assert "return_live" not in rig.log.read_text()
        move = {**key, "op": "continue", "run_id": 1, "pause_id": 1}
        assert c.post(API + "/command", json=move).json()["reason"] == "END"
        assert c.post(API + "/command", json=move).status_code == 409
        assert rig.log.read_text().splitlines().count("continue") == 1
        assert c.post(API + "/command", json={**key, "op": "history", "start_frame": 0, "count": 1}).is_success
        assert c.post(API + "/close", json=key).json()["complete"]


def test_host_tone_input_is_replayable_like_host_audio(rig):
    doc = replay_example()
    node = next(n for n in doc["graph"]["nodes"] if n["id"] == "vehicle")
    node["component"] = "orpheus.builtin.host_tone"
    node["params"] = {"channels": 2}
    rig.path.write_text(json.dumps(doc), encoding="utf-8")
    with TestClient(rig.server, client=("127.0.0.1", 50000)) as c:
        acquire(c)
        opened = c.post(API + "/open", json=REPLAY)
        assert opened.status_code == 200, opened.text
        assert [(b["node"], b["channels"], b["channel_offset"])
                for b in opened.json()["host_replay"]["inputs"]] == [("vehicle", 2, 0), ("audio_in", 30, 2)]


def test_replay_refuses_devices_wrong_quantum_width_and_partial_sources_before_build(rig):
    with TestClient(rig.server, client=("127.0.0.1", 50000)) as c:
        acquire(c)
        assert c.post(API + "/open", json=REPLAY).status_code == 400
        assert c.post(API + "/open", json={**REPLAY, "source": "host-replay"}).status_code == 400
        assert c.post(API + "/open", json={**REPLAY, "file": "x.wav"}).status_code == 400
        wrong_rate = replay_example()
        wrong_rate["sample_rate"] = wrong_rate["tasks"][0]["sample_rate"] = 24000
        oversized = replay_example()
        for node in oversized["graph"]["nodes"]:
            if node["id"] in ("vehicle", "vehicle_out"):
                node["params"]["channels"] = 3  # 3+30：每路都在限额内，合并后超限。
        single = replay_example()
        single["graph"]["nodes"] = [n for n in single["graph"]["nodes"] if not n["id"].startswith("vehicle")]
        single["graph"]["connections"] = [e for e in single["graph"]["connections"]
                                            if e["from"] != "vehicle:out"]
        single["drive_connections"] = [e for e in single["drive_connections"] if e["to"] != "vehicle:tick"]
        overlap = replay_example()
        overlap["graph"]["connections"].append({"from": "vehicle:out", "to": "select_ch0:b"})
        for doc in (wrong_rate, oversized, single, overlap):
            rig.path.write_text(json.dumps(doc), encoding="utf-8")
            response = c.post(API + "/open", json=REPLAY)
            assert response.status_code == 400, response.text
        assert not rig.builds and not rig.children


def test_replay_handshake_obeys_declared_order_not_node_names(rig):
    doc = replay_example()
    # 两个入口独立，调换驱动边仍可编译；原宿主若照旧报告 vehicle 在前，必须拒绝。
    doc["drive_connections"].reverse()
    rig.path.write_text(json.dumps(doc), encoding="utf-8")
    with TestClient(rig.server, client=("127.0.0.1", 50000)) as c:
        acquire(c)
        failed = c.post(API + "/open", json=REPLAY)
        assert failed.status_code == 503 and "封存" in failed.json()["detail"]
        assert c.get(API + "/status").json()["state"] == "closed"
        assert rig.log.read_text().splitlines() == ["status"]
