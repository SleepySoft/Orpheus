"""驱动图：入口与端口声明确定续接，节拍只读取入口声明。"""

from __future__ import annotations

from dataclasses import dataclass, replace
from fractions import Fraction

from orpheus_core.compiler import CompileError, ExecutionPlan, _expand_port_manifests, _resolve_value
from orpheus_core.project import DriveConnection, PortRef, Project, Task
from orpheus_core.registry import Registry


def validate_reblock_cadence(plan: ExecutionPlan) -> None:
    """只验证 WAV 同源直连：每次先交付音频，随后交付一个 tick。"""
    fifos = [node for node, cfg in plan.node_configs.items()
             if cfg["component"] == "orpheus.builtin.audio_reblock_fifo"]
    if not fifos:
        return
    incoming = {node: [] for node in plan.node_configs}
    for source, edges in plan.call_graph.items():
        for edge in edges:
            incoming[edge["node"]].append((source, edge))

    for node in fifos:
        params = plan.node_configs[node]["params"]
        written, read, capacity = (params[k] for k in ("input_frames", "output_frames", "capacity_frames"))
        if capacity < max(written, read):
            raise CompileError(f"节点 {node} 重分块缓冲容量 {capacity} 帧，小于单次读写块长")
        if len(incoming[node]) != 2:
            continue
        entries = {edge.get("target_interface"): (source, edge) for source, edge in incoming[node]}
        if not {"in", "tick"} <= entries.keys():
            continue
        writer, write_edge = entries["in"]
        selector, read_edge = entries["tick"]
        if (plan.node_configs[writer]["component"] != "orpheus.builtin.wav_in"
                or write_edge.get("source_interface") != "out"
                or plan.node_configs[selector]["component"] != "orpheus.builtin.trigger_selector"
                or read_edge.get("source_interface") != "out" or len(incoming[selector]) != 1):
            continue
        tick_source, tick_edge = incoming[selector][0]
        if (tick_source != writer or tick_edge.get("source_interface") != "tick"
                or tick_edge.get("target_interface") != "in"):
            continue

        pattern = plan.node_configs[selector]["params"]["pattern"]
        if not isinstance(pattern, str) or not 1 <= len(pattern) <= 64 or set(pattern) - {"0", "1"}:
            raise CompileError(f"节点 {selector} 的拍型必须为 1–64 个 0 或 1")
        level = 0
        for beat, gate in enumerate(pattern, 1):
            level += written
            if level > capacity:
                raise CompileError(f"节点 {node} 第 {beat} 拍写入后溢出：需要 {level} 帧，容量 {capacity} 帧")
            if gate == "1":
                if level < read:
                    raise CompileError(f"节点 {node} 第 {beat} 拍读取欠载：只有 {level} 帧，需要 {read} 帧")
                level -= read
        if level:
            raise CompileError(f"节点 {node} 每周期剩余 {level} 帧，持续运行会溢出；请调整拍型或块长")


def validate_call_order(edge: DriveConnection) -> None:
    value = edge.call_order
    if value is not None and (type(value) is not int or not 0 <= value <= 2147483647):
        raise CompileError(f"Invalid call_order for {edge.from_ref} -> {edge.to_ref}: expected nonnegative integer <= 2147483647")


def order_outlet_calls(edges: list[DriveConnection]) -> list[DriveConnection]:
    """Rank only effective calls of the same actual outlet.

    Preserve legacy global positions between outlets; publication order across
    different output ports still belongs to the component algorithm.
    """
    if not any(edge.call_order is not None for edge in edges):
        return edges
    result = list(edges)
    groups = {}
    for index, edge in enumerate(edges):
        validate_call_order(edge)
        groups.setdefault(str(edge.from_ref), []).append(index)
    for outlet, indices in groups.items():
        ranked = {}
        for index in indices:
            edge = edges[index]
            rank = edge.call_order
            if rank is None:
                continue
            if rank in ranked and str(ranked[rank].to_ref) != str(edge.to_ref):
                raise CompileError(
                    f"Duplicate call_order {rank} on outlet {outlet}: "
                    f"{ranked[rank].to_ref} and {edge.to_ref}")
            ranked[rank] = edge
        sorted_edges = sorted((edges[i] for i in indices),
                              key=lambda edge: (edge.call_order is None, edge.call_order or 0))
        for index, edge in zip(indices, sorted_edges):
            result[index] = edge
    return result


def resolve_drive_connections(project: Project, registry: Registry, *,
                              validate_order: bool = True) -> list[DriveConnection]:
    """Resolve declared calls and legacy explicit drive overrides first."""
    edges = list(project.drive_connections)
    inferred: list[DriveConnection] = []
    explicit_targets = {edge.to_ref.node_id for edge in edges}
    pairs = {(edge.from_ref.node_id, edge.to_ref.node_id) for edge in edges}
    effective = {(str(edge.from_ref), str(edge.to_ref)): (edges, index)
                 for index, edge in enumerate(edges)}
    ports = {}
    declared_nodes: set[str] = set()
    for node in project.graph.nodes.values():
        info = registry.get(node.component)
        if info is None:
            raise CompileError(f"组件不存在：{node.component}（节点 {node.id}）")
        if "interfaces" in info.manifest:
            declared_nodes.add(node.id)
        task = project.tasks.get(node.task, project.get_default_task())
        for port in _expand_port_manifests(node, info, task):
            ports[f"{node.id}:{port['id']}"] = port

    def passive(connection):
        if validate_order and connection.call_order is not None:
            raise CompileError(f"call_order requires an effective drive call: {connection.from_ref} -> {connection.to_ref}")

    def merge_rank(identity, connection):
        if not validate_order or connection.call_order is None:
            return
        items, index = effective[identity]
        existing = items[index]
        if existing.call_order is not None and existing.call_order != connection.call_order:
            raise CompileError(f"Conflicting call_order on same drive endpoint {identity[0]} -> {identity[1]}: "
                               f"{existing.call_order} != {connection.call_order}")
        if existing.call_order is None:
            items[index] = replace(existing, call_order=connection.call_order)

    def infer(source, target, connection):
        identity = (str(source), str(target))
        effective[identity] = (inferred, len(inferred))
        inferred.append(DriveConnection(source, target, call_order=connection.call_order))

    for connection in project.graph.connections:
        if validate_order:
            validate_call_order(connection)
        src, dst = connection.from_ref.node_id, connection.to_ref.node_id
        if (str(connection.from_ref), str(connection.to_ref)) in project.graph.drive_barriers:
            passive(connection)
            continue
        source_port = ports.get(str(connection.from_ref))
        target_port = ports.get(str(connection.to_ref))
        if source_port is None or target_port is None:
            raise CompileError(f"数据连接引用不存在的端口：{connection.from_ref} → {connection.to_ref}")
        declared = src in declared_nodes
        if declared:
            identity = (str(connection.from_ref), str(connection.to_ref))
            if "drive_port_no" not in source_port or target_port.get("process") is not True:
                passive(connection)
                continue
            if identity in effective:
                merge_rank(identity, connection)
                continue
            infer(connection.from_ref, connection.to_ref, connection)
            continue
        if (target_port.get("process") is False
                or (dst in declared_nodes and target_port.get("process") is not True)):
            passive(connection)
            continue
        if not all(port.get("propagate_drive", port["type"] in ("audio", "bulk"))
                   for port in (source_port, target_port)):
            passive(connection)
            continue
        source, target = PortRef(src, "out"), PortRef(dst, "in")
        identity = (str(source), str(target))
        if dst in explicit_targets or (src, dst) in pairs:
            if identity in effective:
                merge_rank(identity, connection)
            else:
                passive(connection)
            continue
        infer(source, target, connection)
        pairs.add((src, dst))
    effective_edges = inferred + edges
    return order_outlet_calls(effective_edges) if validate_order else effective_edges


@dataclass
class TaskFlow:
    order: list[str]
    roots: dict[str, str]
    ancestors: dict[str, set[str]]
    cadences: dict[str, tuple[int, int]]
    first_calls: dict[str, int]

    def require_before(self, source: str, target: str) -> None:
        if self.first_calls[source] >= self.first_calls[target]:
            raise CompileError(
                f"Task 顺序未声明：{source} 必须在 {target} 之前调用；"
                "请检查驱动入口顺序与端口传播边界；参数控制线不会补充调用顺序"
            )


def build_task_flow(project: Project, registry: Registry) -> TaskFlow:
    nodes = {
        nid: node for nid, node in project.graph.nodes.items()
        if not (registry.get(node.component) and
                registry.get(node.component).manifest.get("execution", {}).get("none"))
    }
    incoming = {nid: [] for nid in nodes}
    outgoing = {nid: [] for nid in nodes}
    seen: set[tuple[str, str]] = set()
    effective_connections = resolve_drive_connections(project, registry)
    for edge in effective_connections:
        src, dst = edge.from_ref.node_id, edge.to_ref.node_id
        if src not in nodes or dst not in nodes:
            raise CompileError(f"驱动连接引用不存在或不可执行的节点：{edge.from_ref} → {edge.to_ref}")
        source_info = registry.get(nodes[src].component)
        target_info = registry.get(nodes[dst].component)
        declared = bool(source_info and "interfaces" in source_info.manifest)
        if declared:
            if source_info is None or target_info is None:
                raise CompileError(f"驱动连接引用不存在的组件：{edge.from_ref} → {edge.to_ref}")
            source_ports = _expand_port_manifests(
                nodes[src], source_info, project.tasks.get(nodes[src].task, project.get_default_task()))
            target_ports = _expand_port_manifests(
                nodes[dst], target_info, project.tasks.get(nodes[dst].task, project.get_default_task()))
            source_port = next((p for p in source_ports if p["id"] == edge.from_ref.port_id), None)
            target_port = next((p for p in target_ports if p["id"] == edge.to_ref.port_id), None)
            if (source_port is None or "drive_port_no" not in source_port
                    or target_port is None or target_port.get("process") is not True):
                raise CompileError(f"驱动连接必须引用已声明的驱动出口和处理入口：{edge.from_ref} → {edge.to_ref}")
            if edge.every != 1 or edge.phase != 0:
                raise CompileError("接口级交付的调用次数由组件控制，连接不能再次分频")
            identity = (str(edge.from_ref), str(edge.to_ref))
        else:
            if edge.from_ref.port_id != "out" or edge.to_ref.port_id != "in":
                raise CompileError("未迁移组件的驱动接口必须使用 node:out → node:in")
            identity = (src, dst)
        if identity in seen:
            raise CompileError(f"驱动连接重复：{src} → {dst}")
        seen.add(identity)
        if (type(edge.every) is not int or edge.every < 1 or
                type(edge.phase) is not int or not 0 <= edge.phase < edge.every):
            raise CompileError(f"驱动连接 {src} → {dst}：every 必须为正整数，phase 必须在 [0, every) 内")
        incoming[dst].append(edge)
        outgoing[src].append(edge)

    degree = {nid: len(edges) for nid, edges in incoming.items()}
    queue = [nid for nid, count in degree.items() if not count]
    order: list[str] = []
    roots: dict[str, str] = {}
    ancestors: dict[str, set[str]] = {}
    cadences: dict[str, tuple[int, int]] = {}
    tasks: dict[str, Task] = {}
    template = project.get_default_task()
    published_entries = {entry["node"] for entry in project.task_entry_anchors}
    for nid in queue:
        info = registry.get(nodes[nid].component)
        if info is None or not info.manifest.get("clock_source"):
            raise CompileError(f"节点 {nid} 没有驱动来源；Task 必须从 clock_source 源开始")
        roots[nid] = nid
        ancestors[nid] = set()
        cadences[nid] = (1, 0)
        old_task = project.tasks.get(nodes[nid].task, template)
        if nodes[nid].task != "default" and nodes[nid].task not in project.tasks:
            raise CompileError(f"Source {nid} 引用不存在的 Task：{nodes[nid].task}")
        task_id = nodes[nid].task if nodes[nid].task != "default" else f"task_{nid}"
        if task_id in tasks:
            raise CompileError(f"每个 Source 必须独占逻辑 Task：{task_id} 包含多个源")
        task = replace(old_task, id=task_id, name=nodes[nid].label or nid)
        # A public entry borrows the default Task's clock scale, not its hardware
        # subscription. A specifically named Task still owns its explicit trigger.
        if nid in published_entries and nodes[nid].task == "default":
            task = replace(task, trigger_group="")
        if nodes[nid].component == "orpheus.builtin.task_source":
            # 同源派生拍可能对应小数 Hz，用帧数表达，不做任何取整。
            frames = nodes[nid].params.get("period_frames", 0)
            if type(frames) is not int or not 0 <= frames <= 192000:
                raise CompileError(f"任务源 {nid}：period_frames 必须为 0 到 192000 的整数")
            if frames:
                task = replace(task, block_size=frames)
            else:
                hz = nodes[nid].params.get("frequency_hz", 100)
                if type(hz) is not int or hz < 1 or hz > 192000 or task.sample_rate % hz:
                    raise CompileError(
                        f"任务源 {nid}：frequency_hz 必须为正整数且整除 Task 时间基准 "
                        f"{task.sample_rate} Hz；不能用取整改变声明的调用频率"
                    )
                task = replace(task, block_size=task.sample_rate // hz)
        tasks[task_id] = task
        nodes[nid].task = task_id

    index = 0
    while index < len(queue):
        nid = queue[index]
        index += 1
        order.append(nid)
        for edge in outgoing[nid]:
            dst = edge.to_ref.node_id
            degree[dst] -= 1
            if degree[dst]:
                continue
            info = registry.get(nodes[dst].component)
            if info and info.manifest.get("clock_source"):
                raise CompileError(f"Source {dst} 不能被另一个 Source 调用；请使用独立 Task 和显式跨 Task 桥")
            parents = incoming[dst]
            source_roots = {roots[e.from_ref.node_id] for e in parents}
            if len(source_roots) != 1:
                raise CompileError(f"节点 {dst} 被多个 Source/Task 直接调用；请通过显式跨 Task 桥交付数据")
            rates = []
            ancestors[dst] = set()
            for e in parents:
                src = e.from_ref.node_id
                period, phase = cadences[src]
                rates.append((period * e.every, phase + period * e.phase))
                ancestors[dst].update(ancestors[src] | {src})
            roots[dst] = next(iter(source_roots))
            nodes[dst].task = nodes[roots[dst]].task
            cadences[dst] = rates[0]
            queue.append(dst)
    if len(order) != len(nodes):
        raise CompileError("驱动图包含循环；当前 Task 顺序模式要求显式无环调用，不将环猜成循环语句")
    if not order:
        raise CompileError("Task 顺序模式至少需要一个 Source")
    first_calls: dict[str, int] = {}
    stack = list(reversed([nid for nid in order if roots[nid] == nid]))
    while stack:
        nid = stack.pop()
        if nid in first_calls:
            continue
        first_calls[nid] = len(first_calls)
        stack.extend(e.to_ref.node_id for e in reversed(outgoing[nid]))
    project.tasks = tasks
    project.drive_connections = effective_connections
    return TaskFlow(list(first_calls), roots, ancestors, cadences, first_calls)


def output_cadence(manifest: dict, port: dict, node, task: Task) -> tuple[int, int]:
    contract = port.get("cadence", {})
    scheduling = manifest.get("scheduling") or {}
    period = _resolve_value(contract.get("period", scheduling.get("divisor", 1)),
                            node, task, exact=True)
    phase = _resolve_value(contract.get("phase", period - 1 if period is not None else -1),
                           node, task, exact=True)
    if (period is None or phase is None or Fraction(period).denominator != 1 or
            Fraction(phase).denominator != 1 or period < 1 or not 0 <= phase < period):
        raise CompileError(f"节点 {node.id} 端口 {port['id']} 的交付周期/相位必须为合法整数")
    return int(period), int(phase)
