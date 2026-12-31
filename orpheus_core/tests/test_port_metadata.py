"""Logical BULK metadata never changes the existing transport or infers audio semantics."""
from pathlib import Path
import json

import jsonschema
import pytest
import yaml

from orpheus_core.compiler import CompileError, GraphCompiler
from orpheus_core.component_definition import ComponentDefinitionError, normalize_component_definition
from orpheus_core.interfaces import preview_interfaces
from orpheus_core.project import Connection, Graph, Node, PortRef, Project, ProjectLoader, SubPort, Subcomponent, project_to_dict
from orpheus_core.registry import Registry
from orpheus_core.subgraph import flatten_project

ROOT = Path(__file__).resolve().parents[2]


def raw_source():
    return yaml.safe_load((ROOT / "components/orpheus/builtin/bulk_constant/component.yaml").read_text(encoding="utf-8"))


def test_schema_and_atomic_definition_preserve_semantic_shape_and_unit():
    raw = raw_source()
    raw["interfaces"]["out"].update(semantic="vector", shape=["param:elements"], unit="rpm")
    schema = json.loads((ROOT / "schemas/component_interface.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(raw, schema)
    port = next(p for p in normalize_component_definition(raw)["ports"] if p["id"] == "out")
    assert (port["semantic"], port["shape"], port["unit"]) == ("vector", ["param:elements"], "rpm")
    raw["interfaces"]["out"].update(semantic="scalar", shape=[])
    with pytest.raises(ComponentDefinitionError, match="contains 1 elements"):
        normalize_component_definition(raw)


@pytest.mark.parametrize("changes", [
    {"type": "audio", "semantic": "scalar", "shape": []},
    {"semantic": "matrix", "shape": [2]},
    {"semantic": "vector", "shape": [0]},
    {"semantic": "vector"},
    {"semantic": "vector", "shape": ["param:no_such_parameter"]},
    {"unit": " "},
])
def test_malformed_atomic_declarations_rejected(changes):
    raw = raw_source()
    raw["interfaces"]["out"].update(changes)
    with pytest.raises(ComponentDefinitionError):
        normalize_component_definition(raw)


@pytest.fixture(scope="module")
def base_registry():
    registry = Registry([ROOT / "components"])
    registry.scan()
    return registry


@pytest.fixture
def registry(base_registry):
    return base_registry.fork()


def metadata(component, port_id, **values):
    next(port for port in component.manifest["ports"] if port["id"] == port_id).update(values)


def edge(a, b):
    return Connection(PortRef.parse(a), PortRef.parse(b))


def graph(observer_component="orpheus.builtin.probe_bulk"):
    return Project(flow_mode="task_sequence", block_size=32, sample_rate=48000, graph=Graph(
        nodes={
            "clock": Node("clock","orpheus.builtin.task_source",params={"period_frames":32}),
            "source": Node("source","orpheus.builtin.bulk_constant",params={"elements":4,"values":"1,2,3,4"}),
            "observer": Node("observer",observer_component,params={"channels":1,"elements":4}),
        },
        connections=[edge("clock:out","source:tick"),edge("source:out","observer:in")]))


def test_compile_and_preview_expose_concrete_shape_and_unchanged_transport(registry):
    metadata(registry.get("orpheus.builtin.bulk_constant"), "out", semantic="matrix", shape=[2,2], unit="V")
    metadata(registry.get("orpheus.builtin.probe_bulk"), "in", semantic="matrix", shape=[1,"param:elements"], unit="V")
    # Neither equal sample count nor matrix label makes differently shaped matrices compatible.
    with pytest.raises(CompileError, match="BULK shape mismatch"):
        GraphCompiler(registry).compile(graph())
    metadata(registry.get("orpheus.builtin.probe_bulk"), "in", shape=[2,2])
    plan = GraphCompiler(registry).compile(graph())
    s = plan.node_configs["source"]["port_signatures"]["out"]
    assert (s["channels"], s["frames"], s["semantic"], s["shape"], s["unit"]) == (1,4,"matrix",[2,2],"V")
    buf = next(b for b in plan.buffers.values() if b["from"] == "source:out")
    assert (buf["channels"], buf["frame_count"], buf["shape"]) == (1,4,[2,2])
    preview = preview_interfaces(graph(), registry)
    port = next(p for p in preview["nodes"]["observer"]["ports"] if p["id"] == "in")
    assert (port["semantic"],port["shape"],port["unit"]) == ("matrix",[2,2],"V")
    assert all(c["status"] == "matched" for c in preview["connections"])
    metadata(registry.get("orpheus.builtin.probe_bulk"), "in", unit="A")
    with pytest.raises(CompileError, match="BULK unit mismatch"):
        GraphCompiler(registry).compile(graph())


def test_one_sided_metadata_preserves_legacy_connections_and_invalid_payload_rejected(registry):
    metadata(registry.get("orpheus.builtin.bulk_constant"), "out", semantic="vector", shape=["param:elements"])
    plan = GraphCompiler(registry).compile(graph())
    assert plan.node_configs["source"]["port_signatures"]["out"]["shape"] == [4]
    assert "semantic" not in plan.node_configs["observer"]["port_signatures"]["in"]
    metadata(registry.get("orpheus.builtin.bulk_constant"), "out", shape=[3])
    with pytest.raises(CompileError, match="BULK payload contains 4"):
        GraphCompiler(registry).compile(graph())


def test_composite_metadata_roundtrip_and_boundary_projection(registry):
    project = graph("observe")
    project.graph.nodes["observer"].params = {}
    project.subcomponents = [Subcomponent(id="observe",
        ports=[SubPort("in","input","leaf:in", signature={"type":"bulk","semantic":"vector","shape":[4],"unit":"V"})],
        graph=Graph(nodes={"leaf":Node("leaf","orpheus.builtin.probe_bulk",params={"elements":4,"channels":1})}))]
    doc = project_to_dict(project)
    assert doc["subcomponents"][0]["ports"][0]["shape"] == [4]
    reloaded = ProjectLoader(registry).load_document(doc, ROOT / "project.yaml")
    assert reloaded.subcomponents[0].ports[0].signature["unit"] == "V"
    flat = flatten_project(reloaded,registry)
    assert flat.interface_bindings[0]["signature"]["shape"] == [4]
    plan = GraphCompiler(registry).compile(flat)
    assert plan.node_configs["observer__leaf"]["port_signatures"]["in"]["semantic"] == "vector"
    preview = preview_interfaces(reloaded,registry)
    assert preview["nodes"]["observer"]["ports"][0]["shape"] == [4]
    metadata(registry.get("orpheus.builtin.probe_bulk"), "in", semantic="matrix", shape=[2,2])
    with pytest.raises(CompileError, match="BULK semantic"):
        GraphCompiler(registry).compile(flatten_project(reloaded,registry))

def test_observation_catalog_preserves_explicit_metadata_without_inference(registry):
    from orpheus_core.server.observation import observation_targets, workbench_profile
    metadata(registry.get("orpheus.builtin.bulk_constant"), "out", semantic="vector", shape=[4], unit="V")
    plan = GraphCompiler(registry).compile(graph())
    targets = observation_targets(plan)
    source = next(t for t in targets if t["node"] == "source" and t["name"] == "out")
    legacy = next(t for t in targets if t["node"] == "observer" and t["name"] == "in")
    assert (source["semantic"], source["shape"], source["unit"]) == ("vector", [4], "V")
    assert "semantic" not in legacy
    # Latest timing is explicit catalog metadata, not a sample rate inference.
    plan.node_configs["observer"]["port_signatures"]["in"]["timing"] = "latest"
    target = next(t for t in observation_targets(plan) if t["node"] == "observer" and t["name"] == "in")
    assert target["timing"] == "latest"
    profile = workbench_profile(plan, targets, {"blocks": 1, "tracks": ["source:out"], "tasks": []}, [])
    assert profile["tracks"][0]["shape"] == [4]
