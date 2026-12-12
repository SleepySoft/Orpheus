"""旧计时缺省兼容、显式物理时长及观察组件的真实 ABI 四入口回归。"""

import math
import struct

import pytest

from orpheus_core.project import Connection, Graph, Node, PortRef, Project
from orpheus_core.registry import Registry
from test_dynamic_interface_delivery import run_backend
from test_interface_delivery import ROOT, audio, compile_delivery_backends, create_component, scalar

SOURCE = r'''
#include "component_state.h"
#include "component_api.h"
#include <math.h>
int orpheus_test_level_clock_algorithm(orpheus_test_level_clock_State* s,
    orpheus_test_level_clock_IO* io, const OrpheusProcessContext* ctx) {
    for (unsigned n=0; n<ctx->frame_count; ++n) {
        float v = s->calls < 2 ? 1.0f : 0.0f;
        if (s->calls == 4) v = (float)sin(2.0 * 3.141592653589793 * 64.0 * n / 1024.0);
        io->out.samples[2*n]=v;
        io->out.samples[2*n+1]=-v*0.5f;
    }
    ++s->calls;
    return orpheus_test_level_clock_emit_out(ctx, &io->out);
}
'''

CAPTURE = r'''
#include "component_state.h"
#include <math.h>
int orpheus_test_level_sink_algorithm(orpheus_test_level_sink_State* s,
    orpheus_test_level_sink_IO* io, const OrpheusProcessContext* ctx) {
    for (unsigned n=0; n<ctx->frame_count; ++n) {
        float v = s->calls < 2 ? 1.0f : 0.0f;
        if (s->calls == 4) v = (float)sin(2.0 * 3.141592653589793 * 64.0 * n / 1024.0);
        if (io->in.samples[2*n]!=v || io->in.samples[2*n+1]!=-v*0.5f)
            return ORPHEUS_ERR_PROCESSING;
    }
    ++s->calls;
    return ORPHEUS_OK;
}
'''

HARNESS = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef DYNAMIC
#include "orpheus_runtime/runtime.h"
static orpheus::Runtime rt;
#define READ(n,k,v) rt.get_parameter(n,k,v)
#define SET(n,k,v) rt.set_parameter(n,k,v)
#define SPECTRUM(v) rt.get_bulk("spectrum","spectrum",v,1023)
#else
#include "orpheus_graph.h"
#include "orpheus_control.h"
#define READ(n,k,v) orpheus_control_get_value(n,k,v)
#define SET(n,k,v) orpheus_control_set_value(n,k,v)
#define SPECTRUM(v) orpheus_control_get_bulk("spectrum","spectrum",v,1023)
#endif
int main(int argc,char** argv) {
    int task=atoi(argv[argc-1]);
#ifdef DYNAMIC
    if (rt.load_plan(orpheus::Plan::load_from_file(argv[1]),argv[2])) return 2;
#else
    if (orpheus_generated_init(@RATE@,@FRAMES@)) return 2;
#endif
    const char* nodes[]={"legacy","explicit_zero","timed","peak"};
    for (int t=0;t<5;++t) {
        if (t==1) {
            OrpheusValue value={ORPHEUS_VALUE_FLOAT};
            for (int i=0;i<4;++i) {
                value.value.f32=20;
                if (SET(nodes[i],"attack_ms",value)) return 3;
                value.value.f32=40;
                if (SET(nodes[i],"release_ms",value)) return 4;
            }
        }
#ifdef DYNAMIC
        int rc=task ? rt.process_task("task_source",@FRAMES@) : rt.process_block(@FRAMES@);
#else
        int rc=task ? orpheus_generated_process_task_task_source(@FRAMES@) :
                      orpheus_generated_process(@FRAMES@);
#endif
        if (rc) return 5;
        float levels[4], spec[1023];
        for (int i=0;i<4;++i) {
            OrpheusValue value={ORPHEUS_VALUE_FLOAT};
            if (READ(nodes[i],"level",&value)) return 6;
            levels[i]=value.value.f32;
        }
        if (memcmp(levels,levels+1,sizeof(float)) || SPECTRUM(spec)) return 7;
        OrpheusValue calls={ORPHEUS_VALUE_INT};
        if (READ("capture","calls",&calls) || calls.value.i32!=t+1) return 8;
        printf("%.17g %.17g %.17g %.17g %.17g\n",levels[0],levels[2],levels[3],spec[0],spec[128]);
    }
    return 0;
}
'''


def single(number):
    return struct.unpack("f", struct.pack("f", number))[0]


@pytest.mark.parametrize("rate,frames", [(48000, 1024), (96000, 240)])
def test_legacy_and_opt_in_timing(tmp_path, rate, frames):
    registry = Registry()
    builtin = ROOT / "components/orpheus/builtin"
    source = create_component(tmp_path, "level_clock", {
        "out": audio("output", channels=2, drive_port_no=1), "calls": scalar("int", 0),
    }, SOURCE, source=True)
    capture = create_component(tmp_path, "level_sink", {
        "in": audio("input", channels=2, process=True), "calls": scalar("int", 0),
    }, CAPTURE)
    manifests = [source, capture, builtin / "level_detect/component.yaml",
                 builtin / "probe_spectrum/component.yaml"]
    for path in manifests:
        registry.add_manifest(path)
    # 旧节点不指定 timing_mode，与显式 0 串联，每次交付比较原始读数位型。
    nodes = {"source": Node("source", "orpheus.test.level_clock")}
    for name, params in [
        ("legacy", {"mode": 1}), ("explicit_zero", {"mode": 1, "timing_mode": 0}),
        ("timed", {"mode": 1, "timing_mode": 1}), ("peak", {"mode": 0, "timing_mode": 1}),
    ]:
        nodes[name] = Node(name, "orpheus.builtin.level_detect", params=params)
    nodes["spectrum"] = Node("spectrum", "orpheus.builtin.probe_spectrum")
    nodes["capture"] = Node("capture", "orpheus.test.level_sink")
    edges = [Connection(PortRef(a, "out"), PortRef(b, "in"))
             for a, b in zip(nodes, list(nodes)[1:])]
    project = Project(flow_mode="task_sequence", sample_rate=rate, block_size=frames,
                      graph=Graph(nodes=nodes, connections=edges))
    harness = HARNESS.replace("@RATE@", str(rate)).replace("@FRAMES@", str(frames))
    case = compile_delivery_backends(tmp_path, registry, project, manifests, harness)
    baseline = None
    for backend in ("dynamic", "generated_backend"):
        for mode in (0, 1):
            result, rows = run_backend(case, backend, mode)
            assert result.returncode == 0, (backend, mode, result.stdout, result.stderr)
            assert len(rows) == 5
            if baseline is None:
                baseline = rows
            assert rows == baseline
    old = envelope = 0.0
    coeff = single(1 - single(math.exp(single(-1 / single(single(.010) * rate)))))
    for i, (legacy, timed, peak, dc, tone) in enumerate(baseline[:4]):
        target = float(i < 2)
        old = single(old + single(coeff * single(target - old)))
        assert legacy == old
        ms = (10, 20, 40, 40)[i]
        step = math.exp(-1000 / (rate * ms))
        first = target + (envelope - target) * step
        envelope = target + (envelope - target) * step**frames
        assert timed == pytest.approx(envelope, abs=2e-6)
        # 峰值读回是一块内最大值，下降时出现在第一个样本。
        assert peak == pytest.approx(max(first, envelope), abs=4e-6)
    if frames == 1024:
        assert baseline[0][3] == pytest.approx(1023/1024, abs=2e-5)
        assert baseline[4][4] == pytest.approx(1023/2048, abs=2e-5)
