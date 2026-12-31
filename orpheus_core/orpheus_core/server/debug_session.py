"""ADR-0007：独立的本机调试会话。仅调试宿主能接触图；服务层不读写活动 DSP 状态。"""

from __future__ import annotations

import ipaddress
import json
import math
import queue
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from typing import Any

from fastapi import HTTPException, Request, Response
from orpheus_core.bridge.identity import build_identity

from orpheus_core.compiler import CompileError, ExecutionPlan, GraphCompiler
from orpheus_core.project import Connection, Graph, Node, PortRef, Project, project_to_dict
from orpheus_core.server.debug_workspace import configure_workspace_graph, native_source, workspace_debug_source_kind
from orpheus_core.server.edit_lease import EDIT_HEADER, LEASE_SECONDS
from orpheus_core.server.manager import ProjectError, ProjectRecord
from orpheus_core.server.local_release_adapter import WARNING as LOCAL_INLINE_WARNING, inline_project, source_path as local_source_path
from orpheus_core.subgraph import flatten_project_with_sources

# 与 orpheus_debug_host 的能力取交集。新组件即使自称 realtime_safe 也不能默认接入。
_SAFE_COMPONENTS = frozenset("orpheus.builtin." + name for name in (
    "device_in device_out null_sink gain mute delay delay_line square biquad biquad_bank "
    "iir iir_bank fir fir_bank probe_peak probe_rms probe_waveform limiter channel_router "
    "channel_selector linear_gain soft_clipper"
).split())
_TASK_SOURCE = "orpheus.builtin.task_source"
_HOST_AUDIO = "orpheus.builtin.host_audio"
_HOST_TONE = "orpheus.builtin.host_tone"
_HOST_FEEDABLE = (_HOST_AUDIO, _HOST_TONE)
_FIFO = "orpheus.builtin.audio_reblock_fifo"
_SIGNAL_SOURCE = "orpheus.builtin.signal_gen"
_DEBUG_SLOT_DEFAULTS = {
    "orpheus.builtin.gain": {"gain_db_slot": ("float", "gain_db", 0.0)},
    "orpheus.builtin.linear_gain": {"gain_slot": ("float", "gain", 1.0)},
    "orpheus.builtin.mute": {"mute_slot": ("bool", "mute", 0.0)},
    "orpheus.builtin.slot_gain": {"gain": ("float", "", 1.0), "invert": ("bool", "", False)},
}
_DEVICE_COMPONENTS = {"orpheus.builtin.device_in", "orpheus.builtin.device_out"}
_REPLAY_COMPONENTS = (_SAFE_COMPONENTS - _DEVICE_COMPONENTS
                      | {_TASK_SOURCE, _HOST_AUDIO, _HOST_TONE, _FIFO})
_GRAPH_COMPONENTS = (_SAFE_COMPONENTS - _DEVICE_COMPONENTS) | {
    _SIGNAL_SOURCE, "orpheus.builtin.parameter_source", "orpheus.builtin.slot_gain",
    "orpheus.builtin.audio_sample",
}
_NATIVE_SOURCES = {"device": "device", "synthetic": "synthetic", "host_replay": "host-replay", "graph": "graph"}
_DEVICE_PLATFORM_REASON = "设备调试仅支持本机 Windows"
_MAX_CAPTURE_BYTES = 128 * 1024 * 1024
_MOVES = {"next_call", "next_audio", "step_into", "step_over", "step_out", "step_delivery", "step_tick",
          "continue", "return_live"}
_STOP_PHASES = {"BEFORE_BIND", "ENTER", "PUBLISH", "RETURN"}
_KINDS = _STOP_PHASES | {"TICK_BEGIN", "TICK_END", "FAULT", ""}
_MAX_ID = (1 << 53) - 1
_MAX_SNAPSHOT_SAMPLES = 32768
_F32_MAX = 3.4028234663852886e38
_REPLY_SECONDS = 5
_CLOSE_SECONDS = 2
# 同一回复可能包含逐事件的端口快照和 1024 帧 × 32 路历史输入，仍需限制单行长度。
_MAX_REPLY = 4 * 1024 * 1024


def debug_owner(request: Request, response: Response) -> str:
    """GET 也可能包含麦克风片段。不能只依赖拦截写请求的中间件。"""
    peer = request.client.host if request.client else ""
    try:
        local = ipaddress.ip_address(peer).is_loopback
    except ValueError:
        local = False
    if not local:
        raise HTTPException(403, "仅允许通过本机回环地址调试")
    owner = request.headers.get(EDIT_HEADER)
    if not request.app.state.edit_lease.owns(owner):
        raise HTTPException(409, "调试需要当前编辑租约")
    response.headers["Cache-Control"] = "no-store"
    return owner


def _integer(value: Any, key: str, lo: int = 0, hi: int = _MAX_ID) -> int:
    if type(value) is not int or not lo <= value <= hi:
        raise HTTPException(400, f"{key} 必须是 {lo}..{hi} 的整数")
    return value


def _keys(body: dict, allowed: set[str]) -> None:
    if body.keys() - allowed:
        raise HTTPException(400, "调试请求包含不支持的字段")


def _replay_inputs(plan: ExecutionPlan) -> list[dict]:
    """同拍两路 PCM 按实际调用边拼接，只读出口绝不回填为下一拍输入。"""
    task, root = plan.tasks[0], plan.entry_nodes[0]
    clock = plan.node_configs[root]
    if (plan.flow_mode != "task_sequence" or plan.sample_rate != 48000 or plan.block_size != 32
            or task.get("source") != root or task.get("entry_nodes") != [root]
            or task.get("clock_domain") or task.get("trigger_group") or plan.control_links
            or clock["component"] != _TASK_SOURCE
            or clock["params"].get("frequency_hz") != plan.sample_rate // plan.block_size):
        raise HTTPException(400, "宿主回放需要 48 kHz / 32 帧、1500 Hz 单 task_source，不支持外部时钟或控制链")

    # 只放行同拍 FIFO：两个宿主源先同步执行，最后从根额外调用一次 FIFO.tick 读取。
    # 这条纯触发边以外的所有节点（包括 FIFO.in）仍须满足原有单父音频树约束。
    fifos = [n for n, cfg in plan.node_configs.items() if cfg["component"] == _FIFO]
    clock_edges = plan.call_graph[root]
    fifo_tick = None
    if fifos:
        if len(fifos) != 1 or not fifos[0] or len(clock_edges) != 3:
            raise HTTPException(400, "宿主回放仅支持一个同拍 FIFO 和一次末尾读取")
        fifo_tick = clock_edges[-1]
        params = plan.node_configs[fifos[0]]["params"]
        fixed = {"channels": 1, "input_frames": 32, "output_frames": 32, "capacity_frames": 64}
        if (fifo_tick["node"] != fifos[0] or fifo_tick.get("target_interface") != "tick"
                or fifo_tick.get("input_port") != 1 or any(
                    type(params.get(k)) is not int or params[k] != v for k, v in fixed.items())):
            raise HTTPException(400, "同拍 FIFO 必须单声道、32 帧写入/读取、容量 64 帧，最后由根触发 tick")
    callers, audio = {}, set()
    for parent, edges in plan.call_graph.items():
        for edge in edges:
            node = edge["node"]
            if (node == root or edge["every"] != 1 or edge["phase"] != 0
                    or edge.get("output_port") != 1 or edge.get("source_interface") != "out"):
                raise HTTPException(400, "宿主回放不支持多次驱动、分频或非标准交付")
            if edge is fifo_tick:
                continue
            if node in callers:
                raise HTTPException(400, "宿主回放不支持重复驱动同一节点")
            callers[node] = (parent, edge)
            if parent != root:
                audio.add((f"{parent}:out", f"{node}:{edge.get('target_interface')}"))
    if len(callers) != len(plan.node_configs) - 1:
        raise HTTPException(400, "宿主回放的所有节点必须由唯一 Task 触发")
    for connection in plan.connections:
        pair = (connection["from"], connection["to"])
        buf = plan.buffers[connection["buffer"]]
        if (pair not in audio or buf["type"] != "audio" or buf["sample_format"] != "f32"
                or buf["frame_count"] != plan.block_size or buf.get("rate_bridge")
                or buf.get("task_bridge") or buf.get("initially_empty")):
            raise HTTPException(400, "宿主回放仅支持与调用边一一对应的 f32 整拍音频")
        audio.remove(pair)
    if audio:
        raise HTTPException(400, "宿主回放缺少匹配的音频连接")
    inputs, outputs = {}, 0
    for node, cfg in plan.node_configs.items():
        if (cfg["task"] != task["id"] or cfg["block_size"] != plan.block_size
                or cfg.get("phase", 0) != 0 or cfg.get("frame_origin", 0) != 0
                or cfg.get("frame_step", 0) not in (0, plan.block_size)):
            raise HTTPException(400, f"宿主回放节点 {node} 不在同一拍")
        if cfg["component"] == _TASK_SOURCE and node != root:
            raise HTTPException(400, "宿主回放只能有一个 task_source")
        if cfg["component"] == _FIFO:
            parent, edge = callers[node]
            if (parent == root or edge.get("target_interface") != "in" or edge.get("input_port") != 0
                    or plan.node_configs[parent]["output_port_channels"].get("out") != 1
                    or cfg["input_ports"] != ["in", "tick"] or cfg["output_ports"] != ["out"]
                    or cfg["output_drive_ports"].get("out") != 1
                    or cfg["output_port_channels"].get("out") != 1
                    or cfg["output_port_block_sizes"].get("out") != 32
                    or cfg["output_port_sample_formats"].get("out") != "f32"):
                raise HTTPException(400, "同拍 FIFO 需要唯一上游音频输入 in")
        if cfg["component"] not in _HOST_FEEDABLE:
            continue
        params = cfg["params"]
        writing = _integer(params.get("mode"), "mode", 0, 1) == 0 if "mode" in params else True
        channels = _integer(params.get("channels"), "channels", 1, 32)
        binding = {
            "port": "in" if writing else "out", "slot": "samples",
            "status": "ready" if writing else "valid", "access": "write" if writing else "read",
            "channels": channels, "frames": plan.block_size, "sample_format": "f32", "connected": False,
        }
        if (cfg.get("host_ports") != [binding] or params.get("ready") or params.get("valid")
                or params.get("missing_blocks") or cfg["input_ports"] != ["in", "tick"]
                or cfg["output_ports"] != ["out"]):
            raise HTTPException(400, f"宿主音频 {node} 必须有唯一驱动、独立且未占用的 f32 整块绑定")
        parent, edge = callers[node]
        if writing:
            if parent != root or edge.get("target_interface") != "tick" or edge.get("input_port") != 1:
                raise HTTPException(400, f"宿主输入 {node} 只能由 task_source 直接驱动 tick，不能另接上游音频")
            inputs[node] = channels
        else:
            if parent == root or edge.get("target_interface") != "in" or plan.call_graph[node]:
                raise HTTPException(400, f"宿主输出 {node} 只允许单路音频驱动的只读末端")
            outputs += channels
    order = [edge["node"] for edge in clock_edges if edge is not fifo_tick]
    if len(inputs) != 2 or len(order) != 2 or set(order) != inputs.keys():
        raise HTTPException(400, "宿主回放需要 task_source 按顺序直驱两个独立 host_audio 输入")
    if sum(inputs.values()) > 32 or outputs > 32:
        raise HTTPException(400, "宿主回放输入、输出须分别合计不超过 32 通道")
    layout, offset = [], 0
    for node in order:
        channels = inputs[node]
        layout.append({"node": node, "port": "in", "channel_offset": offset, "channels": channels,
                       "samples_per_tick": channels * plan.block_size})
        offset += channels
    return layout


def _component_fixture(rec: ProjectRecord, registry, node_id: str) -> Project:
    from orpheus_core.compile_macros import prepare_compile_graph
    try:
        original = prepare_compile_graph(rec.project)
    except CompileError as exc:
        raise HTTPException(400, str(exc)) from exc
    node = original.graph.nodes.get(node_id)
    if node is None:
        raise HTTPException(400, "单组件调试需要已保存主图中的一个节点")
    if node.component not in _SAFE_COMPONENTS - _DEVICE_COMPONENTS:
        raise HTTPException(400, "首版单组件调试仅支持已知安全的内置处理组件")
    if node.param_resources:
        raise HTTPException(400, "首版单组件调试不支持引用外部资源的参数")
    task = original.tasks.get(node.task) if original.tasks else original.get_default_task()
    if task is None:
        raise HTTPException(400, "所选节点没有可用的采样率与块长配置")
    rate = _integer(task.sample_rate, "采样率", 8000, 192000)
    block_size = _integer(task.block_size, "块长", 1, 4096)
    subject = Node(id="component_under_test", component=node.component, label=node.label or node.id,
                   version=node.version, params=deepcopy(node.params), position={"x": 340, "y": 120})
    fixture = Project(sample_rate=rate, block_size=block_size, target="win",
                      flow_mode="task_sequence", registry=original.registry or registry,
                      graph=Graph(nodes={subject.id: subject}))
    try:
        signatures, ports = GraphCompiler(fixture.registry).resolve_port_signatures(fixture)
    except CompileError as exc:
        raise HTTPException(400, f"无法解析被测组件的端口：{exc}") from exc
    slot_inputs = {p["id"] for p in ports[subject.id]
                   if p["direction"] == "input" and p["type"] == "bulk"
                   and p.get("optional") and p.get("timing") == "latest" and not p.get("process")}
    inputs = [p["id"] for p in ports[subject.id] if p["direction"] == "input" and p["id"] not in slot_inputs]
    outputs = [p["id"] for p in ports[subject.id] if p["direction"] == "output"]
    if len(inputs) != 1 or len(outputs) != 1:
        raise HTTPException(400, "首版单组件调试需要一个音频输入和一个音频输出")
    inlet, outlet = PortRef(subject.id, inputs[0]), PortRef(subject.id, outputs[0])
    in_sig, out_sig = signatures[str(inlet)], signatures[str(outlet)]
    for sig in (in_sig, out_sig):
        if (sig["type"] != "audio" or sig.get("sample_format") != "f32"
                or not 1 <= (sig.get("channels") or 0) <= 32):
            raise HTTPException(400, "被测组件需要 1 至 32 声道的 f32 音频端口")
    if any(edge.to_ref.node_id == node_id and edge.to_ref.port_id in slot_inputs
           for edge in original.graph.connections):
        raise HTTPException(400, "被测组件的图参数入口已接线；请使用整图调试以保留上游数据")
    local_slots = original.extra.get("graph_parameter_slots", {})
    if not isinstance(local_slots, dict):
        raise HTTPException(400, "graph_parameter_slots 必须是端口到字面量的映射")
    subject_slots = {f"{subject.id}:{port}": local_slots[f"{node_id}:{port}"]
                     for port in sorted(slot_inputs) if f"{node_id}:{port}" in local_slots}
    if subject_slots:
        fixture.extra["graph_parameter_slots"] = subject_slots
    frames = ((10 * rate + block_size - 1) // block_size) * block_size
    source = Node(id="test_input", component=_SIGNAL_SOURCE, label="正弦测试输入",
                  params={"channels": in_sig["channels"], "sample_rate": rate,
                          "duration_s": frames / rate}, position={"x": 0, "y": 120})
    sink = Node(id="test_output", component="orpheus.builtin.null_sink", label="观测终点",
                params={"channels": out_sig["channels"]}, position={"x": 680, "y": 120})
    fixture.graph = Graph(nodes={n.id: n for n in (source, subject, sink)}, connections=[
        Connection(PortRef(source.id, "out"), inlet), Connection(outlet, PortRef(sink.id, "in")),
    ])
    return fixture


def _compile(root: Path, project: Project, registry, seconds: int,
             source: str) -> tuple[ExecutionPlan, list[dict], dict[str, tuple[str, ...]]]:
    """只编译传入的图，不写工程计划或启动宿主。"""
    if project.target not in ("auto", "win") or len(project.tasks) > 1:
        raise HTTPException(400, "调试仅支持本机 Windows 单 Task 工程")
    replay = source == "host_replay"
    graph_source = source == "graph"
    allowed = _REPLAY_COMPONENTS if replay else _GRAPH_COMPONENTS if graph_source else _SAFE_COMPONENTS
    original = project
    try:
        if graph_source:
            project = inline_project(project, root / "workspace")
        registry = project.registry or registry
        flat, source_paths = flatten_project_with_sources(project)
        if len(flat.tasks) > 1 or flat.bridges or flat.sport_bindings or flat.trigger_groups:
            raise HTTPException(400, "调试不支持多 Task、外部触发或访问桥")
        virtual = {b["endpoint"].split(":")[0] for b in flat.interface_bindings if b.get("virtual_entry")}
        if replay and any(n.component not in allowed and n.id not in virtual for n in flat.graph.nodes.values()):
            raise HTTPException(400, "宿主回放不允许设备、文件、桥、第三方实现或未支持的组件")
        plan = GraphCompiler(registry).compile(flat, target="win", backend="dynamic", allow_test_fixtures=True, host_replay=replay)
    except CompileError as exc:
        raise HTTPException(400, f"调试编译失败：{exc}") from exc
    compat = project is not original
    if compat:
        plan.warnings.append(LOCAL_INLINE_WARNING)
    if not replay and not graph_source and any(c["component"] == _TASK_SOURCE for c in plan.node_configs.values()):
        raise HTTPException(400, "当前任务时钟入口没有原输入调试适配器")
    schedule = plan.schedule or {}
    if (len(plan.tasks) != 1 or schedule.get("multi_clock")
            or schedule.get("tick") != plan.block_size or len(plan.entry_nodes) != 1
            or plan.target != "win" or plan.bridges or plan.declarations or plan.ignored_nodes
            or plan.clock_domains or plan.sport_bindings or plan.trigger_groups):
        raise HTTPException(400, "需要单入口、单时钟、固定整拍的本机图，不支持裁剪或外部资源")
    if not (8000 <= plan.sample_rate <= 192000 and 1 <= plan.block_size <= 4096):
        raise HTTPException(400, "调试仅支持 8000..192000 Hz，块长 1..4096")
    workspace_graph = graph_source and native_source(plan) == "workspace-graph"
    if workspace_graph:
        configure_workspace_graph(root, project, registry, plan)
    for node, cfg in (() if workspace_graph else plan.node_configs.items()):
        cid = cfg["component"]
        if (cid not in allowed or plan.implementations.get(cid) != {"kind": "source"}
                or (cfg.get("host_ports") and cid not in _HOST_FEEDABLE)):
            raise HTTPException(400, f"节点 {node} 不在可隔离调试的内置组件范围内：{cid}")
        if (cfg["sample_rate"] != plan.sample_rate or cfg["frames"] != plan.block_size
                or cfg["period"] != 1 or cfg["divisor"] != 1):
            raise HTTPException(400, f"节点 {node} 不是单拍同速处理")
        info = registry.get(cid)
        expected = root / "components" / "orpheus" / "builtin" / cid.rsplit(".", 1)[-1]
        if not info or info.manifest_path.resolve() != expected / "component.yaml":
            raise HTTPException(400, "调试不能加载工程自带的实现或替代库")
        if cid in ("orpheus.builtin.device_in", "orpheus.builtin.device_out"):
            params = cfg["params"]
            if params.get("device") or params.get("source", "microphone") != "microphone":
                raise HTTPException(400, "调试仅支持默认采集/播放设备，不支持指定设备或环回")
            _integer(params.get("channels", 2), "channels", 1, 32)
    layout = []
    if replay:
        layout = _replay_inputs(plan)
    elif graph_source and not workspace_graph:
        sources = [n for n, cfg in plan.node_configs.items() if cfg["component"] == _SIGNAL_SOURCE]
        if sources != plan.entry_nodes:
            raise HTTPException(400, "原图需要唯一的正弦信号源作为调试入口")
        frames = plan.duration_frames or plan.sample_rate * 10
        if frames % plan.block_size:
            raise HTTPException(400, "正弦源的运行时长须包含完整音频块，请调整时长或块长")
    elif not graph_source:
        sources = [n for n, c in plan.node_configs.items() if c["component"] == "orpheus.builtin.device_in"]
        outputs = [n for n, c in plan.node_configs.items() if c["component"] == "orpheus.builtin.device_out"]
        if sources != plan.entry_nodes or len(outputs) > 1:
            raise HTTPException(400, "调试需要唯一 device_in 入口，最多一个 device_out")
    if not graph_source and seconds > _capture_limit(plan, layout):
        raise HTTPException(400, "原始输入录波超过 128 MiB，请缩短窗口")
    # 只为同一来源的实际执行节点提供路径。调试宿主的事件 ID 是 256 字节 C 字符串；
    # 不能表示时事件会是空 ID，不可将其误认为原图节点。
    paths = {
        node: local_source_path(path) if compat else path for node, path in source_paths.items()
        if all(path) and "\0" not in node and len(node.encode("utf-8")) < 256
        and node in plan.node_configs and plan.node_configs[node]["component"] == flat.graph.nodes[node].component
    }
    if plan.flow_mode == "task_sequence":
        configured = {(slot["node"], slot["port"]) for slot in plan.graph_parameter_slots}
        connected = {edge["to"] for edge in plan.connections}
        for node, cfg in plan.node_configs.items():
            params = cfg["params"]
            if cfg["component"] == "orpheus.builtin.gain" and params.get("gain_mode", 0) != 0:
                continue
            for port, (kind, setting, default) in _DEBUG_SLOT_DEFAULTS.get(cfg["component"], {}).items():
                if port not in cfg["input_ports"] or (node, port) in configured or f"{node}:{port}" in connected:
                    continue
                initial = params.get(setting, default)
                plan.graph_parameter_slots.append({
                    "node": node, "port": port, "kind": kind, "dormant": True,
                    "value": initial > 0.5 if kind == "bool" else initial,
                })
        if any(slot.get("dormant") for slot in plan.graph_parameter_slots):
            plan.bridge_identity = build_identity(plan)
    return plan, layout, paths


def _capture_limit(plan: ExecutionPlan, layout: list[dict]) -> int:
    channels = (sum(item["channels"] for item in layout) if layout
                else plan.node_configs[plan.entry_nodes[0]]["output_port_channels"]["out"])
    return min(10, _MAX_CAPTURE_BYTES // (channels * plan.sample_rate * 4))


def _wire_command(body: dict, plan: ExecutionPlan) -> dict:
    """重新构造白名单协议，不把路径、原始报文或由浏览器指定的传输序号喂给子进程。"""
    op = body.get("op")
    if not isinstance(op, str):
        raise HTTPException(400, "缺少调试命令")
    args = {"op": op}
    if "phases" in body:
        phases = body["phases"]
        if (op not in ("next_audio", "breakpoint") or not isinstance(phases, list)
                or not 1 <= len(phases) <= len(_STOP_PHASES)
                or any(not isinstance(phase, str) or phase not in _STOP_PHASES for phase in phases)
                or len(set(phases)) != len(phases)):
            raise HTTPException(400, "请选择至少一个有效且不重复的停点阶段")
        args["phases"] = phases.copy()
    if op == "snapshot":
        # 请求绑定原始事件和端口；不是控制命令，不接受执行点或命令编号。
        _keys(body, {"op", "session_id", "run_id", "snapshot_id", "seq", "node", "direction", "port"})
        _integer(body.get("seq"), "seq", 1)
        node, direction, port = body.get("node"), body.get("direction"), body.get("port")
        cfg = plan.node_configs.get(node) if isinstance(node, str) and node else None
        if (not cfg or direction not in ("input", "output") or not isinstance(port, str)
                or not port or port not in cfg[direction + "_ports"]
                or cfg["port_signatures"][port]["type"] not in {"audio", "bulk"}):
            raise HTTPException(400, "快照必须指定本次调试计划中的音频或数据端口和方向")
        return {"op": op, "run_id": _integer(body.get("run_id"), "run_id", 1),
                "snapshot_id": _integer(body.get("snapshot_id"), "snapshot_id", 1)}
    if op == "status":
        args.update(since=_integer(body.get("since", 0), "since"),
                    limit=_integer(body.get("limit", 64), "limit", 1, 128))
    elif op in ("record_add", "record_finish", "record_clear", "record_read"):
        args["run_id"] = _integer(body.get("run_id"), "run_id", 1)
        if op == "record_add":
            node, port = body.get("node"), body.get("port")
            cfg = plan.node_configs.get(node) if isinstance(node, str) else None
            sig = cfg["port_signatures"].get(port, {}) if cfg and isinstance(port, str) else {}
            if (not cfg or port not in cfg.get("output_drive_ports", {}) or sig.get("type") != "audio"
                    or sig.get("sample_format") != "f32"
                    or not 1 <= sig["channels"] * sig["frames"] <= _MAX_SNAPSHOT_SAMPLES):
                raise HTTPException(400, "请选择支持录制的交错 f32 音频发布端口")
            args.update(node=node, port=port)
        elif op == "record_read":
            _keys(body, {"op", "session_id", "run_id", "recording_id", "offset"})
            args.update(recording_id=_integer(body.get("recording_id"), "recording_id", 1),
                        offset=_integer(body.get("offset"), "offset", 0, 32768))
    elif op == "history":
        args.update(start_frame=_integer(body.get("start_frame"), "start_frame"),
                    count=_integer(body.get("count"), "count", 1, 1024))
        if "capture_run_id" in body:
            args["capture_run_id"] = _integer(body["capture_run_id"], "capture_run_id", 1)
    elif op == "set_graph_parameter":
        node, port, value = body.get("node"), body.get("port"), body.get("value")
        slot = next((s for s in plan.graph_parameter_slots if s["node"] == node and s["port"] == port), None)
        if slot is None:
            raise HTTPException(400, "无可写的图参数槽")
        if slot.get("source_node"):
            raise HTTPException(400, "图参数槽已绑定上游，不能从目标端写入")
        kind = slot["kind"]
        if not (kind == "bool" and type(value) is bool
                or kind == "int" and type(value) is int and -(1 << 31) <= value < (1 << 31)
                or kind == "float" and type(value) in (float, int) and -_F32_MAX <= value <= _F32_MAX):
            raise HTTPException(400, "图参数值类型不匹配或越界")
        args.update(node=node, port=port, value=value,
                    run_id=_integer(body.get("run_id"), "run_id", 1),
                    pause_id=_integer(body.get("pause_id"), "pause_id", 1))
    elif op in ("watch", "breakpoint"):
        node, port = body.get("node", ""), body.get("port", "")
        if any(not isinstance(s, str) or len(s) > 256 for s in (node, port)):
            raise HTTPException(400, "实例或端口标识无效")
        cfg = plan.node_configs.get(node)
        if node and cfg is None:
            raise HTTPException(400, "实例不属于本次调试计划")
        if op == "breakpoint":
            if "phases" in args:
                if "kind" in body or not node:
                    raise HTTPException(400, "多阶段断点必须指定节点且不能混用 kind")
            else:
                kind = body.get("kind")
                if not isinstance(kind, str) or kind not in _KINDS:
                    raise HTTPException(400, "不支持的断点阶段")
                args["kind"] = kind
            if port and ("PUBLISH" not in args.get("phases", [args.get("kind")])
                         or not cfg or port not in cfg["output_ports"]):
                raise HTTPException(400, "只有 PUBLISH 断点可以指定输出端口")
        if port and (not cfg or port not in cfg["input_ports"] + cfg["output_ports"]):
            raise HTTPException(400, "端口不属于所选实例")
        args.update(node=node, port=port)
    elif op not in _MOVES | {"start", "pause", "stop"}:
        raise HTTPException(400, "不支持的调试命令")
    for key in ("run_id", "pause_id"):
        if key in body or op in _MOVES:
            args[key] = _integer(body.get(key), key, 1 if op in ("next_call", "next_audio") else 0)
    _keys(body, set(args) | {"session_id", "command_id", "expected_state_revision"})
    return args


class _Host:
    """单路有界收发；管道读写都放在独立线程，非响应子进程不会卡住关闭或租约检查。"""

    def __init__(self, exe: Path, components: Path, plan: ExecutionPlan, source: str, seconds: int, waveforms_only: bool):
        self.directory = tempfile.TemporaryDirectory(prefix="orpheus-debug-")
        self.serial = 0
        self.jobs = queue.Queue(maxsize=1)
        try:
            path = Path(self.directory.name) / "plan.json"
            path.write_text(json.dumps(vars(plan), ensure_ascii=False, allow_nan=False),
                            encoding="utf-8", newline="\n")
            command = [str(exe), str(path), str(components), "--source", source]
            if source not in ("graph", "workspace-graph"):
                command.extend(("--capture-seconds", str(seconds)))
            if waveforms_only:
                command.extend(("--waveforms-only", "1"))
            self.proc = subprocess.Popen(
                command,
                cwd=self.directory.name, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, encoding="utf-8", bufsize=1,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, ValueError) as exc:
            self.directory.cleanup()
            raise HTTPException(503, "无法创建隔离调试宿主或计划") from exc
        self.worker = threading.Thread(target=self._pipe, name="debug-pipe", daemon=True)
        try:
            self.worker.start()
        except RuntimeError as exc:
            self.dispose(graceful=False)
            raise HTTPException(503, "调试宿主通信线程无法启动") from exc

    def _pipe(self) -> None:
        while (job := self.jobs.get()) is not None:
            message, result = job
            try:
                self.proc.stdin.write(message + "\n")
                self.proc.stdin.flush()
                line = self.proc.stdout.readline(_MAX_REPLY + 1)
            except (OSError, ValueError):
                line = ""
            result.put(line)
            if not line:
                break

    def request(self, args: dict, timeout: float | None = None) -> dict:
        self.serial += 1
        result = queue.Queue(maxsize=1)
        try:
            self.jobs.put_nowait((json.dumps({"id": self.serial, **args}), result))
            line = result.get(timeout=timeout or _REPLY_SECONDS)
        except (queue.Empty, queue.Full) as exc:
            raise HTTPException(504, "调试宿主响应超时，已中断本次会话") from exc
        try:
            if not line.endswith("\n") or len(line.encode("utf-8")) > _MAX_REPLY:
                raise ValueError
            reply = json.loads(line)
            json.dumps(reply, allow_nan=False)  # 不接受无法交给浏览器的非有限值
            if not isinstance(reply, dict) or type(reply.get("ok")) is not bool:
                raise ValueError
            if reply.get("ok") is False and self.serial == 1:
                raise HTTPException(503, "调试宿主无法准备此计划，请检查输入和资源预算")
            if type(reply.get("id")) is not int or reply.pop("id") != self.serial:
                raise ValueError
            if reply["ok"] and (reply.get("state") not in (
                    "READY_PAUSED", "RUNNING", "PAUSED", "DRAINING", "RESYNCING", "STOPPING", "STOPPED")
                    or type(reply.get("run_id")) is not int or reply["run_id"] < 1
                    or type(reply.get("pause_id")) is not int or reply["pause_id"] < 0):
                raise ValueError
        except (ValueError, RecursionError) as exc:
            raise HTTPException(503, "调试宿主退出或协议错误，未完整收尾") from exc
        return reply

    def dispose(self, *, graceful: bool) -> bool:
        """先让宿主停采集和退栈。仅在失去协议/超时后终止隔离进程，绝不强杀图线程。"""
        complete = graceful
        try:
            if not graceful and self.proc.poll() is None:
                self.proc.kill()
            try:
                self.proc.wait(timeout=_CLOSE_SECONDS)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=_CLOSE_SECONDS)
                complete = False
            return complete and self.proc.returncode == 0
        finally:
            if self.worker.is_alive():
                try:
                    self.jobs.put_nowait(None)
                except queue.Full:
                    pass
                self.worker.join(_CLOSE_SECONDS)
            try:
                self.proc.stdin.close()
            except BrokenPipeError:
                pass
            self.proc.stdout.close()
            self.directory.cleanup()


def _config_snapshot(cfg: dict, registry) -> dict:
    """从已核实的内置声明投影编译配置（含默认值），不冒充事件发生时的实际状态。"""
    info = registry.get(cfg["component"]) if registry else None
    params = cfg["params"]
    omitted = set(params)
    config, labels = [], {}

    def scalar(value, kind):
        if kind == "bool":
            return type(value) is bool
        if kind == "int":
            return type(value) is int and -(1 << 31) <= value < (1 << 31)
        return kind == "float" and (
            (type(value) is float and math.isfinite(value))
            or (type(value) is int and abs(value) <= _MAX_ID)
        )

    for p in info.manifest.get("parameters", []) if info else ():
        key, kind, size = p["id"], p.get("kind", "setting"), p.get("count", 1)
        if (kind not in ("setting", "probe", "state") or p["type"] not in ("int", "float", "bool")
                or p.get("access") == "write" or p.get("private") or "bulk" in p or len(key) > 95):
            continue
        meta = {dest: p[src] for src, dest in (("name", "label"), ("unit", "unit"))
                if isinstance(p.get(src), str) and 0 < len(p[src]) <= 96}
        if size == 1 and meta and len(labels) < 32:
            labels[key] = meta
        if kind != "setting" or p.get("access") == "read":
            omitted.discard(key)
            continue
        if key not in params or len(config) >= 16:
            continue
        value = params[key]
        if isinstance(value, list):
            if not (1 <= len(value) == size <= 8 and all(scalar(v, p["type"]) for v in value)):
                continue
            value = list(value)
        elif size != 1 or not scalar(value, p["type"]):
            continue
        config.append({"name": key, "value": value, **meta})
        omitted.discard(key)

    # 动态宿主额外注册的只读状态槽。仅作标签，旧 DLL 未采集时绝不填值。
    if cfg["component"] == "orpheus.builtin.delay_line":
        labels["write_pos"] = {"label": "环形缓冲写入位置", "unit": "交错样本"}
    elif cfg["component"] == _FIFO:
        labels["head"] = {"label": "FIFO 读游标", "unit": "帧"}
        labels["level"] = {"label": "FIFO 水位", "unit": "帧"}
        labels.setdefault("capacity_frames", {})["unit"] = "帧"
    unavailable = [
        {"name": p["id"], "label": p.get("name", p["id"])}
        for p in info.manifest.get("parameters", []) if p["id"] in omitted
        and p.get("kind", "setting") == "setting" and not p.get("private")
        and p.get("access") != "write" and len(p["id"]) <= 95
    ][:32] if info else []
    return {"config": config, "config_truncated": bool(omitted),
            "config_unavailable": unavailable, "state_info": labels}


def _execution_projection(plan: ExecutionPlan) -> dict:
    """Show planned candidates in runtime dispatch order, never a predicted trace."""
    max_nodes, max_edges, max_bytes = 2048, 4096, 512 * 1024
    result = {"entry_nodes": [], "execution_order": [], "call_graph": {}, "truncated": False}
    remaining = max_bytes - 200  # Keys, delimiters and truncation marker.

    def identifier(value):
        # The native event ABI also bounds identifiers. Omit unrepresentable identities
        # rather than clipping into a potentially different node or port name.
        return isinstance(value, str) and value and "\0" not in value and len(value.encode("utf-8")) < 256

    def fit(value, extra=2):
        nonlocal remaining
        size = len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")) + extra
        if size > remaining:
            result["truncated"] = True
            return False
        remaining -= size
        return True

    for key, values in (("entry_nodes", plan.entry_nodes),
                        ("execution_order", plan.execution_order or list(plan.node_configs))):
        for i, node in enumerate(values):
            if i >= max_nodes:
                result["truncated"] = True
                break
            if not identifier(node):
                result["truncated"] = True
            elif fit(node):
                result[key].append(node)
            else:
                break

    edge_count = 0
    for i, (source, edges) in enumerate(plan.call_graph.items()):
        if not edges:
            continue
        if i >= max_nodes:
            result["truncated"] = True
            break
        if not identifier(source):
            result["truncated"] = True
            continue
        if not fit(source, extra=6):
            break
        projected = []
        for edge in edges:
            if edge_count >= max_edges:
                result["truncated"] = True
                return result
            target = edge["node"]
            inlet, outlet = edge.get("target_interface"), edge.get("source_interface")
            if not identifier(target) or any(p is not None and not identifier(p) for p in (inlet, outlet)):
                result["truncated"] = True
                continue
            every, phase = edge["every"], edge["phase"]
            wire = {"node": target, "source_interface": outlet, "target_interface": inlet,
                    "output_port": edge.get("output_port"), "input_port": edge.get("input_port"),
                    "every": every, "phase": phase,
                    "conditional": edge.get("output_port") is not None or every != 1 or phase != 0}
            if not fit(wire):
                return result
            if not projected:
                result["call_graph"][source] = projected
            projected.append(wire)
            edge_count += 1
    return result


class _Session:
    def __init__(self, owner, rec, plan, source, seconds, host, layout, paths, component_node=None):
        self.replay_inputs = layout
        self.owner, self.name, self.plan, self.host = owner, rec.name, plan, host
        audio_links = []
        for connection in plan.connections:
            if plan.buffers[connection["buffer"]]["type"] != "audio":
                continue
            sender, receiver = PortRef.parse(connection["from"]), PortRef.parse(connection["to"])
            audio_links.append({"source": sender.node_id, "outlet": sender.port_id,
                                "target": receiver.node_id, "inlet": receiver.port_id})
        planned_slots = {(slot["node"], slot["port"]) for slot in plan.graph_parameter_slots}
        parameter_links = []
        for connection in plan.connections:
            receiver = PortRef.parse(connection["to"])
            component = plan.node_configs[receiver.node_id]["component"]
            if (receiver.port_id in _DEBUG_SLOT_DEFAULTS.get(component, {})
                    and (receiver.node_id, receiver.port_id) not in planned_slots):
                parameter_links.append({"node": receiver.node_id, "port": receiver.port_id,
                                        "source": connection["from"], "untracked": True})
        self.identity = {
            "ok": True, "session_id": secrets.token_hex(16),
            "source": source, **({"capture_seconds": seconds} if source != "graph" else {
                "source_kind": workspace_debug_source_kind(plan.node_configs[plan.entry_nodes[0]]["component"]),
                **plan.node_configs[plan.entry_nodes[0]].get("debug_file", {}),
            }),
            **({"component_node": component_node} if component_node is not None else {}),
            "execution_plan": _execution_projection(plan),
            **({"execution_note": LOCAL_INLINE_WARNING} if LOCAL_INLINE_WARNING in plan.warnings else {}),
            "audio_links": audio_links,
            "parameter_links": parameter_links,
            "capabilities": {"stepping": True, "history": source != "graph", "device": source == "device",
                             "replay": bool(layout), "return_live": source in ("device", "synthetic")},
            "nodes": [{"id": n, "component": c["component"], "inputs": c["input_ports"],
                       "outputs": c["output_ports"], "signatures": c["port_signatures"],
                       "source_path": paths.get(n), **_config_snapshot(c, rec.project.registry)}
                      for n, c in plan.node_configs.items()],
            # JS 无法精确表示 64 位身份值。
            "plan_hash": str(plan.bridge_identity["plan_hash"]),
            "graph_hash": str(plan.bridge_identity["graph_hash"]),
            "project_revision": rec.revision,
        }
        self.snapshot_limit = 0
        self.confirmed = {"breakpoint": None, "watch": None}
        self.last_seen = time.monotonic()
        self.last = {}
        self.revision = 0
        self.high_water = 0
        self.receipts = {}
        self.lock = threading.Lock()
        self.released = threading.Event()

    def finish(self, *, acknowledged=False, abort=False) -> bool:
        """持有本会话的操作锁；正常停止的末次状态可浏览到 close，不再保留进程或录音区。"""
        host = self.host
        if host is None:
            return self.last.get("complete", False)
        if not acknowledged and not abort and host.proc.poll() is None:
            try:
                stop = host.request({"op": "stop"}, _CLOSE_SECONDS)
                acknowledged = stop["ok"] and stop["state"] == "STOPPED"
            except HTTPException:
                pass
        complete = host.dispose(graceful=acknowledged)
        self.host = None
        if not complete:
            self.last = {"state": "STOPPED", "reason": "调试宿主中断，未完整收尾"}
        self.last["complete"] = complete
        return complete

    def _verify_start(self, reply: dict) -> None:
        if (reply.get("state") != "READY_PAUSED"
                or reply.get("source") != _NATIVE_SOURCES[self.identity["source"]]
                or reply.get("sample_rate") != self.plan.sample_rate
                or reply.get("block_size") != self.plan.block_size):
            raise HTTPException(503, "调试宿主未按所选源和处理格式在首拍前就绪")
        limits = reply.get("inspection_limits")
        limits = limits if isinstance(limits, dict) else {}
        maximum = limits.get("snapshot_samples")
        if type(maximum) is int and 0 < maximum <= _MAX_SNAPSHOT_SAMPLES:
            self.snapshot_limit = maximum
        self.identity["capabilities"].update(
            next_call=limits.get("next_call") is True, next_audio=limits.get("next_audio") is True,
            next_audio_across_ticks=limits.get("next_audio_across_ticks") is True,
            stop_phases=limits.get("stop_phases") is True,
            snapshot=bool(self.snapshot_limit), recording=limits.get("recording") is True)
        if self.identity["source"] == "graph" and (reply.get("feed") != "graph" or "capture" in reply):
            raise HTTPException(503, "调试宿主未直接使用原图输入")
        if self.replay_inputs:
            replay, capture = reply.get("host_replay"), reply.get("capture")
            frames = self.identity["capture_seconds"] * self.plan.sample_rate
            if (reply.get("feed") != "retained" or reply.get("muted") is not True
                    or not isinstance(replay, dict) or replay.get("synthetic") is not True
                    or replay.get("task_id") != self.plan.tasks[0]["id"]
                    or replay.get("inputs") != self.replay_inputs or not isinstance(capture, dict)
                    or capture.get("channels") != sum(i["channels"] for i in self.replay_inputs)
                    or capture.get("start_frame") != 0 or capture.get("end_frame") != frames
                    or capture.get("capacity_frames") != frames
                    or capture.get("frozen") is not True or capture.get("sealed") is not True):
                raise HTTPException(503, "宿主未按本次计划封存同拍输入，已拒绝回放")

    def _snapshot(self, body: dict, reply: dict) -> dict:
        """只返回请求的历史端口，不用本次读取推进、刷新或回写调试现场。"""
        snap = reply.get("snapshot")
        run, number = body["run_id"], body["snapshot_id"]
        if (reply["state"] != "PAUSED" or reply["run_id"] != run
                or reply["pause_id"] != self.last["pause_id"] or not isinstance(snap, dict)
                or type(snap.get("run_id")) is not int or snap["run_id"] != run
                or type(snap.get("snapshot_id")) is not int or snap["snapshot_id"] != number):
            raise HTTPException(409, "调试宿主未确认请求的快照或运行代次")
        data = {"status": snap.get("status"), "run_id": run, "snapshot_id": number}
        result = {"ok": True, "session_id": self.identity["session_id"], "run_id": run, "snapshot": data}
        if data["status"] == "expired":
            return result

        identity = {key: body[key] for key in ("seq", "node", "direction", "port")}
        identity["kind"] = "ENTER" if body["direction"] == "input" else "PUBLISH"
        if (data["status"] != "ok" or type(snap.get("seq")) is not int
                or any(snap.get(k) != v for k, v in identity.items())):
            raise HTTPException(409, "快照与请求的事件、端口或方向不符")

        sig = self.plan.node_configs[body["node"]]["port_signatures"][body["port"]]
        channels, frames = snap.get("channels"), snap.get("valid_frames")
        fmt, samples = snap.get("format"), snap.get("samples")
        signal_kind = "audio" if sig["type"] == "audio" else "data"
        if (snap.get("signal_kind", signal_kind) != signal_kind
                or type(channels) is not int or channels != sig["channels"] or channels <= 0
                or type(snap.get("stride")) is not int or snap["stride"] != channels
                or type(frames) is not int or not 0 <= frames <= sig["frames"]
                or fmt not in ("f32", "i32") or fmt != sig["sample_format"]
                or not isinstance(samples, list) or not len(samples) == channels * frames <= self.snapshot_limit
                or type(snap.get("non_finite")) is not int or snap["non_finite"] != samples.count(None)):
            raise HTTPException(502, "调试宿主返回的快照形状或长度无效")
        for x in samples:
            if x is None and fmt == "f32":
                continue
            if (type(x) not in (int, float) or not -_F32_MAX <= x <= _F32_MAX
                    or (fmt == "i32" and (type(x) is not int or not -(1 << 31) <= x < (1 << 31)))):
                raise HTTPException(502, "调试宿主返回的快照样本无效")
        data.update(identity, channels=channels, valid_frames=frames, stride=channels, format=fmt,
                    samples=samples, non_finite=snap["non_finite"], signal_kind=signal_kind)
        return result

    def execute(self, body: dict) -> dict:
        args = _wire_command(body, self.plan)
        op = args["op"]
        if "run_id" in args and args["run_id"] != self.last.get("run_id"):
            raise HTTPException(409, "不是当前调试轮次")
        if op == "return_live" and not self.identity["capabilities"]["return_live"]:
            raise HTTPException(400, "当前输入没有现场设备，不能重返现场")
        if op == "history" and not self.identity["capabilities"]["history"]:
            raise HTTPException(400, "原图输入调试不接收外部录波")
        if op.startswith("record_") and not self.identity["capabilities"].get("recording"):
            raise HTTPException(409, "当前调试宿主不支持输出录制，请更新后重开调试")
        command = body.get("command_id")
        if command is not None:
            command = _integer(command, "command_id", 1)
            if command in self.receipts:
                previous, response = self.receipts[command]
                if body != previous:
                    raise HTTPException(409, "同一命令编号不能更换内容")
                return response
            if command <= self.high_water:
                raise HTTPException(409, "命令编号过期，请重新读取状态")
        if "expected_state_revision" in body:
            if _integer(body["expected_state_revision"], "expected_state_revision") != self.revision:
                raise HTTPException(409, "调试状态已变化，请重新读取")
        if op in _MOVES and self.replay_inputs and self.last.get("host_replay", {}).get("terminal"):
            raise HTTPException(409, "本段回放已结束，仍可读取历史；如需重跑请关闭后重新打开")
        if op in _MOVES and self.identity["source"] == "graph" and self.last.get("terminal"):
            raise HTTPException(409, "本段原输入已结束；如需重跑请关闭后重新打开")
        if op in _MOVES and args["pause_id"] != self.last.get("pause_id"):
            raise HTTPException(409, "暂停点已变化，请刷新状态")
        if op == "set_graph_parameter" and (self.last.get("state") != "PAUSED"
                or args["pause_id"] != self.last.get("pause_id") or self.last.get("terminal")):
            raise HTTPException(409, "只允许在当前有效暂停点写入调试值")
        if self.host is None:
            if op in ("status", "stop"):
                return {**self.last, **self.identity, "state_revision": self.revision}
            raise HTTPException(409, "调试已停止，请重新打开")
        if ("phases" in args or args.get("kind") == "BEFORE_BIND") and not self.identity["capabilities"]["stop_phases"]:
            raise HTTPException(409, "当前调试宿主不支持可选停点阶段")
        if op in ("snapshot", "next_call", "next_audio"):
            if not self.identity["capabilities"].get(op):
                raise HTTPException(409, "当前调试宿主不支持该操作，请更新后重开调试")
            if self.last.get("state") != "PAUSED":
                raise HTTPException(409, "请先暂停调试")
            within_tick = op == "next_call" or (op == "next_audio"
                and not self.identity["capabilities"]["next_audio_across_ticks"])
            if within_tick and (self.last.get("current", {}).get("kind") == "TICK_END"
                                or self.last.get("reason") == "WAIT_INPUT"):
                raise HTTPException(409, "本拍已结束，请使用下一拍")
        if command is not None:
            self.high_water = command
        try:
            reply = self.host.request(args)
            if not self.last:
                self._verify_start(reply)
        except HTTPException:
            self.finish(abort=True)
            raise
        if not reply["ok"]:
            if reply.get("state") == "STOPPED":
                self.last = {**reply, "reason": reply.get("reason") or "宿主已停止"}
                self.finish(acknowledged=True)
            raise HTTPException(409, str(reply.get("error") or "调试宿主拒绝命令")[:512])
        if op == "snapshot":
            return self._snapshot(body, reply)
        if op == "record_read":
            page = reply.get("recording_page")
            if (reply["run_id"] != args["run_id"] or not isinstance(page, dict)
                    or page.get("id") != args["recording_id"] or page.get("offset") != args["offset"]
                    or not isinstance(page.get("blocks"), list) or len(page["blocks"]) > 128):
                raise HTTPException(502, "调试宿主返回的录制页无效")
            return {"ok": True, "session_id": self.identity["session_id"], "run_id": reply["run_id"],
                    "recording_page": page}
        reply.pop("snapshot", None)
        if op == "history" and "capture_run_id" in args:
            # 旧宿主可能无声忽略额外参数；不能把当前段波形错标为上一段。
            history = reply.get("history")
            if not isinstance(history, dict) or history.get("run_id") != args["capture_run_id"]:
                raise HTTPException(409, "宿主未确认请求的录波代次")
        if op not in ("history", "status") or any(
            reply.get(k) != self.last.get(k)
            for k in ("state", "run_id", "pause_id", "watch_generation", "reason")
        ):
            self.revision += 1
        # 仅回显宿主确认的配置。watch 会在下一次 TICK_BEGIN 生效，
        # 当前样本适用的观察代次仍以原生事件中的 watch_generation 为准。
        if op == "breakpoint":
            self.confirmed[op] = ({k: args[k] for k in ("node", "phases", "port")} if "phases" in args
                                  else {k: args[k] for k in ("node", "kind", "port")} if args["kind"] else None)
        elif op == "watch":
            self.confirmed[op] = {k: args[k] for k in ("node", "port")}
        reply = {**reply, **self.confirmed}
        self.last = {k: v for k, v in reply.items() if k != "history"}
        if op == "stop" or reply["state"] == "STOPPED":
            done = self.finish(acknowledged=reply["state"] == "STOPPED", abort=True)
            if not done:
                raise HTTPException(503, "调试宿主未完整收尾")
            reply["complete"] = True
        result = {**reply, **self.identity, "state_revision": self.revision}
        # 限定回执数量。读取历史不缓存原始录波；过期重试也绝不能重新推进。
        if command is not None and op not in ("history", "status"):
            if len(self.receipts) >= 8:
                del self.receipts[next(iter(self.receipts))]
            self.receipts[command] = (body, {**result, "command_id": command})
            return self.receipts[command][1]
        return result


class DebugSessionManager:
    """服务内仅一个调试宿主。准入锁不跨构建、管道或设备等待；运行进程不复用 Bridge。"""

    def __init__(self, projects, registry, rt_sessions, lease):
        self.projects, self.registry, self.rt_sessions, self.lease = projects, registry, rt_sessions, lease
        self.lock = threading.Lock()
        self.opening = None
        self.starting_devices = 0
        self.session: _Session | None = None
        self.shutdown = False

    def running_names(self) -> list[str]:
        with self.lock:
            return [self.session.name] if self.session and self.session.host is not None else []

    def _conflict(self, name, device):
        current = self.opening or (self.session.name if self.session and self.session.host else None)
        if current and (current.casefold() == name.casefold() or device):
            raise HTTPException(409, "请先停止调试会话，再启动普通运行")

    def check_run(self, name: str) -> None:
        with self.lock:
            self._conflict(name, False)

    @contextmanager
    def starting(self, name: str, device: bool):
        with self.lock:
            self._conflict(name, device)
            if device:
                self.starting_devices += 1
        try:
            yield
        finally:
            if device:
                with self.lock:
                    self.starting_devices -= 1

    def _check_open_locked(self, name: str) -> None:
        if self.shutdown or self.session or self.opening:
            raise HTTPException(409, "请先关闭已有调试会话")
        rt = self.rt_sessions.get(name)
        if self.starting_devices or self.rt_sessions.has_device_session() or (rt and rt.running):
            raise HTTPException(409, "请先停止普通设备运行或当前工程的实时会话")

    def _project(self, name: str) -> ProjectRecord:
        try:
            return self.projects.get(name)
        except ProjectError as exc:
            raise HTTPException(exc.status_code, exc.message) from exc

    def input_options(self, name: str) -> dict:
        """只检查已保存的图，不构建、不启动宿主、不探测设备。"""
        rec = self._project(name)
        try:
            with self.lock:
                self._check_open_locked(name)
        except HTTPException as exc:
            return {source: {"reason": exc.detail} for source in _NATIVE_SOURCES}
        options = {}
        for source in ("synthetic", "host_replay", "graph"):
            try:
                plan, layout, _ = _compile(self.projects.project_root, rec.project, self.registry, 1, source)
            except HTTPException as exc:
                if exc.status_code != 400:
                    raise
                options[source] = {"reason": exc.detail}
            else:
                options[source] = ({"available": True, "kind": workspace_debug_source_kind(
                    plan.node_configs[plan.entry_nodes[0]]["component"])} if source == "graph"
                                   else {"max_capture_seconds": _capture_limit(plan, layout)})
        options["device"] = (options["synthetic"] if sys.platform == "win32"
                             else {"reason": _DEVICE_PLATFORM_REASON})
        options["original_source"] = (
            "graph" if options["graph"].get("available")
            or any(workspace_debug_source_kind(n.component) is not None
                   for n in rec.project.graph.nodes.values()) else "device"
        )
        return options

    def component_preview(self, name: str, node: str) -> dict:
        rec = self._project(name)
        with self.lock:
            self._check_open_locked(name)
        fixture = _component_fixture(rec, self.registry, node)
        _compile(self.projects.project_root, fixture, self.registry, 1, "graph")
        return {"document": project_to_dict(fixture), "project_revision": rec.revision}

    def open(self, name, owner, body, build_target, build_components, *, build_runtime_components=None) -> dict:
        _keys(body, {"source", "capture_seconds", "waveforms_only", "component_node", "project_revision"})
        waveforms_only = body.get("waveforms_only", False)
        if type(waveforms_only) is not bool:
            raise HTTPException(400, "waveforms_only 必须为布尔值")
        source = body.get("source")
        if not isinstance(source, str) or source not in _NATIVE_SOURCES:
            raise HTTPException(400, "请明确选择 graph、synthetic、device 或 host_replay")
        if source == "graph" and "capture_seconds" in body:
            raise HTTPException(400, "原输入调试不使用外部录波时长")
        component_node = body.get("component_node")
        if "component_node" in body:
            if not isinstance(component_node, str) or not component_node or source != "graph":
                raise HTTPException(400, "单组件调试必须指定节点并使用夹具中的正弦源")
        elif "project_revision" in body:
            raise HTTPException(400, "单组件调试版本必须与节点一起指定")
        if sys.platform != "win32" and source == "device":
            raise HTTPException(400, _DEVICE_PLATFORM_REASON)
        seconds = _integer(body.get("capture_seconds", 10), "capture_seconds", 1, 10)
        with self.lock:
            self._check_open_locked(name)
            self.opening = name
        host = session = None
        try:
            rec = self._project(name)
            if component_node is not None and body.get("project_revision") != rec.revision:
                raise HTTPException(409, "已保存工程已变化，请重新打开单组件调试")
            project = (_component_fixture(rec, self.registry, component_node) if component_node is not None else rec.project)
            root = self.projects.project_root
            plan, layout, paths = _compile(root, project, self.registry, seconds, source)
            exe = "orpheus_debug_host" + (".exe" if sys.platform == "win32" else "")
            if build_runtime_components is not None:
                binary = build_runtime_components(rec, plan, "orpheus_debug_host", exe)
            else:
                binary = build_target("orpheus_debug_host", exe)
                build_components(rec, plan)
            if not self.lease.owns(owner):
                raise HTTPException(409, "构建期间调试租约失效")
            # 构建不持工程锁，若其间另存了工程或改了依赖，不把旧图交给新构建。
            try:
                unchanged = rec.current_dependency_versions() == rec.dependency_versions
            except OSError:
                unchanged = False
            if not unchanged:
                raise HTTPException(409, "构建期间工程或依赖已更改，请重新加载后打开调试")
            host_source = native_source(plan) if source == "graph" else _NATIVE_SOURCES[source]
            host = _Host(binary, root / "build" / "components", plan, host_source, seconds, waveforms_only)
            session = _Session(owner, rec, plan, source, seconds, host, layout, paths, component_node)
            status = session.execute({"op": "status"})
            if component_node is not None:
                status = session.execute({"op": "breakpoint", "node": "component_under_test", "kind": "PUBLISH"})
            with self.lock:
                if self.shutdown or not self.lease.owns(owner):
                    raise HTTPException(409, "调试启动已取消")
                self.session = session
            threading.Thread(target=self._watch, args=(session,), name="debug-lease", daemon=True).start()
            return status
        except Exception:
            if session is not None:
                self._retire(session)
            elif host is not None:
                host.dispose(graceful=False)
            raise
        finally:
            with self.lock:
                self.opening = None

    def _watch(self, session: _Session) -> None:
        # 即使用户仍在编辑，调试窗口意外失联也不得使采集一直持续。
        while not session.released.wait(1.0):
            with session.lock:
                expired = (not self.lease.owns(session.owner)
                           or time.monotonic() - session.last_seen >= LEASE_SECONDS)
                if not expired and session.host and session.host.proc.poll() is not None:
                    session.finish(abort=True)
            if expired:
                self._retire(session)
                return

    def _retire(self, session: _Session) -> bool:
        with session.lock:
            session.released.set()
            complete = session.finish()
        with self.lock:
            if self.session is session:
                self.session = None
        return complete

    def dispatch(self, name: str, owner: str, body: dict, *, close=False) -> dict:
        with self.lock:
            session = self.session
        closed = {"ok": True, "session_id": None, "state": "closed"}
        if not session or session.name != name:
            if close or body.get("op") == "status":
                return closed
            raise HTTPException(409, "此工程没有活动调试会话")
        if owner != session.owner or not self.lease.owns(owner):
            raise HTTPException(409, "不是当前调试租约持有人")
        if close:
            _keys(body, {"session_id"})
        if body.get("op") != "status" or "session_id" in body:
            if body.get("session_id") != session.identity["session_id"]:
                raise HTTPException(409, "调试会话已变化，请重新读取状态")
        if close:
            return {**closed, "complete": self._retire(session)}
        with session.lock:
            if session.released.is_set() or not self.lease.owns(owner):
                raise HTTPException(409, "调试租约已结束")
            result = session.execute(body)
            if not self.lease.owns(owner):
                raise HTTPException(409, "读取期间调试租约已结束")
            session.last_seen = time.monotonic()
            return result

    def stop_all(self) -> None:
        with self.lock:
            self.shutdown = True
            session = self.session
        if session:
            self._retire(session)
