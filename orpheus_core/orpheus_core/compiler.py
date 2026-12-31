"""Graph compiler: parse, type-check, derive signatures, schedule."""

from __future__ import annotations

import math
import re
import copy
from dataclasses import dataclass, field, replace
from fractions import Fraction
from pathlib import Path
from typing import Any, Callable, Literal

from orpheus_core.project import Connection, ControlConnection, Graph, Node, PortRef, Project, Task
from orpheus_core.registry import ComponentInfo, Registry
from orpheus_core.component_definition import ComponentDefinitionError, encode_array_initializer, validate_host_bindings
from orpheus_core.parameter_catalog import component_data_points, id_form_of, id_kind_of, id_value
from orpheus_core.bridge.identity import build_identity
from orpheus_core.port_metadata import (PORT_METADATA, effective_logical_type,
                                       physical_payload_count, resolve_port_metadata, validate_payload_shape)
from orpheus_core.placeholder import COMPONENT_ID as PLACEHOLDER_ID, placeholder_ports, validate_routes

Backend = Literal["dynamic", "generated"]

# 可作为控制连接目标的 update_policy（restart_required/transactional 不允许运行期被驱动）
_BINDABLE_POLICIES = {"immediate", "smoothed", "block_boundary"}
# control_source 参数必须可读：显式 readback，或 kind 为 probe/state
_CONTROL_SOURCE_KINDS = {"probe", "state"}


class CompileError(Exception):
    pass


class NodeSignatureError(CompileError):
    def __init__(self, node_id: str, message: str):
        super().__init__(message)
        self.node_id = node_id


@dataclass
class ResolvedPort:
    node_id: str
    port_id: str
    direction: str
    type: str
    sample_format: str
    channels: int
    sample_rate: Fraction
    block_size: int
    block_size_explicit: bool = False
    timing: str = "sync"
    layout: str | None = None
    frame_size: int | None = None
    semantic: str | None = None
    shape: tuple[int, ...] | None = None
    unit: str | None = None
    logical_type: str | None = None
    logical_layout: str | None = None
    axes: tuple[str, ...] | None = None


def port_signature_to_dict(port: ResolvedPort) -> dict[str, Any]:
    return {
        "direction": port.direction,
        "type": port.type,
        "sample_format": port.sample_format,
        "channels": port.channels,
        "frames": port.block_size,
        "sample_rate": float(port.sample_rate),
        **({"timing": port.timing} if port.timing != "sync" else {}),
        **({"semantic": port.semantic, "shape": list(port.shape)} if port.semantic is not None else {}),
        **({"unit": port.unit} if port.unit is not None else {}),
        **({"logical_type": port.logical_type} if port.logical_type is not None else {}),
        **({"logical_layout": port.logical_layout} if port.logical_layout is not None else {}),
        **({"axes": list(port.axes)} if port.axes is not None else {}),
    }


def _input_buffer_frames(
    source_frames: int, *, merge_frames: int | None = None, task_frames: int | None = None,
) -> int:
    """输入签名与 Buffer 分配共用交付长度，桥接后按消费者视角取值。"""
    if task_frames is not None:
        return task_frames
    return merge_frames if merge_frames is not None else source_frames


def _connection_differences(
    source: ResolvedPort, target: ResolvedPort, input_frames: int | None = None,
) -> list[dict[str, Any]]:
    source_ref = f"{source.node_id}:{source.port_id}"
    target_ref = f"{target.node_id}:{target.port_id}"
    fields = [
        ("type", source.type, target.type, "type mismatch"),
        ("sample_format", source.sample_format, target.sample_format, "format mismatch"),
        ("channels", source.channels, target.channels, "channels mismatch"),
    ]
    if source.type == target.type and source.type in ("bulk", "audio"):
        left_type = effective_logical_type(source.logical_type, source.semantic, source.sample_format)
        right_type = effective_logical_type(target.logical_type, target.semantic, target.sample_format)
        label = source.type.upper()
        if left_type is not None and right_type is not None:
            fields.append(("logical_type", left_type, right_type, f"{label} logical_type mismatch"))
            fields.append(("logical_layout", source.logical_layout, target.logical_layout,
                           f"{label} logical_layout mismatch"))
        for key in ("semantic", "shape", "unit"):
            left, right = getattr(source, key), getattr(target, key)
            if left is not None and right is not None:
                fields.append((key, left, right, f"{label} {key} mismatch"))
    if source.type == target.type == "audio":
        fields.append(("sample_rate", source.sample_rate, target.sample_rate, "sample rate mismatch"))
    if input_frames is not None and source.type == target.type:
        fields.append(("frames", input_frames, target.block_size,
                       "block size mismatch" if source.type == "audio" else "数据形状不匹配"))
        if source.type != "audio":
            fields.extend([
                ("layout", source.layout, target.layout, "数据布局/帧结构不匹配"),
                ("frame_size", source.frame_size, target.frame_size, "数据布局/帧结构不匹配"),
            ])
    return [
        {
            "field": name,
            "source": float(left) if isinstance(left, Fraction) else left,
            "target": float(right) if isinstance(right, Fraction) else right,
            "message": f"{label}: {source_ref} ({left}) -> {target_ref} ({right})",
        }
        for name, left, right, label in fields if left != right
    ]


@dataclass
class ExecutionPlan:
    abi_version: int
    sample_rate: int
    block_size: int
    task_id: str
    flow_mode: str = "dataflow"
    tasks: list[dict[str, Any]] = field(default_factory=list)
    buffer_size: int = 0
    nodes: list[str] = field(default_factory=list)
    execution_order: list[str] = field(default_factory=list)
    call_graph: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    entry_nodes: list[str] = field(default_factory=list)
    task_release_targets: list[dict[str, Any]] = field(default_factory=list)
    task_release_routes: list[dict[str, Any]] = field(default_factory=list)
    model_releases: list[dict[str, Any]] = field(default_factory=list)
    model_port_sources: dict[str, list[str]] = field(default_factory=dict)
    node_configs: dict[str, dict[str, Any]] = field(default_factory=dict)
    backend: Backend | None = None
    implementations: dict[str, dict[str, Any]] = field(default_factory=dict)
    buffers: dict[str, dict[str, Any]] = field(default_factory=dict)
    connections: list[dict[str, str]] = field(default_factory=list)
    graph_parameter_slots: list[dict[str, Any]] = field(default_factory=list)
    # Editor/session namespace only, not additional native registrations.
    parameter_aliases: list[dict[str, Any]] = field(default_factory=list)
    duration_frames: int = 0   # 离线宿主运行时长提示（纯时钟图按扫频 duration_s 推导；0=宿主默认）
    declarations: list[dict[str, Any]] = field(default_factory=list)  # 声明式平台节点（execution.none）
    bridges: list[dict[str, Any]] = field(default_factory=list)  # 外部访问桥（不参与音频执行）
    modules: list[dict[str, Any]] = field(default_factory=list)  # 模块内存布局（ID 寻址：模块 id + 槽）
    id_map: list[dict[str, Any]] = field(default_factory=list)   # 数据点 ID 表（动态/生成两路共用）
    target: str = ""             # 平台解析选定的目标平台（win/dsp/...；空=未解析）
    # 控制链路：编译期校验通过的参数驱动关系（运行时块边界两相快照投递）
    control_links: list[dict[str, Any]] = field(default_factory=list)
    ignored_nodes: list[str] = field(default_factory=list)  # debug_mode 裁剪但仍保留在工程中的节点
    # 节拍分析：宿主按 tick 推进 Task 入口，内部组件只沿直接调用边执行。
    schedule: dict[str, Any] | None = None
    resources: dict[str, Any] = field(default_factory=dict)
    bridge_identity: dict[str, int] = field(default_factory=dict)
    clock_domains: list[dict[str, Any]] = field(default_factory=list)
    trigger_groups: list[dict[str, Any]] = field(default_factory=list)
    sport_bindings: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _resolve_atom(expr: Any, node: Node, task: Task) -> Any:
    if isinstance(expr, str) and expr.startswith("param:"):
        param_id = expr[6:]
        return node.params.get(param_id)
    if expr == "task:sample_rate":
        return task.sample_rate
    if expr == "task:block_size":
        return task.block_size
    # 输入签名表达式在速率/块长传播时解析，初次解析先使用Task默认值。
    if isinstance(expr, str) and expr.startswith("in:"):
        return None
    return expr


def _resolve_value(expr: Any, node: Node, task: Task, *, exact: bool = False) -> Any:
    """Resolve a manifest expression against node params and task context.

    Supports integer arithmetic chains over atoms, e.g.
    ``task:block_size*param:factor`` or ``task:sample_rate/param:factor``.
    """
    if isinstance(expr, str) and ("*" in expr or "/" in expr):
        tokens = [t.strip() for t in re.split(r"([*/])", expr)]
        result = _resolve_atom(tokens[0], node, task)
        i = 1
        while i < len(tokens) - 1:
            op = tokens[i]
            operand = _resolve_atom(tokens[i + 1], node, task)
            if result is None or operand is None:
                return None
            if op == "*":
                result = Fraction(result) * Fraction(operand) if exact else int(result) * int(operand)
            else:
                if int(operand) == 0:
                    raise NodeSignatureError(node.id, f"division by zero in expression {expr!r} (node {node.id})")
                result = Fraction(result) / Fraction(operand) if exact else int(result) // int(operand)
            i += 2
        return result
    return _resolve_atom(expr, node, task)


def _expand_port_manifests(
    node: Node, comp: ComponentInfo, task: Task
) -> list[dict[str, Any]]:
    """Expand a component's port manifests for a node.

    A port entry may declare ``count: <expr>`` (e.g. ``param:channels``) to be
    replicated N times with concrete ids ``<id>0..<id>N-1`` (variable pins,
    e.g. deinterleave outputs).
    """
    expanded: list[dict[str, Any]] = []
    if node.component == PLACEHOLDER_ID or comp.manifest.get("dynamic_interface"):
        try:
            ports = placeholder_ports(node.params)
            validate_routes(node.params, ports)
            return ports
        except ValueError as exc:
            raise CompileError(f"节点 {node.id}：{exc}") from exc
    for pm in comp.manifest.get("ports", []):
        count_expr = pm.get("count")
        if count_expr is None:
            expanded.append(pm)
            continue
        parameter = next((p for p in comp.manifest.get("parameters", [])
                          if count_expr == f"param:{p['id']}"), None)
        count = _resolve_value(count_expr, node, task)
        if (count is None and parameter is not None
                and ("interfaces" not in comp.manifest or parameter["id"] not in node.params)):
            count = parameter.get("default")
        if "interfaces" in comp.manifest:
            if isinstance(count, bool) or not isinstance(count, int):
                raise CompileError(f"节点 {node.id} 端口 {pm['id']} 数量必须是整数，实际为 {count!r}")
            if parameter is not None:
                minimum, maximum = parameter["range"]
                if not minimum <= count <= maximum:
                    raise CompileError(
                        f"节点 {node.id} 端口 {pm['id']} 数量 {count} 超出范围 [{minimum}, {maximum}]")
        try:
            count = int(count)
        except (TypeError, ValueError) as exc:
            raise CompileError(
                f"cannot resolve port count for {node.id}:{pm['id']} ({count_expr!r})"
            ) from exc
        if count == 0 and pm.get("optional") is True:
            continue
        if count < 1:
            raise CompileError(f"invalid port count {count} for {node.id}:{pm['id']}")
        for i in range(count):
            replica = {k: v for k, v in pm.items() if k != "count"}
            replica["id"] = f"{pm['id']}{i}"
            if "drive_port_no" in replica:
                replica["drive_port_no"] += i
            expanded.append(replica)
    if "interfaces" in comp.manifest:
        identifiers = [port["id"] for port in expanded]
        if len(identifiers) != len(set(identifiers)):
            raise CompileError(f"节点 {node.id} 展开后的接口名称重复")
    return expanded


def _resolve_port_signature(
    node: Node,
    comp: ComponentInfo,
    port_manifest: dict[str, Any],
    task: Task,
) -> ResolvedPort:
    direction = port_manifest["direction"]
    port_type = port_manifest.get("type", "audio")
    sample_format = port_manifest.get("sample_format", "f32")
    timing = port_manifest.get("timing", "sync")
    if timing not in ("sync", "latest"):
        raise CompileError(f"节点 {node.id} 端口 {port_manifest['id']}：未知输入时序 {timing}")
    if timing == "latest" and (direction != "input" or port_type not in ("bulk", "control", "debug")
                               or port_manifest.get("process")):
        raise CompileError(f"节点 {node.id}：latest 仅适用于非音频输入端口")
    if port_type != "audio" and sample_format not in ("f32", "i32"):
        raise CompileError(f"节点 {node.id}：非音频数据端口当前仅支持 f32/i32，实际为 {sample_format}")

    channels_expr = port_manifest.get("channels", task.block_size if port_type == "audio" else 1)
    channels = _resolve_value(channels_expr, node, task)
    if channels is None:
        # 尝试从参数默认值读取
        param_id = port_manifest.get("channels_param")
        if param_id:
            for p in comp.manifest.get("parameters", []):
                if p["id"] == param_id:
                    channels = p.get("default")
                    break
    if channels is None:
        raise CompileError(f"cannot resolve channels for {node.id}:{port_manifest['id']}")

    sample_rate_expr = (
        port_manifest.get("sample_rate", "task:sample_rate")
        if port_type in ("audio", "bulk") else "task:sample_rate"
    )
    sample_rate = _resolve_value(sample_rate_expr, node, task, exact=True)
    if sample_rate is None:
        sample_rate = task.sample_rate

    block_size_expr = port_manifest.get(
        "block_size", "task:block_size" if port_type in ("audio", "trigger") else 1)
    block_size = _resolve_value(block_size_expr, node, task, exact=True)
    block_size_explicit = port_manifest.get("block_size") is not None
    if block_size is None:
        block_size = task.block_size
    if Fraction(block_size).denominator != 1:
        raise NodeSignatureError(node.id, f"节点 {node.id} 端口 {port_manifest['id']}：载荷块长必须为正整数，比例不得截断")
    if int(channels) <= 0 or int(block_size) <= 0:
        raise NodeSignatureError(node.id, f"节点 {node.id} 端口 {port_manifest['id']}：通道数与数据长度必须为正整数")

    try:
        metadata = resolve_port_metadata(port_manifest,
            lambda value: _resolve_value(value, node, task, exact=True), None)
    except ValueError as exc:
        raise NodeSignatureError(node.id, f"节点 {node.id} 端口 {port_manifest['id']}：{exc}") from exc
    return ResolvedPort(
        node_id=node.id,
        port_id=port_manifest["id"],
        direction=direction,
        type=port_type,
        sample_format=sample_format,
        channels=int(channels),
        sample_rate=Fraction(sample_rate),
        block_size=int(block_size),
        block_size_explicit=block_size_explicit,
        timing=timing,
        layout=port_manifest.get("layout"),
        semantic=metadata.get("semantic"),
        shape=tuple(metadata["shape"]) if "shape" in metadata else None,
        unit=metadata.get("unit"),
        logical_type=metadata.get("logical_type"),
        logical_layout=metadata.get("logical_layout"),
        axes=tuple(metadata["axes"]) if "axes" in metadata else None,
    )


class GraphCompiler:
    def __init__(self, registry: Registry):
        self.registry = registry

    def _resolve_source_rate(self, project: Project, task: Task) -> Task:
        """Adopt a clock source's sample_rate as the graph rate when declared.

        block_size stays project-global (it is a graph scheduling quantum, not a
        clock property). 任何声明 clock_source 的组件（设备输入、信号发生器、
        扫频发生器）带有 sample_rate 参数时，该值成为图的编译期采样率；
        多个时钟源必须一致。设备原生的采样率校验在实时宿主（rt_host）完成。
        """
        rates: set[int] = set()
        for node in project.graph.nodes.values():
            if node.task != task.id:
                continue
            info = self.registry.get(node.component)
            if info is None or not info.manifest.get("clock_source"):
                continue
            raw = node.params.get("sample_rate")
            if raw is None or raw == 0 or str(raw).strip() == "":
                continue
            try:
                rates.add(int(raw))
            except (TypeError, ValueError) as exc:
                raise CompileError(
                    f"invalid sample_rate {raw!r} on node {node.id}"
                ) from exc
        domain = project.clock_domains.get(task.clock_domain) if task.clock_domain else None
        if domain is not None:
            rates.add(domain.sample_rate)
        if len(rates) > 1:
            raise CompileError(
                f"clock sources disagree on sample_rate in Task {task.id}: {sorted(rates)}"
            )
        if len(rates) == 1:
            return replace(task, sample_rate=next(iter(rates)))
        return task

    def _validate_external_contract(self, project: Project, graph: Graph) -> list[dict[str, Any]]:
        for task in project.tasks.values():
            if task.clock_domain:
                domain = project.clock_domains.get(task.clock_domain)
                if domain is None:
                    raise CompileError(f"Task {task.id} 引用不存在的 clock_domain: {task.clock_domain}")
                if task.sample_rate != domain.sample_rate:
                    raise CompileError(
                        f"Task {task.id} 采样率 {task.sample_rate} 与 clock_domain "
                        f"{domain.id} 的 {domain.sample_rate} 不一致"
                    )
            if task.trigger_group:
                trigger = project.trigger_groups.get(task.trigger_group)
                if trigger is None:
                    raise CompileError(
                        f"Task {task.id} 引用不存在的 trigger_group: {task.trigger_group}"
                    )
                if task.clock_domain and trigger.clock_domain != task.clock_domain:
                    raise CompileError(
                        f"Task {task.id} 与 trigger_group {trigger.id} 的 clock_domain 不一致"
                    )

        for trigger in project.trigger_groups.values():
            if trigger.clock_domain not in project.clock_domains:
                raise CompileError(
                    f"Trigger group {trigger.id} 引用不存在的 clock_domain: {trigger.clock_domain}"
                )
            if trigger.dispatch == "master" and not trigger.members:
                raise CompileError(f"Trigger group {trigger.id} 必须声明 members")
            if trigger.dispatch == "master" and trigger.master not in trigger.members:
                raise CompileError(
                    f"Trigger group {trigger.id} 的 master 必须包含在 members 中"
                )

        output: list[dict[str, Any]] = []
        by_node: set[str] = set()
        resources: set[str] = set()
        for binding in project.sport_bindings:
            if binding.node in by_node:
                raise CompileError(f"SPORT 节点重复绑定: {binding.node}")
            by_node.add(binding.node)
            node = graph.nodes.get(binding.node)
            if node is None:
                raise CompileError(f"SPORT binding 引用不存在的节点: {binding.node}")
            if node.component not in (
                "orpheus.builtin.sport_tdm_in", "orpheus.builtin.sport_tdm_out"
            ):
                raise CompileError(f"SPORT binding 节点不是 SPORT 边界组件: {binding.node}")
            channels = int(node.params.get("channels", 0) or 0)
            mapped: set[int] = set()
            streams: list[dict[str, Any]] = []
            for stream in binding.streams:
                if stream.resource in resources:
                    raise CompileError(f"SPORT resource 重复绑定: {stream.resource}")
                resources.add(stream.resource)
                if len(stream.slots) != len(stream.channels):
                    raise CompileError(
                        f"SPORT {stream.resource} 的 slots/channels 长度不一致"
                    )
                if any(slot >= stream.slot_count for slot in stream.slots):
                    raise CompileError(f"SPORT {stream.resource} 的 slot 超出 slot_count")
                if any(channel >= channels for channel in stream.channels):
                    raise CompileError(f"SPORT {stream.resource} 的逻辑通道越界")
                overlap = mapped & set(stream.channels)
                if overlap:
                    raise CompileError(
                        f"SPORT 节点 {binding.node} 的逻辑通道重复映射: {sorted(overlap)}"
                    )
                mapped.update(stream.channels)
                streams.append({
                    "resource": stream.resource,
                    "slots": list(stream.slots),
                    "channels": list(stream.channels),
                    "slot_count": stream.slot_count,
                    "format": stream.format,
                })
            if mapped != set(range(channels)):
                missing = sorted(set(range(channels)) - mapped)
                raise CompileError(
                    f"SPORT 节点 {binding.node} 未完整映射 {channels} 个逻辑通道，缺少: {missing}"
                )
            output.append({
                "node": binding.node,
                "direction": "input" if node.component.endswith("_in") else "output",
                "task": node.task,
                "streams": streams,
            })

        sport_nodes = {
            node.id for node in graph.nodes.values()
            if node.component in (
                "orpheus.builtin.sport_tdm_in", "orpheus.builtin.sport_tdm_out"
            )
        }
        missing_bindings = sorted(sport_nodes - by_node)
        if missing_bindings:
            raise CompileError(f"SPORT 边界缺少 sport_bindings: {missing_bindings}")
        for task in project.tasks.values():
            if not task.trigger_group:
                continue
            trigger = project.trigger_groups[task.trigger_group]
            if trigger.dispatch == "caller":
                continue
            required = {
                stream["resource"]
                for binding in output
                if binding["task"] == task.id and binding["direction"] == "input"
                for stream in binding["streams"]
            }
            missing = sorted(required - set(trigger.members))
            if missing:
                raise CompileError(
                    f"Trigger group {trigger.id} 未包含 Task {task.id} 的 SPORT 输入: {missing}"
                )
        return output

    def prepare_debug_project(self, project: Project) -> tuple[Project, list[str]]:
        """复制工程并裁剪调试时不参与执行的游离节点/无时钟残留流。"""
        if not project.debug_mode:
            return project, []

        prepared = copy.deepcopy(project)
        graph = prepared.graph
        flow_connections = graph.connections + (
            prepared.drive_connections if prepared.flow_mode == "task_sequence" else []
        )
        if any(
            connection.from_ref.node_id not in graph.nodes
            or connection.to_ref.node_id not in graph.nodes
            for connection in flow_connections
        ) or any(
            connection.from_ref.node_id not in graph.nodes
            or connection.to_ref.node_id not in graph.nodes
            for connection in prepared.control_connections
        ):
            # 无效引用必须由常规校验明确报错，不能被调试裁剪静默吞掉。
            return prepared, []
        if prepared.flow_mode == "task_sequence":
            from orpheus_core.task_flow import resolve_drive_connections
            flow_connections = resolve_drive_connections(prepared, self.registry, validate_order=False)
        connected = {
            node_id
            for connection in flow_connections
            for node_id in (connection.from_ref.node_id, connection.to_ref.node_id)
        }

        parent = {node_id: node_id for node_id in connected}

        def find(node_id: str) -> str:
            while parent[node_id] != node_id:
                parent[node_id] = parent[parent[node_id]]
                node_id = parent[node_id]
            return node_id

        for connection in flow_connections:
            source_id, target_id = connection.from_ref.node_id, connection.to_ref.node_id
            source_root, target_root = find(source_id), find(target_id)
            if source_root != target_root:
                parent[source_root] = target_root

        components: dict[str, set[str]] = {}
        for node_id in connected:
            components.setdefault(find(node_id), set()).add(node_id)

        clocked_components: list[set[str]] = []
        for members in components.values():
            if any((info := self.registry.get(graph.nodes[node_id].component)) is not None
                   and info.manifest.get("clock_source") for node_id in members):
                clocked_components.append(members)

        active = set().union(*clocked_components) if clocked_components else set(connected)

        # alter 候选和当前激活节点属于同一逻辑槽位，平台解析前必须一起保留。
        changed = True
        while changed:
            changed = False
            for node in graph.nodes.values():
                group = {node.id, *node.alters}
                if active & group and not group <= active:
                    active.update(group)
                    changed = True

        # execution.none 节点是平台声明，不是音频流，即使无连线也必须保留。
        for node in graph.nodes.values():
            info = self.registry.get(node.component)
            if info and info.manifest.get("execution", {}).get("none"):
                active.add(node.id)
            if prepared.flow_mode == "task_sequence" and info and info.manifest.get("clock_source"):
                active.add(node.id)

        ignored = sorted(set(graph.nodes) - active)
        if not ignored:
            return prepared, []

        graph.nodes = {node_id: node for node_id, node in graph.nodes.items() if node_id in active}
        graph.connections = [
            connection for connection in graph.connections
            if connection.from_ref.node_id in active and connection.to_ref.node_id in active
        ]
        prepared.control_connections = [
            connection for connection in prepared.control_connections
            if connection.from_ref.node_id in active and connection.to_ref.node_id in active
        ]
        prepared.drive_connections = [
            connection for connection in prepared.drive_connections
            if connection.from_ref.node_id in active and connection.to_ref.node_id in active
        ]
        return prepared, ignored

    def _resolve_graph_ports(
        self, graph: Graph, node_task: Callable[[Node], Task],
        *, preview_inputs: dict[str, dict[str, int | Fraction]] | None = None,
    ) -> tuple[dict[str, ResolvedPort], dict[str, list[dict[str, Any]]],
               dict[str, list[Connection]]]:
        for node in graph.nodes.values():
            comp = self.registry.get(node.component)
            if comp is None:
                raise NodeSignatureError(node.id, f"组件不存在：{node.component}（节点 {node.id}）")
            node.params = {**{p['id']: p['default'] for p in comp.manifest.get('parameters', [])
                             if 'default' in p and not (
                                 comp.manifest.get("clock_source") and p["id"] == "sample_rate"
                             )}, **node.params}
        automatic_wav_rates = {
            node.id for node in graph.nodes.values()
            if node.component == "orpheus.builtin.wav_out" and node.params["sample_rate"] in (0, "0")
        }
        for node_id in automatic_wav_rates:
            node = graph.nodes[node_id]
            node.params = {**node.params, "sample_rate": str(node_task(node).sample_rate)}
        resolved_ports: dict[str, ResolvedPort] = {}
        expanded_ports: dict[str, list[dict[str, Any]]] = {}
        for node in graph.nodes.values():
            comp = self.registry.get(node.component)
            if comp is None:
                raise CompileError(f"component not found: {node.component} (node {node.id})")
            nt = node_task(node)
            port_manifests = _expand_port_manifests(node, comp, nt)
            expanded_ports[node.id] = port_manifests
            for port_manifest in port_manifests:
                if port_manifest["direction"] != "output":
                    continue
                key = f"{node.id}:{port_manifest['id']}"
                resolved_ports[key] = _resolve_port_signature(node, comp, port_manifest, nt)
        for conn in graph.connections:
            to_node = graph.nodes.get(conn.to_ref.node_id)
            if to_node is None or to_node.id not in automatic_wav_rates:
                continue
            fp = resolved_ports.get(str(conn.from_ref))
            if fp is not None and fp.sample_rate.denominator == 1:
                # 仅在编译内存中注入（compile 不持久化工程），运行时/生成路径经 plan 参数消费
                to_node.params = {**to_node.params, "sample_rate": str(int(fp.sample_rate))}

        # 1. Resolve remaining ports (inputs; variable-count expansion already done)
        for node in graph.nodes.values():
            comp = self.registry.get(node.component)
            nt = node_task(node)
            for port_manifest in expanded_ports[node.id]:
                key = f"{node.id}:{port_manifest['id']}"
                if key in resolved_ports:
                    continue
                resolved_ports[key] = _resolve_port_signature(node, comp, port_manifest, nt)

        preview_bulk_rates: dict[str, set[Fraction]] = {}
        for key, signature in (preview_inputs or {}).items():
            port = resolved_ports.get(key)
            if not port or port.direction != "input":
                continue
            if port.type == "bulk" and port.timing != "latest" and "sample_rate" in signature:
                preview_bulk_rates.setdefault(port.node_id, set()).add(Fraction(signature["sample_rate"]))
            if port.type == "audio":
                pm = next(p for p in expanded_ports[port.node_id] if p["id"] == key.split(":", 1)[1])
                if "sample_rate" in signature and "sample_rate" not in pm:
                    port = replace(port, sample_rate=Fraction(signature["sample_rate"]))
                if "block_size" in signature and not port.block_size_explicit:
                    port = replace(port, block_size=int(signature["block_size"]))
                resolved_ports[key] = port

        # 同Task默认端口跟随上游速率；显式速率约束保持不变。
        rate_inputs: dict[str, list[Connection]] = {key: [] for key in graph.nodes}
        for conn in graph.connections:
            target_port = resolved_ports.get(str(conn.to_ref))
            if conn.to_ref.node_id in rate_inputs and target_port and target_port.timing != "latest":
                rate_inputs[conn.to_ref.node_id].append(conn)
        for _ in range(len(graph.nodes) + 1):
            changed = False
            for node in graph.nodes.values():
                incoming = rate_inputs[node.id]
                if any(
                    conn.from_ref.node_id not in graph.nodes
                    or graph.nodes[conn.from_ref.node_id].task != node.task
                    for conn in incoming
                ):
                    continue
                rates = {
                    resolved_ports[str(conn.from_ref)].sample_rate
                    for conn in incoming
                    if str(conn.from_ref) in resolved_ports
                    and resolved_ports[str(conn.from_ref)].type == "audio"
                }
                if not incoming:
                    rates = preview_bulk_rates.get(node.id) or {
                        resolved_ports[f"{node.id}:{pm['id']}"].sample_rate
                        for pm in expanded_ports[node.id]
                        if pm["direction"] == "input" and pm.get("type", "audio") == "audio"
                    } or {Fraction(node_task(node).sample_rate)}
                first_source = resolved_ports.get(str(incoming[0].from_ref)) if incoming else None
                if not rates and first_source is not None:
                    rates = {first_source.sample_rate}
                if len(rates) != 1:
                    continue
                input_rate = next(iter(rates))
                if node.id in automatic_wav_rates and input_rate.denominator == 1:
                    node.params = {**node.params, "sample_rate": str(input_rate)}
                for pm in expanded_ports[node.id]:
                    key = f"{node.id}:{pm['id']}"
                    rp = resolved_ports[key]
                    expr = pm.get("sample_rate")
                    if rp.type == "trigger" or expr is None:
                        rate = input_rate
                    elif isinstance(expr, str) and "in:sample_rate" in expr:
                        rate = _resolve_value(
                            expr.replace("in:sample_rate", str(input_rate)),
                            node, node_task(node), exact=True,
                        )
                        if rate is None or rate <= 0:
                            raise NodeSignatureError(node.id, f"cannot resolve sample rate for {key}")
                    elif node.id in automatic_wav_rates:
                        rate = input_rate
                    else:
                        continue
                    if rp.sample_rate != rate:
                        resolved_ports[key] = replace(rp, sample_rate=Fraction(rate))
                        changed = True
            if not changed:
                break
        for node in graph.nodes.values():
            if node.component == "orpheus.builtin.wav_out":
                rate = resolved_ports[f"{node.id}:in"].sample_rate
                if rate.denominator != 1:
                    raise CompileError(
                        f"节点 {node.id}：WAV只支持整数采样率，不能写入 {rate} Hz；请先重采样"
                    )
            elif node.component in {
                "orpheus.builtin.device_out", "orpheus.builtin.embed_out",
                "orpheus.builtin.sport_tdm_out",
            }:
                for pm in expanded_ports[node.id]:
                    rate = resolved_ports[f"{node.id}:{pm['id']}"].sample_rate
                    if rate.denominator != 1:
                        raise CompileError(
                            f"节点 {node.id}：物理IO端点不能使用 {rate} Hz；请先重采样为整数Hz"
                        )

        return resolved_ports, expanded_ports, rate_inputs

    def _resolve_graph_blocks(
        self, graph: Graph, expanded_ports: dict[str, list[dict[str, Any]]],
        resolved_ports: dict[str, ResolvedPort], rate_inputs: dict[str, list[Connection]],
        node_task: Callable[[Node], Task], execution_order: list[str],
        *, explicit_delivery: bool = False,
        preview_inputs: dict[str, dict[str, int | Fraction]] | None = None,
    ) -> dict[str, int]:
        connected_inputs = {str(conn.to_ref) for conn in graph.connections}
        supplied_frames: dict[str, list[int]] = {}
        for key, signature in (preview_inputs or {}).items():
            port = resolved_ports.get(key)
            if port and port.direction == "input" and port.type == "audio" and "block_size" in signature:
                supplied_frames.setdefault(port.node_id, []).append(port.block_size)
        payload_audio_ports = {
            f"{node.id}:{port['id']}"
            for node in graph.nodes.values()
            if "interfaces" in self.registry.get(node.component).manifest
            for port in expanded_ports[node.id]
            if port["direction"] == "output" and port["type"] == "audio"
            and resolved_ports[f"{node.id}:{port['id']}"].block_size_explicit
        }
        def drives_quantum(conn: Connection) -> bool:
            source = resolved_ports[str(conn.from_ref)]
            target = resolved_ports[str(conn.to_ref)]
            # 同 Task 续调的普通音频入口按交付帧数处理；显式载荷入口不改变处理量子。
            return source.type == "audio" and (
                str(conn.from_ref) not in payload_audio_ports
                or (explicit_delivery and target.type == "audio" and not target.block_size_explicit
                    and graph.nodes[source.node_id].task == graph.nodes[target.node_id].task
                    and any(port["id"] == target.port_id and port.get("process")
                            for port in expanded_ports[target.node_id]))
            )

        # 数据及显式接口载荷不参与处理量子的推导。
        def _compute_in_frames(strict: bool = False) -> dict[str, int]:
            frames: dict[str, int] = {}
            processing: dict[str, int] = {}
            for node_id in execution_order:
                node = graph.nodes[node_id]
                comp = self.registry.get(node.component)
                scheduling = (comp.manifest.get("scheduling") or {}) if comp else {}
                incoming = rate_inputs[node_id]
                sizes = [
                    resolved_ports[str(conn.from_ref)].block_size
                    for conn in incoming
                    if drives_quantum(conn)
                ] + supplied_frames.get(node_id, [])
                if sizes:
                    if strict and len(set(sizes)) > 1 and not scheduling.get("merge"):
                        raise NodeSignatureError(node_id,
                            f"block size mismatch at node {node_id}: inputs differ {sizes}"
                        )
                    quantum = math.lcm(*sizes) if scheduling.get("merge") else sizes[0]
                elif incoming:
                    quantum = processing[incoming[0].from_ref.node_id]
                else:
                    quantum = node_task(node).block_size
                if scheduling.get("async_bridge"):
                    quantum = node_task(node).block_size
                frames[node_id] = quantum
                outputs = [p for p in expanded_ports[node_id] if p["direction"] == "output"]
                processing[node_id] = (
                    resolved_ports[f"{node_id}:{outputs[0]['id']}"].block_size
                    if scheduling.get("split") and outputs else quantum
                )
            return frames

        in_frames = _compute_in_frames()
        input_sources = {
            str(conn.to_ref): str(conn.from_ref) for conn in graph.connections
        }

        # 自动输入按各自连接的交付长度解析，自动输出继承节点处理量子；
        # 迭代至块长收敛，不把 Task 初始值当成已连接输入的最终签名。
        for _ in range(len(execution_order) + 1):
            changed = False
            processing_quanta: dict[str, int] = {}
            for node_id in execution_order:
                node = graph.nodes[node_id]
                nt = node_task(node)
                incoming = rate_inputs[node_id]
                sizes = [
                    resolved_ports[str(conn.from_ref)].block_size for conn in incoming
                    if drives_quantum(conn)
                ] + supplied_frames.get(node_id, [])
                comp = self.registry.get(node.component)
                scheduling = (comp.manifest.get("scheduling") or {}) if comp else {}
                node_in_frames = (
                    nt.block_size if scheduling.get("async_bridge")
                    else math.lcm(*sizes) if sizes and scheduling.get("merge")
                    else sizes[0] if sizes
                    else processing_quanta[incoming[0].from_ref.node_id] if incoming
                    else nt.block_size
                )
                payload_sizes = ([node_in_frames] if sizes and scheduling.get("merge") else sizes) or [
                    resolved_ports[str(conn.from_ref)].block_size for conn in incoming
                ]
                outputs = [p for p in expanded_ports[node_id] if p["direction"] == "output"]
                consumer_frames = nt.block_size if scheduling.get("async_bridge") else node_in_frames
                if scheduling.get("split") and outputs:
                    consumer_frames = resolved_ports[f"{node_id}:{outputs[0]['id']}"].block_size
                for pm in expanded_ports[node_id]:
                    key = f"{node_id}:{pm['id']}"
                    rp = resolved_ports[key]
                    bs_expr = pm.get("block_size")
                    if pm["direction"] == "input":
                        source_key = input_sources.get(key)
                        if source_key is None:
                            continue
                        source = resolved_ports[source_key]
                        payload_size = source.block_size
                        automatic_frames = _input_buffer_frames(
                            payload_size,
                            merge_frames=node_in_frames if scheduling.get("merge") else None,
                            task_frames=consumer_frames
                            if node_task(graph.nodes[source.node_id]).id != nt.id else None,
                        )
                        if rp.type == "audio" and not rp.block_size_explicit and source_key in payload_audio_ports:
                            automatic_frames = consumer_frames
                    else:
                        if (isinstance(bs_expr, str) and "in:block_size" in bs_expr
                                and len(set(payload_sizes)) > 1):
                            raise NodeSignatureError(node_id,
                                f"节点 {node_id}：输入数据长度 {payload_sizes} 不一致，"
                                "无法唯一确定输出 in:block_size；请显式声明输出长度"
                            )
                        payload_size = payload_sizes[0] if payload_sizes else node_in_frames
                        automatic_frames = node_in_frames
                    if isinstance(bs_expr, str) and "in:block_size" in bs_expr:
                        resolved_bs = (
                            payload_size if bs_expr == "in:block_size" else _resolve_value(
                                bs_expr.replace("in:block_size", str(payload_size)), node, nt,
                                exact=True)
                        )
                        if (resolved_bs is None or resolved_bs <= 0
                                or Fraction(resolved_bs).denominator != 1):
                            raise NodeSignatureError(node_id,
                                f"节点 {node_id}：端口块长必须为正整数（{bs_expr}，输入{payload_size}帧）；"
                                "请先用downrate积累到转换比例所需的完整批次"
                            )
                        if resolved_bs is not None and int(resolved_bs) != rp.block_size:
                            resolved_ports[key] = replace(rp, block_size=int(resolved_bs))
                            changed = True
                    elif rp.block_size_explicit or rp.type != "audio":
                        continue
                    elif rp.block_size != automatic_frames:
                        resolved_ports[key] = replace(rp, block_size=automatic_frames)
                        changed = True
                processing_quanta[node_id] = (
                    resolved_ports[f"{node_id}:{outputs[0]['id']}"].block_size
                    if scheduling.get("split") and outputs else node_in_frames
                )
            if not changed:
                break
            in_frames = _compute_in_frames()

        # Converged: validate that no node merges two different block sizes.
        in_frames = _compute_in_frames(strict=True)

        for node_id in execution_order:
            node = graph.nodes[node_id]
            for pm in expanded_ports[node_id]:
                key = f"{node_id}:{pm['id']}"
                port = resolved_ports[key]
                if port.shape is not None:
                    try:
                        validate_payload_shape(port.type, port.shape, port.logical_type,
                                               physical_payload_count(port.type, port.channels, port.block_size, port.logical_layout),
                                               port.logical_layout, channels=port.channels, frames=port.block_size)
                    except ValueError as exc:
                        raise NodeSignatureError(node_id, f"{key}: {exc}") from exc
                if ("layout" in pm or "frame_size" in pm) and port.type == "audio":
                    raise CompileError(f"节点 {node_id}：layout/frame_size 仅用于非音频数据端口")
                if "frame_size" not in pm:
                    continue
                if pm["direction"] == "input" and key not in connected_inputs and key not in (preview_inputs or {}):
                    continue
                size_expr = pm["frame_size"]
                value = _resolve_value(size_expr, node, node_task(node), exact=True)
                if value is None and isinstance(size_expr, str) and size_expr.startswith("param:"):
                    comp = self.registry.get(node.component)
                    value = next((p.get("default") for p in comp.manifest.get("parameters", [])
                                  if p["id"] == size_expr[6:]), None)
                try:
                    size = Fraction(value)
                except (TypeError, ValueError, ZeroDivisionError) as exc:
                    raise CompileError(
                        f"节点 {node_id} 端口 {pm['id']}：无法求值帧结构 {pm['frame_size']}"
                    ) from exc
                if size == 0:
                    size = port.block_size
                if (size <= 0 or size.denominator != 1
                        or port.block_size % int(size)):
                    raise CompileError(
                        f"节点 {node_id} 端口 {pm['id']}：帧结构 {size} 必须为整除"
                        f"数据长度 {port.block_size} 的正整数"
                    )
                if port.logical_layout == "halfcomplex" and int(size) != 2 * (port.shape[1] - 1):
                    raise CompileError(f"{key}: halfcomplex frame_size differs from logical bin axis")
                resolved_ports[key] = replace(port, frame_size=int(size))

        return in_frames

    def _validate_interface_bindings(
        self, project: Project, ports: dict[str, ResolvedPort], expanded: dict[str, list[dict[str, Any]]],
        node_task: Callable[[Node], Task], diagnostics: list[dict[str, Any]] | None = None,
    ) -> None:
        for binding in project.interface_bindings:
            endpoint = binding["endpoint"]
            if endpoint.split(":")[0] not in project.graph.nodes:
                continue
            try:
                self._validate_interface_binding(binding, ports, expanded, node_task)
            except CompileError as exc:
                if diagnostics is None or endpoint not in ports:
                    raise
                diagnostics.append({"origin": binding["origin"], "endpoint": endpoint, "message": str(exc)})

    def _validate_interface_binding(
        self, binding: dict[str, Any], ports: dict[str, ResolvedPort], expanded: dict[str, list[dict[str, Any]]],
        node_task: Callable[[Node], Task],
    ) -> None:
        endpoint = binding["endpoint"]
        port = ports.get(endpoint)
        if port is None:
            origin = binding["origin"]
            raise NodeSignatureError(origin.split(":")[0], f"接口 {origin} 引用不存在的端口 {endpoint}")
        declared = {"direction": binding["direction"], **binding["signature"]}
        actual = port_signature_to_dict(port)
        actual["sample_rate"] = port.sample_rate
        leaf = next(item for item in expanded[port.node_id] if item["id"] == port.port_id)
        actual.update(layout=port.layout, frame_size=port.frame_size, timing=port.timing,
                      process=leaf.get("process", False), drive_port_no=leaf.get("drive_port_no"))
        for key, expression in declared.items():
            if key in PORT_METADATA:
                continue
            key = {"format": "sample_format", "block_size": "frames"}.get(key, key)
            expected = _resolve_value(expression, binding["node"], node_task(binding["node"]), exact=True)
            if key in {"channels", "frames", "sample_rate"}:
                try:
                    expected = Fraction(expected)
                except (TypeError, ValueError, ZeroDivisionError) as exc:
                    raise CompileError(
                        f"接口 {binding['origin']} 的 {key} 无法求值：{expression!r}"
                    ) from exc
            if expected != actual[key]:
                raise CompileError(
                    f"接口 {binding['origin']} 的 {key} 声明 {expected} 与引用 "
                    f"{endpoint} 的实际值 {actual[key]} 不一致"
                )

        try:
            metadata = resolve_port_metadata({**declared, "type": port.type, "sample_format": port.sample_format,
                                              **({"layout": port.layout} if port.layout else {})},
                lambda value: _resolve_value(value, binding["node"], node_task(binding["node"]), exact=True),
                physical_payload_count(port.type, port.channels, port.block_size, declared.get("logical_layout")),
                channels=port.channels, frames=port.block_size)
        except ValueError as exc:
            raise CompileError(f"接口 {binding['origin']}：{exc}") from exc
        # A public contract may describe an untyped leaf, never override its declared meaning.
        declared_type = effective_logical_type(metadata.get("logical_type"), metadata.get("semantic"), port.sample_format)
        leaf_type = effective_logical_type(port.logical_type, port.semantic, port.sample_format)
        if declared_type is not None and leaf_type is not None and declared_type != leaf_type:
            raise CompileError(f"{binding['origin']}: {port.type.upper()} logical_type mismatch: "
                               f"{declared_type} != {endpoint} {leaf_type}")
        if declared_type is not None and leaf_type is not None and metadata.get("logical_layout") != port.logical_layout:
            raise CompileError(f"{binding['origin']}: {port.type.upper()} logical_layout mismatch")
        updates = {}
        for key, value in metadata.items():
            value = tuple(value) if key in ("shape", "axes") else value
            current = getattr(port, key)
            if key == "axes" and current is not None:
                continue  # descriptive axis names are not wiring compatibility rules
            if current is not None and current != value:
                raise CompileError(f"接口 {binding['origin']} 的 {port.type.upper()} {key} 声明 {value} 与实现 "
                                   f"{endpoint} 的实际值 {current} 不一致")
            updates[key] = value
        if updates:
            ports[endpoint] = replace(port, **updates)

    def _connection_diagnostics(
        self, graph: Graph, expanded: dict[str, list[dict[str, Any]]],
        ports: dict[str, ResolvedPort], node_task: Callable[[Node], Task],
        in_frames: dict[str, int],
    ) -> list[dict[str, Any]]:
        results = []
        for connection in graph.connections:
            source = ports[str(connection.from_ref)]
            target = ports[str(connection.to_ref)]
            node = graph.nodes[target.node_id]
            task = node_task(node)
            scheduling = self.registry.get(node.component).manifest.get("scheduling") or {}
            consumer_frames = task.block_size if scheduling.get("async_bridge") else in_frames[node.id]
            outputs = [port for port in expanded[node.id] if port["direction"] == "output"]
            if scheduling.get("split") and outputs:
                consumer_frames = ports[f"{node.id}:{outputs[0]['id']}"].block_size
            delivered = _input_buffer_frames(
                source.block_size,
                merge_frames=in_frames[node.id] if scheduling.get("merge") else None,
                task_frames=consumer_frames
                if node_task(graph.nodes[source.node_id]).id != task.id else None,
            )
            differences = _connection_differences(source, target, delivered)
            results.append({
                "from": str(connection.from_ref), "to": str(connection.to_ref),
                "status": "mismatch" if differences else "matched",
                "differences": differences,
                "message": "\n".join(item["message"] for item in differences),
            })
        return results

    def _validate_parameter_bindings(self, project: Project, node_task: Callable[[Node], Task]) -> None:
        for binding in project.parameter_bindings:
            target = PortRef.parse(binding["endpoint"])
            node = project.graph.nodes.get(target.node_id)
            if node is None:
                continue
            component = self.registry.get(node.component)
            if component is None:
                raise CompileError(f"节点 {node.id} 引用不存在的组件 {node.component}")
            leaf = next((p for p in component.manifest.get("parameters", []) if p["id"] == target.port_id), None)
            origin = binding["origin"]
            if leaf is None:
                raise CompileError(f"接口 {origin} 引用不存在的参数 {target}")
            contract = binding["contract"]
            for key, expected in contract.items():
                if key == "shape":
                    public_node = binding["node"]
                    expected = [_resolve_value(dim, public_node, node_task(public_node), exact=True)
                                for dim in expected]
                    actual = self._resolve_param_shape(leaf, node, component, node_task(node))
                else:
                    actual = leaf.get(key, "immediate" if key == "update_policy" else "float")
                if expected != actual:
                    raise CompileError(
                        f"接口 {origin} 的 {key} 声明 {expected} 与引用 {target} 的实际值 {actual} 不一致"
                    )

    def resolve_port_signatures(
        self, project: Project, *, diagnostics: list[dict[str, Any]] | None = None,
        connection_diagnostics: list[dict[str, Any]] | None = None,
        preview_inputs: dict[str, dict[str, int | Fraction]] | None = None,
    ) -> tuple[dict[str, dict[str, Any]], dict[str, list[dict[str, Any]]]]:
        """只推导接口；无需时钟连通或可执行计划，复用编译阶段的全部签名规则。"""
        project = copy.deepcopy(project)
        default = project.get_default_task()
        tasks = {task.id: self._resolve_source_rate(project, task)
                 for task in (list(project.tasks.values()) or [default])}

        def node_task(node: Node) -> Task:
            if node.task not in tasks:
                raise NodeSignatureError(node.id, f"节点 {node.id} 引用不存在的 Task {node.task}")
            return tasks[node.task]

        ports, expanded, incoming = self._resolve_graph_ports(project.graph, node_task, preview_inputs=preview_inputs)
        for connection in project.graph.connections:
            for ref in (connection.from_ref, connection.to_ref):
                if str(ref) not in ports:
                    raise NodeSignatureError(ref.node_id, f"连接引用不存在的端口 {ref}")
        dependencies = Graph(nodes=project.graph.nodes, connections=[
            connection for connection in project.graph.connections
            if ports[str(connection.to_ref)].timing != "latest"
        ])
        order = self._topological_sort(dependencies)
        in_frames = self._resolve_graph_blocks(
            project.graph, expanded, ports, incoming, node_task, order,
            explicit_delivery=project.flow_mode == "task_sequence",
            preview_inputs=preview_inputs,
        )
        self._validate_interface_bindings(project, ports, expanded, node_task, diagnostics)
        if connection_diagnostics is not None:
            connection_diagnostics.extend(
                self._connection_diagnostics(project.graph, expanded, ports, node_task, in_frames))
        return {key: port_signature_to_dict(port) for key, port in ports.items()}, expanded

    def compile(self, project: Project, target: str | None = None, *,
                backend: Backend | None = None, allow_test_fixtures: bool = False,
                host_replay: bool = False) -> ExecutionPlan:
        from .compile_macros import prepare_compile_graph
        project = prepare_compile_graph(project)
        local_slots = project.extra.get("graph_parameter_slots", {})
        if not isinstance(local_slots, dict):
            raise CompileError("graph_parameter_slots 必须是端口到字面量的映射")
        if local_slots and (backend not in ("dynamic", "generated") or project.flow_mode != "task_sequence"):
            raise CompileError("图参数槽需要显式 Task，并指定 dynamic 或 generated 后端")
        if project.flow_mode not in ("dataflow", "task_sequence"):
            raise CompileError(f"未知流程模式：{project.flow_mode}")
        for node in project.graph.nodes.values():
            if node.component in ("orpheus.builtin.task_source", "orpheus.builtin.buffer_source") and project.flow_mode != "task_sequence":
                raise CompileError("驱动源需要显式启用 flow_mode: task_sequence")
            if node.component == "orpheus.builtin.same_tick_mux" and project.flow_mode != "task_sequence":
                raise CompileError("多路同拍音频切换器需要显式启用 flow_mode: task_sequence")
            comp = self.registry.get(node.component)
            if (comp and comp.manifest.get("test_fixture")
                    and (not allow_test_fixtures or backend == "generated")):
                raise CompileError(f"节点 {node.id} 使用测试夹具 {node.component}，仅可用于调试或测试，不能正式运行或生成代码")
            if comp is None or comp.package_type != "placeholder":
                continue
            blockers = comp.manifest.get("blockers", []) or []
            details = "; ".join(
                f"{item.get('gate', 'unknown')}:{item.get('reason', item.get('id', 'unknown'))}"
                for item in blockers
            ) or "未声明 blocker"
            raise CompileError(
                f"节点 {node.id} 使用未实现算法组件 {node.component}：{details}"
            )

        # 目标平台与 alter 组解析：先把工程解析为选定平台下的等价副本
        # （替换 alter 成员、剔除未激活成员、重映射边），再走现有编译管线。
        from orpheus_core.resolve import resolve_project
        from .model_ports import bind_environment

        project, model_entries, deliveries, adapter_sources = bind_environment(project, host_replay=host_replay)
        project, ignored_nodes = self.prepare_debug_project(project)
        resolved, _resolution = resolve_project(project, self.registry, target, backend=backend)
        project = resolved
        graph = project.graph
        task_flow = None
        if project.flow_mode == "task_sequence":
            from orpheus_core.task_flow import build_task_flow
            task_flow = build_task_flow(project, self.registry)
        elif any(edge.call_order is not None for edge in graph.connections + project.drive_connections + graph.drive_connections):
            raise CompileError("call_order is only supported in task_sequence mode")
        resolved_platform = _resolution.platform
        default_task = project.get_default_task()
        task_values = list(project.tasks.values()) or [default_task]
        resolved_tasks = {
            task.id: self._resolve_source_rate(project, task)
            for task in task_values
        }
        resolved_task = resolved_tasks[default_task.id]

        def node_task(node: Node) -> Task:
            return resolved_tasks.get(node.task, resolved_task)

        for entry, name, drive in model_entries:
            if entry not in graph.nodes:
                raise CompileError(f"模型端口 {name} 的驱动入口已失效")
            task = node_task(graph.nodes[entry])
            if drive["kind"] == "periodic" and (
                task.sample_rate != drive["reference_rate"] or task.block_size != drive["period_frames"]
            ):
                raise CompileError(f"模型端口 {name} 驱动规格不符，环境为 {task.sample_rate} Hz 每 {task.block_size} 帧")

        sport_bindings = self._validate_external_contract(project, graph)

        # 声明式平台节点（execution.none，如 platform_hook）：不参与执行计划，
        # 仅作为声明进入 plan.declarations，生成器据此产出用户钩子（不连线）。
        declarations: list[dict[str, Any]] = []
        bridges: list[dict[str, Any]] = [
            {
                "id": bridge.id,
                "transport": bridge.transport,
                "codec": bridge.codec,
                "enabled": bridge.enabled,
                "params": dict(bridge.params),
            }
            for bridge in project.bridges
        ]
        for nid in list(graph.nodes):
            decl_comp = self.registry.get(graph.nodes[nid].component)
            if decl_comp and decl_comp.manifest.get("execution", {}).get("none"):
                for conn in graph.connections:
                    if conn.from_ref.node_id == nid or conn.to_ref.node_id == nid:
                        raise CompileError(
                            f"平台资源节点 {nid}（{graph.nodes[nid].component}）不支持连线"
                        )
                node = graph.nodes[nid]
                if node.component == "orpheus.builtin.uart_link":
                    bridges.append({
                        "id": nid,
                        "transport": "uart",
                        "codec": "olink",
                        "enabled": True,
                        "params": dict(node.params),
                        "resource_access": {
                            p["id"]: p["access"]
                            for p in [*comp.manifest.get("parameters", []), *comp.manifest.get("bulk_slots", [])]
                            if "access" in p
                        },
                    })
                elif decl_comp.manifest.get("bridge_config"):
                    params = dict(node.params)
                    bridges.append({
                        "id": nid,
                        "transport": str(params.pop("transport", "uart")),
                        "codec": str(params.pop("codec", "olink")),
                        "enabled": bool(params.pop("enabled", True)),
                        "params": params,
                    })
                else:
                    declarations.append(
                        {
                            "id": nid,
                            "component": node.component,
                            "params": dict(node.params),
                        }
                    )
                graph.nodes.pop(nid)

        bridge_ids: set[str] = set()
        for bridge in bridges:
            bridge_id = bridge["id"]
            if bridge_id in bridge_ids:
                raise CompileError(f"Bridge ID 重复：{bridge_id}")
            if bridge_id in graph.nodes:
                raise CompileError(f"Bridge ID 与音频节点重复：{bridge_id}")
            bridge_ids.add(bridge_id)
            if not bridge.get("enabled", True):
                continue
            transport = bridge.get("transport")
            codec = bridge.get("codec")
            if transport != "uart" or codec != "olink":
                raise CompileError(
                    f"Bridge {bridge_id} 的 Adapter 尚未安装：transport={transport}, codec={codec}；"
                    "当前支持 uart + olink"
                )
            params = bridge.setdefault("params", {})
            duplex = str(params.get("duplex", "half"))
            if duplex not in ("half", "full"):
                raise CompileError(
                    f"Bridge {bridge_id} 的 duplex 无效：{duplex}；可选 half / full"
                )
            params["duplex"] = duplex

        resolved_ports, expanded_ports, rate_inputs = self._resolve_graph_ports(graph, node_task)

        # sweep_record：采集参数自动跟随扫频发生器（时长/起始/结束频率/对数）
        # 免手填，且频率轴与发生器一致（参数不一致会提前完结或频率映射错乱）
        sweep_params: dict[str, Any] = {}
        sweep_dur = 0.0
        for node in graph.nodes.values():
            if node.component != "orpheus.builtin.sweep_gen":
                continue
            try:
                sweep_dur = max(sweep_dur, float(node.params.get("duration_s", 0.0) or 0.0))
            except (TypeError, ValueError):
                pass
            for k in ("start_freq", "end_freq", "duration_s", "log_scale"):
                if node.params.get(k) is not None:
                    sweep_params[k] = node.params[k]
        if sweep_params:
            for node in graph.nodes.values():
                if node.component == "orpheus.builtin.sweep_record":
                    node.params = {**node.params, **sweep_params}

        connected_inputs = {str(conn.to_ref) for conn in graph.connections}
        for node in graph.nodes.values():
            comp = self.registry.get(node.component)
            for group in comp.manifest.get("input_alternatives", []):
                if any(
                    f"{node.id}:{port}" not in resolved_ports
                    or resolved_ports[f"{node.id}:{port}"].direction != "input"
                    for port in group
                ):
                    raise CompileError(f"节点 {node.id}：输入互斥组包含未知输入 {group}")
                count = sum(f"{node.id}:{port}" in connected_inputs for port in group)
                if count != 1:
                    raise CompileError(f"节点 {node.id}：输入互斥组 {group} 必须且只能连接一个输入")

        # 2. Validate connections
        driven_inputs: set[str] = set()
        for conn in graph.connections:
            from_key = str(conn.from_ref)
            to_key = str(conn.to_ref)
            if to_key in driven_inputs:
                raise CompileError(f"input port driven by multiple sources: {to_key}")
            driven_inputs.add(to_key)
            from_port = resolved_ports.get(from_key)
            to_port = resolved_ports.get(to_key)
            if from_port is None:
                raise CompileError(f"unknown source port: {from_key}")
            if to_port is None:
                raise CompileError(f"unknown target port: {to_key}")
            if from_port.direction != "output":
                raise CompileError(f"source port is not output: {from_key}")
            if to_port.direction != "input":
                raise CompileError(f"target port is not input: {to_key}")
            differences = _connection_differences(from_port, to_port)
            if differences:
                raise CompileError(differences[0]["message"])
            from_task = node_task(graph.nodes[conn.from_ref.node_id]).id
            to_task = node_task(graph.nodes[conn.to_ref.node_id]).id
            if from_task != to_task:
                if from_port.type != "audio":
                    raise CompileError(
                        f"非音频数据连接不能直接跨 Task：{from_key} → {to_key}；"
                        "请使用显式数据快照/事务桥，latest 不提供跨线程同步"
                    )
                to_comp = self.registry.get(graph.nodes[conn.to_ref.node_id].component)
                scheduling = (to_comp.manifest.get("scheduling") or {}) if to_comp else {}
                if not (scheduling.get("async_bridge") or scheduling.get("merge")):
                    raise CompileError(
                        f"跨 Task 连接必须经过异步任务桥：{from_key}（{from_task}）→ "
                        f"{to_key}（{to_task}）；请在目标 Task 插入 orpheus.builtin.async_bridge"
                    )

        for node in graph.nodes.values():
            if node.component != PLACEHOLDER_ID or node.params.get("mode", "passthrough") != "passthrough":
                continue
            inputs = [p for p in expanded_ports[node.id] if p["direction"] == "input"]
            for token in node.params.get("routes", "0").split(","):
                if not token.strip() or int(token) < 0:
                    continue
                port_id = inputs[int(token)]["id"]
                if f"{node.id}:{port_id}" not in driven_inputs:
                    raise CompileError(f"占位模块 {node.id} 的透传输入 {port_id} 未连接；请连接或显式使用 -1 置零")

        # 2.5 Clock domains: every flow must be driven by exactly one clock
        clock_graph = Graph(
            nodes=graph.nodes,
            connections=graph.connections + (project.drive_connections if task_flow else []),
        )
        self._validate_clock_domains(clock_graph, node_task, source_tasks=bool(task_flow))

        # 2.6 控制连接校验（control_source/bindable/类型/形状），产出 plan.control_links
        control_links = self._validate_control_links(graph, project.control_connections, node_task)

        # 3. Topological sort
        execution_order = task_flow.order if task_flow else self._topological_sort(graph)
        if task_flow:
            delivered_connections = set()
            for edge in project.drive_connections:
                source = self.registry.get(graph.nodes[edge.from_ref.node_id].component)
                if source is not None and "interfaces" in source.manifest:
                    delivered_connections.add((str(edge.from_ref), str(edge.to_ref)))
            for conn in graph.connections:
                if (graph.nodes[conn.from_ref.node_id].task == graph.nodes[conn.to_ref.node_id].task
                        and resolved_ports[str(conn.to_ref)].timing != "latest"
                        and (str(conn.from_ref), str(conn.to_ref)) not in delivered_connections):
                    task_flow.require_before(conn.from_ref.node_id, conn.to_ref.node_id)
            for link in control_links:
                if graph.nodes[link["src_node"]].task != graph.nodes[link["dst_node"]].task:
                    raise CompileError("Task 顺序模式的参数连接不能隐式跨 Task；请使用显式快照/事务桥")
                task_flow.require_before(link["src_node"], link["dst_node"])
                link["delivery"] = "before_call"

        # 3.5 Rate divisor propagation (multi-rate scheduling)
        node_divisor = ({nid: value[0] for nid, value in task_flow.cadences.items()}
                        if task_flow else self._propagate_rate_divisors(
            graph, expanded_ports, execution_order, node_task, rate_inputs
        ))

        # 4. Build execution plan
        plan = ExecutionPlan(
            abi_version=7,
            sample_rate=resolved_task.sample_rate,
            block_size=resolved_task.block_size,
            buffer_size=project.buffer_size,
            task_id=resolved_task.id,
            flow_mode=project.flow_mode,
            nodes=list(graph.nodes.keys()),
            execution_order=execution_order,
        )
        plan.declarations = declarations
        plan.bridges = bridges
        plan.target = resolved_platform
        plan.backend = backend
        plan.implementations = _resolution.implementations
        plan.control_links = control_links
        plan.ignored_nodes = ignored_nodes
        plan.clock_domains = [
            {
                "id": domain.id,
                "sample_rate": domain.sample_rate,
                "assurance": domain.assurance,
            }
            for domain in project.clock_domains.values()
        ]
        plan.trigger_groups = [
            {
                "id": trigger.id,
                "clock_domain": trigger.clock_domain,
                "dispatch": trigger.dispatch,
                "master": trigger.master,
                "members": list(trigger.members),
            }
            for trigger in project.trigger_groups.values()
        ]
        plan.sport_bindings = sport_bindings

        signature_order = execution_order
        if task_flow:
            signature_order = self._topological_sort(Graph(
                nodes=graph.nodes,
                connections=[
                    conn for incoming in rate_inputs.values() for conn in incoming
                    if graph.nodes[conn.from_ref.node_id].task == graph.nodes[conn.to_ref.node_id].task
                ],
            ))
        in_frames = self._resolve_graph_blocks(
            graph, expanded_ports, resolved_ports, rate_inputs, node_task, signature_order,
            explicit_delivery=task_flow is not None,
        )
        self._validate_interface_bindings(project, resolved_ports, expanded_ports, node_task)
        from .model_ports import validate_state_bindings
        validate_state_bindings(project, task_flow, model_entries)
        self._validate_parameter_bindings(project, node_task)
        if local_slots and len(resolved_tasks) != 1:
            raise CompileError("图参数槽首版仅支持单 Task")
        for endpoint, value in local_slots.items():
            if not isinstance(endpoint, str) or endpoint.count(":") != 1:
                raise CompileError("图参数槽地址必须为 节点:端口")
            ref = PortRef.parse(endpoint)
            port = resolved_ports.get(endpoint)
            declaration = next((p for p in expanded_ports.get(ref.node_id, ()) if p["id"] == ref.port_id), None)
            if (not port or not declaration or port.direction != "input" or port.type != "bulk"
                    or port.timing != "latest" or declaration.get("process") is True
                    or not declaration.get("optional") or port.channels != 1
                    or port.block_size != 1):
                raise CompileError(f"图参数槽 {endpoint} 需要非驱动、可选的单元素 latest BULK 输入")
            fmt = port.sample_format
            kind = "bool" if type(value) is bool else "float" if fmt == "f32" else "int"
            if not (
                fmt == "f32" and type(value) in (float, int) and -3.4028234663852886e38 <= value <= 3.4028234663852886e38
                or fmt == "i32" and (type(value) is bool or type(value) is int and -(1 << 31) <= value < (1 << 31))
            ):
                raise CompileError(f"图参数槽 {endpoint} 的字面量与 {fmt} 不匹配或越界")
            slot = {"node": ref.node_id, "port": ref.port_id, "kind": kind, "value": value}
            connection = next((edge for edge in graph.connections if str(edge.to_ref) == endpoint), None)
            if connection is not None:
                sender = connection.from_ref
                source_port = next((p for p in expanded_ports[sender.node_id] if p["id"] == sender.port_id), None)
                if not source_port or not source_port.get("drive_port_no"):
                    raise CompileError(f"图参数槽 {endpoint} 的上游 {sender} 必须显式发布数据")
                slot.update(source_node=sender.node_id, source_port=sender.port_id)
            plan.graph_parameter_slots.append(slot)

        for connection in self._connection_diagnostics(
            graph, expanded_ports, resolved_ports, node_task, in_frames,
        ):
            if connection["differences"]:
                raise CompileError(connection["differences"][0]["message"])

        node_rates: dict[str, Fraction] = {}
        for node_id in signature_order:
            node = graph.nodes[node_id]
            comp = self.registry.get(node.component)
            nt = node_task(node)
            port_manifests = expanded_ports[node.id]
            incoming = rate_inputs[node.id]
            audio_inputs = [
                resolved_ports[str(conn.from_ref)] for conn in incoming
                if resolved_ports[str(conn.from_ref)].type == "audio"
            ]
            audio_ports = [
                resolved_ports[f"{node.id}:{pm['id']}"] for pm in port_manifests
                if pm.get("type", "audio") == "audio"
            ]
            if audio_inputs:
                node_rate = audio_inputs[0].sample_rate
            elif incoming:
                node_rate = node_rates[incoming[0].from_ref.node_id]
            else:
                node_rate = audio_ports[0].sample_rate if audio_ports else Fraction(nt.sample_rate)
            node_rates[node.id] = node_rate
            out_ports = [p for p in port_manifests if p["direction"] == "output"]
            # 每个节点的速率域调度量子（block_size）：源=其 Task 块长，下游=输入超级块长。
            # 显式落盘到 plan，运行/生成两路按其自身值取 config.block_size，
            # 不依赖工程全局 block_size（后者仅是宿主导入默认/旧版回退）。
            scheduling = (comp.manifest.get("scheduling") or {}) if comp else {}
            node_quantum = nt.block_size if scheduling.get("async_bridge") else in_frames.get(node.id, nt.block_size)
            required_input = scheduling.get("input_block_size")
            if required_input is not None:
                expected = _resolve_value(required_input, node, nt)
                if expected != node_quantum:
                    raise CompileError(
                        f"节点 {node.id}：输入块长需为 {expected} 帧，实际为 {node_quantum} 帧"
                    )
            processing_frames = (
                resolved_ports[f"{node.id}:{out_ports[0]['id']}"].block_size
                if scheduling.get("split") else node_quantum
            )
            plan.node_configs[node.id] = {
                "component": node.component,
                "version": comp.version if comp else "",
                "params": dict(node.params),
                "task": nt.id,
                "divisor": node_divisor[node.id],
                "block_size": node_quantum,
                "frames": processing_frames,
                "sample_rate": int(node_rate) if node_rate.denominator == 1 else float(node_rate),
                **({
                    "sample_rate_ratio": [node_rate.numerator, node_rate.denominator],
                } if node_rate.denominator != 1 else {}),
                # ordered port ids: runtime binds buffers by port id, not order
                "input_ports": [p["id"] for p in port_manifests if p["direction"] == "input"],
                "input_audio_payload_ports": [
                    p["id"] for p in port_manifests
                    if "interfaces" in comp.manifest and p["direction"] == "input"
                    and p["type"] == "audio" and "block_size" in p
                ],
                "output_ports": [p["id"] for p in out_ports],
                "port_signatures": {
                    p["id"]: port_signature_to_dict(resolved_ports[f"{node.id}:{p['id']}"])
                    for p in port_manifests
                },
                "output_port_block_sizes": {
                    p["id"]: resolved_ports[f"{node.id}:{p['id']}"].block_size
                    for p in out_ports
                },
                "output_port_channels": {
                    p["id"]: resolved_ports[f"{node.id}:{p['id']}"].channels
                    for p in out_ports
                },
                "output_port_sample_formats": {
                    p["id"]: resolved_ports[f"{node.id}:{p['id']}"].sample_format
                    for p in out_ports
                },
                "input_port_timings": {
                    p["id"]: resolved_ports[f"{node.id}:{p['id']}"].timing
                    for p in port_manifests if p["direction"] == "input"
                },
            }
            cfg = plan.node_configs[node.id]
            cfg["array_parameters"] = []
            if "interfaces" in comp.manifest:
                for parameter in comp.manifest.get("parameters", []):
                    if "count" not in parameter or parameter["type"] not in ("float", "int", "bool"):
                        continue
                    parameter_id = parameter["id"]
                    cfg["array_parameters"].append(parameter_id)
                    try:
                        cfg["params"][parameter_id] = encode_array_initializer(
                            parameter, cfg["params"].get(parameter_id, parameter["default"]))
                    except ComponentDefinitionError as exc:
                        raise CompileError(f"节点 {node.id} 参数 {parameter_id} 初始化失败：{exc}") from exc
            cfg["output_drive_ports"] = {
                p["id"]: p["drive_port_no"] for p in out_ports if "drive_port_no" in p
            }
            cfg["trigger_output_ports"] = [p["id"] for p in out_ports if p["type"] == "trigger"]
            cfg["host_ports"] = []
            params = {
                p["id"]: node.params.get(p["id"], p.get("default"))
                for p in comp.manifest.get("parameters", [])
            }
            slots = {s["id"]: s for s in comp.manifest.get("bulk_slots", [])}
            try:
                validate_host_bindings(port_manifests, comp.manifest.get("parameters", []), list(slots.values()))
            except ComponentDefinitionError as exc:
                raise CompileError(f"节点 {node.id} {exc}") from exc
            bound_slots: set[str] = set()
            for pm in port_manifests:
                binding = pm.get("host_binding")
                if not binding:
                    continue
                slot = slots[binding["slot"]]
                if any(params[key] != value for key, value in binding.get("when", {}).items()):
                    continue
                active_slots = {point["id"] for point in component_data_points(comp.manifest, params)}
                if slot["id"] not in active_slots:
                    raise CompileError(f"节点 {node.id} 宿主端口 {pm['id']} 绑定的资源在当前配置中未启用")
                if binding["slot"] in bound_slots:
                    raise CompileError(f"节点 {node.id} 的宿主端口不能同时占用同一存储：{binding['slot']}")
                bound_slots.add(binding["slot"])
                signature = cfg["port_signatures"][pm["id"]]
                if signature["sample_format"] != "f32":
                    raise CompileError(f"节点 {node.id} 宿主端口 {pm['id']} 当前只支持交错 f32")
                shape_schema = {
                    **slot,
                    "shape": [cfg["frames"] if elem == "config:frames" else elem
                              for elem in slot.get("shape", [])],
                }
                shape = self._resolve_param_shape(shape_schema, node, comp, nt)
                count = math.prod(shape) if shape else int(slot["count"])
                if count != signature["channels"] * signature["frames"] or count > slot["count"]:
                    raise CompileError(f"节点 {node.id} 宿主端口 {pm['id']} 的存储形状与端口签名不一致")
                connected = any(str(c.to_ref) == f"{node.id}:{pm['id']}" for c in graph.connections)
                cfg["host_ports"].append({
                    "port": pm["id"], "slot": binding["slot"], "status": binding["status"],
                    "access": binding["access"], "connected": connected,
                    "channels": signature["channels"], "frames": signature["frames"],
                    "sample_format": signature["sample_format"],
                })

        # 4.5 静态调度表：每个节点的触发间隔统一折算为图采样率帧数
        #     I_n = frames_n × 图速率 / 节点流速率（整除不了立即报错，不静默掩盖），
        #     主步长 tick = 所有 I_n 的 GCD，节点周期 period_n = I_n / tick。
        def _node_stream_rate(node_id: str) -> Fraction:
            return node_rates[node_id]

        intervals: dict[str, int] = {}
        output_intervals: dict[str, Fraction] = {}
        output_history: dict[str, Fraction] = {}
        for node_id in signature_order:
            cfg = plan.node_configs[node_id]
            frames_n = int(cfg["frames"])
            rate_n = _node_stream_rate(node_id)
            task_rate = node_task(graph.nodes[node_id]).sample_rate
            comp = self.registry.get(graph.nodes[node_id].component)
            scheduling = (comp.manifest.get("scheduling") or {}) if comp else {}
            if task_flow:
                from orpheus_core.task_flow import output_cadence
                nt = node_task(graph.nodes[node_id])
                period, phase = task_flow.cadences[node_id]
                intervals[node_id] = nt.block_size * period
                history = max(
                    (output_history[str(conn.from_ref)] for conn in rate_inputs[node_id]
                     if graph.nodes[conn.from_ref.node_id].task == graph.nodes[node_id].task),
                    default=Fraction(0),
                )
                if "interfaces" in comp.manifest and not comp.manifest.get("clock_source"):
                    cfg["timeline_from_delivery"] = True
                else:
                    step = Fraction(intervals[node_id], task_rate) * rate_n
                    if step.denominator != 1:
                        raise CompileError(f"节点 {node_id} 的显式调用时间线步长不是整数样本：{step}")
                    cfg["frame_step"] = int(step)
                    origin = Fraction((phase + 1) * nt.block_size, task_rate) * rate_n - frames_n
                    if origin < 0 and origin.denominator == 1 and -origin <= history * rate_n:
                        cfg["initial_padding_frames"] = int(-origin)
                        origin = Fraction(0)
                    if origin < 0 or origin.denominator != 1:
                        raise CompileError(
                            f"节点 {node_id} 的启动相位无法提供完整输入数据："
                            f"块起点={origin}，每次处理={frames_n}；"
                            "请声明足够的启动相位/交付节拍，不隐式预填充或截断时间线"
                        )
                    cfg["frame_origin"] = int(origin)
                cfg["output_cadences"] = {}
                for pm in expanded_ports[node_id]:
                    if pm["direction"] != "output":
                        continue
                    key = f"{node_id}:{pm['id']}"
                    padding = history
                    if scheduling.get("history") and resolved_ports[key].type == "audio":
                        extra = resolved_ports[key].block_size - frames_n
                        if extra < 0:
                            raise CompileError(f"历史窗口 {node_id} 的输出不能短于本次新输入")
                        padding += Fraction(extra, resolved_ports[key].sample_rate)
                    output_history[key] = padding
                    relative_period, relative_phase = output_cadence(
                        comp.manifest, pm, graph.nodes[node_id], nt,
                    )
                    cfg["output_cadences"][pm["id"]] = {
                        "period": period * relative_period,
                        "phase": phase + period * relative_phase,
                    }
                continue
            incoming = {
                output_intervals[conn.from_ref.node_id]
                for conn in rate_inputs[node_id]
            }
            if not incoming or scheduling.get("async_bridge"):
                seconds = frames_n / rate_n
            elif scheduling.get("merge"):
                seconds = Fraction(
                    math.lcm(*(value.numerator for value in incoming)),
                    math.gcd(*(value.denominator for value in incoming)),
                )
            elif len(incoming) != 1:
                raise CompileError(f"时钟链不匹配：节点 {node_id} 的输入交付周期不同，请显式对齐")
            else:
                seconds = next(iter(incoming))
                if scheduling.get("split"):
                    seconds *= Fraction(frames_n, int(cfg["block_size"]))
            interval = seconds * task_rate
            if rate_n <= 0 or interval <= 0 or interval.denominator != 1:
                raise CompileError(
                    f"时钟链不匹配：节点 {node_id} 的触发间隔无法折算为 Task 速率整数帧"
                    f"（frames={frames_n}, node_rate={rate_n}, task_rate={task_rate}）"
                )
            intervals[node_id] = int(interval)
            frame_step = seconds * rate_n
            if frame_step.denominator != 1:
                raise CompileError(f"节点 {node_id} 的时间线步长不是整数样本：{frame_step}")
            if frame_step != frames_n:
                cfg["frame_step"] = int(frame_step)
            factor_expr = scheduling.get("divisor", 1)
            factor = _resolve_value(factor_expr, graph.nodes[node_id],
                                    node_task(graph.nodes[node_id]))
            output_intervals[node_id] = seconds * int(factor)
        tick = 0
        for iv in intervals.values():
            tick = iv if tick == 0 else math.gcd(tick, iv)
        if tick <= 0:
            tick = plan.block_size
        periods = {nid: iv // tick for nid, iv in intervals.items()}
        task_domains = {task.clock_domain for task in resolved_tasks.values() if task.clock_domain}
        plan.schedule = {
            "tick": tick,
            "periods": periods,
            "multi_clock": len(task_domains) > 1 or bool(
                task_flow and len(set(task_flow.roots.values())) > 1
            ),
        }
        for nid, cfg in plan.node_configs.items():
            cfg["period"] = periods[nid]
            if task_flow:
                nt = node_task(graph.nodes[nid])
                scale = nt.block_size // tick
                cfg["phase"] = task_flow.cadences[nid][1] * scale + scale - 1

        effective_tasks = list(resolved_tasks.values()) or [resolved_task]
        for task in effective_tasks:
            task_nodes = [
                nid for nid in execution_order
                if plan.node_configs[nid]["task"] == task.id
            ]
            task_tick = 0
            for nid in task_nodes:
                task_tick = intervals[nid] if task_tick == 0 else math.gcd(task_tick, intervals[nid])
            if task_tick <= 0:
                task_tick = task.block_size
            plan.tasks.append(
                {
                    "id": task.id,
                    "name": task.name,
                    "sample_rate": task.sample_rate,
                    "block_size": task.block_size,
                    "priority": task.priority,
                    "clock_domain": task.clock_domain,
                    "trigger_group": task.trigger_group,
                    "nodes": task_nodes,
                    "execution_order": task_nodes,
                    "schedule": {
                        "tick": task_tick,
                        "periods": {nid: intervals[nid] // task_tick for nid in task_nodes},
                        **({"phases": {nid: task_flow.cadences[nid][1] for nid in task_nodes}}
                           if task_flow else {}),
                    },
                    **({
                        "source": next(nid for nid in task_nodes if task_flow.roots[nid] == nid),
                        "frequency_hz": task.sample_rate / task_tick,
                    } if task_flow else {}),
                }
            )

        # 调用边按声明顺序保存，不展开为执行表，也不对会合节点去重。
        plan.call_graph = {nid: [] for nid in execution_order}
        edges = (
            [(e.from_ref, e.to_ref, e.every, e.phase)
             for e in project.drive_connections]
            if task_flow else
            [(e.from_ref, e.to_ref, 1, 0) for e in graph.connections]
        )
        for source_ref, target_ref, every, phase in edges:
            src, dst = source_ref.node_id, target_ref.node_id
            if src not in plan.call_graph or dst not in plan.call_graph:
                continue
            if plan.node_configs[src]["task"] != plan.node_configs[dst]["task"]:
                continue
            source_component = self.registry.get(graph.nodes[src].component)
            declared = bool(source_component and "interfaces" in source_component.manifest)
            if declared:
                target_port = next(
                    (p for p in expanded_ports[dst] if p["id"] == target_ref.port_id), None)
                if (source_ref.port_id not in plan.node_configs[src]["output_drive_ports"]
                        or target_port is None or target_port.get("process") is not True):
                    continue
            if not task_flow and not declared:
                # 数据流声明的节拍在编译期落到调用边；不由输出就绪隐式触发。
                if periods[dst] < periods[src]:
                    continue
                if periods[dst] % periods[src]:
                    raise CompileError(f"调用节拍不能整分频：{src} → {dst}")
                every = periods[dst] // periods[src]
                phase = every - 1
            edge = {"node": dst, "every": every, "phase": phase}
            drive_ports = plan.node_configs[src].get("output_drive_ports", {})
            if source_ref.port_id in drive_ports:
                edge.update({
                    "output_port": drive_ports[source_ref.port_id],
                    "input_port": plan.node_configs[dst]["input_ports"].index(target_ref.port_id),
                    "source_interface": source_ref.port_id,
                    "target_interface": target_ref.port_id,
                    "every": 1,
                    "phase": 0,
                })
            if edge not in plan.call_graph[src]:
                plan.call_graph[src].append(edge)
        if task_flow:
            from orpheus_core.task_flow import validate_reblock_cadence
            validate_reblock_cadence(plan)
        children = {edge["node"] for targets in plan.call_graph.values() for edge in targets}
        plan.entry_nodes = [nid for nid in execution_order if nid not in children]
        for task in plan.tasks:
            task["entry_nodes"] = [
                nid for nid in plan.entry_nodes if nid in task["nodes"]
            ]

        # 离线运行时长：无文件输入时，宿主按时钟源声明的时长跑（信号发生器/扫频发生器/扫频记录
        # 的 duration_s），否则固定 10s 会截断长信号（60s 只跑 10s，或跟着 1s 的 wav 只跑 1s）。
        max_dur = 0.0
        for cfg in plan.node_configs.values():
            if cfg["component"] in ("orpheus.builtin.sweep_gen", "orpheus.builtin.sweep_record",
                                    "orpheus.builtin.signal_gen", "orpheus.builtin.task_source"):
                try:
                    d = float(cfg["params"].get("duration_s", 0.0) or 0.0)
                except (TypeError, ValueError):
                    d = 0.0
                if d > max_dur:
                    max_dur = d
        if max_dur > 0.0:
            plan.duration_frames = int(max_dur * resolved_task.sample_rate + 0.5)


        # 分配 buffer id：每个连接一个 buffer
        # 同一生产端的普通扇出共享缓冲区，首次交付前须统一标记为空。
        initially_empty_sources = {
            str(conn.from_ref)
            for conn in graph.connections
            if project.flow_mode == "task_sequence"
            and any(port["id"] == conn.to_ref.port_id and port.get("allow_unready")
                    for port in expanded_ports[conn.to_ref.node_id])
        }
        buffer_id = 0
        for conn in graph.connections:
            if resolved_ports[str(conn.from_ref)].type == "trigger":
                continue
            key = f"buf_{buffer_id}"
            buffer_id += 1
            from_port = resolved_ports[str(conn.from_ref)]
            to_node_id = conn.to_ref.node_id
            to_comp = self.registry.get(graph.nodes[to_node_id].component)
            merging = bool(to_comp and (to_comp.manifest.get("scheduling") or {}).get("merge"))
            if merging and from_port.type != "audio":
                raise CompileError(
                    f"非音频数据连接不能使用音频批次合流：{conn.from_ref} → {conn.to_ref}"
                )
            from_task = node_task(graph.nodes[conn.from_ref.node_id]).id
            to_task = node_task(graph.nodes[to_node_id]).id
            task_bridge = from_task != to_task
            frame_count = int(from_port.block_size)
            if merging:
                # rate-bridge：合流（merge）节点的输入边深度 = 合流量子（各源块长的 LCM，
                # 天然是公倍数）。生产者照旧按自己的块长直写 staging，runtime/生成路径
                # 按写游标滚入桥接 buffer，merge 节点在同步点整块读出。
                # 约束：桥接源必须是整写组件（每次触发完整交付输出端口块 = 节点量子）；
                # downrate/resample 等部分产出组件直连接入在此报错，不打表面补丁。
                producer_frames = int(plan.node_configs[conn.from_ref.node_id]["frames"])
                frame_step = int(plan.node_configs[conn.from_ref.node_id].get("frame_step", producer_frames))
                if frame_count != producer_frames or frame_step != producer_frames:
                    raise CompileError(
                        f"时钟链不匹配：合流节点 {to_node_id} 的源 {conn.from_ref.node_id} "
                        f"不是整写组件（每次触发产出 {producer_frames} 帧，输出端口块长 "
                        f"{frame_count}）；请在分频/重采样之后加一级直通组件（如 gain）再合流"
                    )
            frame_count = _input_buffer_frames(
                frame_count,
                merge_frames=int(in_frames[to_node_id]) if merging else None,
                task_frames=int(plan.node_configs[to_node_id]["frames"]) if task_bridge else None,
            )
            if task_bridge:
                configured_capacity = int(graph.nodes[to_node_id].params.get("capacity_frames", 0) or 0)
                capacity_frames = configured_capacity or (math.lcm(
                    int(plan.node_configs[conn.from_ref.node_id]["frames"]), frame_count
                ) * 2)
            plan.buffers[key] = {
                "from": str(conn.from_ref),
                "to": str(conn.to_ref),
                "type": from_port.type,
                "timing": resolved_ports[str(conn.to_ref)].timing,
                "sample_format": from_port.sample_format,
                "channels": from_port.channels,
                "frame_count": frame_count,
                **({"initially_empty": True} if str(conn.from_ref) in initially_empty_sources else {}),
                **({"layout": from_port.layout} if from_port.layout is not None else {}),
                **({"frame_size": from_port.frame_size} if from_port.frame_size is not None else {}),
                **{name: (list(value) if name in ("shape", "axes") else value)
                   for name in PORT_METADATA
                   if (value := getattr(from_port, name)) is not None},
                **({"rate_bridge": True} if merging else {}),
                **({
                    "task_bridge": True,
                    "producer_frames": int(plan.node_configs[conn.from_ref.node_id]["frames"]),
                    "capacity_frames": capacity_frames,
                } if task_bridge else {}),
            }
            plan.connections.append(
                {
                    "from": str(conn.from_ref),
                    "to": str(conn.to_ref),
                    "buffer": key,
                }
            )

        # 模块布局：按节点 id 的 `__` 路径前缀组织模块树，DFS 分配稳定模块 id。
        # flatten 只决定执行拓扑；内存布局按模块连续（生成路径=嵌套结构体/动态路径=按模块切片）。
        plan.modules = self._build_module_layout(execution_order)
        # 数据点 ID 表：同一份工程内稳定，动态 Runtime 与代码生成共用同一寻址
        plan.id_map = self._build_id_map(plan, getattr(project, "double_bank", "auto"))
        registered = {(r["node"], r["key"]): r for r in plan.id_map}
        aliases = set()
        for alias in project.parameter_aliases:
            origin = alias["node"], alias["key"]
            target = alias["target_node"], alias["target_key"]
            if origin in aliases or origin[0] in project.graph.nodes:
                raise CompileError(f"Ambiguous public parameter alias {origin}")
            aliases.add(origin)
            if target[0] not in project.graph.nodes:
                raise CompileError(f"Public parameter {origin} maps to missing node {target[0]}")
            atom = project.graph.nodes[target[0]]
            component = self.registry.get(atom.component)
            declarations = ((*component.manifest.get("parameters", []), *component.manifest.get("bulk_slots", []))
                            if component is not None else ())
            if not any(p["id"] == target[1] for p in declarations):
                raise CompileError(f"Public parameter {origin} maps to unknown parameter {target}")
            entry = registered.get(target)
            plan.parameter_aliases.append({**alias, "id": entry["id"] if entry else None,
                "writable": bool(alias["writable"] and entry and entry["kind"] == "RTC")})
        plan.model_port_sources = {node: path for node, path in adapter_sources.items() if node in plan.node_configs}
        if deliveries:
            from .model_drives import finish_deliveries
            finish_deliveries(plan, deliveries, {key: (node, drive) for node, key, drive in model_entries}, self.registry)
        if project.task_release_routes or project.task_entry_anchors:
            from orpheus_core.task_release import materialize_task_releases
            materialize_task_releases(project, plan)
        selection = getattr(project, "_compile_macro_selection", None)
        if selection is not None:
            plan.compile_selection = selection
        from .model_resources import build_resources
        plan.resources = build_resources(plan, self.registry, project.extra)
        plan.bridge_identity = build_identity(plan)

        for node in graph.nodes.values():
            if node.component == PLACEHOLDER_ID:
                plan.warnings.append(
                    f"节点 {node.id} 是未实现的占位模块，仅执行 "
                    f"{node.params.get('mode', 'passthrough')} 桩行为；不能作为模型等价证据"
                )
        return plan

    def _resolve_param_shape(
        self, param: dict[str, Any], node: Node, comp: ComponentInfo, task: Task
    ) -> list[int]:
        """求值参数 shape 声明（元素为整数或 ``param:xxx`` 表达式），缺省 = 标量 []。"""
        dims: list[int] = []
        for elem in param.get("shape") or []:
            value = _resolve_value(elem, node, task)
            if value is None and isinstance(elem, str) and elem.startswith("param:"):
                # 节点未显式给值时回退到 manifest 默认值（与端口 count 展开同一策略）
                param_id = elem[6:]
                for p in comp.manifest.get("parameters", []):
                    if p["id"] == param_id:
                        value = p.get("default")
                        break
            try:
                value = int(value)
            except (TypeError, ValueError) as exc:
                raise CompileError(
                    f"无法求值参数形状：节点 {node.id} 参数 {param['id']} 的 shape 元素 {elem!r}"
                ) from exc
            if value < 1:
                raise CompileError(
                    f"非法参数形状：节点 {node.id} 参数 {param['id']} 的维度 {value} < 1"
                )
            dims.append(value)
        return dims

    def _validate_control_links(
        self,
        graph: Graph,
        control_connections: list[ControlConnection],
        node_task,
    ) -> list[dict[str, Any]]:
        """校验控制连接并产出 plan.control_links。

        规则（design_control_link_eval §3/§8）：源参数须声明 control_source 且可读；
        目标参数须声明 bindable、非 affects_signature、update_policy 合规；
        两端类型严格相同、shape 按各自节点参数求值后严格相等（禁止隐式转换）。
        """
        links: list[dict[str, Any]] = []
        driven_targets: set[str] = set()  # 同一目标参数只允许一个控制源（两相快照下同块两写是模糊行为）
        for cc in control_connections:
            src_ref, dst_ref = cc.from_ref, cc.to_ref
            if str(dst_ref) in driven_targets:
                raise CompileError(
                    f"控制连接目标重复：{dst_ref} 已被其他控制连接驱动；"
                    f"同一参数只能有一个控制源（需汇聚时请显式加适配组件）"
                )
            driven_targets.add(str(dst_ref))
            src_node = graph.nodes.get(src_ref.node_id)
            if src_node is None:
                raise CompileError(f"控制连接源节点不存在：{src_ref.node_id}（{src_ref}）")
            dst_node = graph.nodes.get(dst_ref.node_id)
            if dst_node is None:
                raise CompileError(f"控制连接目标节点不存在：{dst_ref.node_id}（{dst_ref}）")
            src_task = node_task(src_node).id
            dst_task = node_task(dst_node).id
            if src_task != dst_task:
                raise CompileError(
                    f"跨 Task 控制连接必须经过显式控制桥：{src_ref}（{src_task}）→ "
                    f"{dst_ref}（{dst_task}）"
                )
            src_comp = self.registry.get(src_node.component)
            dst_comp = self.registry.get(dst_node.component)

            def param_of(comp: ComponentInfo, param_id: str) -> dict[str, Any] | None:
                for p in comp.manifest.get("parameters", []):
                    if p["id"] == param_id:
                        return p
                return None

            src_param = param_of(src_comp, src_ref.port_id) if src_comp else None
            if src_param is None:
                raise CompileError(f"控制连接源参数不存在：{src_ref}（组件 {src_node.component}）")
            if not src_param.get("control_source"):
                raise CompileError(
                    f"控制连接源参数未声明 control_source：{src_ref}；"
                    f"请在组件 manifest 中为该参数加 control_source: true"
                )
            if src_param.get("access") == "write" or not (
                src_param.get("access") in ("read", "read_write")
                or src_param.get("readback") or src_param.get("kind") in _CONTROL_SOURCE_KINDS
            ):
                raise CompileError(
                    f"控制连接源参数不可读：{src_ref}；control_source 要求 readback: true 或 kind 为 probe/state"
                )
            dst_param = param_of(dst_comp, dst_ref.port_id) if dst_comp else None
            if dst_param is None:
                raise CompileError(f"控制连接目标参数不存在：{dst_ref}（组件 {dst_node.component}）")
            if not dst_param.get("bindable"):
                raise CompileError(
                    f"控制连接目标参数不允许绑定：{dst_ref}；"
                    f"请在组件 manifest 中为该参数加 bindable: true"
                )
            if dst_param.get("access") == "read":
                raise CompileError(f"控制连接目标参数只读，不允许绑定：{dst_ref}")
            if dst_param.get("affects_signature"):
                raise CompileError(
                    f"控制连接目标参数影响端口签名（affects_signature），不允许绑定：{dst_ref}"
                )
            policy = dst_param.get("update_policy", "immediate")
            if policy not in _BINDABLE_POLICIES:
                raise CompileError(
                    f"控制连接目标参数更新策略不允许绑定：{dst_ref}（update_policy: {policy}）；"
                    f"仅支持 immediate/smoothed/block_boundary"
                )
            src_type = src_param.get("type", "float")
            dst_type = dst_param.get("type", "float")
            if src_type != dst_type:
                raise CompileError(
                    f"控制连接类型不匹配：{src_ref}（{src_type}）→ {dst_ref}（{dst_type}）；禁止隐式转换"
                )
            src_shape = self._resolve_param_shape(src_param, src_node, src_comp, node_task(src_node))
            dst_shape = self._resolve_param_shape(dst_param, dst_node, dst_comp, node_task(dst_node))
            if src_shape != dst_shape:
                fmt = lambda s: "标量" if not s else "[" + "×".join(str(d) for d in s) + "]"
                raise CompileError(
                    f"控制连接形状不匹配：{src_ref}（{fmt(src_shape)}）→ {dst_ref}（{fmt(dst_shape)}）"
                )
            count = 1
            for d in dst_shape:
                count *= d
            src_bulk = src_param.get("kind") == "bulk"
            dst_bulk = dst_param.get("kind") == "bulk"
            if src_bulk != dst_bulk:
                raise CompileError(
                    f"控制连接传输形式不匹配：{src_ref}（{'BULK' if src_bulk else '标量'}）→ "
                    f"{dst_ref}（{'BULK' if dst_bulk else '标量'}）"
                )
            transport = "bulk" if src_bulk else "scalar"
            if count > 1 and transport != "bulk":
                raise CompileError(
                    f"数组控制连接必须使用显式 BULK 参数与同名 bulk_slots："
                    f"{src_ref} → {dst_ref}（count={count}）"
                )
            if transport == "bulk":
                def bulk_slot(comp: ComponentInfo, param_id: str) -> dict[str, Any] | None:
                    return next(
                        (slot for slot in comp.manifest.get("bulk_slots", [])
                         if slot.get("id") == param_id),
                        None,
                    )

                src_slot_id = src_param.get("bulk_slot", src_ref.port_id)
                dst_slot_id = dst_param.get("bulk_slot", dst_ref.port_id)
                src_slot = bulk_slot(src_comp, src_slot_id)
                dst_slot = bulk_slot(dst_comp, dst_slot_id)
                if src_slot is None or dst_slot is None:
                    missing = src_ref if src_slot is None else dst_ref
                    raise CompileError(f"BULK 控制参数缺少同名 bulk_slots 声明：{missing}")
                for slot, node, comp, ref in ((src_slot, src_node, src_comp, src_ref),
                                               (dst_slot, dst_node, dst_comp, dst_ref)):
                    active = {point["id"] for point in component_data_points(comp.manifest, node.params)}
                    if slot["id"] not in active:
                        raise CompileError(f"BULK 控制参数在当前配置中未启用：{ref}")
                if (src_slot.get("type", "float") != src_type or
                        dst_slot.get("type", "float") != dst_type):
                    raise CompileError(f"BULK 槽元素类型必须与参数类型一致：{src_ref}/{dst_ref}")
                if src_slot.get("count", 0) < count or dst_slot.get("count", 0) < count:
                    raise CompileError(
                        f"BULK 槽容量必须不小于控制形状元素数 {count}："
                        f"{src_ref}={src_slot.get('count')}，{dst_ref}={dst_slot.get('count')}"
                    )
                if not dst_slot.get("double_bank") and not dst_slot.get("tune"):
                    raise CompileError(f"BULK 控制目标必须启用 double_bank：{dst_ref}")
            links.append(
                {
                    "src_node": src_ref.node_id,
                    "src_param": src_ref.port_id,
                    "dst_node": dst_ref.node_id,
                    "dst_param": dst_ref.port_id,
                    "type": dst_type,
                    "shape": dst_shape,
                    "count": count,
                    "transport": transport,
                          **({"src_slot": src_slot_id, "dst_slot": dst_slot_id}
                              if transport == "bulk" else {}),
                }
            )
        return links

    def _module_data_points(self, plan: ExecutionPlan, module: dict) -> list[dict[str, Any]]:
        """模块内数据点：叶子按执行序 × manifest 参数序 + bulk_slots 序（槽序号同此顺序）。"""
        points: list[dict[str, Any]] = []
        for leaf in module.get("leaves", []):
            nid = leaf["node"]
            cfg = plan.node_configs[nid]
            info = self.registry.get(cfg["component"])
            key_index: dict[str, int] = {}
            for schema in component_data_points(info.manifest if info else {}, cfg["params"]):
                point = {**schema, "node": nid}
                if point.get("runtime") and schema.get("shape"):
                    task_cfg = next(
                        (task for task in plan.tasks if task["id"] == cfg["task"]), {}
                    )
                    task = Task(
                        id=cfg["task"],
                        sample_rate=task_cfg.get("sample_rate", plan.sample_rate),
                        block_size=task_cfg.get("block_size", plan.block_size),
                    )
                    node = Node(id=nid, component=cfg["component"], params=cfg["params"])
                    shape_schema = {
                        **schema,
                        "shape": [cfg["frames"] if elem == "config:frames" else elem
                                  for elem in schema["shape"]],
                    }
                    shape = self._resolve_param_shape(shape_schema, node, info, task)
                    count = math.prod(shape)
                    if count > int(schema["count"]):
                        raise CompileError(f"节点 {nid} BULK槽 {schema['id']} 形状超出声明容量")
                    point.update(shape=shape, count=count)
                if schema["id"] in key_index:
                    points[key_index[schema["id"]]] = point
                else:
                    key_index[schema["id"]] = len(points)
                    points.append(point)
            for ch in (info.manifest.get("custom_handles", []) if info else []):
                points.append({**ch, "node": nid, "kind": "custom", "type": "string"})
        return points

    def _build_id_map(self, plan: ExecutionPlan, double_bank_mode: str = "auto") -> list[dict[str, Any]]:
        """32 位数据 ID 表（用途 kind + 形式 form + 类型/个数 + 双 bank 生效位），动态/生成两路共用。"""
        entries: list[dict[str, Any]] = []
        for module in plan.modules:
            for slot, p in enumerate(self._module_data_points(plan, module)):
                kind = id_kind_of(p)
                declared = bool(p.get("double_bank", False))
                effective = (
                    False if p.get("tune") else True if double_bank_mode == "on"
                    else False if double_bank_mode == "off"
                    else declared
                )
                entries.append(
                    {
                        "id": id_value(kind, module["id"], slot),
                        "node": p["node"],
                        "key": p["id"],
                        "kind": kind,
                        "form": id_form_of(p),
                        "type": p.get("type", "float"),
                        "count": int(p.get("count", 1) or 1),
                        "name": p.get("name", p["id"]),
                        "runtime": bool(p.get("runtime", False)),
                        "double_bank": effective,
                        "reply": bool(p.get("reply", False)),
                    }
                )
        return entries

    def _build_module_layout(self, execution_order: list[str]) -> list[dict[str, Any]]:
        """按 flatId 路径前缀分组：模块=子组件实例路径（根="" 存顶层叶子）。

        - 模块 id：模块树 DFS 前序（根=0，子模块按路径字典序），同一份工程内稳定；
        - 模块内叶子槽：按执行序编号（叶子=该模块的直接子节点）。
        数据点级槽（参数/探针/bulk）由生成器按 manifest 顺序继续展开。
        """
        module_limit = 256  # 8 bit module id
        paths = {""}
        for nid in execution_order:
            parts = nid.split("__")
            for i in range(1, len(parts)):
                paths.add("__".join(parts[:i]))

        def children(path: str) -> list[str]:
            prefix = path + "__" if path else ""
            return sorted(
                q for q in paths
                if q != path and q.startswith(prefix) and "__" not in q[len(prefix):]
            )

        ordered: list[str] = []

        def dfs(path: str) -> None:
            ordered.append(path)
            for child in children(path):
                dfs(child)

        dfs("")
        if len(ordered) > module_limit:
            raise CompileError(
                f"module count {len(ordered)} exceeds {module_limit} (8-bit module id)"
            )
        ids = {path: i for i, path in enumerate(ordered)}

        modules: list[dict[str, Any]] = []
        for path in ordered:
            prefix = path + "__" if path else ""
            leaves = []
            slot = 0
            for nid in execution_order:
                if path == "":
                    direct = "__" not in nid
                else:
                    direct = nid.startswith(prefix) and "__" not in nid[len(prefix):]
                if direct:
                    leaves.append({"node": nid, "slot": slot})
                    slot += 1
            modules.append({"path": path, "id": ids[path], "leaves": leaves})
        return modules

    def _validate_clock_domains(self, graph: Graph, node_task, *, source_tasks: bool = False) -> None:
        """Every connected flow must be driven by exactly one clock domain.

        Clock sources are components tagged `clock_source: true` with a
        `clock_domain` (e.g. device/file). A graph without any clock source
        runs on the implicit host clock (legacy behavior). Otherwise every
        connected component must contain a clock source, and no component may
        mix two strong (non-file) domains.
        """
        parent = {nid: nid for nid in graph.nodes}

        def find(x: str) -> str:
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for conn in graph.connections:
            source_task = node_task(graph.nodes[conn.from_ref.node_id])
            target_task = node_task(graph.nodes[conn.to_ref.node_id])
            target_info = self.registry.get(graph.nodes[conn.to_ref.node_id].component)
            target_scheduling = (target_info.manifest.get("scheduling") or {}) \
                if target_info else {}
            if source_task.id != target_task.id and target_scheduling.get("async_bridge"):
                continue
            a, b = find(conn.from_ref.node_id), find(conn.to_ref.node_id)
            if a != b:
                parent[a] = b

        components: dict[str, list[str]] = {}
        for nid in graph.nodes:
            components.setdefault(find(nid), []).append(nid)

        any_clocked = False
        undriven: list[str] = []
        for members in components.values():
            domains: set[str] = set()
            for nid in members:
                node = graph.nodes[nid]
                task = node_task(node)
                if task.clock_domain:
                    domains.add(task.clock_domain)
                info = self.registry.get(node.component)
                manifest = info.manifest if info else {}
                scheduling = manifest.get("scheduling") or {}
                if not task.clock_domain and scheduling.get("async_bridge") and not source_tasks:
                    domains.add(f"task:{task.id}")
                if manifest.get("clock_source"):
                    domains.add(
                        str(node.params.get("clock_domain") or
                            task.clock_domain or
                            manifest.get("clock_domain", node.component))
                    )
            strong = domains - {"file"}
            if len(strong) > 1:
                raise CompileError(
                    f"conflicting clock domains {sorted(strong)} in flow {sorted(members)}; "
                    f"separate them or insert an async bridge"
                )
            if domains:
                any_clocked = True
            else:
                undriven.extend(members)
        if any_clocked and undriven:
            raise CompileError(
                f"flow not driven by any clock source (cannot start): {sorted(undriven)}. "
                f"Connect it to a clocked flow or remove it."
            )

    def _propagate_rate_divisors(
        self,
        graph: Graph,
        expanded_ports: dict[str, list[dict[str, Any]]],
        execution_order: list[str],
        node_task,
        rate_inputs: dict[str, list[Connection]],
    ) -> dict[str, int]:
        """Propagate rate divisors along edges.

        A component may declare ``scheduling.divisor: <expr>`` (e.g. resample):
        it runs at its input rate every block, while its output domain (and all
        downstream nodes) run once every N blocks.
        """
        port_divisor: dict[str, int] = {}
        node_divisor: dict[str, int] = {}
        for node_id in execution_order:
            node = graph.nodes[node_id]
            incoming = rate_inputs[node_id]
            up = {port_divisor[str(c.from_ref)] for c in incoming}
            comp = self.registry.get(node.component)
            merging = bool(comp and (comp.manifest.get("scheduling") or {}).get("merge"))
            if len(up) > 1 and not merging:
                raise CompileError(
                    f"rate mismatch at node {node_id}: input divisors {sorted(up)} "
                    f"(merge different rates via appropriate rate components)"
                )
            # merge 节点输入可来自不同速率域：向下游暴露其中最慢的调度除数
            # （与块长 LCM 语义一致：输出按公倍数 tick 对齐）。
            d_in = max(up) if up else 1
            node_divisor[node_id] = d_in
            comp = self.registry.get(node.component)
            factor_expr = (comp.manifest.get("scheduling") or {}).get("divisor") if comp else None
            factor = 1
            if factor_expr is not None:
                task = node_task(node)
                resolved = _resolve_value(factor_expr, node, task)
                if resolved is None:
                    raise CompileError(f"cannot resolve rate divisor for node {node_id}")
                factor = int(resolved)
                if factor < 1:
                    raise CompileError(f"invalid rate divisor {factor} for node {node_id}")
            for pm in expanded_ports[node_id]:
                if pm["direction"] == "output":
                    port_divisor[f"{node_id}:{pm['id']}"] = d_in * factor
        return node_divisor

    def _topological_sort(self, graph: Graph) -> list[str]:
        in_degree: dict[str, int] = {n: 0 for n in graph.nodes}
        adj: dict[str, list[str]] = {n: [] for n in graph.nodes}
        for conn in graph.connections:
            src = conn.from_ref.node_id
            dst = conn.to_ref.node_id
            if src in adj and dst in in_degree:
                adj[src].append(dst)
                in_degree[dst] += 1

        queue = [n for n, d in in_degree.items() if d == 0]
        order: list[str] = []
        while queue:
            node = queue.pop(0)
            order.append(node)
            for neighbor in adj[node]:
                in_degree[neighbor] -= 1
                if in_degree[neighbor] == 0:
                    queue.append(neighbor)

        if len(order) != len(graph.nodes):
            raise CompileError("graph contains cycle")
        return order
