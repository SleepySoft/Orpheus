"""Outlet-local ordering is explicit, backward compatible and survives lowering."""
from copy import deepcopy
from pathlib import Path

import pytest
import jsonschema

from orpheus_core import schemas
from orpheus_core.compiler import CompileError, GraphCompiler
from orpheus_core.project import (Connection, DriveConnection, Graph, Node, PortRef, Project,
                                  ProjectLoader, Subcomponent, SubPort, project_to_dict)
from orpheus_core.registry import Registry
from orpheus_core.subgraph import flatten_project
from orpheus_core.task_flow import order_outlet_calls, resolve_drive_connections

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def registry():
    value = Registry([ROOT / "components"])
    value.scan()
    return value


def data(source, dest, rank=None):
    return Connection(PortRef.parse(source), PortRef.parse(dest), call_order=rank)


def drive(source, dest, rank=None):
    return DriveConnection(PortRef.parse(source), PortRef.parse(dest), call_order=rank)


def divider(name):
    return Node(name, "orpheus.builtin.trigger_divider", params={"factor":1})


def mixed():
    return Project(flow_mode="task_sequence", block_size=32, graph=Graph(
        nodes={"clock":Node("clock","orpheus.builtin.task_source",params={"period_frames":32}),
               **{n:divider(n) for n in ("a","b","c")}},
        connections=[data("clock:out","a:in"),data("clock:out","c:in")]),
        drive_connections=[drive("clock:out","b:in")])


def calls(plan, node="clock"):
    return [entry["node"] for entry in plan.call_graph[node]]


def test_mixed_ranked_and_unranked_calls_and_roundtrip(registry):
    project=mixed()
    assert calls(GraphCompiler(registry).compile(project))==["a","c","b"]
    project.graph.connections[1].call_order=10
    project.drive_connections[0].call_order=2
    plan=GraphCompiler(registry).compile(project)
    assert calls(plan)==["b","c","a"]
    assert plan.execution_order==["clock","b","c","a"]
    doc=project_to_dict(project)
    assert doc["graph"]["connections"][1]["call_order"]==10
    assert doc["drive_connections"][0]["call_order"]==2
    # Missing means genuinely omitted, never a default rank.
    assert "call_order" not in doc["graph"]["connections"][0]
    reloaded=ProjectLoader(registry).load_document(doc,ROOT/"project.yaml")
    assert calls(GraphCompiler(registry).compile(reloaded))==["b","c","a"]
    assert project_to_dict(reloaded)["graph"]["connections"]==doc["graph"]["connections"]


@pytest.mark.parametrize("invalid",[-1,True,1.5,None,2147483648])
def test_invalid_rank_rejected_by_schema_and_loader(registry,invalid):
    doc=project_to_dict(mixed())
    doc["graph"]["connections"][0]["call_order"]=invalid
    schema=schemas.load_project_schema()
    with pytest.raises(jsonschema.ValidationError):
        schemas.validate(doc,schema)
    with pytest.raises((ValueError,jsonschema.ValidationError)):
        ProjectLoader(registry).load_document(doc,ROOT/"project.yaml")
    doc=project_to_dict(mixed())
    doc["drive_connections"][0]["call_order"]=invalid
    with pytest.raises(jsonschema.ValidationError):
        schemas.validate(doc,schema)


def test_same_endpoint_explicit_override_inherits_or_conflicts(registry):
    project=mixed()
    project.graph.connections.append(data("clock:out","b:in",1))
    project.graph.connections[0].call_order=2
    edges=resolve_drive_connections(project,registry)
    assert [(e.to_ref.node_id,e.call_order) for e in edges]==[("b",1),("a",2),("c",None)]
    assert project.drive_connections[0].call_order is None
    project.drive_connections[0].call_order=1
    assert calls(GraphCompiler(registry).compile(project))==["b","a","c"]
    project.drive_connections[0].call_order=3
    with pytest.raises(CompileError,match="Conflicting call_order"):
        GraphCompiler(registry).compile(project)


def test_duplicate_distinct_target_rank_rejected_but_other_outlet_independent(registry):
    project=mixed()
    project.graph.connections[0].call_order=0
    project.drive_connections[0].call_order=0
    with pytest.raises(CompileError,match="Duplicate call_order 0 on outlet clock:out"):
        GraphCompiler(registry).compile(project)
    edges=[drive("source:left","a:in",3),drive("source:right","b:in",0),
           drive("source:left","c:in",0),drive("source:right","d:in",2)]
    ordered=order_outlet_calls(edges)
    # Only reorder positions belonging to the same outlet.
    assert [str(e.to_ref) for e in ordered]==["c:in","b:in","a:in","d:in"]
    assert [str(e.from_ref) for e in ordered]==[str(e.from_ref) for e in edges]


def test_ranked_passive_data_or_wrong_flow_mode_rejected(registry):
    project=mixed()
    project.graph.connections[0].call_order=0
    project.graph.drive_barriers.add(("clock:out","a:in"))
    with pytest.raises(CompileError,match="call_order requires an effective drive"):
        GraphCompiler(registry).compile(project)
    project=Project(flow_mode="dataflow",graph=Graph(
        nodes={"source":Node("source","orpheus.builtin.signal_gen",params={"channels":1}),
               "sink":Node("sink","orpheus.builtin.gain",params={"channels":1})},
        connections=[data("source:out","sink:in",0)]))
    with pytest.raises(CompileError,match="only supported in task_sequence"):
        GraphCompiler(registry).compile(project)


def test_macro_removes_conflicting_branch_without_requiring_contiguous_ranks(registry):
    project=mixed()
    project.graph.connections[0].call_order=10
    project.graph.connections[1].call_order=20
    project.drive_connections[0].call_order=10
    project.graph.nodes["b"].compile_condition="TEST"
    project.extra.update(compile_macros={"TEST":{}},compile_configs={"release":{"defines":[]}},
                         active_compile_config="release")
    flat=flatten_project(project,registry)
    assert calls(GraphCompiler(registry).compile(flat))==["a","c"]
    assert [e.call_order for e in flat.graph.connections]==[10,20]


def nested():
    sub=Subcomponent(id="demo.branch",graph=Graph(
        nodes={"entry":divider("entry"),"inside":divider("inside")},
        connections=[data("entry:out","inside:in",20)]),
        ports=[SubPort("entry_in","input","entry:in"),SubPort("branch","output","entry:out")])
    project=Project(flow_mode="task_sequence",graph=Graph(
        nodes={"clock":Node("clock","orpheus.builtin.task_source"),
               "sub":Node("sub",sub.id),"outside":divider("outside")},
        connections=[data("clock:out","sub:entry_in"),
                     data("sub:branch","outside:in",10)]),subcomponents=[sub])
    return project


def test_nested_boundary_resolves_to_same_real_outlet_and_preserves_ranks(registry):
    project=nested()
    doc=project_to_dict(project)
    assert doc["subcomponents"][0]["graph"]["connections"][0]["call_order"]==20
    flat=flatten_project(ProjectLoader(registry).load_document(doc,ROOT/"project.yaml"),registry)
    assert calls(GraphCompiler(registry).compile(flat),"sub__entry")==["outside","sub__inside"]
    outer=project.graph.connections[1]
    outer.call_order=20
    with pytest.raises(CompileError,match="Duplicate call_order 20 on outlet sub__entry:out"):
        GraphCompiler(registry).compile(flatten_project(project,registry))


def test_nested_explicit_legacy_cartesian_ambiguous_rank_rejected(registry):
    sub=Subcomponent(id="demo.two",graph=Graph(nodes={"a":divider("a"),"b":divider("b")}),
        ports=[SubPort("a","input","a:in"),SubPort("b","input","b:in")])
    project=Project(flow_mode="task_sequence",graph=Graph(
        nodes={"clock":Node("clock","orpheus.builtin.task_source"),"sub":Node("sub",sub.id)}),
        subcomponents=[sub],drive_connections=[drive("clock:out","sub:in",1)])
    with pytest.raises(CompileError,match="expands to multiple calls per outlet"):
        flatten_project(project,registry)
    project.drive_connections[0].call_order=None
    flat=flatten_project(project,registry)
    assert calls(GraphCompiler(registry).compile(flat))==["sub__a","sub__b"]


def test_model_adapter_preserves_first_rank_and_rejects_merged_trigger(registry):
    from orpheus_core.model_ports import bind_environment
    project=ProjectLoader(registry).load(ROOT/"examples/19_ehc_learning/project.yaml")
    flat=flatten_project(project,project.registry or registry)
    trigger=next(e for e in flat.graph.connections if str(e.from_ref)=="invoke:out")
    trigger.call_order=5
    lowered,_,_,_=bind_environment(flat)
    assert any(str(e.from_ref)=="invoke:out" and str(e.to_ref).endswith("_check_mic:tick")
               and e.call_order==5 for e in lowered.graph.connections)
    GraphCompiler(project.registry or registry).compile(flat)
    # If one actual outlet supplies both audio and tick, lowering would merge
    # them into one callback. Do not silently discard the ranked tick.
    trigger.from_ref=PortRef("mic_rms","out")
    with pytest.raises(CompileError,match="share an outlet"):
        bind_environment(flat)

def test_model_direct_tick_without_audio_keeps_original_rank():
    from orpheus_core.model_ports import bind_environment
    project=Project(flow_mode="task_sequence",graph=Graph(
        nodes={"clock":Node("clock","orpheus.builtin.task_source"),"leaf":divider("leaf")},
        connections=[data("clock:out","leaf:in",3)]))
    project.interface_bindings=[{"origin":"model:tick","endpoint":"leaf:in","direction":"input",
        "signature":{"type":"trigger"},"instance":"model",
        "model_port":{"drive":{"kind":"periodic","reference_rate":48000,"period_frames":32},"requires":[]}}]
    lowered,entries,_,_=bind_environment(project)
    assert [(str(e.from_ref),str(e.to_ref),e.call_order) for e in lowered.graph.connections]==[
        ("clock:out","leaf:in",3)]
    assert entries[0][0]=="leaf"


def test_bridge_identity_changes_only_if_real_call_order_changes(registry):
    project=mixed()
    original=GraphCompiler(registry).compile(project)
    project.graph.connections[0].call_order=0
    project.graph.connections[1].call_order=10
    project.drive_connections[0].call_order=20
    same=GraphCompiler(registry).compile(project)
    assert same.call_graph==original.call_graph
    assert same.bridge_identity==original.bridge_identity
    project.drive_connections[0].call_order=1
    altered=GraphCompiler(registry).compile(project)
    assert altered.bridge_identity["graph_hash"]!=same.bridge_identity["graph_hash"]
    assert altered.bridge_identity["plan_hash"]!=same.bridge_identity["plan_hash"]
