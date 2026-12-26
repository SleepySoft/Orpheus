"""模型任务释放的契约、实际调用点与宿主交付。"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from orpheus_core.compiler import CompileError, GraphCompiler
from orpheus_core.generator import CodeGenerator
from orpheus_core.model_export import export_model
from orpheus_core.model_drives import validate_drives
from orpheus_core.project import ProjectLoader
from orpheus_core.registry import Registry
from orpheus_core.server.static_timing import preview_static_timing
from orpheus_core.subgraph import flatten_project
from test_generated_double_bank import _build

ROOT = Path(__file__).resolve().parents[2]
EXAMPLE = ROOT / "examples/18_task_release/project.yaml"


@pytest.fixture(scope="module")
def loader():
    registry = Registry([ROOT / "components"])
    registry.scan()
    return ProjectLoader(registry)


def compile_env(p, backend="generated"):
    return GraphCompiler(p.registry).compile(flatten_project(p, p.registry), backend=backend)


def test_tree(loader):
    p = loader.load(EXAMPLE)
    timing = preview_static_timing(p, p.registry)
    assert not timing["multi_clock"]
    assert [(r["source"], r["target"], r["steps"][0]["every"], r["steps"][0]["phase"])
            for r in timing["model_releases"]] == [("A", "B", 2, 1), ("B", "C", 4, 3)]
    assert sum(not t.get("activation") for t in timing["tasks"]) == 1


@pytest.mark.parametrize("fault,reason", [
    ("missing", "必须由环境交付"), ("double", "重复"), ("endpoint", "调度端点"),
    ("direct_wire", "只能绑定一个来源"), ("period", "分频后周期"),
    ("inactive", "唯一绑定"), ("source", "没有实际调用路径"),
])
def test_invalid_delivery(loader, fault, reason):
    p = loader.load(EXAMPLE)
    rows = p.extra["model_deliveries"]
    ports = {port.id: port.model_port for port in p.subcomponents[0].ports}
    if fault == "missing":
        rows.pop()
    elif fault == "double":
        rows.append(rows[0])
    elif fault == "endpoint":
        rows[0].update(policy="external", endpoint="")
    elif fault == "direct_wire":
        from orpheus_core.project import Connection, PortRef
        p.graph.connections.append(Connection(PortRef("clock", "out"), PortRef("engine", "B")))
    elif fault == "period":
        ports["B"]["drive"]["period_frames"] = 72
    elif fault == "inactive":
        ports["B"]["drive"]["mode"] = "active"
    elif fault == "source":
        ports["release_C"]["release"]["source"] = "A"
    with pytest.raises(CompileError, match=reason):
        compile_env(p)


@pytest.mark.parametrize("pattern,kind,valid", [
    ("01", "periodic", True), ("0101", "periodic", True), ("001", "periodic", False),
    ("0111", "periodic", False), ("0111", "event", True),
])
def test_selector(loader, pattern, kind, valid):
    p = loader.load(EXAMPLE)
    sub = p.subcomponents[0]
    selector = sub.graph.nodes["slow"]
    selector.component = "orpheus.builtin.trigger_selector"
    selector.params = {"pattern": pattern}
    port = next(p for p in sub.ports if p.id == "C")
    port.model_port["drive"].update(kind=kind, period_frames=96)
    if valid:
        assert compile_env(p).model_releases[1]["steps"][0]["pattern"] == pattern
    else:
        with pytest.raises(CompileError, match="分频后周期"):
            compile_env(p)


def test_cycle():
    ports = {k: {"drive": {"mode": "triggered"}} for k in "AB"}
    for source, target in ("AB", "BA"):
        ports["release_" + target] = {"release": dict(source=source, target=target)}
    with pytest.raises(CompileError, match="有环"):
        validate_drives("engine", ports)


def test_dynamic_entries(loader, tmp_path):
    plan = compile_env(loader.load(EXAMPLE), "dynamic")
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(plan.__dict__), encoding="utf8")
    exe = ROOT / "build/orpheus_runtime.exe"
    if not exe.exists():
        pytest.skip("需要动态运行时")
    for args, ok in (([], True), (["--task", "task_clock", "8"], True), (["--task", "mp0_drive_B", "1"], False)):
        result = subprocess.run([exe, path, ROOT / "build/components", *args], encoding="utf8", capture_output=True)
        assert (result.returncode == 0) == ok, result.stderr


@pytest.mark.parametrize("mode", ["model", "direct", "external"])
def test_generated_entries(loader, tmp_path, mode):
    doc = yaml.safe_load(EXAMPLE.read_text(encoding="utf8"))
    if mode == "external":
        doc["active_environment"] = "软中断适配"
    p = loader.load_document(doc, EXAMPLE)
    dest = tmp_path / "output"
    if mode == "model":
        export_model(p, p.extra["models"][0], dest, ROOT)
        shutil.copyfile(EXAMPLE.with_name("host.c"), dest / "src/main.c")
    else:
        CodeGenerator(p.registry, ROOT).generate(compile_env(p), dest)
        with (dest / "src/orpheus_graph.c").open("a", encoding="utf8", newline="\n") as f:
            f.write("""
int verify_counts(void) {
    return g_chain_task_mp0_drive_B_engine__slow.calls == 4 &&
           g_chain_task_mp0_drive_C_engine__work.calls == 1 &&
           !g_chain_global_engine__slow.calls && !g_chain_global_engine__work.calls;
}
""")
        (dest / "src/main.c").write_text("#define EXTERNAL " + str(int(mode == "external")) + """
#include "orpheus_graph.h"
#include <string.h>
#define CHECK(e) do { if (!(e)) return __LINE__; } while (0)
int verify_counts(void);
#if EXTERNAL
static int notify(void* u, const char* endpoint, const char* task, uint64_t seq) {
    if (!strcmp(task, "mp0_drive_B")) return strcmp(endpoint, "SWI_0") || seq > 5;
    return strcmp(task, "mp0_drive_C") || strcmp(endpoint, "SWI_1") || seq != 1;
}
#endif
int main(void) {
    CHECK(!orpheus_graph_init(48000, 24));
    CHECK(orpheus_graph_process_task_mp0_drive_B(0));
#if EXTERNAL
    orpheus_graph_set_release_handler(notify, 0);
#endif
    for (int i=1; i<=8; i++) {
        CHECK(!orpheus_graph_process(24));
#if EXTERNAL
        if (!(i%2)) {
            CHECK(orpheus_graph_process_task_mp0_drive_B(24));
            CHECK(!orpheus_graph_process_task_mp0_drive_B(48));
            CHECK(orpheus_graph_process_task_mp0_drive_B(0));
        }
        if (i==8) CHECK(!orpheus_graph_process_task_mp0_drive_C(0));
#endif
    }
    CHECK(verify_counts());
#if EXTERNAL
    CHECK(!orpheus_graph_process(24));
    CHECK(!orpheus_graph_process(24));
    CHECK(!orpheus_graph_process(24));
    CHECK(orpheus_graph_process(24));
#endif
    orpheus_graph_teardown();
    return 0;
}
""", encoding="utf8", newline="\n")
    app = _build(dest, tmp_path).with_name("orpheus_generated_app.exe")
    result = subprocess.run([app], cwd=tmp_path, encoding="utf8", capture_output=True)
    assert not result.returncode, f"{mode} 调用示例第 {result.returncode} 行断言失败"
