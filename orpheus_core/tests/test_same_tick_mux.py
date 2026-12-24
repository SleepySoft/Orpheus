import pytest

from orpheus_core.compiler import CompileError, GraphCompiler
from orpheus_core.project import Connection, Graph, Node, PortRef, Project
from orpheus_core.registry import Registry
from test_dynamic_interface_delivery import run_backend
from test_interface_delivery import ROOT, compile_delivery_backends, create_component, scalar


SOURCE = r'''
#include "component_state.h"
int orpheus_test_mux_source_algorithm(orpheus_test_mux_source_State* s,
    orpheus_test_mux_source_IO* io, const OrpheusProcessContext* ctx) {
    const unsigned block = (unsigned)(ctx->frame_index / 4);
    for (unsigned i = 0; i < 4; ++i) {
        io->base.samples[2*i] = 0.0f;
        io->base.samples[2*i+1] = -0.0f;
        io->wet.samples[2*i] = 8.0f;
        io->wet.samples[2*i+1] = -8.0f;
    }
    if (s->mode == 3 && block == 0) return orpheus_test_mux_source_emit_tick(ctx, &io->tick);
    if ((!block && s->mode == 4) || (block && !(s->mode == 1 && block == 2))) {
        if (!block) io->wet.delivery.epoch = 0;
        if (s->mode == 5 && block == 1) io->wet.delivery.frame_index = 0;
        if (block == 1) io->wet.delivery.timeline_flags |= ORPHEUS_TIMELINE_DISCONTINUITY;
        int rc = orpheus_test_mux_source_emit_wet(ctx, &io->wet);
        if (rc) return rc;
        // 借用块在返回后可被上游重写；提交必须使用已保存的数据。
        io->wet.samples[0] = 99.0f;
    }
    if (block == 5) io->base.delivery.timeline_flags |= ORPHEUS_TIMELINE_DISCONTINUITY;
    int rc = orpheus_test_mux_source_emit_base(ctx, &io->base);
    if (rc) return rc;
    if (s->mode == 6) return orpheus_test_mux_source_emit_base(ctx, &io->base);
    rc = orpheus_test_mux_source_emit_tick(ctx, &io->tick);
    if (rc || s->mode != 2) return rc;
    return orpheus_test_mux_source_emit_tick(ctx, &io->tick);
}
'''

CAPTURE = r'''
#include "component_state.h"
#include <math.h>
int orpheus_test_mux_capture_algorithm(orpheus_test_mux_capture_State* s,
    orpheus_test_mux_capture_IO* io, const OrpheusProcessContext* ctx) {
    static const float expected[6][4] = {
        {0,0,0,0}, {1,2,3,4}, {5,6,7,8}, {7,6,5,4}, {3,2,1,0}, {0,0,0,0}
    };
    if (s->calls >= 6 || ctx->frame_index != (uint64_t)s->calls * 4
        || ctx->epoch != 1 || ctx->valid_frames != 4
        || !!(ctx->timeline_flags & ORPHEUS_TIMELINE_DISCONTINUITY) != (s->calls == 0 || s->calls == 5))
        return ORPHEUS_ERR_INVALID_ARG;
    for (unsigned i = 0; i < 4; ++i) {
        float want = s->hard ? (s->calls == 1 ? 8.0f : 0.0f) : expected[s->calls][i];
        if (io->in.samples[2*i] != want || io->in.samples[2*i+1] != -want
            || !signbit(io->in.samples[2*i+1])) return ORPHEUS_ERR_INVALID_ARG;
    }
    ++s->calls;
    return ORPHEUS_OK;
}
'''

HARNESS = r'''
#include <stdio.h>
#include <stdlib.h>
#ifdef DYNAMIC
#include "orpheus_runtime/runtime.h"
#define SET(node, key, value) runtime.set_parameter(node, key, value)
#define GET(value) runtime.get_parameter("capture", "calls", value)
#define RUN() (task ? runtime.process_task("task_source",4) : runtime.process_block(4))
#else
#include "orpheus_graph.h"
#include "orpheus_control.h"
#define SET(node, key, value) orpheus_control_set_value(node, key, value)
#define GET(value) orpheus_control_get_value("capture", "calls", value)
#define RUN() (task ? orpheus_generated_process_task_task_source(4) : orpheus_generated_process(4))
#endif
int main(int argc, char** argv) {
    const int argument = atoi(argv[argc-1]);
    const int mode = argument / 2, task = argument % 2;
#ifdef DYNAMIC
    orpheus::Runtime runtime;
    if (runtime.load_plan(orpheus::Plan::load_from_file(argv[1]),argv[2])) return 1;
#else
    if (orpheus_generated_init(48000,4)) return 1;
#endif
    OrpheusValue v = {ORPHEUS_VALUE_INT};
    v.value.i32 = mode;
    if (SET("source", "mode", v)) return 2;
    v.value.i32 = 4;
    if (SET("mux", "select", v) != ORPHEUS_ERR_INVALID_ARG) return 3;
    for (int block = 0; block < 6; ++block) {
        if (block == 2) {
            v.value.i32 = 1;
            if (SET("mux", "select", v)) return 4;
        }
        const int rc = RUN();
        if (GET(&v)) return 5;
        printf("%d %d %d\n", block, rc == ORPHEUS_ERR_PROCESSING, v.value.i32);
        if (rc) return rc == ORPHEUS_ERR_PROCESSING ? 0 : 6;
    }
    return 0;
}
'''


@pytest.mark.parametrize("ramp_ms", [0.15625, 0.0], ids=["crossfade", "hard-switch"])
def test_same_tick_mux_warmup_switching_and_delivery_errors(tmp_path, ramp_ms):
    def audio(direction, **fields):
        return dict(direction=direction, type="audio", sample_format="f32", channels=2,
                    block_size=4, **fields)

    source = create_component(tmp_path, "mux_source", {
        "base": audio("output", drive_port_no=1),
        "wet": audio("output", drive_port_no=2),
        "tick": {"direction": "output", "type": "trigger", "drive_port_no": 3},
        "mode": scalar("int", 0),
    }, SOURCE, source=True)
    capture = create_component(tmp_path, "mux_capture", {
        "in": audio("input", process=True), "calls": scalar("int", 0), "hard": scalar("bool", False),
    }, CAPTURE)
    mux = ROOT / "components" / "orpheus" / "builtin" / "same_tick_mux" / "component.yaml"
    registry = Registry()
    for manifest in (source, capture, mux):
        registry.add_manifest(manifest)
    project = Project(flow_mode="task_sequence", block_size=4, graph=Graph(nodes={
        "source": Node("source", "orpheus.test.mux_source"),
        "capture": Node("capture", "orpheus.test.mux_capture", params={"hard": ramp_ms == 0}),
        "mux": Node("mux", "orpheus.builtin.same_tick_mux",
                    params={"inputs": 3, "frames": 4, "select": 3, "ramp_ms": ramp_ms}),
    }, connections=[
        Connection(PortRef("source", "base"), PortRef("mux", "in0")),
        Connection(PortRef("source", "wet"), PortRef("mux", "in2")),
        Connection(PortRef("source", "tick"), PortRef("mux", "tick")),
        Connection(PortRef("mux", "out"), PortRef("capture", "in")),
    ]))
    case = compile_delivery_backends(tmp_path, registry, project, [source, capture, mux], HARNESS)
    normal = [[block, 0, block + 1] for block in range(6)]
    cases = [normal, normal if ramp_ms == 0 else normal[:2] + [[2, 1, 2]],
             [[0, 1, 1]], [[0, 1, 0]], normal, normal[:1] + [[1, 1, 1]], [[0, 1, 0]]]
    for scenario, expected in enumerate(cases):
        for backend in ("dynamic", "generated_backend"):
            for task in (0, 1):
                result, rows = run_backend(case, backend, mode=2 * scenario + task)
                assert result.returncode == 0, (backend, scenario, task, result.stdout, result.stderr)
                assert rows == expected, (backend, scenario, task, result.stderr)


def test_same_tick_mux_requires_explicit_delivery():
    registry = Registry()
    registry.add_manifest(ROOT / "components" / "orpheus" / "builtin" / "same_tick_mux" / "component.yaml")
    project = Project(graph=Graph(nodes={"mux": Node("mux", "orpheus.builtin.same_tick_mux")}))
    with pytest.raises(CompileError, match="task_sequence"):
        GraphCompiler(registry).compile(project)
