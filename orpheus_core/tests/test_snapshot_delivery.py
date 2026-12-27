"""真实双缓冲在运行时与生成 C 中均须拒绝覆盖待提交快照。"""
import subprocess
from pathlib import Path

from orpheus_core.model_export import export_model
from orpheus_core.project import ProjectLoader
from orpheus_core.registry import Registry
from orpheus_core.subgraph import flatten_project
from orpheus_core.tuning_import import inspect_model
from test_interface_delivery import compile_delivery_backends, create_component

ROOT = Path(__file__).resolve().parents[2]

ALGORITHM = """
#include "component_state.h"
#include "component_api.h"
int orpheus_test_mailbox_algorithm(orpheus_test_mailbox_State* s,
    orpheus_test_mailbox_IO* io, const OrpheusProcessContext* ctx) {
    s->algorithm.sent[0] = 9;
    s->algorithm.sent[1] = 10;
    ++s->sequence;
    return orpheus_test_mailbox_emit_out(ctx, &io->out);
}
"""

HARNESS = r"""
#include <stdlib.h>
#ifdef DYNAMIC
#include "orpheus_runtime/runtime.h"
static orpheus::Runtime runtime;
#define GET runtime.get_parameter
#define WRITE runtime.write_bulk
#define READ runtime.get_bulk
#define STEP() runtime.process_block(24)
#else
#include "orpheus_graph.h"
#include "orpheus_control.h"
#define GET orpheus_control_get_value
#define WRITE orpheus_control_write_bulk
#define READ orpheus_control_get_bulk
#define STEP() orpheus_graph_process(24)
#endif
#define CHECK(expr) do { if (!(expr)) return __LINE__; } while (0)
int main(int argc, char** argv) {
    const int busy = atoi(argv[argc-1]);
    float data[2] = {3,4};
#ifdef DYNAMIC
    CHECK(!runtime.load_plan(orpheus::Plan::load_from_file(argv[1]),argv[2]));
#else
    CHECK(!orpheus_graph_init(48000,24));
#endif
    if (busy) CHECK(!WRITE("engine__slow", "received", data, 2));
    int rc = STEP();
    CHECK(rc == (busy ? ORPHEUS_ERR_PROCESSING : ORPHEUS_OK));
    CHECK(!READ("engine__slow", "received", data, 2));
    CHECK(data[0] == (busy ? 0 : 9) && data[1] == (busy ? 0 : 10));
    OrpheusValue flag;
    CHECK(!GET("engine__slow", "ready", &flag) && flag.value.b == !busy);
    CHECK(!GET("engine__fast", "ready", &flag) && flag.value.b == !busy);
    if (!busy) {
        /* 接收端故意不消费，下一次交付不能覆盖仍然就绪的请求。 */
        CHECK(STEP() == ORPHEUS_ERR_PROCESSING);
        CHECK(!READ("engine__fast", "received", data, 2));
        CHECK(data[0] == 9 && data[1] == 10);
    }
#ifndef DYNAMIC
    if (busy) {
        orpheus_control_commit_bulk();
        CHECK(!READ("engine__slow", "received", data, 2));
        CHECK(data[0] == 3 && data[1] == 4);
    }
    orpheus_graph_teardown();
#endif
    return 0;
}
"""


def test_snapshot_delivery(tmp_path):
    registry = Registry([ROOT / "components"])
    registry.scan()
    def bank(key, writable):
        return dict(type="string", default="", capacity=1, persistent=False, shape=[2],
                    access="read_write" if writable else "read",
                    bulk=dict(sample_format="f32", capacity=2, storage="algorithm." + key,
                              slot_key=key, double_bank=writable))

    manifest = create_component(tmp_path, "mailbox", {
        "in": dict(type="trigger", direction="input", process=True),
        "out": dict(type="trigger", direction="output", drive_port_no=1),
        "send": bank("sent", False), "receive": bank("received", True),
        "sequence": dict(type="int", default=0, kind="probe", access="read", readback=True, persistent=False),
        "ready": dict(type="bool", default=False, kind="setting", access="read_write", readback=True,
                      update_policy="immediate", persistent=False),
    }, ALGORITHM)
    user = tmp_path / "mailbox/user"
    (user / "algorithm.h").write_text(
        "#pragma once\ntypedef struct { float sent[2], received[2]; } orpheus_test_mailbox_AlgorithmState;\n",
        encoding="utf8")

    registry.add_manifest(manifest)
    project = ProjectLoader(registry).load(ROOT / "examples/18_task_release/project.yaml")
    sub = project.subcomponents[0]
    sub.ports = [p for p in sub.ports if p.id not in ("C", "release_C")]
    ports = {p.id: p.model_port for p in sub.ports}
    ports["B"]["drive"]["period_frames"] = 24
    ports["release_B"]["release"]["request"] = {
        "from": "fast:sent", "sequence": "sequence", "to": "slow:received", "ready": "ready"}
    ports["release_B"]["release"]["response"] = {
        "from": "slow:sent", "sequence": "sequence", "to": "fast:received", "ready": "ready"}
    project.extra["model_deliveries"].pop()
    del sub.graph.nodes["work"]
    for node in sub.graph.nodes.values():
        node.params = {}
        node.component = "orpheus.test.mailbox"
    manifests = [manifest] + [registry.get("orpheus.builtin." + name).manifest_path
                              for name in ("task_source", "trigger_divider")]
    dest = tmp_path / "standalone"
    export_model(project, sub.id, dest, ROOT)
    header = (dest / "include/orpheus_model.h").read_text(encoding="utf8")
    assert "请求快照就绪" in header and "含回传快照" in header
    assert "on_release_B -> orpheus_model_run_B(request)" in header
    slots = inspect_model(project, project.registry).slots
    owned = [s for s in slots if s["slot"] in ("received", "ready")]
    assert len(owned) == 4 and all(not s["host_candidate"] for s in owned)
    _, plan, _, _, _ = compile_delivery_backends(
        tmp_path, project.registry, flatten_project(project), manifests, HARNESS)
    build = tmp_path / "build"
    for backend, args in (("dynamic", [plan, build / "components"]), ("generated_backend", [])):
        for busy in ("0", "1"):
            subprocess.run([build / backend, *args, busy], cwd=tmp_path, check=True, encoding="utf8")
