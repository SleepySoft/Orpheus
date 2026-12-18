"""Metadata and source-isolation checks without launching a native host."""

from pathlib import Path
from shutil import copytree
from struct import pack
from types import SimpleNamespace

from fastapi import HTTPException
from fastapi.testclient import TestClient
import pytest

from orpheus_core.project import Connection, Graph, Node, PortRef, Project
from orpheus_core.registry import Registry
from orpheus_core.server.app import create_app
from orpheus_core.server.debug_session import _compile
from orpheus_core.server.edit_lease import EDIT_HEADER
from orpheus_core.server.debug_workspace import _pcm_frames, configure_workspace_graph

ROOT = Path(__file__).resolve().parents[2]


def _chunk(name, payload):
    return pack("<4sI", name, len(payload)) + payload + b"\0" * (len(payload) % 2)


def _write_wave(path, kind, bits, *, samples=5):
    align = 2 * (bits // 8)
    fmt = pack("<HHIIHH", kind, 2, 48000, 48000 * align, align, bits)
    body = b"WAVE" + _chunk(b"JUNK", b"1") + _chunk(b"fmt ", fmt) + _chunk(
        b"data", b"\0" * (samples * align))
    path.write_bytes(pack("<4sI", b"RIFF", len(body)) + body)


@pytest.mark.parametrize("kind,bits", [(1, 16), (1, 32), (3, 32)])
def test_workspace_wav_metadata_accepts_supported_sample_formats(tmp_path, kind, bits):
    wav = tmp_path / "input.wav"
    _write_wave(wav, kind, bits)
    assert _pcm_frames(wav, 48000, 2) == 5
    with pytest.raises(ValueError, match="48000 Hz"):
        _pcm_frames(wav, 44100, 2)
    wav.write_bytes(wav.read_bytes()[:-1])
    with pytest.raises(ValueError):
        _pcm_frames(wav, 48000, 2)


@pytest.mark.parametrize("kind,bits,samples", [(1, 24, 5), (3, 32, 0)])
def test_workspace_wav_metadata_rejects_unsupported_or_empty_audio(tmp_path, kind, bits, samples):
    wav = tmp_path / "input.wav"
    _write_wave(wav, kind, bits, samples=samples)
    with pytest.raises(ValueError):
        _pcm_frames(wav, 48000, 2)


@pytest.mark.parametrize("component", ["task_source", "host_tone", "host_audio", "wav_out"])
def test_workspace_io_builtin_id_cannot_be_shadowed_by_project_source(tmp_path, component):
    directory = tmp_path / "workspace" / "model"
    directory.mkdir(parents=True)
    cid = "orpheus.builtin." + component
    shadow = directory / "components" / component / "component.yaml"
    shadow.parent.mkdir(parents=True)
    shadow.touch()
    registry = {cid: SimpleNamespace(manifest_path=shadow)}
    plan = SimpleNamespace(entry_nodes=["source"], flow_mode="task_sequence",
                           node_configs={"source": {"component": cid, "params": {}}},
                           implementations={cid: {"kind": "source"}})
    with pytest.raises(HTTPException) as err:
        configure_workspace_graph(tmp_path, SimpleNamespace(root_dir=directory), registry, plan)
    assert err.value.status_code == 400
    assert cid in err.value.detail


def test_original_ent_status_offers_saved_task_clock_graph():
    ent = ROOT / "workspace" / "ExperimentalModel" / "model_ent" / "project.yaml"
    if not ent.is_file():
        pytest.skip("Experimental ENT workspace is absent")
    with TestClient(create_app(ROOT), client=("127.0.0.1", 50000)) as client:
        lease = client.post('/api/editor/acquire', json={})
        assert lease.status_code == 200, lease.text
        client.headers[EDIT_HEADER] = lease.json()['token']
        response = client.get("/api/projects/ExperimentalModel:model_ent/debug/status")
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["state"] == "closed"
    options = body["input_options"]
    assert options["graph"]["available"] is True
    assert options["original_source"] == "graph"
    for mode in ("synthetic", "device", "host_replay"):
        assert options[mode].get("reason"), mode

@pytest.mark.parametrize("flow_mode", ["dataflow", "task_sequence"])
def test_builtin_wav_graph_debug_is_not_model_specific(tmp_path, flow_mode):
    root = tmp_path / "repo"
    directory = root / "workspace" / "wav_test"
    directory.mkdir(parents=True)
    # 核验真实清单、原始路径和计划，不构造不同的测试输入节点。
    builtin = root / "components" / "orpheus" / "builtin"
    for name in ("wav_in", "wav_out"):
        copytree(ROOT / "components" / "orpheus" / "builtin" / name, builtin / name)
    registry = Registry([builtin])
    registry.scan()
    source = Node("source", "orpheus.builtin.wav_in", params={"file_path": "in.wav", "channels": 2})
    sink = Node("sink", "orpheus.builtin.wav_out", params={"file_path": "never-write.wav", "channels": 2})
    project = Project(root_dir=directory, registry=registry, block_size=24, flow_mode=flow_mode,
                      graph=Graph(nodes={n.id: n for n in (source, sink)}, connections=[
                          Connection(PortRef("source", "out"), PortRef("sink", "in"))]))
    _write_wave(directory / "in.wav", 1, 16, samples=25)
    plan, _, _ = _compile(root, project, registry, 10, "graph")
    assert plan.entry_nodes == ["source"] and plan.duration_frames == 48
    assert plan.node_configs["source"]["params"]["file_path"] == str(directory / "in.wav")
    assert plan.node_configs["sink"]["params"]["file_path"] == ""
    assert source.params["file_path"] == "in.wav"
    assert sink.params["file_path"] == "never-write.wav"
    assert not (directory / "never-write.wav").exists()
