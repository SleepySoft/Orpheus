"""非音频数据尺寸、同步依赖与最新值读取的编译及执行回归。"""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import asdict
from pathlib import Path

import pytest
import yaml

from orpheus_core.compiler import CompileError, GraphCompiler
from orpheus_core.generator import CodeGenerator
from orpheus_core.project import (
    Connection, ControlConnection, Graph, Node, PortRef, Project, ProjectLoader, Task, Subcomponent, SubPort,
    project_to_dict,
)
from orpheus_core.registry import Registry
from orpheus_core.subgraph import flatten_project
from test_interface_delivery import runtime_library_dir

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = Path(__file__).parent / "fixtures" / "data_ports"


@pytest.fixture
def compiler():
    registry = Registry()
    registry.add_search_path(ROOT / "components")
    registry.scan()
    registry.add_manifest(FIXTURE / "component.yaml")
    return GraphCompiler(registry)


def edge(source: str, target: str) -> Connection:
    return Connection(PortRef.parse(source), PortRef.parse(target))


def data_project(*, latest: bool = False) -> Project:
    project = Project(metadata={"name": "非音频数据链路"})
    project.tasks = {"default": Task(id="default", sample_rate=48000, block_size=128)}
    nodes = [
        Node(id="clock", component="orpheus.builtin.signal_gen", params={"channels": 1}),
        Node(id="producer", component="orpheus.test.data_probe"),
        Node(id="consumer", component="orpheus.test.data_probe", params={"mode": 1}),
    ]
    connections = [
        edge("clock:out", "producer:audio"),
        edge("producer:vector_out", "consumer:vector"),
    ]
    if latest:
        nodes.extend([
            Node(id="batch", component="orpheus.builtin.downrate",
                 params={"factor": 3, "channels": 1}),
            Node(id="slow", component="orpheus.test.data_probe"),
        ])
        # 先调用慢速更新分支，再调用读取 latest 的分支；不依赖全局拓扑重排。
        connections.insert(0, edge("clock:out", "batch:in"))
        connections.extend([
            edge("batch:out", "slow:audio"),
            edge("slow:scalar_out", "consumer:held"),
        ])
    else:
        connections.append(edge("producer:scalar_out", "consumer:scalar"))
    project.graph = Graph(nodes={node.id: node for node in nodes}, connections=connections)
    return project


def test_data_shapes_do_not_determine_processing_quantum(compiler):
    plan = compiler.compile(data_project())
    assert plan.schedule["tick"] == 128
    assert set(plan.schedule["periods"].values()) == {1}
    for node in ("producer", "consumer"):
        assert plan.node_configs[node]["frames"] == 128
        assert plan.node_configs[node]["block_size"] == 128
    vector = next(buf for buf in plan.buffers.values() if buf["to"] == "consumer:vector")
    scalar = next(buf for buf in plan.buffers.values() if buf["to"] == "consumer:scalar")
    assert (vector["type"], vector["channels"], vector["frame_count"]) == ("bulk", 2, 129)
    assert (scalar["type"], scalar["channels"], scalar["frame_count"]) == ("control", 1, 1)


def test_audio_and_data_inputs_can_have_different_sizes(compiler):
    project = data_project()
    project.graph.connections.append(edge("clock:out", "consumer:audio"))
    plan = compiler.compile(project)
    assert plan.node_configs["consumer"]["frames"] == 128


def native_node(name, component, **params):
    return Node(name, "orpheus.builtin." + component, params=params)


def modern_project(nodes, connections, *, block_size=128, sample_rate=48000):
    return Project(flow_mode="task_sequence", block_size=block_size, sample_rate=sample_rate,
                   graph=Graph(nodes={node.id: node for node in nodes},
                               connections=[edge(a, b) for a, b in connections]))


def test_latest_input_does_not_drive_consumer_clock(compiler):
    project = modern_project([
        native_node("clock", "wav_in", channels=1, file_path="unused.wav"),
        native_node("batch", "downrate", channels=1, factor=3, input_frames=128),
        native_node("release", "trigger_divider", factor=3, phase=2),
        native_node("slow", "audio_sample", channels=1, frames=384),
        native_node("consumer", "gain", channels=1), native_node("out", "null_sink", channels=1),
    ], [("clock:out", "batch:in"), ("clock:out", "consumer:in"),
        ("clock:tick", "release:in"), ("release:out", "batch:tick"),
        ("batch:out", "slow:in"), ("slow:out0", "consumer:gain_db_slot"),
        ("consumer:out", "out:in")])
    plan = compiler.compile(project)
    assert plan.schedule["tick"] == 128
    assert plan.node_configs["consumer"]["frames"] == 128
    assert [call["node"] for call in plan.call_graph["clock"]] == ["batch", "consumer", "release"]
    assert int(plan.node_configs["release"]["params"]["factor"]) == 3
    assert plan.call_graph["slow"] == []  # latest numeric delivery never drives a consumer
    held = next(buf for buf in plan.buffers.values() if buf["to"] == "consumer:gain_db_slot")
    assert (held["timing"], held["frame_count"], held["channels"]) == ("latest", 1, 1)
    assert not held.get("rate_bridge")


def test_sync_data_inputs_from_independent_clocks_require_bridge(compiler):
    # Do not assume a static divider field on an interface-level delivery.
    # Real independent clocks with different release periods cannot silently
    # drive a common synchronous consumer without an explicit bridge.
    project = modern_project([
        native_node("clock", "wav_in", channels=1, file_path="unused.wav"),
        native_node("other", "task_source", frequency_hz=1000),
        native_node("fast", "audio_sample", channels=1, frames=128),
        native_node("slow", "bulk_constant", elements=1, values="1"),
        native_node("consumer", "scalar_math"),
    ], [("clock:out", "fast:in"), ("other:out", "slow:tick"),
        ("fast:out0", "consumer:a"), ("slow:out", "consumer:b")])
    with pytest.raises(CompileError, match="Source/Task"):
        compiler.compile(project)


@pytest.mark.parametrize("field,value", [("block_size", 128), ("channels", 3)])
def test_data_shape_mismatch_is_rejected(compiler, field, value):
    info = compiler.registry.get("orpheus.test.data_probe")
    next(port for port in info.manifest["ports"] if port["id"] == "vector")[field] = value
    with pytest.raises(CompileError, match="数据形状|channels mismatch"):
        compiler.compile(data_project())


@pytest.mark.parametrize("port_id", ["audio", "scalar_out"])
def test_latest_is_only_valid_on_non_audio_inputs(compiler, port_id):
    info = compiler.registry.get("orpheus.test.data_probe")
    next(port for port in info.manifest["ports"] if port["id"] == port_id)["timing"] = "latest"
    with pytest.raises(CompileError, match="latest.*非音频输入"):
        compiler.compile(data_project())


def test_latest_cannot_cross_tasks_without_a_bridge(compiler):
    project = data_project(latest=True)
    project.tasks["other"] = Task(id="other", sample_rate=48000, block_size=128)
    project.graph.nodes["consumer"].task = "other"
    with pytest.raises(CompileError, match="跨 Task"):
        compiler.compile(project)


def test_data_only_chain_inherits_fractional_audio_timeline(compiler):
    project = modern_project([
        native_node("clock", "wav_in", channels=1, file_path="unused.wav"),
        native_node("batch", "downrate", channels=1, factor=13, input_frames=128),
        native_node("release", "trigger_divider", factor=13, phase=12),
        native_node("src", "rational_resample", channels=1, up=3, down=13, input_frames=1664),
        native_node("sample", "audio_sample", channels=1, frames=384),
        native_node("math", "scalar_math"), native_node("consumer", "scalar_to_i32"),
    ], [("clock:out", "batch:in"), ("clock:tick", "release:in"), ("release:out", "batch:tick"),
        ("batch:out", "src:in"), ("src:out", "sample:in"), ("sample:out0", "math:a"),
        ("math:out", "consumer:in")])
    plan = compiler.compile(project)
    for name in ("sample", "math", "consumer"):
        assert plan.node_configs[name]["sample_rate_ratio"] == [144000, 13]
    assert int(plan.node_configs["release"]["params"]["factor"]) == 13
    assert [(call["node"], call["target_interface"]) for call in plan.call_graph["release"]] == [("batch", "tick")]
    assert next(buf["frame_count"] for buf in plan.buffers.values() if buf["to"] == "sample:in") == 384
    for target in ("math:a", "consumer:in"):
        assert next(buf["frame_count"] for buf in plan.buffers.values() if buf["to"] == target) == 1


def test_data_shape_defaults_to_scalar_not_audio_block(compiler):
    info = compiler.registry.get("orpheus.test.data_probe")
    for port in info.manifest["ports"]:
        if port["type"] != "audio":
            port.pop("block_size")
            port.pop("channels")
    plan = compiler.compile(data_project())
    assert all(buf["frame_count"] == 1 and buf["channels"] == 1
               for buf in plan.buffers.values() if buf["type"] != "audio")
    assert plan.node_configs["consumer"]["frames"] == 128


def test_data_sample_rate_metadata_does_not_change_timeline(compiler):
    info = compiler.registry.get("orpheus.test.data_probe")
    for port in info.manifest["ports"]:
        if port["type"] != "audio":
            port["sample_rate"] = 17 if port["direction"] == "input" else 23
    plan = compiler.compile(data_project())
    assert plan.node_configs["consumer"]["sample_rate"] == 48000
    assert plan.node_configs["consumer"]["frames"] == 128
    assert plan.schedule["tick"] == 128


def test_non_audio_integer_format_is_preserved(compiler):
    info = compiler.registry.get("orpheus.test.data_probe")
    for port in info.manifest["ports"]:
        if port["type"] != "audio":
            port["sample_format"] = "i32"
    plan = compiler.compile(data_project())
    assert all(buf["sample_format"] == "i32"
               for buf in plan.buffers.values() if buf["type"] != "audio")
    assert plan.node_configs["consumer"]["output_port_sample_formats"]["scalar_out"] == "i32"


def test_unsupported_non_audio_format_is_rejected(compiler):
    info = compiler.registry.get("orpheus.test.data_probe")
    for port in info.manifest["ports"]:
        if port["type"] != "audio":
            port["sample_format"] = "i16"
    with pytest.raises(CompileError, match="仅支持 f32/i32"):
        compiler.compile(data_project())


def test_non_audio_integer_float_mismatch_is_rejected(compiler):
    info = compiler.registry.get("orpheus.test.data_probe")
    next(port for port in info.manifest["ports"] if port["id"] == "scalar_out")["sample_format"] = "i32"
    with pytest.raises(CompileError, match="format mismatch"):
        compiler.compile(data_project())


def test_data_only_sources_use_task_clock(compiler):
    project = data_project()
    del project.graph.nodes["clock"]
    project.graph.connections = project.graph.connections[1:]
    plan = compiler.compile(project)
    assert plan.schedule["tick"] == 128
    assert plan.node_configs["consumer"]["frames"] == 128


def test_latest_edges_do_not_hide_data_cycles(compiler):
    project = data_project(latest=True)
    project.graph.connections.append(edge("consumer:scalar_out", "producer:held"))
    with pytest.raises(CompileError, match="cycle"):
        compiler.compile(project)


def test_latest_snapshot_audio_reconstruction_uses_explicit_clock(compiler):
    project = modern_project([
        native_node("clock", "wav_in", channels=1, file_path="unused.wav"),
        native_node("src", "rational_resample", channels=1, up=1, down=3, input_frames=126),
        native_node("snapshot", "audio_bulk_snapshot", channels=1, elements=42),
        native_node("latch", "audio_block_latch", channels=1, frames=42),
        native_node("out", "null_sink", channels=1),
    ], [("clock:out", "src:in"), ("src:out", "snapshot:in"), ("snapshot:out", "latch:in"),
        ("clock:tick", "latch:read"), ("clock:tick", "latch:commit"), ("latch:out", "out:in")],
        block_size=126, sample_rate=32000)
    plan = compiler.compile(project)
    assert plan.node_configs["snapshot"]["sample_rate_ratio"] == [32000, 3]
    assert plan.call_graph["snapshot"] == []
    assert [(call["node"], call["target_interface"]) for call in plan.call_graph["clock"]] == [
        ("src", "in"), ("latch", "read"), ("latch", "commit")]
    # Latest data carries a payload, not the fractional source's clock.
    assert plan.node_configs["out"]["sample_rate"] == 32000
    assert plan.node_configs["out"]["frames"] == 42
    project.graph.nodes["src"].params["input_frames"] = 128
    with pytest.raises(CompileError, match="载荷块长必须为正整数"):
        compiler.compile(project)


def test_unknown_data_source_port_reports_compile_error(compiler):
    project = data_project()
    project.graph.connections[1] = edge("producer:missing", "consumer:vector")
    with pytest.raises(CompileError, match="unknown source port"):
        compiler.compile(project)


def test_composite_data_ports_survive_load_save_and_flatten(compiler, tmp_path):
    project = modern_project([
        native_node("clock", "wav_in", channels=2, file_path="unused.wav"),
        native_node("capture", "audio_bulk_snapshot", channels=2, elements=129),
        Node("consumer", "sub:wrapper"), native_node("out", "null_sink", channels=2),
    ], [("clock:out", "capture:in"), ("capture:out", "consumer:in"),
        ("clock:tick", "consumer:read"), ("clock:tick", "consumer:commit"), ("consumer:out", "out:in")],
        block_size=129)
    project.subcomponents = [Subcomponent(id="wrapper",
        graph=Graph(nodes={"inner": native_node("inner", "audio_block_latch", channels=2, frames=129)}),
        ports=[SubPort("in", "input", "inner:in", signature={"type":"bulk", "channels":2, "block_size":129, "timing":"latest"}),
               SubPort("read", "input", "inner:read"), SubPort("commit", "input", "inner:commit"),
               SubPort("out", "output", "inner:out")])]
    path = tmp_path / "project.yaml"
    loader = ProjectLoader(compiler.registry)
    loader.save(project, path)
    loaded = loader.load(path)
    loader.save(loaded, path)
    loaded = loader.load(path)
    plan = GraphCompiler(loaded.registry or compiler.registry).compile(flatten_project(loaded, loaded.registry or compiler.registry))
    assert plan.call_graph["capture"] == []
    assert [(call["node"], call["target_interface"]) for call in plan.call_graph["clock"]] == [
        ("capture", "in"), ("consumer__inner", "read"), ("consumer__inner", "commit")]
    assert plan.node_configs["consumer__inner"]["input_port_timings"]["in"] == "latest"
    vector = next(buf for buf in plan.buffers.values() if buf["to"] == "consumer__inner:in")
    assert (vector["type"], vector["frame_count"], vector["channels"]) == ("bulk", 129, 2)


@pytest.mark.parametrize("case", ["sync", "latest", "parameter_fallback", "data_overrides_parameter"])
def test_data_ports_dynamic_generated_values_and_timeline(compiler, tmp_path, case):
    from test_generated_double_bank import _build, _run

    latest = case in {"latest", "data_overrides_parameter"}
    project = data_project(latest=latest)
    hybrid = case in {"parameter_fallback", "data_overrides_parameter"}
    if hybrid:
        project.graph.nodes["producer"].params["fallback"] = 10.0
        project.graph.nodes["consumer"].params["fallback"] = 3.0
        project.control_connections = [
            ControlConnection(PortRef("producer", "fallback"), PortRef("consumer", "fallback")),
        ]
    if case == "parameter_fallback":
        project.graph.connections = [conn for conn in project.graph.connections
                                     if str(conn.to_ref) != "consumer:scalar"]
    project.graph.nodes["fanout"] = Node(
        id="fanout", component="orpheus.test.data_probe", params={"mode": 1},
    )
    project.graph.connections.extend([
        edge("producer:vector_out", "fanout:vector"),
        edge("producer:scalar_out", "fanout:scalar"),
    ])
    project.graph.nodes = dict(reversed(list(project.graph.nodes.items())))
    plan = compiler.compile(project)
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(asdict(plan)), encoding="utf-8")
    generated = tmp_path / "generated"
    CodeGenerator(compiler.registry, ROOT).generate(plan, generated)
    # DLL 与静态图使用同一份验收组件源码，不把测试组件加入标准组件目录。
    cmake = generated / "CMakeLists.txt"
    cxx_compiler = next(
        line.split("=", 1)[1]
        for line in (ROOT / "build" / "CMakeCache.txt").read_text(encoding="utf-8").splitlines()
        if line.startswith("CMAKE_CXX_COMPILER:") and "=" in line
    )
    archives = [
        runtime_library_dir(ROOT / "build") / "liborpheus_runtime_lib.a",
        ROOT / "build" / "orpheus_abi" / "liborpheus_bridge_endpoint.a",
        ROOT / "build" / "orpheus_abi" / "liborpheus_olink.a",
    ]
    cmake.write_text(
        cmake.read_text(encoding="utf-8") + "\n"
        + f'add_library(data_probe_dynamic SHARED "{(FIXTURE / "src" / "data_probe.c").as_posix()}")\n'
        + f'target_include_directories(data_probe_dynamic PRIVATE "{(FIXTURE / "include").as_posix()}")\n'
        + 'set_target_properties(data_probe_dynamic PROPERTIES PREFIX "lib" '
          'OUTPUT_NAME "orpheus_test_data_probe" WINDOWS_EXPORT_ALL_SYMBOLS ON '
          'RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/components" '
          'LIBRARY_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/components")\n'
        + f'set(CMAKE_CXX_COMPILER "{Path(cxx_compiler).as_posix()}")\n'
        + 'enable_language(CXX)\n'
        + 'if(CMAKE_C_COMPILER_ID MATCHES "GNU|Clang")\n'
        + '  target_compile_options(data_probe_dynamic PRIVATE -Werror=incompatible-pointer-types)\n'
        + '  target_compile_options(orpheus_test_data_probe PRIVATE -Werror=incompatible-pointer-types)\n'
        + 'endif()\n'
        + f'add_executable(data_runtime_task "{(FIXTURE / "runtime_task.cpp").as_posix()}")\n'
        + f'target_include_directories(data_runtime_task PRIVATE "{(ROOT / "orpheus_runtime" / "include").as_posix()}")\n'
        + 'target_link_libraries(data_runtime_task PRIVATE '
        + " ".join(f'"{archive.as_posix()}"' for archive in archives) + ')\n'
        + f'add_executable(data_generated_task "{(FIXTURE / "generated_task.c").as_posix()}")\n'
        + 'target_link_libraries(data_generated_task PRIVATE orpheus_graph)\n',
        encoding="utf-8",
    )
    generated_exe = _build(generated, tmp_path)
    components = generated / "build" / "components"
    for name in ("signal_gen", "downrate"):
        for library in (ROOT / "build" / "components").glob(f"*orpheus_builtin_{name}.*"):
            if library.suffix in (".dll", ".so", ".dylib"):
                shutil.copy2(library, components / library.name)
    amplitude_id = next(item["id"] for item in plan.id_map
                        if item["node"] == "clock" and item["key"] == "amplitude")
    for node in ("consumer", "fanout"):
        dynamic = subprocess.run(
            [str(ROOT / "build" / "orpheus_runtime.exe"), str(plan_path), str(components),
             "--rw", str(amplitude_id), "0.1", "--run", "7", "--getbulk", node, "metrics"],
            cwd=tmp_path, capture_output=True, text=True, encoding="utf-8",
        )
        assert dynamic.returncode == 0, dynamic.stdout + dynamic.stderr
        static = _run(generated_exe, tmp_path, "0", "--run", "7",
                      "--read-bulk", node, "metrics")
        assert static.returncode == 0, static.stdout + static.stderr
        dynamic_task = _run(generated / "build" / "data_runtime_task.exe", tmp_path,
                            str(plan_path), str(components), node)
        static_task = _run(generated / "build" / "data_generated_task.exe", tmp_path, node)
        rows = []
        for result in (dynamic, static, dynamic_task, static_task):
            assert result.returncode == 0, result.stdout + result.stderr
            line = next((line for line in result.stdout.splitlines()
                         if line.startswith("BULKVALUE ")), None)
            assert line is not None, result.stdout + result.stderr
            # 动态协议输出 ID，生成 CLI 输出 node/key。
            start = 2 if result is dynamic else 3
            rows.append([float(value) for value in line.split()[start:]])
        assert all(row == rows[0] for row in rows)
        metrics = rows[0]
        assert len(metrics) == 32
        fallback_only = case == "parameter_fallback" and node == "consumer"
        assert metrics[:7] == [7, 128, 768, 128, 129, 2, 0 if fallback_only else 1]
        assert metrics[7] == (10 if hybrid and node == "consumer" else 0)
        expected = [
            33153 + 258 * call
            + ((3 if call == 1 else 10) if fallback_only
               else 10 * (call // 3) if latest and node == "consumer" else 10 * call)
            for call in range(1, 8)
        ]
        assert metrics[8:15] == expected
