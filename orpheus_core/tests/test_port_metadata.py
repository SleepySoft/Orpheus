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


def complex_metadata(shape=(), semantic="scalar"):
    return {"logical_type": "complex<f32>", "semantic": semantic, "shape": list(shape)}


def test_complex_definition_schema_and_physical_word_count():
    raw = raw_source()
    payload = raw["interfaces"]["out"]
    payload.update(complex_metadata((2,), "vector"))
    raw["interfaces"]["elements"]["default"] = 4
    schema = json.loads((ROOT / "schemas/component_interface.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(raw, schema)
    result = next(p for p in normalize_component_definition(raw)["ports"] if p["id"] == "out")
    assert result["logical_type"] == "complex<f32>" and result["shape"] == [2]
    payload["shape"] = [4]
    with pytest.raises(ComponentDefinitionError, match="requires 8 f32 words"):
        normalize_component_definition(raw)


@pytest.mark.parametrize("changes", [
    {"logical_type": "complex<f32>"},
    {"logical_type": "complex<f64>", "semantic": "scalar", "shape": []},
    {**complex_metadata((2,), "vector"), "sample_format": "i32"},
    {**complex_metadata((2,), "vector"), "layout": "halfcomplex"},
    {"logical_type": "f32", "semantic": "scalar", "shape": [], "sample_format": "i16"},
])
def test_invalid_explicit_logical_type(changes):
    raw = raw_source()
    raw["interfaces"]["out"].update(changes)
    schema = json.loads((ROOT / "schemas/component_interface.schema.json").read_text(encoding="utf-8"))
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(raw, schema)
    with pytest.raises(ComponentDefinitionError):
        normalize_component_definition(raw)


def test_bulk_complex_logical_shape_and_legacy_real_incompatibility(registry):
    metadata(registry.get("orpheus.builtin.bulk_constant"), "out", **complex_metadata((2,), "vector"))
    plan = GraphCompiler(registry).compile(graph())
    sig = plan.node_configs["source"]["port_signatures"]["out"]
    assert sig["logical_type"] == "complex<f32>" and sig["shape"] == [2]
    assert (sig["channels"], sig["frames"], sig["sample_format"]) == (1,4,"f32")
    assert "logical_type" not in plan.node_configs["observer"]["port_signatures"]["in"]
    # Legacy vector [4] is an explicit real-valued contract, not unspecified.
    metadata(registry.get("orpheus.builtin.probe_bulk"), "in", semantic="vector", shape=[4])
    with pytest.raises(CompileError, match="logical_type mismatch"):
        GraphCompiler(registry).compile(graph())
    metadata(registry.get("orpheus.builtin.probe_bulk"), "in", **complex_metadata((2,), "vector"))
    plan = GraphCompiler(registry).compile(graph())
    buf = next(b for b in plan.buffers.values() if b["from"] == "source:out")
    assert buf["logical_type"] == "complex<f32>" and buf["shape"] == [2]


def complex_audio_graph(observer_component="orpheus.builtin.probe_waveform"):
    return Project(flow_mode="task_sequence", block_size=32, sample_rate=48000, graph=Graph(
        nodes={
            "source": Node("source","orpheus.builtin.signal_gen",params={"channels":2}),
            "observer": Node("observer",observer_component,params={"channels":2}),
        },connections=[edge("source:out","observer:in")]))


def test_audio_complex_shape_is_per_sample_not_per_block(registry):
    src = registry.get("orpheus.builtin.signal_gen")
    dst = registry.get("orpheus.builtin.probe_waveform")
    metadata(src, "out", **complex_metadata())
    plan = GraphCompiler(registry).compile(complex_audio_graph())
    signature = plan.node_configs["source"]["port_signatures"]["out"]
    assert signature["shape"] == [] and signature["logical_type"] == "complex<f32>"
    assert (signature["channels"], signature["frames"], signature["sample_rate"]) == (2,32,48000)
    preview = preview_interfaces(complex_audio_graph(),registry)
    assert next(p for p in preview["nodes"]["source"]["ports"] if p["id"] == "out")["logical_type"] == "complex<f32>"
    metadata(dst, "in", logical_type="f32", semantic="vector", shape=[2])
    with pytest.raises(CompileError, match="AUDIO logical_type mismatch"):
        GraphCompiler(registry).compile(complex_audio_graph())
    metadata(dst, "in", **complex_metadata())
    assert GraphCompiler(registry).compile(complex_audio_graph()).node_configs["observer"]["port_signatures"]["in"]["shape"] == []
    metadata(src, "out", **complex_metadata((2,), "vector"))
    metadata(dst, "in", **complex_metadata((2,), "vector"))
    with pytest.raises(CompileError, match="audio frame contains 2"):
        GraphCompiler(registry).compile(complex_audio_graph())


def test_audio_complex_composite_boundary_roundtrip_and_live_rejection(registry):
    project = complex_audio_graph("observe_complex")
    project.graph.nodes["observer"].params={}
    project.subcomponents=[Subcomponent(id="observe_complex",ports=[
        SubPort("in","input","leaf:in", signature={"type":"audio",**complex_metadata()})],
        graph=Graph(nodes={"leaf":Node("leaf","orpheus.builtin.probe_waveform",params={"channels":2})}))]
    metadata(registry.get("orpheus.builtin.signal_gen"), "out", **complex_metadata())
    doc=project_to_dict(project)
    reloaded=ProjectLoader(registry).load_document(doc,ROOT/"project.yaml")
    assert reloaded.subcomponents[0].ports[0].signature["logical_type"] == "complex<f32>"
    plan=GraphCompiler(registry).compile(flatten_project(reloaded,registry))
    assert plan.node_configs["observer__leaf"]["port_signatures"]["in"]["logical_type"] == "complex<f32>"
    from orpheus_core.server.observation import observation_targets
    from orpheus_core.server.live_observation import validate_live
    source=next(t for t in observation_targets(plan) if t["node"]=="source" and t["name"]=="out")
    assert source["logical_type"]=="complex<f32>" and source["shape"]==[]
    with pytest.raises(ValueError, match="logical complex"):
        validate_live(plan, dict(schema=1, tracks=[dict(node="source",name="out",kind="output",mode="publication")]), revision="test")


def test_complex_model_state_rejected_without_real_initializer_assumption():
    from orpheus_core.model_ports import contract
    sig={"type":"bulk","channels":1,"block_size":2,"timing":"latest","process":False,**complex_metadata()}
    with pytest.raises(CompileError, match="complex<f32> state is not yet supported"):
        contract("anc",[{"origin":"anc:w","endpoint":"leaf:in","direction":"input",
                          "model_port":{"initial":[0.,0.]},"signature":sig}])

def test_complex_audio_explicit_type_does_not_allow_latest():
    raw = yaml.safe_load((ROOT / "components/orpheus/builtin/probe_waveform/component.yaml").read_text(encoding="utf-8"))
    raw["interfaces"]["in"].update(complex_metadata(), timing="latest", process=False)
    with pytest.raises(ComponentDefinitionError, match="latest"):
        normalize_component_definition(raw)


def test_complex_shape_parameter_resolves_dynamic_word_count(registry):
    metadata(registry.get("orpheus.builtin.bulk_constant"), "out", **complex_metadata((2,2), "matrix"))
    metadata(registry.get("orpheus.builtin.probe_bulk"), "in", **complex_metadata((2,2), "matrix"))
    project=graph()
    project.graph.nodes["source"].params.update(elements=8,values="1,2,3,4,5,6,7,8")
    project.graph.nodes["observer"].params.update(elements=8)
    plan=GraphCompiler(registry).compile(project)
    assert plan.node_configs["source"]["port_signatures"]["out"]["shape"] == [2,2]
    assert plan.node_configs["source"]["port_signatures"]["out"]["frames"] == 8

def test_offline_archive_uses_frozen_logical_metadata_and_checks_header(registry,tmp_path):
    from orpheus_core.server.observation import prepare_observation, observation_summary
    metadata(registry.get("orpheus.builtin.signal_gen"), "out", **complex_metadata())
    plan=GraphCompiler(registry).compile(complex_audio_graph())
    plan_path=tmp_path/"plan.json"
    plan_path.write_text(json.dumps(plan.__dict__),encoding="utf-8")
    request=dict(schema=1, tracks=[dict(node="source",name="out",kind="output",mode="publication")])
    sidecar, artifact, config=prepare_observation(plan,request,tmp_path,"a"*32,"test-revision",plan_path)
    assert json.loads(sidecar.read_text(encoding="utf-8"))["track_metadata"][0]["logical_type"] == "complex<f32>"
    native_track={**config["tracks"][0], "dtype":"f32","channels":2,"frame_capacity":32,
                 "rate":48000,"interleaved":True}
    header=dict(record="header",schema=1,max_bytes=config["max_bytes"],
                tracks=[native_track],**config["plan_identity"])
    footer=dict(record="footer",status="complete",run_complete=True,run_rc=0,
                processed_frames=32,rows=1,track_summary=[dict(rows=1)])
    def write():
        artifact.write_text(json.dumps(header)+"\n"+json.dumps(footer)+"\n",encoding="utf-8",newline="\n")
    write()
    # A later editor change must not retype a recording.
    plan.node_configs["source"]["port_signatures"]["out"]["shape"].append(99)
    result=observation_summary(tmp_path,sidecar,artifact,config)
    assert result["status"]=="complete" and result["track_metadata"][0]["shape"]==[]
    assert result["track_metadata"][0]["signal_type"]=="audio"
    assert result["track_metadata"][0]["logical_type"]=="complex<f32>"
    assert result["track_metadata"][0]["sample_rate"]==48000
    header["plan_hash"]="0"
    write()
    result=observation_summary(tmp_path,sidecar,artifact,config)
    assert result["status"]=="complete" and result["metadata_status"]=="unverified" and "track_metadata" not in result
    header["plan_hash"]=config["plan_identity"]["plan_hash"]
    native_track["mode"]="block_end"
    write()
    result=observation_summary(tmp_path,sidecar,artifact,config)
    assert result["status"]=="complete" and result["metadata_status"]=="unverified" and "track_metadata" not in result

def test_recorded_task_counter_metadata_matches_native_shape():
    from io import BytesIO
    from orpheus_core.server.observation import recorded_track_metadata
    selector=dict(node="task_root",kind="task",name="released_task",mode="block_end",every=2)
    metadata={**selector,"dtype":"u64","signal_type":"counter","channels":1,"frames":1}
    identity=dict(graph_hash="1",plan_hash="2",id_map_hash="3")
    config=dict(track_metadata=[metadata],tracks=[selector],plan_identity=identity,max_bytes=131072)
    header=dict(record="header",schema=1,tracks=[{**selector,"dtype":"u64","channels":1,"frame_capacity":1}],
                max_bytes=131072,**identity)
    assert recorded_track_metadata(BytesIO((json.dumps(header)+"\n").encode()),config)==[metadata]


def test_extended_fixed_layout_types_and_invalid_payloads():
    from orpheus_core.port_metadata import resolve_port_metadata, validate_port_metadata
    shape = ["param:batches", "rfft_bins:param:fft_size", "param:channels"]
    p = dict(type="audio", sample_format="f32", logical_type="complex<f32>",
             semantic="tensor", shape=shape, axes=["batch", "bin", "channel"],
             logical_layout="halfcomplex")
    params = {"param:batches": 2, "param:fft_size": 8, "param:channels": 3}
    actual = resolve_port_metadata(p, params.get, 48, channels=3, frames=16)
    assert actual["shape"] == [2, 5, 3]
    with pytest.raises(ValueError, match="FFT frame/batch"):
        resolve_port_metadata(p, params.get, 48, channels=3, frames=8)
    with pytest.raises(ValueError, match="channel axis"):
        resolve_port_metadata(p, params.get, 48, channels=2, frames=16)
    params["param:fft_size"] = 7
    with pytest.raises(ValueError):
        resolve_port_metadata(p, params.get, 48, channels=3, frames=16)
    with pytest.raises(ValueError, match="halfcomplex requires tensor"):
        validate_port_metadata({**p, "semantic":"matrix", "shape":[2,3],"axes":["bin","channel"]})
    with pytest.raises(ValueError, match="axes"):
        validate_port_metadata({**p, "axes":["bin","bin","channel"]})
    ri = dict(type="bulk", sample_format="f32", logical_type="complex<f32>",
              semantic="tensor", shape=[2,5,3], logical_layout="ri_split_channels")
    assert resolve_port_metadata(ri, lambda x:x, 60, channels=3, frames=20)["shape"] == [2,5,3]
    with pytest.raises(ValueError,match="physical channels"):
        resolve_port_metadata(ri, lambda x:x, 60, channels=2, frames=30)
    for logical in ("i32","bool"):
        int_port = dict(type="bulk",sample_format="i32",logical_type=logical,semantic="scalar",shape=[])
        assert resolve_port_metadata(int_port, lambda x:x, 1)["logical_type"]==logical
        with pytest.raises(ValueError,match="i32 physical"):
            validate_port_metadata({**int_port,"sample_format":"f32"})


def test_fft_declarations_actual_builtin_default_payloads():
    schema=json.loads((ROOT/"schemas/component_interface.schema.json").read_text(encoding="utf-8"))
    half=dict(logical_type="complex<f32>",semantic="tensor",
              shape=["param:batches","rfft_bins:param:fft_size","param:channels"],
              axes=["batch","bin","channel"],logical_layout="halfcomplex")
    for name, ports in {
        "rfft":["spectrum"], "ifft":["in","spectrum"],
        "halfcomplex_decode":["in","spectrum"], "halfcomplex_encode":["out","spectrum"]
    }.items():
        raw=yaml.safe_load((ROOT/f"components/orpheus/builtin/{name}/component.yaml").read_text(encoding="utf-8"))
        for port in ports: raw["interfaces"][port].update(half)
        jsonschema.validate(raw,schema)
        normal=normalize_component_definition(raw)
        for port in normal["ports"]:
            if port["id"] in ports:
                assert port["logical_layout"]=="halfcomplex"


def test_whole_block_audio_plan_preserves_transport_and_layout_compatibility(registry):
    project=complex_audio_graph()
    source=registry.get("orpheus.builtin.signal_gen")
    target=registry.get("orpheus.builtin.probe_waveform")
    original=GraphCompiler(registry).compile(project)
    whole=dict(logical_type="f32", semantic="matrix", shape=[32,2], axes=["sample","channel"],logical_layout="row_major_block")
    metadata(source,"out",**whole)
    metadata(target,"in",**{**whole,"axes":["time","channel"]})
    plan=GraphCompiler(registry).compile(project)
    sig=plan.node_configs["source"]["port_signatures"]["out"]
    assert sig["shape"]==[32,2] and sig["logical_layout"]=="row_major_block"
    assert sig["axes"]==["sample","channel"]
    assert (sig["channels"],sig["frames"],sig["sample_rate"])==(2,32,48000)
    assert plan.execution_order==original.execution_order and plan.call_graph==original.call_graph
    assert plan.bridge_identity['id_map_hash']==original.bridge_identity['id_map_hash']
    preview=preview_interfaces(project,registry)
    out=next(p for p in preview["nodes"]["source"]["ports"] if p["id"]=="out")
    assert out["axes"]==["sample","channel"] and out["logical_layout"]=="row_major_block"
    metadata(target,"in",logical_type="f32", semantic="vector",shape=[2],axes=["channel"],logical_layout=None)
    # Remove explicit null to emulate legacy per-frame typed endpoint.
    next(p for p in target.manifest["ports"] if p["id"]=="in").pop("logical_layout")
    with pytest.raises(CompileError,match="logical_layout mismatch"):
        GraphCompiler(registry).compile(project)
