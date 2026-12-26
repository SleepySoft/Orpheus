"""Check timing projections with real compiler edges, not visual ordering."""

import copy
import shutil
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from orpheus_core.component_definition import ComponentDefinitionError, normalize_component_definition
from orpheus_core.server.app import create_app


ROOT = Path(__file__).resolve().parents[2]
BUILTINS = ROOT / "components/orpheus/builtin"


@pytest.mark.parametrize("contract", [
    {"ports": ["out", "out"], "may_skip": True},
    {"ports": ["out", "filename"], "may_skip": True},
    {"ports": ["out", "tick"], "may_skip": 1},
    {"ports": ["out", "tick"]},
])
def test_emission_order_validates_identity_not_drive_port_id(contract):
    definition = yaml.safe_load((BUILTINS / "wav_in/component.yaml").read_text(encoding="utf-8"))
    definition["execution"]["emission_order"] = contract
    with pytest.raises(ComponentDefinitionError, match="execution.emission_order"):
        normalize_component_definition(definition)
    definition["execution"]["emission_order"] = {"ports": ["tick", "out"], "may_skip": True}
    assert normalize_component_definition(definition)["execution"]["emission_order"]["ports"] == ["tick", "out"]


def test_timing_route_checks_saved_or_draft_without_writing(tmp_path):
    directory = tmp_path / "workspace" / "timing"
    directory.mkdir(parents=True)
    source = Path(__file__).with_name("fixtures") / "13_host_replay_debug.yaml"
    project = directory / "project.yaml"
    shutil.copyfile(source, project)
    for name in ["task_source", "host_audio", "channel_selector", "delay_line"]:
        shutil.copytree(BUILTINS / name, tmp_path / "components" / name)
    with TestClient(create_app(tmp_path)) as client:
        revision = client.get("/api/projects/timing").headers["etag"]
        response = client.post("/api/projects/timing/timing", json={})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["project_revision"] == revision
        assert body["flow_mode"] == "task_sequence" and body["multi_clock"] is False
        task, = body["tasks"]
        assert task["source"] == {"node": "program_clock", "source_path": ["program_clock"]}
        assert task["sample_rate"] == 48000 and task["tick_frames"] == 32
        nodes = {node["id"]: node for node in body["nodes"]}
        assert nodes["audio_in"]["task"] == nodes["vehicle"]["task"] == task["id"]
        assert [(e["to_node"], e["ordinal"], e["kind"]) for e in nodes["program_clock"]["dispatch"]] == [
            ("vehicle", 1, "trigger"), ("audio_in", 2, "trigger"),
        ]
        draft = yaml.safe_load(source.read_text(encoding="utf-8"))
        draft["drive_connections"].reverse()
        response = client.post("/api/projects/timing/timing", json={"document": draft})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["project_revision"] is None
        clock = next(node for node in body["nodes"] if node["id"] == "program_clock")
        assert [edge["to_node"] for edge in clock["dispatch"]] == ["audio_in", "vehicle"]
        broken = copy.deepcopy(draft)
        broken["graph"]["nodes"][0]["component"] = "no.such.component"
        assert client.post("/api/projects/timing/timing", json={"document": broken}).status_code == 422
    assert project.read_bytes() == source.read_bytes()
    assert list(directory.iterdir()) == [project]




def test_clock_tree_keeps_dividers_attached_and_represents_a_rejoin_once(tmp_path):
    directory = tmp_path / "workspace" / "clock"
    directory.mkdir(parents=True)
    for name in ["task_source", "trigger_divider", "trigger_selector", "trigger_counter", "scalar_math",
                 "signal_gen", "async_bridge"]:
        shutil.copytree(BUILTINS / name, tmp_path / "components" / name)

    def node(id, comp, **params):
        return {"id": id, "component": "orpheus.builtin." + comp, "params": params}

    def drive(source, target):
        return {"from": source, "to": target}

    document = {
        "version": "0.1.0", "sample_rate": 48000, "block_size": 48, "target": "win",
        "flow_mode": "task_sequence", "graph": {"nodes": [
            node("clock", "task_source", frequency_hz=1000),
            node("other", "task_source", frequency_hz=1000),
            node("spare", "task_source", frequency_hz=1000),
            node("bound_audio", "signal_gen", channels=1),
            node("bridge", "async_bridge", channels=1),
            node("tally", "trigger_counter", target=4, wrap=True),
            node("counter_sibling", "scalar_math"),
            node("divide", "trigger_divider", factor=4, phase=2),
            node("select", "trigger_selector", pattern="011"),
            node("join", "scalar_math"),
        ], "connections": [drive("bound_audio:out", "bridge:in")]},
        "drive_connections": [
            drive("clock:out", "divide:in"), drive("clock:out", "select:in"),
            drive("divide:out", "join:tick"), drive("select:out", "join:tick"),
            drive("other:out", "tally:tick"),
            drive("tally:out", "bridge:tick"), drive("tally:out", "counter_sibling:tick"),
        ],
    }
    (directory / "project.yaml").write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    with TestClient(create_app(tmp_path)) as client:
        response = client.post("/api/projects/clock/timing", json={})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["multi_clock"] and body["clock_tree_capabilities"]["physical_alignment_verified"] is False
    trees = {item["root"]["node"]: item for item in body["clock_trees"]}
    assert set(trees) == {"clock", "other"}
    other = {item["id"]: item for item in trees["other"]["nodes"]}
    assert set(other) == {"other", "bridge", "tally", "counter_sibling"}
    assert other["tally"]["dispatch_style"] == "port_fanout"
    assert other["tally"]["role"] == "member" and other["tally"]["timing_distribution"] is False
    assert [item["id"] for item in body["tasks"] if item["source"]["node"] == "spare"] == ["task_spare"]
    unattached = {row["node"]: row for row in body["unattached_sources"]}
    assert {node: row["reason"] for node, row in unattached.items()} == {
        "spare": "isolated_root", "bound_audio": "binding_only",
    }
    assert all(row["active"] and row["source_kind"] == "clock_source" for row in unattached.values())
    assert trees["clock"]["sample_rate"] == 48000 and trees["clock"]["tick_frames"] == 48
    nodes = {item["id"]: item for item in trees["clock"]["nodes"]}
    assert len(nodes) == len(trees["clock"]["nodes"]) == 4
    assert nodes["clock"]["role"] == "root" and nodes["clock"]["dispatch_style"] == "port_fanout"
    assert nodes["clock"]["timing_distribution"] is False
    assert nodes["divide"]["role"] == "divider" and nodes["divide"]["timing_distribution"] is True
    assert nodes["divide"]["dispatch_style"] is None  # One outgoing branch still distributes the clock.
    assert nodes["divide"]["divider"] == {"every": 4, "phase": 2, "basis": "received_trigger"}
    assert nodes["select"]["role"] == "selector" and nodes["select"]["timing_distribution"] is True
    assert nodes["select"]["selector"] == {"pattern": "011", "basis": "received_trigger"}
    assert [nodes[n]["incoming"][0]["ordinal"] for n in ("divide", "select")] == [1, 2]
    assert [(edge["node"], edge["kind"], edge["from_port"], edge["to_port"])
            for edge in nodes["join"]["incoming"]] == [
        ("divide", "sync_emit", "out", "tick"), ("select", "sync_emit", "out", "tick"),
    ]


def test_debug_dataflow_lists_pruned_clock_source_but_not_connected_source_or_gain(tmp_path):
    directory = tmp_path / "workspace" / "clock"
    directory.mkdir(parents=True)
    for name in ["signal_gen", "gain"]:
        shutil.copytree(BUILTINS / name, tmp_path / "components" / name)
    doc = {
        "version": "0.1.0", "sample_rate": 48000, "block_size": 32, "target": "win",
        "debug_mode": True, "graph": {
            "nodes": [
                {"id": id, "component": "orpheus.builtin." + comp, "params": {"channels": 1}}
                for id, comp in [("used", "signal_gen"), ("spare", "signal_gen"),
                                 ("out", "gain"), ("dsp_only", "gain")]
            ],
            "connections": [{"from": "used:out", "to": "out:in"}],
        },
    }
    (directory / "project.yaml").write_text(yaml.safe_dump(doc, sort_keys=False), encoding="utf-8")
    with TestClient(create_app(tmp_path)) as client:
        response = client.post("/api/projects/clock/timing", json={})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["clock_trees"] == []
    spare, = body["unattached_sources"]
    assert spare["source_path"] == ["spare"]
    assert spare["reason"] == "excluded_from_plan" and spare["detail"] == "debug_pruned"
    assert spare["active"] is False
