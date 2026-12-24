"""win 实时宿主代码生成测试。

覆盖：含设备组件的图（平台解析为 win）生成 miniaudio 宿主（host_win.c +
orpheus_host_config.h + miniaudio.h + CMake 链接），main.c 让出 main()；
alter 对按 target 选择宿主形态（dsp=platform_io.c 骨架，win=host_win.c）；
平台不可达报错；文件时钟图生成结果不变（回归）；控制层标量 API 落盘。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from orpheus_core.compiler import CompileError, GraphCompiler
from orpheus_core.generator import CodeGenerator
from orpheus_core.project import Connection, Graph, Node, PortRef, Project
from orpheus_core.registry import Registry

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture()
def registry():
    reg = Registry()
    reg.add_search_path(ROOT / "components")
    reg.scan()
    return reg


def _node(node_id: str, component: str, alters: list[str] | None = None,
          params: dict | None = None) -> Node:
    # 手工构造的 Node 不经 ProjectLoader 默认值填充，参数（如 channels）需显式给全
    return Node(id=node_id, component=component, alters=list(alters or []),
                params=dict(params or {}))


def _project(nodes: list[Node], connections: list[Connection], target: str = "auto") -> Project:
    project = Project(target=target)
    project.graph = Graph(nodes={n.id: n for n in nodes}, connections=connections)
    return project


def _device_project(target: str = "auto") -> Project:
    return _project(
        nodes=[
            _node("dev_in", "orpheus.builtin.device_in", params={"channels": 2}),
            _node("g", "orpheus.builtin.gain", params={"channels": 2}),
            _node("dev_out", "orpheus.builtin.device_out", params={"channels": 2}),
        ],
        connections=[
            Connection(PortRef.parse("dev_in:out"), PortRef.parse("g:in")),
            Connection(PortRef.parse("g:out"), PortRef.parse("dev_out:in")),
        ],
        target=target,
    )


def _alter_project(target: str = "auto") -> Project:
    """device_in(win) 与 embed_in(dsp) 互为 alter 的输入链。"""
    return _project(
        nodes=[
            _node("in_pc", "orpheus.builtin.device_in", alters=["in_dsp"],
                  params={"channels": 2}),
            _node("in_dsp", "orpheus.builtin.embed_in", params={"channels": 2}),
            _node("g", "orpheus.builtin.gain", params={"channels": 2}),
            _node("out", "orpheus.builtin.wav_out",
                  params={"channels": 2, "file_path": "out.wav"}),
        ],
        connections=[
            Connection(PortRef.parse("in_pc:out"), PortRef.parse("g:in")),
            Connection(PortRef.parse("g:out"), PortRef.parse("out:in")),
        ],
        target=target,
    )


def _generate(registry, project: Project, out_dir: Path, target: str | None = None):
    plan = GraphCompiler(registry).compile(project, target=target)
    CodeGenerator(registry, ROOT).generate(plan, out_dir)
    return plan


def test_device_graph_generates_win_host(registry, tmp_path) -> None:
    """含设备组件的图（auto → win）生成 miniaudio 实时宿主，main.c 让出 main()。"""
    plan = _generate(registry, _device_project(), tmp_path)
    assert plan.target == "win"

    host = (tmp_path / "src" / "host_win.c").read_text(encoding="utf-8")
    assert "int main(int argc, char** argv)" in host
    assert "ma_device_init" in host

    cfg = (tmp_path / "include" / "orpheus_host_config.h").read_text(encoding="utf-8")
    assert "#define ORPHEUS_HOST_HAS_IN 1" in cfg
    assert "#define ORPHEUS_HOST_HAS_OUT 1" in cfg
    assert "#define ORPHEUS_HOST_LOOPBACK 0" in cfg
    assert f"#define ORPHEUS_HOST_SAMPLE_RATE {plan.sample_rate}u" in cfg
    assert f"#define ORPHEUS_HOST_BLOCK_SIZE {plan.block_size}u" in cfg

    assert (tmp_path / "include" / "miniaudio.h").is_file()

    graph_c = (tmp_path / "src" / "orpheus_graph.c").read_text(encoding="utf-8")
    assert "int main(" not in graph_c
    assert "fprintf(" not in graph_c
    assert "OrpheusBuffer* orpheus_host_device_in_buffer(void)" in graph_c
    assert "OrpheusBuffer* orpheus_host_device_out_buffer(void)" in graph_c
    assert "void orpheus_generated_teardown(void)" in graph_c
    assert "int orpheus_generated_process(uint32_t frame_count) {" in graph_c
    # 内部实现可为 static；供宿主链接的处理入口必须保持公开。
    assert "int orpheus_generated_process(uint32_t frame_count) {" in graph_c
    assert "static int orpheus_generated_process(uint32_t frame_count) {" not in graph_c

    main_c = (tmp_path / "src" / "main.c").read_text(encoding="utf-8")
    assert "orpheus_graph_init" in main_c
    assert "orpheus_graph_process" in main_c
    assert "orpheus_graph_teardown" in main_c
    assert "--write-bulk" not in main_c

    gen_h = (tmp_path / "include" / "orpheus_graph.h").read_text(encoding="utf-8")
    assert "orpheus_host_device_in_buffer" in gen_h
    assert "orpheus_graph_last_error" in gen_h
    assert "#define ORPHEUS_GRAPH_TICK" in gen_h
    compat_h = (tmp_path / "include" / "orpheus_generated.h").read_text(encoding="utf-8")
    assert '#include "orpheus_graph.h"' in compat_h

    cmake = (tmp_path / "CMakeLists.txt").read_text(encoding="utf-8")
    assert "src/orpheus_graph.c" in cmake
    assert "add_library(orpheus_graph STATIC" in cmake
    assert "src/host_win.c" in cmake
    assert "target_link_libraries(orpheus_generated_app PRIVATE ole32 oleaut32 uuid winmm)" in cmake


def test_device_loopback_and_device_params_in_host_config(registry, tmp_path) -> None:
    """设备参数（loopback/设备名/通道数）注入 orpheus_host_config.h。"""
    project = _project(
        nodes=[
            _node("dev_in", "orpheus.builtin.device_in",
                  params={"source": "loopback", "channels": 2, "device": "Speaker"}),
            _node("dev_out", "orpheus.builtin.device_out",
                  params={"channels": 2, "device": "Headphone"}),
        ],
        connections=[Connection(PortRef.parse("dev_in:out"), PortRef.parse("dev_out:in"))],
    )
    _generate(registry, project, tmp_path)
    cfg = (tmp_path / "include" / "orpheus_host_config.h").read_text(encoding="utf-8")
    assert "#define ORPHEUS_HOST_LOOPBACK 1" in cfg
    assert '#define ORPHEUS_HOST_IN_DEVICE "Speaker"' in cfg
    assert '#define ORPHEUS_HOST_OUT_DEVICE "Headphone"' in cfg


def test_alter_pair_target_dsp_keeps_embed_skeleton(registry, tmp_path) -> None:
    """alter 对 + target=dsp：激活 embed_in，生成嵌入骨架，不产生 win 宿主。"""
    plan = _generate(registry, _alter_project(target="dsp"), tmp_path)
    assert plan.target == "dsp"
    assert (tmp_path / "src" / "platform_io.c").is_file()
    assert not (tmp_path / "src" / "host_win.c").exists()
    graph_c = (tmp_path / "src" / "orpheus_graph.c").read_text(encoding="utf-8")
    assert "int main(" not in graph_c
    assert "fprintf(" not in graph_c
    main_c = (tmp_path / "src" / "main.c").read_text(encoding="utf-8")
    assert "int main(" in main_c


def test_alter_pair_target_win_generates_win_host(registry, tmp_path) -> None:
    """alter 对 + target=win：激活 device_in，生成 win 实时宿主。"""
    plan = _generate(registry, _alter_project(target="win"), tmp_path)
    assert plan.target == "win"
    assert (tmp_path / "src" / "host_win.c").is_file()
    assert not (tmp_path / "src" / "platform_io.c").exists()


def test_alter_pair_auto_prefers_win(registry, tmp_path) -> None:
    """alter 对 + auto：win 优先，生成 win 实时宿主。"""
    plan = _generate(registry, _alter_project(), tmp_path)
    assert plan.target == "win"
    assert (tmp_path / "src" / "host_win.c").is_file()


def test_dsp_target_unreachable_without_alter(registry, tmp_path) -> None:
    """设备组件无 alter 且 target=dsp：平台不可达，编译报错并列出断点。"""
    with pytest.raises(CompileError, match="dsp"):
        GraphCompiler(registry).compile(_device_project(target="dsp"))


def test_control_scalar_api_generated(registry, tmp_path) -> None:
    """控制层产出标量读写/探针枚举/按 ID 读写 API（win 宿主控制面依赖）。"""
    _generate(registry, _device_project(), tmp_path)
    ctrl = (tmp_path / "src" / "orpheus_control.c").read_text(encoding="utf-8")
    for sym in ("orpheus_control_set_value(", "orpheus_control_get_value(",
                "orpheus_control_probe_count(", "orpheus_control_probe_get(",
                "orpheus_control_set_value_id(", "orpheus_control_get_value_id("):
        assert sym in ctrl
    hdr = (tmp_path / "include" / "orpheus_control.h").read_text(encoding="utf-8")
    assert "orpheus_control_probe_get" in hdr


def test_id_map_entries_carry_node_and_key(registry, tmp_path) -> None:
    """OrpheusIdEntry 带 node/key（宿主 RESOLVE/MAP 与 GETBULK 反查依赖）。"""
    _generate(registry, _device_project(), tmp_path)
    id_map = (tmp_path / "src" / "orpheus_id_map.c").read_text(encoding="utf-8")
    assert '"g", "gain_db"' in id_map  # 叶子数据点带节点与槽 key


def test_file_graph_unchanged(registry, tmp_path) -> None:
    """回归：文件时钟图（无设备组件）生成结果不变——文件宿主 main() 保留。"""
    project = _project(
        nodes=[
            _node("src", "orpheus.builtin.wav_in",
                  params={"channels": 2, "file_path": "in.wav"}),
            _node("g", "orpheus.builtin.gain", params={"channels": 2}),
            _node("out", "orpheus.builtin.wav_out",
                  params={"channels": 2, "file_path": "out.wav"}),
        ],
        connections=[
            Connection(PortRef.parse("src:out"), PortRef.parse("g:in")),
            Connection(PortRef.parse("g:out"), PortRef.parse("out:in")),
        ],
    )
    _generate(registry, project, tmp_path)
    assert not (tmp_path / "src" / "host_win.c").exists()
    assert not (tmp_path / "include" / "orpheus_host_config.h").exists()
    graph_c = (tmp_path / "src" / "orpheus_graph.c").read_text(encoding="utf-8")
    assert "int main(" not in graph_c
    main_c = (tmp_path / "src" / "main.c").read_text(encoding="utf-8")
    host_cli = (tmp_path / "src" / "host_cli.c").read_text(encoding="utf-8")
    assert "int main(" in main_c
    assert "--write-bulk" not in main_c
    assert "--write-bulk" in host_cli
    assert "g_created_nodes" in graph_c
    assert "orpheus_control_reset();" in graph_c
    assert "if (!g_graph_initialized)" in graph_c
    cmake = (tmp_path / "CMakeLists.txt").read_text(encoding="utf-8")
    assert "add_library(orpheus_graph STATIC" in cmake
    assert "add_executable(orpheus_generated_app src/main.c)" in cmake
    assert "add_executable(orpheus_generated_cli src/host_cli.c)" in cmake
    cmake = (tmp_path / "CMakeLists.txt").read_text(encoding="utf-8")
    assert "winmm" not in cmake


def test_generated_graph_advances_absolute_timeline(registry, tmp_path) -> None:
    project = _project(
        nodes=[
            _node("sig", "orpheus.builtin.signal_gen",
                  params={"sample_rate": 48000, "channels": 1}),
            _node("sink", "orpheus.builtin.null_sink", params={"channels": 1}),
        ],
        connections=[Connection(PortRef.parse("sig:out"), PortRef.parse("sink:in"))],
    )
    _generate(registry, project, tmp_path)
    source = (tmp_path / "src" / "orpheus_graph.c").read_text(encoding="utf-8")

    assert "static uint64_t g_frame_index = 0;" in source
    assert "static uint64_t g_timeline_epoch = 0;" in source
    assert "ctx.frame_index = (node->calls - 1u) * (uint64_t)ctx.frame_count;" in source
    assert "ctx.timestamp = ctx.sample_rate > 0 ? (double)ctx.frame_index / (double)ctx.sample_rate : 0.0;" in source
    assert "ctx.timeline_flags = run->timeline_flags |" in source
    assert "g_frame_index += advance;" in source
    assert "g_timeline_flags = ORPHEUS_TIMELINE_NONE;" in source
