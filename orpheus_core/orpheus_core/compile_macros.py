"""Compile-time graph conditions. No runtime selection or rewiring."""
from __future__ import annotations

import copy
import re
from dataclasses import replace

from .compiler import CompileError

NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*\Z")


def selected_macros(project):
    extra = project.extra
    macros = extra.get("compile_macros", {})
    configs = extra.get("compile_configs", {})
    selected = extra.get("active_compile_config")
    if not isinstance(macros, dict) or not all(isinstance(k, str) and NAME.fullmatch(k) for k in macros):
        raise CompileError("compile_macros must be a mapping of valid macro names")
    if not isinstance(configs, dict) or not all(isinstance(k, str) and k for k in configs):
        raise CompileError("compile_configs must be a mapping")
    if macros or configs or selected is not None:
        if not isinstance(selected, str) or selected not in configs:
            raise CompileError("select a named active_compile_config")
        for name, config in configs.items():
            if not isinstance(config, dict) or not isinstance(config.get("defines"), list):
                raise CompileError(f"compile config {name}: defines must be a list")
            definitions = config["defines"]
            if not all(isinstance(m, str) and m in macros for m in definitions) or len(set(definitions)) != len(definitions):
                raise CompileError(f"compile config {name}: unknown or duplicate macro")
        return selected, set(configs[selected]["defines"]), set(macros)
    return None, set(), set()


def condition_active(condition, defines, registered):
    if condition is None or condition == "":
        return True
    if not isinstance(condition, str):
        raise CompileError("compile_condition must be a macro name or !macro")
    negated = condition.startswith("!")
    macro = condition[1:] if negated else condition
    if not NAME.fullmatch(macro) or macro not in registered:
        raise CompileError(f"unknown or invalid compile condition {condition!r}")
    return (macro not in defines) if negated else (macro in defines)


def _references(graph, edges, location):
    for edge in edges:
        for ref in (edge.from_ref, edge.to_ref):
            if ref.node_id not in graph.nodes:
                raise CompileError(f"{location}: unknown node in connection {ref}")


def _active_graph(graph, defines, registered, location):
    _references(graph, graph.connections + graph.drive_connections, location)
    keep = set()
    for node in graph.nodes.values():
        active = condition_active(node.compile_condition, defines, registered)
        # A platform alternative is a different, anchor-remapping contract.
        # An entire group can be gated, but never change its membership by a macro.
        for other in node.alters:
            if other not in graph.nodes:
                raise CompileError(f"{location}: unknown alter member {other}")
            if (node.compile_condition or "") != (graph.nodes[other].compile_condition or ""):
                raise CompileError(f"{location}: alter group members must declare the same compile_condition")
        if active:
            keep.add(node.id)
    return replace(graph,
                   nodes={k: v for k, v in graph.nodes.items() if k in keep},
                   connections=[e for e in graph.connections if e.from_ref.node_id in keep and e.to_ref.node_id in keep],
                   drive_connections=[e for e in graph.drive_connections if e.from_ref.node_id in keep and e.to_ref.node_id in keep],
                   drive_barriers={(a, b) for a, b in graph.drive_barriers
                                   if a.split(":", 1)[0] in keep and b.split(":", 1)[0] in keep})


def prepare_compile_graph(project):
    """Select the ordinary effective graph on a copy, before flatten/compile.
    No macro fields are persisted back to the source Project.
    """
    if getattr(project, "_compile_macro_selection", None) is not None:
        return project
    name, defines, registered = selected_macros(project)
    all_graphs = [project.graph] + [sub.graph for sub in project.subcomponents]
    if name is None and not any(n.compile_condition for graph in all_graphs for n in graph.nodes.values()):
        return project
    # All source graphs must use valid macro names, including disabled definitions.
    for graph in all_graphs:
        for node in graph.nodes.values():
            condition_active(node.compile_condition, defines, registered)
    original_subs = {s.id: s for s in project.subcomponents}
    if len(original_subs) != len(project.subcomponents):
        raise CompileError("duplicate subcomponent id")
    # Keep every active node; only explicit compile conditions exclude nodes.
    top = _active_graph(project.graph, defines, registered, "main")
    _references(project.graph, project.drive_connections + project.control_connections, "main")
    effective = copy.copy(project)
    effective.graph = top
    keep = set(top.nodes)
    effective.drive_connections = [e for e in project.drive_connections if e.from_ref.node_id in keep and e.to_ref.node_id in keep]
    effective.control_connections = [e for e in project.control_connections if e.from_ref.node_id in keep and e.to_ref.node_id in keep]
    effective.sport_bindings = [b for b in project.sport_bindings if b.node not in project.graph.nodes or b.node in keep]
    effective.extra = dict(project.extra)
    if isinstance(effective.extra.get("graph_parameter_slots"), dict):
        effective.extra["graph_parameter_slots"] = {k:v for k,v in effective.extra["graph_parameter_slots"].items() if k.split(":", 1)[0] not in project.graph.nodes or k.split(":", 1)[0] in keep}
    subs = {}
    disabled = []
    def walk(before, after, prefix, stack):
        for nid, node in before.nodes.items():
            path = (*prefix, nid)
            if nid not in after.nodes:
                disabled.append(list(path))
                continue
            sub_id = node.component.removeprefix("sub:")
            sub = original_subs.get(sub_id)
            if sub is None:
                continue
            if sub_id in stack:
                raise CompileError(f"subcomponent cycle: {' -> '.join((*stack, sub_id))}")
            if sub_id not in subs:
                graph = _active_graph(sub.graph, defines, registered, sub_id)
                # Public ports/params retain their declarations. Existing flatten
                # validates that they still map to a real active endpoint.
                task_entries = [e for e in sub.task_entries
                                if e.get("maps_to") not in sub.graph.nodes or e.get("maps_to") in graph.nodes]
                subs[sub_id] = replace(sub, graph=graph, task_entries=task_entries)
            walk(sub.graph, subs[sub_id].graph, path, (*stack, sub_id))
    walk(project.graph, top, (), ())
    effective.subcomponents = [subs[s.id] for s in project.subcomponents if s.id in subs]
    excluded = {tuple(path) for path in disabled}
    def inactive(path):
        path = tuple(path)
        return any(path[:i] in excluded for i in range(1, len(path)+1))
    routes = []
    for route in project.task_release_routes:
        source = route.get("from", {}).get("root_source_path", [])
        target = route.get("to", {}).get("instance_path", [])
        if inactive(target):
            continue
        # The target entry itself may be macro-gated.
        graph = project.graph
        parent = None
        for part in target:
            node = graph.nodes.get(part)
            parent = original_subs.get(node.component.removeprefix("sub:")) if node else None
            if parent is None:
                break
            graph = parent.graph
        if parent is not None:
            entry = next((e for e in parent.task_entries if e["id"] == route.get("to", {}).get("entry")), None)
            if entry and inactive([*target, entry["maps_to"]]):
                continue
        if inactive(source):
            # An alternative route may still bind this entry. Check after selection.
            continue
        routes.append(route)
    effective.task_release_routes = routes
    for route in project.task_release_routes:
        target = route.get("to", {})
        if inactive(route.get("from", {}).get("root_source_path", [])) and not inactive(target.get("instance_path", [])) and not any(r.get("to")==target for r in routes):
            # A disabled root must not silently turn a live release target into a manual task.
            graph = project.graph
            sub = None
            for part in target.get("instance_path", []):
                node = graph.nodes.get(part)
                sub = original_subs.get(node.component.removeprefix("sub:")) if node else None
                if sub is None: break
                graph = sub.graph
            entry = next((e for e in (sub.task_entries if sub else []) if e["id"] == target.get("entry")), None)
            if not entry or not inactive([*target.get("instance_path", []), entry["maps_to"]]):
                raise CompileError(f"macro disabled root for active task release {route.get('id')}")
    effective._compile_macro_selection = {"name": name, "defines": sorted(defines), "excluded_instance_paths": disabled}
    return effective
