"""Subcomponent (composite) expansion: flatten hierarchical graphs before compile.

Composite components are referenced by the same component ids as atomic
components. Flattening expands every composite instance recursively
into a pure-atomic graph, so the compiler / runtime / codegen never see the
hierarchy (Simulink "virtual subsystem" style).
"""

from __future__ import annotations

import copy
from dataclasses import replace

from orpheus_core.compiler import CompileError
from orpheus_core.project import Connection, ControlConnection, DriveConnection, Graph, Node, PortRef, Project, Subcomponent
from orpheus_core.registry import Registry

SUB_PREFIX = "sub:"
NODE_SEP = "__"
BRIDGE_COMPONENTS = {
    "orpheus.builtin.access_bridge",
    "orpheus.builtin.uart_link",
}


def is_subcomponent_ref(component: str, subs: dict[str, Subcomponent] | None = None) -> bool:
    return component.startswith(SUB_PREFIX) or bool(subs and component in subs)


def subcomponent_id(component: str) -> str:
    """Return the logical id for legacy ``sub:id`` or a uniform bare id."""
    return component[len(SUB_PREFIX):] if component.startswith(SUB_PREFIX) else component


def _validate_subcomponent(sub: Subcomponent, subs: dict[str, Subcomponent]) -> None:
    bridge_nodes = [node.id for node in sub.graph.nodes.values() if node.component in BRIDGE_COMPONENTS]
    if bridge_nodes:
        raise CompileError(
            f"subcomponent {sub.id}: Bridge 配置只能位于工程主图：{sorted(bridge_nodes)}"
        )
    seen: set[str] = set()
    for port in sub.ports:
        if port.propagate_drive is not None and type(port.propagate_drive) is not bool:
            raise CompileError(f"复合组件 {sub.id} 端口 {port.id}：propagate_drive 必须为布尔值")
        if port.id in seen:
            raise CompileError(f"subcomponent {sub.id}: duplicate port id {port.id!r}")
        seen.add(port.id)
        if port.model_port is not None and port.maps_to == "@unbound:port":
            raise CompileError(f"模型端口 {sub.id}:{port.id} 尚未连接内部接点")
        try:
            ref = PortRef.parse(port.maps_to)
        except ValueError as exc:
            raise CompileError(
                f"subcomponent {sub.id}: invalid maps_to {port.maps_to!r}: {exc}"
            ) from exc
        node = sub.graph.nodes.get(ref.node_id)
        if node is None:
            raise CompileError(
                f"subcomponent {sub.id}: port {port.id!r} maps to unknown node {ref.node_id!r}"
            )
    seen_params: set[str] = set()
    for param in sub.public_parameters:
        if param.id in seen_params:
            raise CompileError(f"subcomponent {sub.id}: duplicate public parameter id {param.id!r}")
        seen_params.add(param.id)
        if param.direction not in ("input", "output"):
            raise CompileError(
                f"subcomponent {sub.id}: public parameter {param.id!r} has invalid direction {param.direction!r}"
            )
        try:
            ref = PortRef.parse(param.maps_to)
        except ValueError as exc:
            raise CompileError(
                f"subcomponent {sub.id}: invalid public parameter maps_to {param.maps_to!r}: {exc}"
            ) from exc
        node = sub.graph.nodes.get(ref.node_id)
        if node is None:
            raise CompileError(
                f"subcomponent {sub.id}: public parameter {param.id!r} maps to unknown node {ref.node_id!r}"
            )


    entry_ids, entry_targets = set(), set()
    for entry in sub.task_entries:
        key, mapped = entry["id"], entry["maps_to"]
        if key in entry_ids or mapped in entry_targets:
            raise CompileError(f"复合组件 {sub.id}: Task 入口重复：{key} → {mapped}")
        entry_ids.add(key)
        entry_targets.add(mapped)
        node = sub.graph.nodes.get(mapped)
        if node is None or node.component != "orpheus.builtin.task_source":
            raise CompileError(f"复合组件 {sub.id}: Task 入口 {key} 须映射该定义内的 task_source 节点：{mapped}")


def _bind_task_release_anchors(project, subs, source_paths):
    atomic_by_path = {path: node_id for node_id, path in source_paths.items()}
    entries = {}

    def find_entries(graph, prefix=()):
        for node in graph.nodes.values():
            sub = subs.get(subcomponent_id(node.component))
            if sub is None:
                continue
            instance = (*prefix, node.id)
            for entry in sub.task_entries:
                path = (*instance, entry["maps_to"])
                flat_node = atomic_by_path.get(path)
                if flat_node is None:
                    raise CompileError(f"Task 入口无法定位实例 {'/'.join(path)}")
                row = {"instance_path": list(instance), "entry": entry["id"],
                       "source_path": list(path), "node": flat_node}
                entries[(instance, entry["id"])] = row
            find_entries(sub.graph, instance)

    find_entries(project.graph)
    routes = []
    seen = set()
    for route in project.task_release_routes:
        key, upstream, downstream = route["id"], route["from"], route["to"]
        if key in seen:
            raise CompileError(f"Task 释放路由 ID 重复：{key}")
        seen.add(key)
        if project.flow_mode != "task_sequence":
            raise CompileError(f"Task 释放路由 {key} 需要 task_sequence")
        if upstream.get("branch_path"):
            raise CompileError(f"Task 释放路由 {key} 首版仅支持直连驱动根，不支持已有派生枝")
        if route.get("capture") is not None:
            raise CompileError(f"Task 释放路由 {key} 首版不支持工程声明 capture；由测试宿主明确提交")
        source_path = tuple(upstream["root_source_path"])
        source = atomic_by_path.get(source_path)
        if source is None:
            raise CompileError(f"Task 释放路由 {key} 的源实例不存在：{'/'.join(source_path)}")
        instance_path = tuple(downstream["instance_path"])
        target = entries.get((instance_path, downstream["entry"]))
        if target is None:
            raise CompileError(f"Task 释放路由 {key} 的实例入口未公开：{'/'.join(instance_path)}.{downstream['entry']}")
        cadence = route.get("cadence") or {"every": 1, "phase": 0}
        every, phase = cadence["every"], cadence["phase"]
        if type(every) is not int or type(phase) is not int or not 1 <= every <= 192000 or not 0 <= phase < every:
            raise CompileError(f"Task 释放路由 {key} 的 cadence 需要 1 ≤ every ≤ 192000 且 0 ≤ phase < every")
        routes.append({
            "id": key, "source_node": source, "source_path": list(source_path),
            "target_node": target["node"], "target_path": target["source_path"],
            "target_instance_path": target["instance_path"], "entry": target["entry"],
            "every": every, "phase": phase, "capture": None,
        })
    return list(entries.values()), routes



def _resolve_boundary_port(
    sub: Subcomponent,
    port_id: str,
    subs: dict[str, Subcomponent],
    stack: tuple[str, ...] = (),
) -> PortRef:
    port = next((candidate for candidate in sub.ports if candidate.id == port_id), None)
    if port is None:
        raise CompileError(f"component {sub.id!r} has no port {port_id!r}")
    target = PortRef.parse(port.maps_to)
    node = sub.graph.nodes[target.node_id]
    if not is_subcomponent_ref(node.component, subs):
        return target
    child_id = subcomponent_id(node.component)
    if child_id in stack:
        raise CompileError("component cycle: " + " -> ".join((*stack, child_id)))
    child = subs.get(child_id)
    if child is None:
        raise CompileError(f"undefined composite component: {node.component!r}")
    nested = _resolve_boundary_port(child, target.port_id, subs, (*stack, sub.id))
    return PortRef(node_id=f"{target.node_id}{NODE_SEP}{nested.node_id}", port_id=nested.port_id)


def _resolve_public_parameter(
    sub: Subcomponent,
    parameter_id: str,
    subs: dict[str, Subcomponent],
    stack: tuple[str, ...] = (),
    chain: list | None = None,
) -> tuple[Subcomponent, object, PortRef]:
    public = next(
        (candidate for candidate in sub.public_parameters if candidate.id == parameter_id),
        None,
    )
    if public is None:
        raise CompileError(f"component {sub.id!r} has no public parameter {parameter_id!r}")
    if chain is not None:
        chain.append(public)
    target = PortRef.parse(public.maps_to)
    node = sub.graph.nodes[target.node_id]
    if not is_subcomponent_ref(node.component, subs):
        return sub, public, target
    child_id = subcomponent_id(node.component)
    if child_id in stack:
        raise CompileError("component cycle: " + " -> ".join((*stack, child_id)))
    child = subs.get(child_id)
    if child is None:
        raise CompileError(f"undefined composite component: {node.component!r}")
    _, leaf_public, nested = _resolve_public_parameter(
        child, target.port_id, subs, (*stack, sub.id), chain
    )
    return child, leaf_public, PortRef(
        node_id=f"{target.node_id}{NODE_SEP}{nested.node_id}", port_id=nested.port_id
    )


def instantiate_subgraph(node: Node, sub: Subcomponent) -> Graph:
    """在直接子实例上注入公开初始化值，递归展开和定义预览共用。"""
    output_overrides = [
        public.id for public in sub.public_parameters
        if public.direction == "output" and public.id in node.params
    ]
    if output_overrides:
        raise CompileError(f"node {node.id}: 子组件控制输出不可由实例赋值: {output_overrides}")
    graph = copy.deepcopy(sub.graph)
    for public in sub.public_parameters:
        if public.direction != "input":
            continue
        value = node.params.get(public.id, public.default)
        if value is None:
            continue
        target = PortRef.parse(public.maps_to)
        if target.node_id not in graph.nodes:
            raise CompileError(f"公开参数 {sub.id}:{public.id} 引用不存在的节点 {target.node_id}")
        graph.nodes[target.node_id].params[target.port_id] = copy.deepcopy(value)
    return graph


def _expand_graph(
    graph: Graph,
    subs: dict[str, Subcomponent],
    prefix: str,
    stack: tuple[str, ...],
    context: Project,
    registry: Registry | None,
    source_paths: dict[str, tuple[str, ...]] | None,
    instance_path: tuple[str, ...] = (),
) -> Graph:
    """Return a flattened copy of `graph` with all node ids prefixed."""
    flat = Graph()
    drive_boundaries: dict[str, tuple[list[str], list[str]]] = {}

    for node in graph.nodes.values():
        if not is_subcomponent_ref(node.component, subs):
            cloned = copy.deepcopy(node)
            cloned.id = prefix + node.id
            if source_paths is not None:
                # 实例 ID 可含 "__"；只在真正生成叶子 ID 的位置记录，不能反向切分。
                if cloned.id in source_paths:
                    raise CompileError(f"展开后的节点 ID 冲突：{cloned.id}，无法唯一定位原图实例")
                source_paths[cloned.id] = (*instance_path, node.id)
            flat.nodes[cloned.id] = cloned
            continue

        sub_id = subcomponent_id(node.component)
        sub = subs.get(sub_id)
        if sub is None:
            raise CompileError(f"undefined subcomponent: {node.component!r} (node {node.id})")
        if sub_id in stack:
            cycle = " -> ".join((*stack, sub_id))
            raise CompileError(f"subcomponent cycle: {cycle}")
        inner_source = instantiate_subgraph(node, sub)
        inner = _expand_graph(
            inner_source, subs, f"{prefix}{node.id}{NODE_SEP}", (*stack, sub_id),
            context, registry, source_paths, (*instance_path, node.id) if source_paths is not None else (),
        )
        public_node = replace(node, params={
            **{p.id: p.default for p in sub.public_parameters if p.default is not None},
            **node.params,
        })
        for port in sub.ports:
            target = _resolve_boundary_port(sub, port.id, subs)
            context.interface_bindings.append({
                "origin": f"{prefix}{node.id}:{port.id}",
                "endpoint": f"{prefix}{node.id}{NODE_SEP}{target}",
                "direction": port.direction,
                "signature": port.signature,
                **({"model_port": port.model_port, "instance": prefix + node.id}
                   if port.model_port is not None else {}),
                **({"virtual_entry": True} if port.virtual_entry else {}),
                "node": public_node,
            })
        for parameter in sub.public_parameters:
            chain = []
            _, _, leaf = _resolve_public_parameter(sub, parameter.id, subs, chain=chain)
            context.parameter_aliases.append({
                "node": prefix + node.id, "key": parameter.id,
                "target_node": f"{prefix}{node.id}{NODE_SEP}{leaf.node_id}",
                "target_key": leaf.port_id,
                "writable": all(p.direction == "input"
                                and p.update_policy in ("immediate", "smoothed", "block_boundary")
                                and p.contract.get("access") != "read"
                                and not p.contract.get("affects_signature")
                                for p in chain),
            })
            if parameter.contract:
                context.parameter_bindings.append({
                    "origin": f"{prefix}{node.id}:{parameter.id}",
                    "endpoint": f"{prefix}{node.id}{NODE_SEP}{leaf}",
                    "contract": parameter.contract,
                    "node": public_node,
                })
        flat.nodes.update(inner.nodes)
        flat.connections.extend(inner.connections)
        flat.drive_connections.extend(inner.drive_connections)
        flat.drive_barriers.update(inner.drive_barriers)
        boundary_connections = inner.drive_connections
        if context.flow_mode == "task_sequence" and registry is not None:
            from orpheus_core.task_flow import resolve_drive_connections
            boundary_connections = resolve_drive_connections(
                replace(context, graph=inner, drive_connections=inner.drive_connections), registry,
                validate_order=False,
            )
        elif context.flow_mode == "task_sequence" and inner.connections and not boundary_connections:
            raise CompileError("自动推导复合组件驱动入口需要组件 Registry；请传入 flatten_project(project, registry)")
        called = {c.to_ref.node_id for c in inner.connections + inner.drive_connections}
        callers = {c.from_ref.node_id for c in boundary_connections}
        input_entries = [
            f"{prefix}{node.id}{NODE_SEP}{_resolve_boundary_port(sub, port.id, subs).node_id}"
            for port in sub.ports if port.direction == "input"
        ]
        drive_boundaries[node.id] = (
            list(dict.fromkeys(input_entries)) if input_entries else
            [nid for nid in inner.nodes if nid not in called],
            [nid for nid in inner.nodes if nid not in callers],
        )

    def map_endpoint(ref: PortRef) -> PortRef:
        node = graph.nodes.get(ref.node_id)
        if node is None or not is_subcomponent_ref(node.component, subs):
            return PortRef(node_id=prefix + ref.node_id, port_id=ref.port_id)
        sub = subs[subcomponent_id(node.component)]
        inner = _resolve_boundary_port(sub, ref.port_id, subs)
        return PortRef(
            node_id=f"{prefix}{ref.node_id}{NODE_SEP}{inner.node_id}",
            port_id=inner.port_id,
        )

    def boundary_blocks(ref: PortRef) -> bool:
        node = graph.nodes.get(ref.node_id)
        if node is None or not is_subcomponent_ref(node.component, subs):
            return False
        sub = subs[subcomponent_id(node.component)]
        port = next(p for p in sub.ports if p.id == ref.port_id)
        return port.propagate_drive is False or boundary_blocks_in_sub(sub, port.maps_to)

    def boundary_blocks_in_sub(sub: Subcomponent, endpoint: str) -> bool:
        ref = PortRef.parse(endpoint)
        child_node = sub.graph.nodes[ref.node_id]
        if not is_subcomponent_ref(child_node.component, subs):
            return False
        child = subs[subcomponent_id(child_node.component)]
        port = next(p for p in child.ports if p.id == ref.port_id)
        return port.propagate_drive is False or boundary_blocks_in_sub(child, port.maps_to)

    for conn in graph.connections:
        mapped = Connection(from_ref=map_endpoint(conn.from_ref), to_ref=map_endpoint(conn.to_ref),
                            call_order=conn.call_order)
        flat.connections.append(mapped)
        if (boundary_blocks(conn.from_ref) or boundary_blocks(conn.to_ref)
                or (str(conn.from_ref), str(conn.to_ref)) in graph.drive_barriers):
            flat.drive_barriers.add((str(mapped.from_ref), str(mapped.to_ref)))

    for conn in graph.drive_connections:
        source = conn.from_ref.node_id
        target = conn.to_ref.node_id
        if conn.from_ref.port_id != "out" or conn.to_ref.port_id != "in":
            flat.drive_connections.append(DriveConnection(
                map_endpoint(conn.from_ref), map_endpoint(conn.to_ref), conn.every, conn.phase,
                call_order=conn.call_order,
            ))
            continue
        sources = drive_boundaries[source][1] if source in drive_boundaries else [prefix + source]
        targets = drive_boundaries[target][0] if target in drive_boundaries else [prefix + target]
        if not sources or not targets:
            raise CompileError(f"子组件驱动边界为空或存在循环：{source} → {target}")
        if conn.call_order is not None and len(set(targets)) > 1:
            raise CompileError(f"call_order on {conn.from_ref} -> {conn.to_ref} expands to multiple calls per outlet; "
                               "rank the individual target calls inside the composite instead")
        for src in sources:
            for dst in targets:
                flat.drive_connections.append(DriveConnection(
                    PortRef(src, "out"), PortRef(dst, "in"), conn.every, conn.phase,
                    call_order=conn.call_order,
                ))

    return flat


def flatten_project(project: Project, registry: Registry | None = None) -> Project:
    """Return a new Project whose graph contains only atomic components."""
    return _flatten_project(project, registry, None)


def flatten_project_with_sources(
    project: Project, registry: Registry | None = None,
) -> tuple[Project, dict[str, tuple[str, ...]]]:
    """在调试编译的同一次展开中收集原图实例链，绝不带入工程或执行计划。"""
    sources: dict[str, tuple[str, ...]] = {}
    flat = _flatten_project(project, registry, sources)
    return flat, sources


def _flatten_project(
    project: Project, registry: Registry | None, source_paths: dict[str, tuple[str, ...]] | None,
    *, scope: str = "environment",
) -> Project:
    from .compile_macros import prepare_compile_graph
    project = prepare_compile_graph(project)
    from .model_ports import resolve_entry
    from .graph_roles import check_graph_roles
    # 接口预览的局部片段可能来自模型内部，不能按环境图检查。
    definitions = project.subcomponents if scope == "preview" else check_graph_roles(
        project, registry or project.registry, standalone=scope == "standalone")
    subs = {s.id: resolve_entry(s) for s in definitions}
    has_release_metadata = bool(project.task_release_routes or any(sub.task_entries for sub in subs.values()))
    if has_release_metadata and source_paths is None:
        source_paths = {}
    if source_paths is not None and len(subs) != len(definitions):
        raise CompileError("复合组件定义 ID 重复，无法唯一定位原图实例")
    for sub in subs.values():
        _validate_subcomponent(sub, subs)

    def map_control_endpoint(ref: PortRef, expected_direction: str) -> PortRef:
        node = project.graph.nodes.get(ref.node_id)
        if node is None or not is_subcomponent_ref(node.component, subs):
            return copy.deepcopy(ref)
        sub = subs[subcomponent_id(node.component)]
        _, public, target = _resolve_public_parameter(sub, ref.port_id, subs)
        if public.direction != expected_direction:
            role = "源" if expected_direction == "output" else "目标"
            raise CompileError(
                f"控制连接{role} {ref} 的公开参数方向应为 {expected_direction}，"
                f"实际为 {public.direction}"
            )
        return PortRef(node_id=f"{node.id}{NODE_SEP}{target.node_id}", port_id=target.port_id)

    flat_control: list[ControlConnection] = []
    for cc in project.control_connections:
        flat_control.append(ControlConnection(
            from_ref=map_control_endpoint(cc.from_ref, "output"),
            to_ref=map_control_endpoint(cc.to_ref, "input"),
        ))

    flat = copy.copy(project)  # shallow: tasks/metadata shared, graph replaced
    graph = copy.copy(project.graph)
    graph.drive_connections = project.drive_connections
    flat.interface_bindings = []
    flat.parameter_bindings = []
    flat.parameter_aliases = []
    flat.graph = _expand_graph(graph, subs, prefix="", stack=(),
                               context=flat, registry=registry or project.registry, source_paths=source_paths)
    flat.drive_connections = flat.graph.drive_connections
    flat.graph.drive_connections = []
    flat.bridges = copy.deepcopy(project.bridges)
    flat.subcomponents = []
    if has_release_metadata:
        flat.task_entry_anchors, flat.task_release_anchors = _bind_task_release_anchors(project, subs, source_paths)
    flat.control_connections = flat_control
    return flat
