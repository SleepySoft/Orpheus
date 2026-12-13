"""显式选拍重分块与整数抽取的动态/生成一致性；SRC 等见各接口专用测试。"""
from __future__ import annotations

import json
import struct
import subprocess
import wave
from dataclasses import asdict
from pathlib import Path

import pytest

from orpheus_core.compiler import CompileError, GraphCompiler
from orpheus_core.generator import CodeGenerator
from orpheus_core.project import Connection, Graph, Node, PortRef, Project, ProjectLoader, Task
from orpheus_core.registry import Registry
from orpheus_core.subgraph import flatten_project

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("pattern, capacity, indirect, error", [
    pytest.param("0111", 48, False, None, id="selected-ticks"),
    pytest.param("1011", 48, False, "第 1 拍读取欠载", id="wrong-phase"),
    pytest.param("0111", 47, False, "第 2 拍写入后溢出", id="short-capacity"),
    pytest.param("0101", 64, False, "每周期剩余 32 帧", id="drift"),
    pytest.param("1011", 48, True, None, id="runtime-underflow"),
])
def test_reblock_24_to_32(tmp_path, pattern, capacity, indirect, error):
    from test_interface_delivery import compile_delivery_backends, create_component, scalar
    from test_table_interfaces import check_four_entries, four_entry_harness

    capture = create_component(tmp_path, "reblock_capture", {
        "in": {"direction": "input", "type": "audio", "sample_format": "f32",
               "channels": 2, "block_size": 32, "process": True},
        "calls": scalar("int", 0), "last": scalar("int", 0), "frame": scalar("int", 0),
    }, r'''
#include "component_state.h"
int orpheus_test_reblock_capture_algorithm(orpheus_test_reblock_capture_State* s,
    orpheus_test_reblock_capture_IO* io, const OrpheusProcessContext* ctx) {
    const int start = s->calls * 32;
    if (!ctx->delivery || !ctx->delivery->buffer || !io->in.samples || ctx->sample_rate != 48000 ||
        ctx->delivery->buffer->frame_count != 32 || ctx->frame_index != (uint64_t)start)
        return ORPHEUS_ERR_PROCESSING;
    for (int i = 0; i < 32; ++i) {
        const float left = (float)(start+i+1) / 32768.0f;
        if (io->in.samples[2*i] != left || io->in.samples[2*i+1] != -left)
            return ORPHEUS_ERR_PROCESSING;
    }
    ++s->calls;
    s->last += 32;
    s->frame = (int32_t)ctx->frame_index;
    return ORPHEUS_OK;
}
''')
    path = tmp_path / "input.wav"
    with wave.open(str(path), "wb") as stream:
        stream.setparams((2, 2, 48000, 0, "NONE", "not compressed"))
        stream.writeframes(b"".join(struct.pack("<hh", i, -i) for i in range(1, 193)))
    builtin = ROOT / "components" / "orpheus" / "builtin"
    manifests = [builtin / name / "component.yaml"
                 for name in ("wav_in", "trigger_selector", "audio_reblock_fifo")]
    registry = Registry()
    for manifest in [*manifests, builtin / "audio_reblock" / "component.yaml", capture]:
        registry.add_manifest(manifest)
    document = {
        "version": "0.1.0", "flow_mode": "task_sequence", "sample_rate": 48000, "block_size": 24,
        "imports": [{"component": "orpheus.builtin.audio_reblock"}],
        "graph": {
            "nodes": [
                {"id": "source", "component": "orpheus.builtin.wav_in",
                 "params": {"file_path": str(path), "channels": 2}},
                {"id": "reblock", "component": "orpheus.builtin.audio_reblock",
                 "params": {"input_frames": 24, "output_frames": 32, "pattern": pattern,
                            "capacity_frames": capacity}},
                {"id": "capture", "component": "orpheus.test.reblock_capture"},
            ],
            "connections": [
                {"from": "source:out", "to": "reblock:in"},
                {"from": "source:tick", "to": "reblock:tick"},
                {"from": "reblock:out", "to": "capture:in"},
            ],
        },
    }
    if indirect:
        document["graph"]["nodes"].append(
            {"id": "relay", "component": "orpheus.builtin.trigger_selector", "params": {"pattern": "1"}})
        document["graph"]["connections"][1:2] = [
            {"from": "source:tick", "to": "relay:in"},
            {"from": "relay:out", "to": "reblock:tick"},
        ]
    project = ProjectLoader(registry).load_document(document, tmp_path / "project.yaml")
    flat = flatten_project(project, project.registry)
    if error:
        with pytest.raises(CompileError, match=error):
            GraphCompiler(project.registry).compile(flat)
        return
    if not indirect:
        from orpheus_core.interfaces import preview_interfaces

        preview = preview_interfaces(project, project.registry)
        ports = {port["id"]: port for port in preview["nodes"]["reblock"]["ports"]}
        assert [(ports[key]["frames"], ports[key]["channels"], ports[key]["sample_rate"])
                for key in ("in", "out")] == [(24, 2, 48000), (32, 2, 48000)]
    harness = four_entry_harness().replace(",8)", ",24)").replace("(8)", "(24)").replace(
        "tick<2", "tick<1" if indirect else "tick<8")
    if indirect:
        harness = harness.replace("if((atoi(argv[argc-1])", "return (atoi(argv[argc-1])").replace(
            "24))) return 3;", "24)) == ORPHEUS_ERR_PROCESSING ? 0 : 3;")
    case = compile_delivery_backends(tmp_path, project.registry, flat, [*manifests, capture], harness)
    if indirect:
        check_four_entries(case, [])
        return
    assert case[2].node_configs["capture"]["sample_rate"] == 48000
    check_four_entries(case, [
        [0, 0, 0, 0], [1, 1, 32, 0], [2, 2, 64, 32], [3, 3, 96, 64],
        [4, 3, 96, 64], [5, 4, 128, 96], [6, 5, 160, 128], [7, 6, 192, 160],
    ])


@pytest.fixture(scope="module")
def compiler():
    registry = Registry()
    registry.add_search_path(ROOT / "components")
    registry.scan()
    return GraphCompiler(registry)


def test_integer_decimation_dynamic_generated_global_task(compiler, tmp_path):
    from test_generated_double_bank import _build

    frames = 4096
    samples = [[((frame * 101 + channel * 719) % 16001) - 8000 for channel in range(10)]
               for frame in range(frames)]
    with wave.open(str(tmp_path / "input.wav"), "wb") as stream:
        stream.setnchannels(10)
        stream.setsampwidth(2)
        stream.setframerate(48000)
        stream.writeframes(b"".join(struct.pack("<10h", *row) for row in samples))
    cases = [(16, 0, 10, 1), (64, 0, 1, 1), (16, 15, 2, 1),
             (64, 63, 2, 1), (2, 0, 2, 0)]
    nodes = [Node(id="source", component="orpheus.builtin.wav_in",
                  params={"channels": 10, "file_path": "input.wav"})]
    edges = []
    for i, (factor, phase, channels, mode) in enumerate(cases):
        nodes.extend([
            Node(id=f"route{i}", component="orpheus.builtin.channel_router",
                 params={"channels_in": 10, "channels_out": channels,
                         "indices": ",".join(str(c) for c in range(channels))}),
            Node(id=f"down{i}", component="orpheus.builtin.resample",
                 params={"channels": channels, "factor": factor,
                         **({"mode": mode, "phase": phase} if mode else {})}),
            Node(id=f"output{i}", component="orpheus.builtin.wav_out",
                 params={"channels": channels, "file_path": f"output{i}.wav"}),
            Node(id=f"read{i}", component="orpheus.builtin.trigger_divider",
                 params={"factor": factor, "phase": factor - 1}),
        ])
        for left, right in (("source", f"route{i}"), (f"route{i}", f"down{i}"),
                            (f"down{i}", f"output{i}")):
            edges.append(Connection(from_ref=PortRef(left, "out"), to_ref=PortRef(right, "in")))
        edges.extend([
            Connection(PortRef("source", "tick"), PortRef(f"read{i}", "in")),
            Connection(PortRef(f"read{i}", "out"), PortRef(f"down{i}", "tick")),
        ])
    project = Project(metadata={"name": "整数抽取双路径"}, flow_mode="task_sequence")
    project.tasks = {"default": Task(id="default", sample_rate=48000, block_size=32)}
    project.graph = Graph(nodes={n.id: n for n in reversed(nodes)}, connections=edges)
    plan = compiler.compile(project)
    assert not plan.warnings
    for i, (factor, _, _, _) in enumerate(cases):
        assert plan.node_configs[f"output{i}"]["sample_rate"] == 48000 / factor
        assert plan.schedule["periods"][f"output{i}"] == 1
        assert plan.node_configs[f"output{i}"]["timeline_from_delivery"] is True
    path = tmp_path / "plan.json"
    path.write_text(json.dumps(asdict(plan)), encoding="utf-8")
    generated = tmp_path / "generated"
    CodeGenerator(compiler.registry, ROOT).generate(plan, generated)
    executable = _build(generated, tmp_path)
    runtime = ROOT / "build/orpheus_runtime.exe"
    components = ROOT / "build/components"
    commands = [
        [str(runtime), str(path), str(components), "--run", str(frames // 32)],
        [str(executable), str(frames // 32)],
        [str(runtime), str(path), str(components), "--task", "task_source", str(frames // 32)],
        [str(executable), "0", "--task", "task_source", str(frames // 32)],
    ]
    references = {}
    for command in commands:
        for i in range(len(cases)):
            (tmp_path / f"output{i}.wav").unlink(missing_ok=True)
        result = subprocess.run(command, cwd=tmp_path, capture_output=True,
                                text=True, encoding="utf-8")
        assert result.returncode == 0, result.stdout + result.stderr
        for i, (factor, phase, channels, mode) in enumerate(cases):
            output = tmp_path / f"output{i}.wav"
            data = output.read_bytes()
            assert data == references.setdefault(i, data)
            with wave.open(str(output), "rb") as stream:
                assert (stream.getnframes(), stream.getframerate(), stream.getnchannels()) == (
                    frames // factor, 48000 // factor, channels,
                )
                actual = struct.unpack(f"<{frames // factor * channels}h",
                                       stream.readframes(frames // factor))
            expected = []
            for frame in range(0, frames, factor):
                for channel in range(channels):
                    value = samples[frame + phase][channel] if mode else sum(
                        samples[j][channel] for j in range(frame, frame + factor)
                    ) / factor
                    expected.append(int(value * 32767 / 32768))
            assert max(abs(a - b) for a, b in zip(actual, expected)) <= 1
