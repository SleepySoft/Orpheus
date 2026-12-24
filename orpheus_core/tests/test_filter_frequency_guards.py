"""自动滤波器：局部采样率、f32 极点、危险中性段以及动态/生成设置的失败原子性。"""
from contextlib import closing
import math
import os
import random
import subprocess

import pytest

from orpheus_core.project import Connection, Graph, Node, PortRef, Project, Task
from orpheus_core.registry import Registry
import test_filters_delay_interfaces as native
from test_interface_delivery import ROOT, compile_delivery_backends


@pytest.mark.parametrize("name,rate,settings", [
    ("biquad", 16000, {"fc": 12000.0}),
    ("biquad", 16000, {"fc": 8000.0, "type": "notch"}),
    ("biquad", 32000, {"fc": 15999.999, "q": 10.0}),  # 低于 Nyquist，但 f32 极点不稳定
    ("biquad_bank", 16000, {"fc0": 12000.0, "gain_db0": 6.0}),
    ("biquad_bank", 6000, {"gain_db1": -3.0}),
    ("midrange", 8000, {"fc": 6000.0, "gain_db": 6.0}),
    ("spatial_enhancer", 32000, {"air_fc": 14000.0, "air": 0.5}),
    ("spatial_enhancer", 16000, {"air": 1.0}),  # 原递推在 3 Fs/8 已到单位圆
])
def test_active_automatic_filter_rejects_before_audio(monkeypatch, name, rate, settings):
    monkeypatch.setattr(native, "SR", rate)
    with closing(native.Instance(name, settings, 2)) as instance:
        assert instance.prepare() == -1


@pytest.mark.parametrize("form", ["df1", "df2t"])
@pytest.mark.parametrize("rate", [4000, 6000])
def test_invalid_neutral_sections_do_not_recurse_or_block_raw_coefficients(monkeypatch, form, rate):
    monkeypatch.setattr(native, "SR", rate)
    rng = random.Random(1)
    samples = [rng.randint(-16384, 16384) / 32768.0 for _ in range(4096)]
    # 第 1 段保持合法的旧实现，DF1 可能有少量末位舍入；第 2 段需要单位节。
    with closing(native.Instance("biquad_bank", {"form": form}, frames=len(samples))) as bank:
        assert bank.prepare() == 0
        assert bank.run(samples) == pytest.approx(samples, abs=1e-6)
    # 显式五项系数才是该段的事实源。不按无关的 fc 或 gain_db 拒绝。
    params = {"form": form, "bq0_coefs": "1,0,0,0,0", "bq1_coefs": "0.5,0,0,0,0",
              "fc1": 12000.0, "gain_db1": 6.0}
    with closing(native.Instance("biquad_bank", params, frames=len(samples))) as bank:
        assert bank.prepare() == 0
        assert bank.run(samples) == [v / 2 for v in samples]
    for kind in ("peaking", "lowshelf", "highshelf"):
        with closing(native.Instance("biquad", {"type": kind, "fc": 3000.0, "form": form},
                                     frames=len(samples))) as eq:
            assert eq.prepare() == 0
            assert eq.run(samples) == samples


def test_neutral_only_rejects_live_enable_and_recovers_after_prepare(monkeypatch):
    monkeypatch.setattr(native, "SR", 8000)
    samples = [1.0] + [0.0] * 1023
    with closing(native.Instance("midrange", {"fc": 6000.0}, frames=len(samples))) as eq:
        assert eq.prepare() == 0 and eq.run(samples) == samples
        assert eq.set("gain_db", 6.0) == -1
        assert eq.get("gain_db") == 0 and eq.run(samples) == samples
        monkeypatch.setattr(native, "SR", 48000)
        eq.config.sample_rate = 48000
        assert eq.prepare() == 0 and eq.set("gain_db", 6.0) == 0
        assert eq.run(samples) != samples


def test_air_disabled_still_processes_width_and_mono_mix(monkeypatch):
    monkeypatch.setattr(native, "SR", 32000)
    params = {"air_fc": 14000.0, "width": 2.0, "mono_mix": 0.25}
    samples = [0.75, -0.25] * 1024
    with closing(native.Instance("spatial_enhancer", params, 2, 1024)) as se:
        assert se.prepare() == 0
        assert se.run(samples) == [0.5, 0.0] * 1024
        assert se.set("air", 0.5) == -1
        assert se.get("air") == 0.0
        assert se.run(samples) == [0.5, 0.0] * 1024
        assert se.set("width", 1.0) == 0 and se.set("mono_mix", 1.0) == 0
        assert se.api.reset(se.state) == 0 and se.run(samples) == samples
        # 直接 ABI 写入 air_fc 只改读回值；当前能否开启由已准备的系数决定。
        assert se.set("air_fc", 8000.0) == 0 and se.get("air_fc") == 8000.0
        assert se.set("air", 0.5) == -1 and se.get("air") == 0.0
        fc_slot = list(se.ids).index(b"air_fc")
        se.values[fc_slot] = native.value(8000.0)
        assert se.prepare() == 0 and se.set("air", 0.5) == 0
        assert se.set("air_fc", 14000.0) == 0 and se.get("air_fc") == 14000.0
        assert se.set("air", 0.25) == 0
        se.values[fc_slot] = native.value(14000.0)
        assert se.set("air", 0.0) == 0 and se.prepare() == 0
        assert se.set("air", 0.5) == -1 and se.get("air") == 0.0
        monkeypatch.setattr(native, "SR", 48000)
        se.config.sample_rate = 48000
        assert se.prepare() == 0 and se.set("air", 0.5) == 0
        assert all(math.isfinite(v) for v in se.run(samples))


HARNESS = r'''
#ifdef DYNAMIC
#include "orpheus_runtime/runtime.h"
static orpheus::Runtime runtime;
#define GET(n, k, v) runtime.get_parameter(n, k, v)
#define SET(n, k, v) runtime.set_parameter(n, k, v)
#else
#include "orpheus_graph.h"
#include "orpheus_control.h"
#define GET(n, k, v) orpheus_control_get_value(n, k, v)
#define SET(n, k, v) orpheus_control_set_value(n, k, v)
#endif

int main(int argc, char** argv) {
#ifdef DYNAMIC
    if (runtime.load_plan(orpheus::Plan::load_from_file(argv[1]), argv[2])) return 2;
#else
    if (orpheus_generated_init(8000, 8)) return 2;
#endif
    const char* nodes[] = {"eq", "ms"};
    const char* keys[] = {"gain_db", "air"};
    for (int i = 0; i < 2; ++i) {
        OrpheusValue value = {ORPHEUS_VALUE_FLOAT};
        value.value.f32 = .5f;
        if (SET(nodes[i], keys[i], value) != ORPHEUS_ERR_INVALID_ARG) return 3;
        if (GET(nodes[i], keys[i], &value) || value.value.f32 != 0.0f) return 4;
    }
#ifdef DYNAMIC
    return runtime.process_block(8) ? 5 : 0;
#else
    int rc = orpheus_generated_process(8);
    orpheus_generated_teardown();
    return rc ? 5 : 0;
#endif
}
'''


@pytest.mark.parametrize("gain", [0.0, 6.0])
def test_dynamic_and_generated_reject_unsafe_start_or_live_set(tmp_path, gain):
    nodes = {
        "source": Node("source", "orpheus.builtin.constant_source", params={"channels": 2}),
        "eq": Node("eq", "orpheus.builtin.midrange", params={"fc": 6000.0, "gain_db": gain}),
        "ms": Node("ms", "orpheus.builtin.spatial_enhancer"),
        "output": Node("output", "orpheus.builtin.null_sink", params={"channels": 2}),
    }
    registry = Registry()
    manifests = []
    for node in nodes.values():
        manifest = ROOT / "components" / node.component.replace(".", "/") / "component.yaml"
        registry.add_manifest(manifest)
        manifests.append(manifest)
    edges = [Connection(PortRef(src, "out"), PortRef(dst, "in"))
             for src, dst in zip(nodes, list(nodes)[1:])]
    project = Project(flow_mode="task_sequence", sample_rate=8000, block_size=8,
                      tasks={"default": Task("default", sample_rate=8000, block_size=8)},
                      graph=Graph(nodes=nodes, connections=edges))
    _, plan, *_ = compile_delivery_backends(tmp_path, registry, project, manifests, HARNESS)
    build = tmp_path / "build"
    for name in ("dynamic", "generated_backend"):
        args = [build / (name + (".exe" if os.name == "nt" else ""))]
        if name == "dynamic":
            args.extend([plan, build / "components"])
        result = subprocess.run(args, cwd=tmp_path, capture_output=True, text=True, encoding="utf-8")
        assert result.returncode == (2 if gain else 0), result.stderr
        assert "midrange: fc=6000 Hz, Fs=8000 Hz" in result.stderr
        if not gain:
            assert "spatial_enhancer: air_fc=6000 Hz, Fs=8000 Hz" in result.stderr
