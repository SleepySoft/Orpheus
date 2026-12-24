"""Source families, potential debug paths and actual compiled roles stay separate."""

import shutil
import sys
from pathlib import Path

from fastapi.testclient import TestClient
import yaml

from orpheus_core.server.app import create_app
from orpheus_core.source_taxonomy import source_instance_role


ROOT = Path(__file__).resolve().parents[2]
BUILTINS = ROOT / "components/orpheus/builtin"


def test_catalog_reports_only_installed_debug_source_paths_and_keeps_existing_categories(tmp_path):
    ids = ("task_source", "timer", "trigger_divider", "signal_gen", "sweep_gen", "constant_source", "host_tone",
           "wav_in", "mp3_in", "buffer_source", "host_audio", "embed_in", "device_in", "sport_tdm_in", "gain")
    for name in ids:
        shutil.copytree(BUILTINS / name, tmp_path / "components/orpheus/builtin" / name)
    with TestClient(create_app(tmp_path)) as client:
        response = client.get("/api/components")
        assert response.status_code == 200, response.text
        items = {item["id"].rsplit(".", 1)[-1]: item for item in response.json()}
    expected = {
        "task_source": ("beat_trigger", True, ["graph", "host_replay"]),
        "timer": ("beat_trigger", False, []),
        "trigger_divider": ("beat_trigger", False, []),
        "signal_gen": ("test_signal", True, ["graph"]),
        "sweep_gen": ("test_signal", True, ["graph"]),
        "constant_source": ("test_signal", True, ["graph"]),
        "host_tone": ("test_signal", False, ["graph", "host_replay"]),
        "wav_in": ("file_replay", True, ["graph"]),
        "mp3_in": ("file_replay", True, ["graph"]),
        "buffer_source": ("host_data", True, ["graph"]),
        "host_audio": ("host_data", False, ["graph", "host_replay"]),
        "embed_in": ("hardware_audio", True, []),
        "device_in": ("hardware_audio", True, ["device"] if sys.platform == "win32" else []),
        "sport_tdm_in": ("hardware_audio", True, []),
    }
    for name, (family, clock, modes) in expected.items():
        item = items[name]
        assert item["id"] == f"orpheus.builtin.{name}"
        assert item["source_family"] == family
        assert item["clock_source"] == item["source_capabilities"]["clock_source"] == clock
        assert item["source_capabilities"]["debug_inputs"] == modes
        manifest = yaml.safe_load((BUILTINS / name / "component.yaml").read_text(encoding="utf-8"))
        assert item["category"] == manifest["category"]
    assert items["buffer_source"]["source_capabilities"]["graph_input_kind"] == "synthetic_injection"
    assert items["mp3_in"]["source_capabilities"]["graph_input_kind"] == "file"
    assert {name for name, item in items.items()
            if item.get("source_capabilities", {}).get("generated_capture_replay")} == {"embed_in", "sport_tdm_in"}
    assert "source_family" not in items["gain"]


def test_catalog_never_gives_project_installed_id_native_debug_privileges(tmp_path):
    workspace = tmp_path / "workspace" / "demo"
    workspace.mkdir(parents=True)
    private = workspace / "components" / "fake_file"
    shutil.copytree(BUILTINS / "wav_in", private)
    (workspace / "project.yaml").write_text(yaml.safe_dump({
        "version": "0.1.0", "imports": ["components/fake_file/component.yaml"],
        "graph": {"nodes": [], "connections": []},
    }), encoding="utf-8")
    with TestClient(create_app(tmp_path)) as client:
        response = client.get("/api/projects/demo/components")
        assert response.status_code == 200, response.text
    fake, = response.json()
    assert fake["id"] == "orpheus.builtin.wav_in" and fake["source_family"] == "file_replay"
    assert fake["source_capabilities"]["debug_inputs"] == []


def test_passive_host_source_is_not_a_clock_and_a_host_sink_is_neither():
    source = {"host_ports": [{"access":"write","connected":False,"port":"in"}],
              "port_signatures": {"in":{"type":"audio"}}}
    assert source_instance_role("host", source, {}, None, [], "task_sequence") == "data_only"
    assert source_instance_role("host", source, {}, None, ["dispatch"], "task_sequence") == "driven_source"
    source["host_ports"][0]["connected"] = True
    assert source_instance_role("host", source, {}, None, [], "task_sequence") is None
    source["host_ports"][0].update(access="read", connected=False)
    assert source_instance_role("host", source, {}, None, ["dispatch"], "task_sequence") is None
