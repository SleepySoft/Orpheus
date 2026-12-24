"""联动动态：离线逐帧参考与动态/生成、全图/Task 四入口的声音和读回。"""
import math

import pytest

from orpheus_core.project import Connection, Graph, Node, PortRef, Project
from orpheus_core.registry import Registry
from test_dynamic_interface_delivery import run_backend
from test_interface_delivery import ROOT, audio, compile_delivery_backends, create_component, scalar
from test_table_interfaces import f32

D = 48
MANIFEST = ROOT / "components/orpheus/builtin/linked_dynamics/component.yaml"

SOURCE = r'''
#include "component_state.h"
#include "component_api.h"
#include <string.h>
#include <math.h>
int orpheus_test_ld_source_algorithm(orpheus_test_ld_source_State* s,
    orpheus_test_ld_source_IO* io, const OrpheusProcessContext* ctx) {
    static const float data[] = {@DATA@};
    static const float detector[] = {@KEY@};
    unsigned off = s->calls * @B@;
    if (s->calls >= 4 || ctx->frame_count != @B@) return ORPHEUS_ERR_PROCESSING;
    memcpy(io->audio.samples, data + off*@C@, @B@*@C@*sizeof(float));
    if (io->key.buffer) {
        memcpy(io->key.samples, detector + off, @B@*sizeof(float));
        if (s->fault == 1) io->key.delivery.frame_index++;
        if (s->fault == 2) io->key.samples[@B@-1] = NAN;
        if (s->fault != 3) {
            int rc = orpheus_test_ld_source_emit_key(ctx, &io->key);
            if (rc) return rc;
            if (s->fault == 4) {
                rc = orpheus_test_ld_source_emit_key(ctx, &io->key);
                if (rc) return rc;
            }
        }
    }
    if (s->fault == 5) io->audio.samples[@B@*@C@-1] = INFINITY;
    ++s->calls;
    return orpheus_test_ld_source_emit_audio(ctx, &io->audio);
}
'''

CAPTURE = r'''
#include "component_state.h"
#include <math.h>
int orpheus_test_ld_capture_algorithm(orpheus_test_ld_capture_State* s,
    orpheus_test_ld_capture_IO* io, const OrpheusProcessContext* ctx) {
    static const float expected[] = {@OUT@};
    if (s->calls >= 4 || ctx->frame_count != @B@ ||
        ctx->frame_index != (uint64_t)s->calls*@B@) return ORPHEUS_ERR_PROCESSING;
    for (unsigned i = 0; i < @B@*@C@; ++i) {
        float sample = io->in.samples[i];
        if (!isfinite(sample) || fabsf(sample) > @CEILING@ + 1e-7f ||
            fabsf(sample - expected[s->calls*@B@*@C@+i]) > 3e-6f)
            return ORPHEUS_ERR_PROCESSING;
    }
    ++s->calls;
    return ORPHEUS_OK;
}
'''

HARNESS = r'''
#include <stdlib.h>
#include <stdio.h>
#ifdef DYNAMIC
#include "orpheus_runtime/runtime.h"
static orpheus::Runtime runtime;
#define READ(n,k,v) runtime.get_parameter(n,k,v)
#define FAULT(v) runtime.set_parameter("source","fault",v)
#else
#include "orpheus_graph.h"
#include "orpheus_control.h"
#define READ(n,k,v) orpheus_control_get_value(n,k,v)
#define FAULT(v) orpheus_control_set_value("source","fault",v)
#endif
int main(int argc,char** argv) {
    int mode = atoi(argv[argc-1]);
#ifdef DYNAMIC
    if (runtime.load_plan(orpheus::Plan::load_from_file(argv[1]), argv[2])) return 2;
#else
    if (orpheus_generated_init(48000,@B@)) return 2;
#endif
    if (mode >= 2) {
        OrpheusValue fault = {ORPHEUS_VALUE_INT};
        fault.value.i32 = mode-1;
        if (FAULT(fault)) return 3;
    }
    for (int tick = 0; tick < 4; ++tick) {
#ifdef DYNAMIC
        int rc = mode ? runtime.process_task("task_source",@B@) : runtime.process_block(@B@);
#else
        int rc = mode ? orpheus_generated_process_task_task_source(@B@) : orpheus_generated_process(@B@);
#endif
        OrpheusValue gr={ORPHEUS_VALUE_FLOAT}, peak={ORPHEUS_VALUE_FLOAT}, calls={ORPHEUS_VALUE_INT};
        if (READ("capture","calls",&calls)) return 4;
        if (mode >= 2) return rc && !calls.value.i32 ? 0 : 5;
        if (rc || READ("dyn","gain_reduction_db",&gr) || READ("dyn","peak_reduction_db",&peak)) return 6;
        printf("%d %.9g %.9g\n", calls.value.i32, gr.value.f32, peak.value.f32);
    }
    return 0;
}
'''


def linear(db):
    return 10 ** (db / 20)


def reference(rows, key, params, block):
    """非环形、双精度离线预期；从每个峰向前铺直线，最小上界约束释放。"""
    def step(ms):
        return 1 - math.exp(-1 / (48 * ms)) if ms else 1

    ceiling = linear(params["ceiling_db"])
    reduction = 0.0
    past, gr, bounds = [], [], [1.0] * (len(rows)+D)
    for i, row in enumerate(rows):
        level = abs(key[i]) if key else max(map(abs, row))
        over = max(0, 20 * math.log10(max(level, 1e-30)) - params["threshold_db"])
        desired = over * (1 - 1 / params["ratio"])
        reduction += (desired - reduction) * step(params["attack_ms" if desired > reduction else "release_ms"])
        compressed = [v * linear(-reduction) for v in row]
        past.append(compressed)
        gr.append(reduction)
        peak = max(map(abs, compressed))
        if peak > ceiling:
            depth = 1 - ceiling / peak
            for output in range(i, i+D+1):
                bounds[output] = min(bounds[output], 1 - depth * (output-i)/D)
    samples, readings = [], []
    guard = 1.0
    for i in range(len(rows)):
        j = i-D
        if i % block == 0:
            readings.append([1 + i//block, 0, 0])
        guard = min(bounds[i], guard + (1-guard) * step(params["peak_release_ms"]))
        samples.extend(x*guard for x in (past[j] if j >= 0 else [0.0] * len(rows[0])))
        peak_db = -20 * math.log10(guard)
        readings[-1][1] = max(readings[-1][1], peak_db + (gr[j] if j >= 0 else 0))
        readings[-1][2] = max(readings[-1][2], peak_db)
    return samples, readings


def literals(values):
    return ",".join(f32(v).hex() + "f" for v in values)


@pytest.mark.parametrize("channels,hot,kind,block", [
    (1, 0, "compress", 64), (2, 0, "compress", 64), (2, 1, "compress", 64),
    (4, 3, "compress", 64), (2, 0, "limit", 63), (2, 1, "limit", 64),
    (4, 0, "limit", 65), (2, 1, "external", 64),
    (2, 0, "startup", 24), (4, 0, "copy", 64),
])
def test_linked_dynamics_four_entries(tmp_path, channels, hot, kind, block):
    key = []
    rows = []
    external = kind == "external"
    params = dict(channels=channels, external_key=external, threshold_db=-18.0,
                  ratio=1.0 if kind in ("limit", "startup") else 4.0, ceiling_db=-6.0,
                  attack_ms=0.5 if external or kind == "copy" else 0.0, release_ms=1.0 if external else 0.0,
                  peak_release_ms=1.0 if external else 0.0)
    for i in range(4*block):
        row = [-0.0625] * channels
        if kind == "compress":
            row[hot] = linear(-6)
        elif kind == "copy":
            row = [linear(-6)] * channels
        elif kind == "startup":
            row[hot] = 1.0 if i == 0 else 0.125
        elif external:
            key.append(linear(-6) if i < block else 0.0)
            row[hot] = 1.5 if i == 2*block else 0.125
        elif i in (64, 64+D, 64+2*D+1):
            row[hot] = 1.0
        rows.append(row if i < 4*block-D else [0.0] * channels)
    expected, meters = reference(rows, key, params, block)
    if kind == "compress":
        assert expected[D*channels+hot] == pytest.approx(linear(-15))
        assert meters[-1][1] == pytest.approx(9)
    elif kind == "limit":
        # 峰分别在块末、块首、首帧之后；峰前载波已衰减，不是延后硬削波。
        assert abs(expected[(64+D-1)*channels+hot]) < 0.05
        assert expected[(64+D)*channels+hot] == pytest.approx(linear(-6))
    elif kind == "startup":
        assert not any(expected[:D*channels]) and meters[0][2] > 0
        assert expected[D*channels] == pytest.approx(linear(-6))
    elif kind == "copy":
        assert expected[D*channels:(D+1)*channels] == pytest.approx(
            [linear(-6 - 9 * (1 - math.exp(-1/24)))] * channels)
    else:
        assert meters[0][1] > 0 and meters[2][2] > 0

    def fill(text):
        return text.replace("@C@", str(channels)).replace("@B@", str(block))

    source = create_component(tmp_path, "ld_source", {
        "audio": audio("output", channels=channels, drive_port_no=1),
        "key": audio("output", channels=1, drive_port_no=2),
        "calls": scalar("int", 0), "fault": scalar("int", 0),
    }, fill(SOURCE).replace("@DATA@", literals(v for row in rows for v in row))
       .replace("@KEY@", literals(key or [0.0] * (4*block))), source=True)
    capture = create_component(tmp_path, "ld_capture", {
        "in": audio("input", channels=channels, process=True), "calls": scalar("int", 0),
    }, fill(CAPTURE).replace("@OUT@", literals(expected))
       .replace("@CEILING@", literals([linear(params["ceiling_db"])])))
    manifests = [source, MANIFEST, capture]
    registry = Registry()
    for item in manifests:
        registry.add_manifest(item)
    edges = [Connection(PortRef("source", "audio"), PortRef("dyn", "in")),
             Connection(PortRef("dyn", "out"), PortRef("capture", "in"))]
    if external:
        edges.insert(0, Connection(PortRef("source", "key"), PortRef("dyn", "key")))
    project = Project(flow_mode="task_sequence", block_size=block, graph=Graph(nodes={
        "source": Node("source", "orpheus.test.ld_source"),
        "dyn": Node("dyn", "orpheus.builtin.linked_dynamics", params=params),
        "capture": Node("capture", "orpheus.test.ld_capture"),
    }, connections=edges))
    case = compile_delivery_backends(tmp_path, registry, project, manifests, fill(HARNESS))
    for backend in ("dynamic", "generated_backend"):
        for mode in range(7 if external else 2):
            result, actual = run_backend(case, backend, mode)
            assert result.returncode == 0, (backend, mode, result.stdout, result.stderr)
            if mode < 2:
                assert len(actual) == len(meters)
                for observed, target in zip(actual, meters):
                    assert observed == pytest.approx(target, abs=2e-5)
