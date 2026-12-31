"""模型端口在环境、独立生成和双执行路径之间的边界。"""
import json
import struct
import subprocess
from pathlib import Path

import pytest
import yaml

from orpheus_core.compiler import CompileError, GraphCompiler
from orpheus_core.model_export import export_model
from orpheus_core.project import Connection, Graph, Node, PortRef, ProjectLoader, Subcomponent, SubPort
from orpheus_core.registry import Registry
from orpheus_core.subgraph import flatten_project
from test_generated_double_bank import _build
from test_host_audio import execute_host_graph

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples/model_ports/project.yaml"
INLINE = Path(__file__).with_name("fixtures") / "model_ports_inline.yaml"


@pytest.fixture(scope="module")
def loader():
    registry = Registry([ROOT / "components"])
    registry.scan()
    return ProjectLoader(registry)


@pytest.mark.parametrize("backend", ["dynamic", "generated"])
def test_tuning_model_port_sources(loader, backend):
    from orpheus_core.tuning_import import inspect_model, TuningImportError

    project = loader.load(EXAMPLE)
    binding = inspect_model(project, project.registry, backend=backend)
    assert binding.sources["mp0_check_in"] == ("amp", "@port/in", "check")
    assert binding.sources["mp0_read_in"] == ("amp", "@port/in", "read")
    assert binding.sources["amp__gain"] == ("amp", "gain")
    assert set(binding.plan.node_configs) <= binding.sources.keys()
    assert all(not s["host_candidate"] for s in binding.slots if s["node"].startswith("mp0_"))
    again = inspect_model(project, project.registry, backend=backend, compiled_plan=binding.plan)
    assert again.compatibility == binding.compatibility
    # 外形相同但未由编译器声明的节点仍须拒绝。
    binding.plan.node_configs["mp0_check_unknown"] = {}
    with pytest.raises(TuningImportError, match="ambiguous instance mapping"):
        inspect_model(project, project.registry, backend=backend, compiled_plan=binding.plan)


def compile_env(project):
    return GraphCompiler(project.registry).compile(flatten_project(project))


@pytest.mark.parametrize("fault,reason", [
    ("unbound", "amp:in"), ("missing_sink", "amp:out"), ("drive", "驱动规格"),
    ("dependency", "音频依赖"), ("channels", "channels"), ("format", "f32"),
])
def test_reject_invalid_binding(loader, fault, reason):
    project = loader.load(EXAMPLE)
    audio, tick, _ = project.subcomponents[0].ports
    if fault == "unbound":
        project.graph.connections.pop(1)
    elif fault == "missing_sink":
        project.graph.connections.pop()
    elif fault == "drive":
        tick.model_port["drive"]["period_frames"] = audio.signature["block_size"] = 12
    elif fault == "dependency":
        tick.model_port["requires"] = ["out"]
    elif fault == "channels":
        audio.signature["channels"] = 3
    else:
        audio.signature["sample_format"] = "s16"
    with pytest.raises(CompileError, match=reason):
        compile_env(project)


def test_multiple_instances_keep_independent_bindings(loader):
    doc = yaml.safe_load(INLINE.read_text(encoding="utf8"))
    graph = doc["graph"]
    graph["nodes"].extend([dict(graph["nodes"][2], id="spare"), dict(graph["nodes"][3], id="monitor")])
    graph["connections"].extend([
        {"from": "tone:out", "to": "spare:in"},
        {"from": "clock:out", "to": "spare:tick"},
        {"from": "spare:out", "to": "monitor:in"},
    ])
    p = loader.load_document(doc, EXAMPLE)
    plan = compile_env(p)
    assert {"amp__gain", "spare__gain", "mp0_check_in", "mp1_check_in"} <= plan.node_configs.keys()
    assert len(p.graph.nodes) == 6
    p.graph.connections.pop()
    with pytest.raises(CompileError, match="spare:out"):
        compile_env(p)


def test_environment_may_keep_old_wires_and_model_exports_independently(loader, tmp_path):
    p = loader.load(INLINE)
    sub = p.subcomponents[0]
    sub.ports[-1].id = "monitor"
    path = tmp_path / "project.yaml"
    loader.save(p, path)
    saved = loader.load(path)
    assert str(saved.graph.connections[-1].from_ref) == "amp:out"
    assert saved.extra["environments"][0]["settings"]["graph"]["connections"][-1]["from"] == "amp:out"
    export_model(saved, sub.id, tmp_path / "model", ROOT)
    with pytest.raises(CompileError, match="amp:out.*已失效"):
        compile_env(saved)
    saved.graph.connections[-1].from_ref.port_id = "monitor"
    compile_env(saved)
    assert saved.extra["environments"][0]["settings"]["graph"]["connections"][-1]["from"] == "amp:out"


def _gain_in_environment(project, component="orpheus.builtin.gain"):
    project.graph.nodes["env_gain"] = Node("env_gain", component, params={"channels": 2})
    edge = next(c for c in project.graph.connections if str(c.to_ref) == "amp:in")
    edge.to_ref = PortRef("env_gain", "in")
    project.graph.connections.append(Connection(PortRef("env_gain", "out"), PortRef("amp", "in")))


def _ordinary_gain(id, child="orpheus.builtin.gain"):
    return Subcomponent(id=id, graph=Graph(nodes={"inner": Node("inner", child, params={"channels": 2})}),
                        ports=[SubPort("in", "input", "inner:in"), SubPort("out", "output", "inner:out")])


def test_role_validation_inside_model_and_environment(loader, tmp_path):
    p = loader.load(EXAMPLE)
    _gain_in_environment(p)
    plan = compile_env(p)
    assert plan.node_configs["env_gain"]["component"] == "orpheus.builtin.gain"
    export_model(p, "demo.amp", tmp_path / "ok", ROOT)
    p = loader.load(EXAMPLE)
    p.subcomponents[0].graph.nodes["gain"].component = "orpheus.builtin.device_out"
    with pytest.raises(CompileError, match="gain.*环境组件"):
        compile_env(p)
    with pytest.raises(CompileError, match="gain.*环境组件"):
        export_model(p, "demo.amp", tmp_path / "invalid", ROOT)


def test_shared_ordinary_composite_can_compile_in_both_contexts(loader):
    p = loader.load(EXAMPLE)
    p.subcomponents.extend([_ordinary_gain("demo.shared"), _ordinary_gain("demo.group", "demo.shared")])
    _gain_in_environment(p, "demo.group")
    model = next(s for s in p.subcomponents if s.id == "demo.amp")
    model.graph.nodes["gain"].component = "demo.group"
    model.graph.nodes["gain"].params = {}
    plan = compile_env(p)
    assert {"env_gain__inner__inner", "amp__gain__inner__inner"} <= plan.node_configs.keys()


def test_environment_only_composite_keeps_platform_and_recursive_model_checks(loader):
    p = loader.load(EXAMPLE)
    tone = p.graph.nodes["tone"]
    env_source = Subcomponent(id="demo.source", graph=Graph(nodes={"inner":
        Node("inner", tone.component, params=tone.params)}), ports=[
        SubPort("tick", "input", "inner:tick"), SubPort("out", "output", "inner:out")])
    p.subcomponents.append(env_source)
    outer = Subcomponent(id="demo.outer", graph=Graph(nodes={"inner": Node("inner", env_source.id)}), ports=[
        SubPort("tick", "input", "inner:tick"), SubPort("out", "output", "inner:out")])
    p.subcomponents.append(outer)
    tone.component, tone.params = outer.id, {}
    plan = compile_env(p)
    assert plan.node_configs["tone__inner__inner"]["component"] == "orpheus.builtin.host_tone"
    # 允许环境复合组件并不绕过目标平台限制。
    with pytest.raises(CompileError, match="平台|dsp|win"):
        GraphCompiler(p.registry).compile(flatten_project(p), target="dsp")
    # 环境 tone 在 model amp 前访问相同的多层定义；模型上下文必须独立检查。
    model = next(s for s in p.subcomponents if s.id == "demo.amp")
    model.graph.nodes["gain"].component = outer.id
    with pytest.raises(CompileError, match="demo.source.*inner.*环境组件"):
        compile_env(p)


@pytest.mark.parametrize("violation", [None, "wire", "mapping"])
def test_environment_composite_model_boundary_cannot_expose_private_port(loader, violation):
    p = loader.load(EXAMPLE)
    model = next(s for s in p.subcomponents if s.id == "demo.amp")
    model.ports.append(SubPort("private_out", "output", "gain:out"))
    outer = Subcomponent(id="demo.adapter", graph=Graph(nodes={"inner": Node("inner", model.id)}), ports=[
        SubPort("in", "input", "inner:in"), SubPort("tick", "input", "inner:tick"),
        SubPort("out", "output", "inner:out")])
    if violation == "wire":
        outer.graph.nodes["unused"] = Node("unused", "orpheus.builtin.null_sink", params={"channels": 2})
        outer.graph.connections.append(Connection(PortRef("inner", "private_out"), PortRef("unused", "in")))
    elif violation == "mapping":
        outer.ports[-1].maps_to = "inner:private_out"
    p.subcomponents.append(outer)
    p.graph.nodes["amp"].component = outer.id
    if violation:
        with pytest.raises(CompileError, match="inner:private_out.*模型端口"):
            compile_env(p)
    else:
        plan = compile_env(p)
        assert "amp__inner__gain" in plan.node_configs


def test_model_can_be_an_unreferenced_draft(loader):
    from copy import deepcopy
    p = loader.load(EXAMPLE)
    draft = deepcopy(p.subcomponents[0])
    draft.id = "demo.draft"
    draft.ports[0].maps_to = "@unbound:port"
    p.subcomponents.append(draft)
    compile_env(p)


def test_environment_cannot_connect_ordinary_export(loader):
    p = loader.load(EXAMPLE)
    p.subcomponents[0].ports[-1].model_port = None
    with pytest.raises(CompileError, match="amp:out.*模型端口"):
        compile_env(p)


def test_unmapped_port_can_be_saved_but_not_exported(loader, tmp_path):
    p = loader.load(INLINE)
    p.subcomponents[0].ports[0].maps_to = "@unbound:port"
    path = tmp_path / "project.yaml"
    loader.save(p, path)
    with pytest.raises(CompileError, match="尚未连接"):
        export_model(loader.load(path), "demo.amp", tmp_path / "out", ROOT)


def test_environment_does_not_change_model(loader, tmp_path):
    p = loader.load(EXAMPLE)
    def generate(folder, model):
        export_model(model, "demo.amp", folder, ROOT)
        return {path.relative_to(folder): path.read_bytes() for path in folder.rglob("*") if path.is_file()}
    initial = generate(tmp_path / "first", p)
    doc = yaml.safe_load(EXAMPLE.read_text(encoding="utf8"))
    doc["active_environment"] = "音频回调"
    callback = loader.load_document(doc, EXAMPLE)
    compile_env(callback)
    assert initial == generate(tmp_path / "callback", callback)
    assert b"audio_checkpoint" not in initial[Path("CMakeLists.txt")]
    p.graph.nodes.clear()
    p.graph.connections.clear()
    p.target = "dsp"
    p.sample_rate = 44100
    assert initial == generate(tmp_path / "second", p)
    assert len(json.loads(initial[Path("model_ports.json")])["ports"]) == 3


@pytest.mark.parametrize("same_source", [False, True])
def test_model_four_entries(loader, tmp_path, same_source):
    p = loader.load(EXAMPLE)
    p.graph.nodes["tone"].component = "orpheus.builtin.host_audio"
    if same_source:
        p.graph.connections[2].from_ref = p.graph.connections[1].from_ref
    plan = compile_env(p)
    data = execute_host_graph(tmp_path, p.registry, plan, {"tone": 2}, {"sink": 2}, blocks=4)
    values = [(((b * 17 + f * 3 + ch * 13) % 257) - 128) / 1024
              for b in range(4) for f in range(24) for ch in range(2)]
    assert data == struct.pack("<192f", *values)


def test_two_inputs_and_trigger_output(loader, tmp_path):
    doc = yaml.safe_load(INLINE.read_text(encoding="utf8"))
    sub = doc["subcomponents"][0]
    sub["graph"]["nodes"].extend([
        dict(id="other", component="orpheus.builtin.gain", params={"channels": 2}),
        dict(id="divider", component="orpheus.builtin.trigger_divider", params={"factor": 2, "phase": 1})])
    audio, tick, out = sub["ports"]
    tick["maps_to"] = "divider:in"
    tick["model_port"]["requires"].append("ref")
    sub["ports"].extend([dict(audio, id="ref", maps_to="other:in"), dict(out, id="echo", maps_to="other:out"),
                         dict(id="done", type="trigger", direction="output", maps_to="divider:out", model_port={})])
    p = loader.load_document(doc, EXAMPLE)
    dest = tmp_path / "model"
    export_model(p, "demo.amp", dest, ROOT)
    header = (dest / "include/orpheus_model.h").read_text(encoding="utf8")
    assert "音频输入 in -> ref" in header and "普通触发输出 done" in header
    assert "2 通道 × 24 帧 @ 48000 Hz | f32 | count = 48" in header
    assert "OrpheusModelCallbacks" not in header
    (dest / "src/main.c").write_text("""
#include "orpheus_model.h"
#define CHECK(expr) do { if (!(expr)) return __LINE__; } while(0)
int main(void) {
    float a[ORPHEUS_AUDIO_in_SAMPLES] = {0.5f}, b[ORPHEUS_AUDIO_ref_SAMPLES] = {-0.25f}, y[ORPHEUS_AUDIO_out_SAMPLES];
    CHECK(ORPHEUS_TASK_tick_FRAMES == 24 && ORPHEUS_TASK_tick_REFERENCE_HZ == 48000);
    CHECK(!orpheus_model_init());
    CHECK(orpheus_model_trigger_tick(0));
    CHECK(orpheus_model_submit_in(0,a,47));
    CHECK(!orpheus_model_submit_in(0,a,48));
    CHECK(orpheus_model_submit_in(0,b,48));
    CHECK(orpheus_model_trigger_tick(0));
    CHECK(orpheus_model_submit_ref(1,b,48));
    CHECK(orpheus_model_read_out(y,48));
    CHECK(!orpheus_model_submit_ref(0,b,48));
    CHECK(!orpheus_model_published_out());
    CHECK(orpheus_model_trigger_tick(1));
    CHECK(!orpheus_model_trigger_tick(0));
    CHECK(!orpheus_model_read_out(y,48) && y[0]==a[0]);
    CHECK(!orpheus_model_read_echo(y,48) && y[0]==b[0]);
    CHECK(orpheus_model_trigger_tick(0));
    CHECK(orpheus_model_submit_in(0,b,48));
    CHECK(!orpheus_model_published_done());
    CHECK(!orpheus_model_submit_ref(1,a,48));
    CHECK(!orpheus_model_submit_in(1,b,48));
    CHECK(!orpheus_model_trigger_tick(1));
    CHECK(orpheus_model_published_done()==1);
    CHECK(!orpheus_model_read_out(y,48) && y[0]==b[0]);
    orpheus_model_teardown();
    return 0;
}
""", encoding="utf8", newline="\n")
    app = _build(dest, tmp_path).with_name("orpheus_generated_app.exe")
    result = subprocess.run([app], cwd=tmp_path, encoding="utf8", capture_output=True)
    assert not result.returncode, f"调用示例第 {result.returncode} 行断言失败"


def test_model_timing_uses_definition_without_environment(loader):
    from orpheus_core.server.static_timing import preview_static_timing

    p = loader.load(EXAMPLE)
    p.graph.connections.clear()
    timing = preview_static_timing(p, p.registry, "demo.amp")
    assert timing["tasks"][0]["source"]["source_path"] == ["@port/tick"]
    assert ["gain"] in [node["source_path"] for node in timing["nodes"]]
    assert not timing["clock_tree_capabilities"]["instance_task_release"]
    with pytest.raises(CompileError, match="没有找到模型"):
        preview_static_timing(p, p.registry, "missing")


# Values at a model boundary have an independent lifecycle from audio blocks.
def _state_contract_inputs(semantic="scalar", shape=None, initial=850.0, **overrides):
    from orpheus_core.model_ports import contract
    if shape is None:
        shape = []
    import math
    state = {"origin": "m:rpm", "endpoint": "inner:rpm", "direction": "input",
             "signature": {"type": "bulk", "sample_format": "f32", "channels": 1,
                           "block_size": math.prod(shape), "timing": "latest", "process": False,
                           "semantic": semantic, "shape": shape, **overrides},
             "model_port": {"initial": initial}}
    tick = {"origin": "m:tick", "endpoint": "inner:run", "direction": "input",
            "signature": {"type": "trigger"},
            "model_port": {"drive": {"kind": "periodic", "reference_rate": 48000, "period_frames": 24}}}
    return contract, [state, tick]


@pytest.mark.parametrize("semantic,shape,initial", [
    ("scalar", [], 850.0), ("vector", [3], [1, 2, 3]),
    ("matrix", [2, 2], [1, 2, 3, 4]),
])
def test_state_model_contract_no_audio_timing(semantic, shape, initial):
    contract, bindings = _state_contract_inputs(semantic, shape, initial)
    ports = contract("m", bindings)
    assert ports["rpm"]["initial"] == initial
    assert ports["rpm"]["owner"] == "tick"
    assert ports["rpm"]["shape"] == shape
    assert ports["rpm"]["timing"] == "latest"
    assert "sample_rate" not in ports["rpm"]
    assert ports["tick"]["requires"] == []


@pytest.mark.parametrize("fault", ["rate", "shape", "process", "timing", "initial", "nan", "owner", "requires", "dtype", "multi", "storage"])
def test_state_model_contract_rejects_invalid_state(fault):
    from copy import deepcopy
    contract, rows = _state_contract_inputs()
    state, tick = rows
    if fault == "rate":
        state["signature"]["sample_rate"] = 48000
    elif fault == "shape":
        state["signature"]["shape"] = [1]
    elif fault == "process":
        state["signature"]["process"] = True
    elif fault == "timing":
        state["signature"]["timing"] = "sync"
    elif fault == "initial":
        state["model_port"].pop("initial")
    elif fault == "nan":
        state["model_port"]["initial"] = float("nan")
    elif fault == "owner":
        state["model_port"]["owner"] = "missing"
    elif fault == "requires":
        tick["model_port"]["requires"] = ["rpm"]
    elif fault == "dtype":
        state["signature"]["sample_format"] = "i32"
    elif fault == "storage":
        state["signature"].update(channels=129, semantic="vector", shape=[129])
        state["model_port"]["initial"] = [0.0] * 129
    elif fault == "multi":
        second = deepcopy(tick)
        second.update(origin="m:other", endpoint="other:run")
        rows.append(second)
    with pytest.raises(CompileError):
        contract("m", rows)


@pytest.mark.parametrize("backend", ["dynamic", "generated"])
def test_ehc_state_model_boundary_compiles_without_pcm_adapter(loader, backend):
    from orpheus_core.model_ports import compile_model_plan
    project = loader.load(ROOT / "examples/19_ehc_learning/project.yaml")
    plan = GraphCompiler(project.registry).compile(flatten_project(project), backend=backend)
    assert plan.node_configs["rpm"]["component"] == "orpheus.builtin.scalar_source"
    assert not any(node in plan.node_configs for node in ("pair", "split_pair", "mp0_check_rpm", "mp0_read_rpm"))
    assert plan.node_configs["anc__reference"]["port_signatures"]["rpm"]["type"] == "bulk"
    _, isolated, ports = compile_model_plan(project, "example.s19.ehc", target="win")
    assert ports["rpm"]["semantic"] == "scalar"
    assert isolated.node_configs["supply_rpm"]["component"] == "orpheus.builtin.scalar_source"
    assert isolated.node_configs["supply_rpm"]["params"]["value"] == 850.0
    assert "rpm" not in ports["tick"]["requires"]



def test_ehc_state_source_must_publish_before_first_model_read(loader):
    project = loader.load(ROOT / "examples/19_ehc_learning/project.yaml")
    link = next(c for c in project.graph.connections if str(c.to_ref) == "rpm:tick")
    project.graph.connections.remove(link)
    project.graph.connections.append(link)
    with pytest.raises(CompileError, match="rpm.*anc__reference"):
        compile_env(project)
