"""Read-only timing facts derived from the same flattened plan as the executor."""

from collections import defaultdict

from orpheus_core.compiler import GraphCompiler
from orpheus_core.resolve import _build_groups
from orpheus_core.source_taxonomy import source_instance_role
from orpheus_core.subgraph import flatten_project_with_sources
from orpheus_core.task_release import source_release_contract


def _clock_trees(plan, timing_nodes, timing_tasks, registry):
    """Group synchronous dispatch topology by a compiler-designated Task root.

    This is a rooted DAG: multi-parent rejoins remain one node with all inbound
    edges. A Task bridge only transports data; it does not activate the reader.
    """
    if plan.flow_mode != "task_sequence":
        return []
    incoming = defaultdict(list)
    members = defaultdict(list)
    for node in timing_nodes:
        members[node["task"]].append(node)
        for edge in node["dispatch"]:
            incoming[edge["to_node"]].append({
                "node": node["id"], "source_path": node["source_path"],
                "from_port": edge["from_port"], "to_port": edge["to_port"],
                "kind": "sync_emit" if edge["from_port"] is not None else "sync_continue",
                "ordinal": edge["ordinal"],
                **({k: edge[k] for k in ("every", "phase")} if "every" in edge else {}),
            })

    releases_by_source = defaultdict(list)
    release_by_target = {}
    for release in plan.task_release_routes:
        releases_by_source[release["source_task"]].append(release)
        release_by_target[release["target_node"]] = release
        incoming[release["target_node"]].append({
            "node": release["source_node"], "source_path": release["source_path"],
            "from_port": None, "to_port": release["entry"], "kind": "task_release",
            "route_id": release["id"], "every": release["every"], "phase": release["phase"],
        })

    # 有公开入口待接入时，唯一外部驱动根即使没有下游，也要先显示出来。
    external_entries = set(plan.entry_nodes) - {row["node"] for row in plan.task_release_targets}
    plan_tasks = {task["id"]: task for task in plan.tasks}
    trees = []
    for task in timing_tasks:
        if task.get("activation"):
            continue  # Published Task entries are not independent scheduling roots.
        root = task["source"]
        releases = releases_by_source[task["id"]]
        if root is None:
            continue
        pending_release_root = (
            bool(plan.task_release_targets)
            and external_entries == {root["node"]}
            and source_release_contract(plan, plan_tasks[task["id"]]) is not None
            and task["tick_frames"] == task["block_size"]
        )
        if not (plan.call_graph.get(root["node"]) or releases or pending_release_root):
            continue
        tree_nodes = []
        branch_nodes = [*members[task["id"]]]
        for release in releases:
            branch_nodes.extend(members[release["target_task"]])
        # 下级任务保留各自执行树中的选拍、分频等节点信息。
        descendants = [task["id"]]
        for parent in descendants:
            for link in plan.model_releases:
                if link["source_task"] == parent and link["target_task"] not in descendants:
                    descendants.append(link["target_task"])
                    branch_nodes.extend(members[link["target_task"]])
        for node in branch_nodes:
            release = release_by_target.get(node["id"])
            cid = plan.node_configs[node["id"]]["component"]
            cfg = plan.node_configs[node["id"]]
            params = cfg["params"]
            spec = registry.get(cid).manifest.get("trigger_cadence", {})
            ports = defaultdict(int)
            for edge in node["dispatch"]:
                ports[edge["from_port"]] += 1
            explicit = {port: count for port, count in ports.items() if port is not None}
            fanout = any(count > 1 for count in explicit.values())
            if len(explicit) > 1:
                style = "mixed" if fanout else "multi_port"
            elif fanout:
                style = "port_fanout"
            elif ports[None] > 1:
                style = "legacy_fanout"
            else:
                style = None
            # 扇出和多驱动口只描述拓扑；分发源由组件的节拍职责认定。
            role = "member"
            divider = selector = None
            if node["id"] == root["node"]:
                role = "root"
            elif release is not None:
                role = "derived_task"
            elif cfg.get("release_task"):
                role = "model_release"
            elif "factor" in spec:
                role = "divider"
                every, phase = params.get(spec["factor"]), params.get(spec["phase"])
                if type(every) is int and type(phase) is int and 0 <= phase < every:
                    divider = {"every": every, "phase": phase, "basis": "received_trigger"}
            elif "pattern" in spec:
                role = "selector"
                pattern = params.get(spec["pattern"])
                if isinstance(pattern, str) and 1 <= len(pattern) <= 64 and set(pattern) <= {"0", "1"}:
                    selector = {"pattern": pattern, "basis": "received_trigger"}
            tree_nodes.append({
                "id": node["id"], "source_path": node["source_path"], "role": role,
                "incoming": incoming[node["id"]], "dispatch_style": style,
                "timing_distribution": role in ("divider", "selector", "derived_task"),
                **({"task_release": release} if release is not None else {}),
                **({"divider": divider} if role == "divider" else {}),
                **({"selector": selector} if role == "selector" else {}),
            })
        root_cfg = plan.node_configs[root["node"]]
        root_info = registry.get(root_cfg["component"])
        trees.append({
            **{k: task[k] for k in ("clock_domain", "trigger_group", "sample_rate", "tick_frames")},
            "task": task["id"], "root": root, "basis": "task_source", "nodes": tree_nodes,
            "root_clock_hint": root_info.manifest.get("clock_domain") if root_info else None,
        })
    return trees


def _source_kind(node, config, info, data_inputs):
    manifest = info.manifest if info else {}
    if manifest.get("clock_source") is True:
        return "clock_source"
    if config is not None:
        signatures = config["port_signatures"]
        if any(binding["access"] == "write" and not binding["connected"]
               and signatures.get(binding["port"], {}).get("direction") == "input"
               and signatures.get(binding["port"], {}).get("type") == "audio"
               for binding in config["host_ports"]):
            return "host_audio_input"
        return None

    # Omitted platform alternatives have no runtime config. Only a host-write
    # audio input with a matching authored/default mode is evidence of a
    # declared ingress here; a generic audio output or a source-package is not.
    defaults = {item["id"]: item.get("default") for item in manifest.get("parameters", [])}
    values = {**defaults, **node.params}
    for port in manifest.get("ports", []):
        binding = port.get("host_binding") or {}
        if (port.get("direction") == "input" and port.get("type") == "audio"
                and binding.get("access") == "write"
                and (node.id, port["id"]) not in data_inputs
                and all(values.get(key) == expected for key, expected in binding.get("when", {}).items())):
            return "host_audio_input"
    return None


def _unattached_sources(flat, plan, paths, trees, registry):
    attached = {node["id"] for tree in trees for node in tree["nodes"]}
    if plan.flow_mode != "task_sequence":
        # Dataflow is not projected as Task trees. Do not call connected
        # dataflow sources unattached merely because that projection is absent.
        for source, edges in plan.call_graph.items():
            if edges:
                attached.add(source)
                attached.update(edge["node"] for edge in edges)

    graph = flat.graph
    omitted = set(plan.ignored_nodes)
    active = set(plan.node_configs)
    selected_alternates = {}
    resolution_nodes = [node for node in graph.nodes.values() if node.id not in omitted]
    for group in _build_groups(resolution_nodes, graph):
        selected = active.intersection(group)
        if len(selected) == 1:
            counterpart, = selected
            selected_alternates.update({item: counterpart for item in group if item not in active})
    binding_nodes = {edge[side].split(":", 1)[0]
                     for edge in plan.connections for side in ("from", "to")}
    binding_nodes.update(edge[side] for edge in plan.control_links for side in ("src_node", "dst_node"))
    data_inputs = {(edge.to_ref.node_id, edge.to_ref.port_id) for edge in graph.connections}
    entries = set(plan.entry_nodes)

    public_entries = {row["node"]: row for row in plan.task_release_targets}
    sources = []
    for node in graph.nodes.values():
        if node.id in attached:
            continue
        config = plan.node_configs.get(node.id)
        info = registry.get(node.component)
        kind = _source_kind(node, config, info, data_inputs)
        if not kind:
            continue
        row = {
            "node": node.id, "source_path": list(paths[node.id]), "label": node.label or node.id,
            "source_kind": kind, "active": config is not None,
            "root_clock_hint": info.manifest.get("clock_domain") if info and kind == "clock_source" else None,
        }
        if node.id in public_entries:
            entry = public_entries[node.id]
            row.update(reason="manual_task_entry", source_kind="task_entry", root_clock_hint=None,
                       instance_path=entry["instance_path"], entry=entry["entry"], task=entry["task"])
        elif config is None:
            if node.id in omitted:
                row.update(reason="excluded_from_plan", detail="debug_pruned")
            elif node.id in selected_alternates:
                counterpart = selected_alternates[node.id]
                row.update(reason="inactive_platform_alternative", active_source_path=list(paths[counterpart]))
            else:
                row.update(reason="excluded_from_plan")
        else:
            row["task"] = config["task"]
            if node.id in binding_nodes:
                row["reason"] = "binding_only"
            elif kind == "clock_source" and node.id in entries:
                row["reason"] = "isolated_root"
            else:
                row["reason"] = "no_driver_connection"
        sources.append(row)
    return sources


def preview_static_timing(project, registry, model_id=None):
    if model_id is None:
        flat, paths = flatten_project_with_sources(project, registry)
        plan = GraphCompiler(registry).compile(flat, backend="dynamic", allow_test_fixtures=True)
    else:
        from orpheus_core.model_ports import compile_model_plan
        paths = {}
        flat, plan, ports = compile_model_plan(project, model_id, paths=paths)
        # 去掉独立编译的临时实例前缀，入口和供数适配器定位到模型端口。
        paths = {node: path[1:] if path[0] == "model" else path for node, path in paths.items()}
        for key, port in ports.items():
            prefix = "drive_" if "drive" in port else "supply_" if port["direction"] == "input" else "capture_"
            paths[prefix + key] = ["@port/" + key]
    for release in getattr(plan, "model_releases", []):
        for node, key in (("sink", "release"), ("root", "target")):
            if model_id is None or release["instance"] != "model":
                paths[release[node]] = [release["instance"], "@port/" + release[key]]
    for node in plan.node_configs:
        paths.setdefault(node, [node])
    tasks = {item["id"]: item for item in plan.tasks}

    def endpoint(node):
        return {"node": node, "source_path": list(paths[node])} if node in paths else None

    def evidence_type(kind):
        return kind if kind in {"audio", "bulk", "trigger"} else "unknown"

    entries = set(plan.entry_nodes)
    result = []
    for node in plan.execution_order:
        cfg = plan.node_configs[node]
        task = tasks[cfg["task"]]
        schedule = task["schedule"]
        period = schedule["periods"][node]
        phase = schedule.get("phases", {}).get(node) if plan.flow_mode == "task_sequence" else period - 1
        info = registry.get(cfg["component"])
        signatures = cfg["port_signatures"]
        dispatch = []
        ordinals = defaultdict(int)
        for edge in plan.call_graph[node]:
            source = edge.get("source_interface")
            ordinals[source] += 1
            dispatch.append({
                "from_port": source, "to_node": edge["node"], "to_path": list(paths[edge["node"]]),
                "to_port": edge.get("target_interface"), "ordinal": ordinals[source],
                "kind": evidence_type(signatures.get(source, {}).get("type")),
                **({"every": edge["every"], "phase": edge["phase"]} if source is None else {}),
            })

        ports = list(cfg.get("output_drive_ports", {}))
        declaration = (info.manifest.get("execution", {}).get("emission_order") if info else None)
        # Metadata is a component contract, not a proof that native code follows
        # it. Only surface it when the compiled output shape agrees exactly.
        if declaration and set(declaration["ports"]) == set(ports):
            emission = {"kind": "declared", **declaration}
        elif len(ports) == 1:
            emission = {"kind": "single", "ports": ports, "may_skip": True}
        else:
            emission = {"kind": "unknown", "ports": [], "may_skip": True}
        source_role = source_instance_role(node, cfg, task, info, dispatch, plan.flow_mode)
        result.append({
            "id": node, "source_path": list(paths[node]), "task": cfg["task"],
            **({"source_role": source_role} if source_role else {}),
            "entry": node in entries, "sample_rate": cfg["sample_rate"], "frames": cfg["frames"],
            "period": period, "phase": phase, "clock_domain": task["clock_domain"],
            "dispatch": dispatch, "emission": emission,
        })
    timing_tasks = [{
        "id": task["id"], "name": task["name"], "sample_rate": task["sample_rate"],
        "block_size": task["block_size"], "tick_frames": task["schedule"]["tick"],
        "clock_domain": task["clock_domain"], "trigger_group": task["trigger_group"],
        "entries": [endpoint(node) for node in task["entry_nodes"]], "source": endpoint(task.get("source")),
        **({"activation": task["activation"]} if task.get("activation") else {}),
    } for task in plan.tasks]
    trees = _clock_trees(plan, result, timing_tasks, registry)
    roots = []
    if plan.flow_mode == "task_sequence":
        for task, timing_task in zip(plan.tasks, timing_tasks, strict=True):
            if timing_task["source"] and not task.get("activation") and (contract := source_release_contract(plan, task)):
                roots.append({
                    **timing_task["source"], "task": task["id"], "sample_rate": task["sample_rate"],
                    "frames": task["block_size"], "source_release_contract": contract,
                })
    return {
        "flow_mode": plan.flow_mode, "target": plan.target,
        **({"compile_selection": plan.compile_selection} if hasattr(plan, "compile_selection") else {}),
        "multi_clock": (sum(1 for task in timing_tasks if not task.get("activation")) > 1
                        if plan.task_release_targets else plan.schedule["multi_clock"]),
        "clock_domains": plan.clock_domains, "trigger_groups": plan.trigger_groups,
        "tasks": timing_tasks, "nodes": result,
        "clock_trees": trees,
        "unattached_sources": _unattached_sources(flat, plan, paths, trees, registry),
        "task_release_roots": roots,
        "task_release_targets": plan.task_release_targets,
        "task_release_routes": plan.task_release_routes,
        "model_releases": getattr(plan, "model_releases", []),
        "clock_tree_capabilities": {
            "queued_task_activation": False, "physical_alignment_verified": False,
            "instance_task_release": model_id is None and plan.flow_mode == "task_sequence",
        },
        "activations": [],
    }
