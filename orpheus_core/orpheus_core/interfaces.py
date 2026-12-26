"""编辑态端口预览：沿公开引用展开，签名只由编译器推导，不写回声明。"""

from __future__ import annotations

import copy
from dataclasses import replace
from fractions import Fraction
from typing import Any

from orpheus_core.compiler import CompileError, GraphCompiler, NodeSignatureError, _resolve_value
from orpheus_core.project import Graph, Node, Project, Subcomponent
from orpheus_core.registry import Registry
from orpheus_core.subgraph import NODE_SEP, _flatten_project, instantiate_subgraph, subcomponent_id


def _groups(graph: Graph, members: set[str] | None = None) -> list[set[str]]:
    adjacent = {node: set() for node in (graph.nodes if members is None else members)}
    for edge in graph.connections:
        source, target = edge.from_ref.node_id, edge.to_ref.node_id
        if source in adjacent and target in adjacent:
            adjacent[source].add(target)
            adjacent[target].add(source)
    groups = []
    remaining = set(adjacent)
    while remaining:
        group: set[str] = set()
        pending = [min(remaining)]
        while pending:
            node = pending.pop()
            if node in group:
                continue
            group.add(node)
            pending.extend(adjacent[node] - group)
        remaining -= group
        groups.append(group)
    return groups


def _definitions(graph: Graph, subs: dict[str, Subcomponent]) -> list[Subcomponent]:
    needed: dict[str, Subcomponent] = {}
    pending = list(graph.nodes.values())
    while pending:
        component = subcomponent_id(pending.pop().component)
        if component in subs and component not in needed:
            needed[component] = subs[component]
            pending.extend(subs[component].graph.nodes.values())
    return list(needed.values())


def preview_interfaces(project: Project, registry: Registry, view_key: str = "main") -> dict[str, Any]:
    """定位签名错误；保留不依赖失败节点的预览结果。"""
    from .compile_macros import prepare_compile_graph
    original = project
    project = prepare_compile_graph(project)
    if view_key != "main" and project is not original and not any(s.id == subcomponent_id(view_key) for s in project.subcomponents):
        return {"view_key": view_key, "nodes": {}, "connections": [], "diagnostics": []}
    subs = {sub.id: sub for sub in project.subcomponents}
    graph = project.graph
    definition = None
    if view_key != "main":
        definition = subs.get(subcomponent_id(view_key))
        if definition is None:
            raise CompileError(f"不存在的组件视图：{view_key}")
        graph = instantiate_subgraph(Node(id=definition.id, component=definition.id), definition)
    compiler = GraphCompiler(registry)
    nodes: dict[str, Any] = {}
    diagnostics = []
    connections = []
    downstream: dict[str, set[str]] = {key: set() for key in graph.nodes}
    for edge in graph.connections:
        if edge.from_ref.node_id in downstream:
            downstream[edge.from_ref.node_id].add(edge.to_ref.node_id)
        if edge.from_ref.node_id not in graph.nodes and edge.to_ref.node_id not in graph.nodes:
            diagnostics.append({"nodes": [], "message": f"连接引用不存在的节点：{edge.from_ref} → {edge.to_ref}"})
    parts: list[tuple[set[str], Graph, Project]] = []

    def report_error(group: set[str], message: str, owners: set[str]) -> set[str]:
        diagnostics.append({"nodes": sorted(owners), "message": message})
        affected = set(owners) if owners else set(group)
        pending = list(affected)
        while pending:
            for target in (downstream[pending.pop()] & group) - affected:
                affected.add(target)
                pending.append(target)
        for key in affected:
            nodes[key] = {"status": "error" if key in owners else "blocked", "message": message}
        return group - affected

    def flatten(group: set[str]) -> tuple[Graph, Project]:
        part = Graph(
            nodes={key: copy.deepcopy(graph.nodes[key]) for key in graph.nodes if key in group},
            connections=[edge for edge in graph.connections
                         if (edge.from_ref.node_id in group or edge.to_ref.node_id in group)
                         and all(ref.node_id in group or ref.node_id not in graph.nodes
                                 for ref in (edge.from_ref, edge.to_ref))],
        )
        snapshot = replace(
            project, graph=part, subcomponents=_definitions(part, subs),
            # 这里只解析局部接口；工程级释放绑定可能引用本片段以外的节点。
            # 完整时序检查和编译继续验证原工程的绑定。
            control_connections=[], drive_connections=[], task_release_routes=[], flow_mode="dataflow",
        )
        # The full graph has already been macro-selected. A local signature
        # preview may omit another member of an alter group; do not re-filter it.
        if getattr(project, "_compile_macro_selection", None) is not None:
            snapshot._compile_macro_selection = project._compile_macro_selection
        return part, replace(_flatten_project(snapshot, registry, None, scope="preview"), flow_mode=project.flow_mode)

    def expand(group: set[str]) -> None:
        try:
            part, flat = flatten(group)
            parts.append((group, part, flat))
        except (CompileError, ValueError) as exc:
            broken = {}
            for key in sorted(group):
                try:
                    flatten({key})
                except (CompileError, ValueError) as local:
                    broken[key] = str(local)
            remaining = report_error(group, str(exc), set(broken))
            for key, message in broken.items():
                nodes[key]["message"] = message
            for component in _groups(graph, remaining):
                expand(component)

    for group in _groups(graph):
        expand(group)

    clock_context = replace(project, graph=Graph(nodes={
        key: node for _, _, flat in parts for key, node in flat.graph.nodes.items()
    }))
    tasks = {}
    task_errors = {}
    for task in list(project.tasks.values()) or [project.get_default_task()]:
        try:
            tasks[task.id] = compiler._resolve_source_rate(clock_context, task)
        except CompileError as exc:
            task_errors[task.id] = str(exc)
    def visible_owner(group: set[str], node_id: str) -> str | None:
        return max(
            (key for key in group if node_id == key or node_id.startswith(key + NODE_SEP)),
            key=len, default=None,
        )

    for group, part, flat in parts:
        owners: set[str] = set()
        try:
            for node in flat.graph.nodes.values():
                if node.task in task_errors:
                    owners = {owner for item in flat.graph.nodes.values() if item.task == node.task
                              if (owner := visible_owner(group, item.id)) is not None}
                    raise CompileError(task_errors[node.task])
            flat = replace(flat, tasks=tasks)
            conflicts: list[dict[str, Any]] = []
            edge_diagnostics: list[dict[str, Any]] = []
            bindings = {binding["origin"]: binding["endpoint"] for binding in flat.interface_bindings}
            preview_inputs: dict[str, dict[str, int | Fraction]] = {}
            if definition is not None:
                connected = {str(edge.to_ref) for edge in flat.graph.connections}
                instance = Node(id=definition.id, component=definition.id,
                                params={p.id: p.default for p in definition.public_parameters})
                for port in definition.ports:
                    if (port.direction != "input" or port.signature.get("type") not in (None, "audio", "bulk")
                            or port.maps_to.split(":", 1)[0] not in group):
                        continue
                    endpoint = bindings.get(port.maps_to, port.maps_to)
                    if endpoint in connected:
                        continue
                    leaf = flat.graph.nodes[endpoint.split(":", 1)[0]]
                    fields = ("sample_rate",) if port.signature.get("type") == "bulk" else ("block_size", "sample_rate")
                    for field in fields:
                        if field not in port.signature:
                            continue
                        value = _resolve_value(port.signature[field], instance, tasks[leaf.task], exact=True)
                        if (value is None or value <= 0
                                or (field == "block_size" and Fraction(value).denominator != 1)):
                            raise NodeSignatureError(leaf.id, f"接口 {port.id} 的 {field} 无法解析为有效值")
                        preview_inputs.setdefault(endpoint, {})[field] = Fraction(value)
            signatures, expanded = compiler.resolve_port_signatures(
                flat, diagnostics=conflicts, connection_diagnostics=edge_diagnostics,
                preview_inputs=preview_inputs)
            diagnostics.extend(conflicts)
            for key, node in part.nodes.items():
                sub = subs.get(subcomponent_id(node.component))
                declarations = (
                    [{"id": port.id, "direction": port.direction, "maps_to": port.maps_to,
                      **({"ui_role": port.ui_role} if port.ui_role is not None else {}),
                      **({"propagate_drive": port.propagate_drive}
                         if port.propagate_drive is not None else {})}
                     for port in sub.ports]
                    if sub else expanded[key]
                )
                ports = []
                for declaration in declarations:
                    endpoint = bindings.get(f"{key}:{declaration['id']}", f"{key}:{declaration['id']}")
                    leaf = flat.graph.nodes[endpoint.split(":")[0]]
                    messages = [item["message"] for item in conflicts if item["endpoint"] == endpoint]
                    ports.append({
                        **declaration, **signatures[endpoint],
                        "block_size": signatures[endpoint]["frames"],
                        "resolution": {"status": "conflict" if messages else "resolved",
                                       "message": "；".join(messages),
                                       "endpoint": endpoint, "component": leaf.component},
                    })
                nodes[key] = {
                    "status": "resolved", "ports": ports,
                    "diagnostics": [item for item in conflicts if item["origin"].startswith(
                        (f"{key}:", f"{key}__"),
                    )],
                }
            by_edge = {(edge["from"], edge["to"]): edge for edge in edge_diagnostics}
            for edge in part.connections:
                source, target = str(edge.from_ref), str(edge.to_ref)
                resolved = by_edge[(bindings.get(source, source), bindings.get(target, target))]
                constraints = [item["message"] for item in conflicts if item["origin"] in (source, target)]
                message = "\n".join([resolved["message"], *constraints]).strip()
                connection = {
                    **resolved, "from": source, "to": target,
                    "status": "mismatch" if resolved["differences"] or constraints else "matched",
                    "message": message,
                }
                connections.append(connection)
                if message:
                    diagnostics.append({"nodes": [edge.from_ref.node_id, edge.to_ref.node_id],
                                        "from": source, "to": target, "message": message})
        except (CompileError, ValueError, TypeError, ZeroDivisionError) as exc:
            if isinstance(exc, NodeSignatureError):
                owner = visible_owner(group, exc.node_id)
                owners = {owner} if owner is not None else set()
            remaining = report_error(group, str(exc), owners)
            for component in _groups(graph, remaining):
                expand(component)
    for edge in graph.connections:
        affected = next((result for ref in (edge.from_ref, edge.to_ref)
                         if (result := nodes.get(ref.node_id)) and result["status"] != "resolved"), None)
        if affected:
            connections.append({
                "from": str(edge.from_ref), "to": str(edge.to_ref),
                "status": "blocked", "differences": [], "message": affected["message"],
            })
    return {"view_key": view_key, "nodes": nodes, "connections": connections, "diagnostics": diagnostics}
