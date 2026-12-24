"""Resolve first-slice logical Task release routes without adding call-graph edges."""

from struct import pack, unpack

from orpheus_core.compiler import CompileError


_PCM_RELEASE_KINDS = {
    "orpheus.builtin.wav_in": "wav_delivery",
    "orpheus.builtin.mp3_in": "mp3_delivery",
    "orpheus.builtin.sweep_gen": "sweep_delivery",
    "orpheus.builtin.constant_source": "constant_delivery",
    "orpheus.builtin.device_in": "device_capture",
    "orpheus.builtin.embed_in": "embed_callback",
    "orpheus.builtin.sport_tdm_in": "sport_tdm_event",
}
_HOST_TASKS = {"orpheus.builtin.task_source", "orpheus.builtin.buffer_source", "orpheus.builtin.signal_gen"}


def source_release_contract(plan, task):
    """Describe a release adapter requirement, not stock host or device support."""
    node = task["source"]
    config = plan.node_configs[node]
    component = config["component"]
    group_id = task.get("trigger_group")
    if task["schedule"]["tick"] != task["block_size"]:
        return None
    if component in _HOST_TASKS and not group_id:
        return {"kind": "host_task", "basis": "accepted_root_block"}
    kind = _PCM_RELEASE_KINDS.get(component)
    if kind is None or config.get("frames") != task["block_size"]:
        return None
    signature = config.get("port_signatures", {}).get("out", {})
    if (signature.get("type") != "audio" or signature.get("direction") != "output"
            or signature.get("sample_format") != "f32"
            or signature.get("frames") != task["block_size"] or signature.get("sample_rate") != task["sample_rate"]):
        return None
    # These sources need the graph PCM buffer for delivery. Embedded/SPORT
    # instead consume a registered host slot and can release without a PCM sink.
    if kind in ("wav_delivery", "mp3_delivery", "device_capture", "sweep_delivery", "constant_delivery") and not any(
            edge["from"] == f"{node}:out" for edge in plan.connections):
        return None
    if kind in ("wav_delivery", "mp3_delivery") and not config["params"].get("file_path"):
        return None
    if kind == "sweep_delivery":
        duration = config["params"].get("duration_s")
        if type(duration) not in (int, float) or not 0.1 <= duration <= 300.0:
            return None
        # The component stores this parameter as float; use the host adapter's
        # same native precision before deciding if even one complete block fits.
        native_duration, = unpack("<f", pack("<f", duration))
        if native_duration * task["sample_rate"] < task["block_size"]:
            return None
    if kind == "sport_tdm_event":
        domain = task.get("clock_domain")
        group = next((g for g in plan.trigger_groups if g["id"] == group_id), None)
        binding = next((b for b in plan.sport_bindings if b["node"] == node and b["direction"] == "input"), None)
        resources = {stream["resource"] for stream in binding["streams"]} if binding else set()
        if (not domain or not group or group.get("clock_domain") != domain or group.get("dispatch") != "master"
                or not resources or group.get("master") not in resources or not resources <= set(group["members"])):
            return None
    elif group_id:
        return None
    return {"kind": kind, "basis": "accepted_root_block"}


def materialize_task_releases(project, plan):
    if not (project.task_entry_anchors or project.task_release_routes):
        return
    if project.task_release_routes and not project.task_release_anchors:
        raise CompileError("Task 释放路由须先展开复合实例，不能绕过入口校验")
    if plan.flow_mode != "task_sequence":
        raise CompileError("公开 Task 入口需要 task_sequence")
    tasks = {task["source"]: task for task in plan.tasks}
    roots = set(plan.entry_nodes)
    targets = {}
    for item in project.task_entry_anchors:
        node = item["node"]
        task = tasks.get(node)
        if task is None or node not in roots:
            # Unselected platform alternatives are not eligible destinations.
            if node not in plan.node_configs:
                continue
            raise CompileError(f"公开 Task 入口 {'/'.join(item['instance_path'])}.{item['entry']} 不是独立执行入口")
        if node in targets:
            raise CompileError(f"公开 Task 入口 {'/'.join(item['instance_path'])}.{item['entry']} 与其他公开入口共享执行 Task")
        if task.get("trigger_group"):
            raise CompileError(f"公开 Task 入口 {'/'.join(item['instance_path'])}.{item['entry']} 已有宿主触发组，不能重复驱动")
        task["activation"] = {"kind": "manual_task_entry"}
        row = {**item, "task": task["id"], "sample_rate": task["sample_rate"], "frames": task["block_size"]}
        targets[node] = row
        plan.task_release_targets.append(row)
    if not project.task_release_routes:
        return
    external_roots = roots - targets.keys()
    if len(external_roots) != 1:
        raise CompileError("Task 释放路由首版需要且仅允许一个外部驱动根；公开 Task 入口不是外部时钟")
    assigned = set()
    for route in project.task_release_anchors:
        key = route["id"]
        source, target = route["source_node"], route["target_node"]
        if source not in external_roots or source not in tasks:
            raise CompileError(f"Task 释放路由 {key} 未接到当前有效的外部驱动根：{'/'.join(route['source_path'])}")
        if target not in targets:
            raise CompileError(f"Task 释放路由 {key} 的实例入口在当前平台未激活：{'/'.join(route['target_path'])}")
        if target in assigned:
            raise CompileError(f"Task 释放路由 {key} 的实例入口已有释放路由，不允许重复驱动")
        assigned.add(target)
        a, b = tasks[source], tasks[target]
        contract = source_release_contract(plan, a)
        if contract is None:
            raise CompileError(f"Task 释放路由 {key} 的根没有受支持的完整块释放契约；请检查输入、固定拍长和外部触发绑定")
        if (a["sample_rate"] != b["sample_rate"]
                or (b.get("clock_domain") and a.get("clock_domain") != b["clock_domain"])):
            raise CompileError(f"Task 释放路由 {key} 的源与入口时基不同；首版不做时钟域转换")
        a_frames, b_frames = a["block_size"], b["block_size"]
        if a["schedule"]["tick"] != a_frames or b["schedule"]["tick"] != b_frames:
            raise CompileError(f"Task 释放路由 {key} 需要两个 Task 均以固定整块推进")
        if a_frames * route["every"] != b_frames:
            raise CompileError(f"Task 释放路由 {key} 的节拍不匹配：源每拍 {a_frames} 帧 × {route['every']}，入口块长 {b_frames} 帧")
        b["activation"] = {"kind": "task_release", "route_id": key}
        plan.task_release_routes.append({
            **route, "source_task": a["id"], "target_task": b["id"],
            "sample_rate": a["sample_rate"], "source_frames": a_frames, "target_frames": b_frames,
            "source_release_contract": contract,
        })
