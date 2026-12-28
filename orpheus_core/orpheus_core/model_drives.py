"""模型释放契约、环境交付和编译后的任务入口。"""
import re
from fractions import Fraction

from .compiler import CompileError
from .project import Connection, Node, PortRef, Task


def validate_drives(instance, ports):
    parents = {}
    for key, port in ports.items():
        if "release" not in port:
            continue
        relation = port["release"]
        if not isinstance(relation, dict):
            raise CompileError(f"{instance}:{key} 任务释放声明无效")
        source, target = relation.get("source"), relation.get("target")
        if not all(isinstance(k, str) and "drive" in ports.get(k, {}) for k in (source, target)):
            raise CompileError(f"{instance}:{key} 必须选择本模型的来源和目标驱动")
        if ports[target]["drive"]["mode"] != "triggered" or target in parents:
            raise CompileError(f"{instance}:{target} 必须是唯一绑定的需触发型驱动")
        parents[target] = source
    for key, port in ports.items():
        if "drive" not in port:
            continue
        if port["drive"]["mode"] == "triggered" and key not in parents:
            raise CompileError(f"{instance}:{key} 需触发型驱动缺少任务释放")
        path = set()
        while key in parents:
            if key in path:
                raise CompileError(f"{instance}:{key} 任务释放关系有环")
            path.add(key)
            key = parents[key]


def prepare_delivery(instance, ports, graph, tasks, pending, index):
    """只创建可调用的目标入口和实际发布的接收点，不为目标注册外部时钟。"""
    result = []
    for key, port in ports.items():
        if "release" not in port:
            continue
        source, target = (port["release"][k] for k in ("source", "target"))
        origin = f"{instance}:{key}"
        row = pending.pop(origin, None)
        if not row or row.get("to") != f"{instance}:{target}":
            raise CompileError(f"任务释放 {origin} 必须由环境交付给 {instance}:{target}")
        if row.get("policy") not in ("direct", "external") or row.get("busy") != "reject":
            raise CompileError(f"{origin} 需要显式选择交付方式和忙时策略")
        if row["policy"] == "external" and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}", row.get("endpoint") or ""):
            raise CompileError(f"{origin} 缺少外部调度端点")
        drive = ports[target]["drive"]
        root, sink = f"mp{index}_drive_{target}", f"mp{index}_release_{key}"
        if root in tasks or root in graph.nodes or sink in graph.nodes:
            raise CompileError(f"{origin} 任务入口或释放节点重名")
        tasks[root] = Task(root, root, drive["reference_rate"], drive["period_frames"])
        graph.nodes[root] = Node(root, "orpheus.builtin.task_source", task=root,
                                 params={"period_frames": drive["period_frames"]})
        graph.nodes[sink] = Node(sink, "orpheus.builtin.trigger_divider", params={"factor": 1, "phase": 0})
        graph.connections.extend([
            Connection(PortRef.parse(port["endpoint"]), PortRef(sink, "in")),
            Connection(PortRef(root, "out"), PortRef.parse(ports[target]["endpoint"])),
        ])
        result.append(dict(instance=instance, source=source, target=target, release=key,
                           sink=sink, root=root, policy=row["policy"], endpoint=row.get("endpoint", ""),
                           busy="reject", outlet=port["endpoint"], snapshots=snapshot_specs(port["release"])))
    return result


def check_path(plan, start, stop, parent, child, registry):
    """从实际调用边核实来源。未知发布规律不虚构分频系数。"""
    stack = [(start, Fraction(1), [])]
    seen = set()
    while stack:
        node, factor, steps = stack.pop()
        if node == stop:
            if child["kind"] == "periodic" and parent["kind"] != "periodic":
                raise CompileError(f"任务释放 {stop} 的事件型来源无法保证周期型目标")
            if child["kind"] == "periodic" and factor is not None:
                if (
                    factor * parent["period_frames"] * child["reference_rate"]
                    != child["period_frames"] * parent["reference_rate"]
                ):
                    raise CompileError(f"任务释放 {stop} 分频后周期与目标驱动规格不符")
            return steps
        if node in seen:
            continue
        seen.add(node)
        cfg = plan.node_configs[node]
        spec = registry.get(cfg["component"]).manifest.get("trigger_cadence", {})
        for edge in plan.call_graph.get(node, []):
            ratio, trace = factor, steps
            if spec and (not isinstance(spec, dict) or not spec.get("outlet") or
                         any(spec.get(k) not in cfg["params"] for k in
                             (("factor", "phase") if "factor" in spec else ("pattern",)))):
                raise CompileError(f"{node} 触发节拍声明无效")
            if spec and edge.get("source_interface") == spec["outlet"]:
                if "factor" in spec:
                    value = cfg["params"][spec["factor"]]
                    phase = cfg["params"][spec["phase"]]
                    if type(value) is not int or type(phase) is not int or not 0 <= phase < value:
                        raise CompileError(f"{node} 分频倍率或相位无效")
                    ratio = factor * value if factor is not None else None
                    trace = steps + [dict(node=node, every=value, phase=phase)]
                else:
                    pattern = cfg["params"][spec["pattern"]]
                    if not isinstance(pattern, str) or not re.fullmatch("[01]{1,64}", pattern):
                        raise CompileError(f"{node} 选拍拍型无效")
                    ones = [i for i, c in enumerate(pattern) if c == "1"]
                    gaps = [b - a for a, b in zip(ones, ones[1:] + [ones[0] + len(pattern)])] if ones else []
                    if len(set(gaps)) != 1:
                        ratio = 0
                    elif factor is not None:
                        ratio = factor * gaps[0]
                    trace = steps + [dict(node=node, pattern=pattern)]
            else:
                ratio = None
            stack.append((edge["node"], ratio, trace))
    raise CompileError(f"任务释放 {stop} 与声明的来源驱动没有实际调用路径")


def snapshot_specs(relation):
    return {key: relation[key] for key in ("request", "response") if key in relation}


def bind_snapshot(plan, row, direction, spec, claimed, registry):
    """显式、单项、同实例的数值快照。提交和返回都在串行任务边界完成。"""
    def endpoint(key):
        value = spec.get(key) if isinstance(spec, dict) else None
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_/]+:[A-Za-z_][A-Za-z0-9_]*", value):
            raise CompileError(f"{row['release']} 的 {direction}.{key} 必须是实例路径:资源")
        node, slot = value.split(":")
        return row["instance"] + "__" + node.replace("/", "__"), slot

    src, read = endpoint("from")
    dst, write = endpoint("to")
    sequence, ready = spec.get("sequence"), spec.get("ready")
    a, b = row["source_task"], row["target_task"]
    if direction == "response":
        a, b = b, a
    slots = {(x["node"], x["key"]): x for x in plan.id_map if x["node"] in {src, dst}}
    # 快照使用组件声明的内部槽能力，不要求用户创建监测点或向宿主导出。
    from .parameter_catalog import component_data_points, kind_of

    def capabilities(node):
        cfg = plan.node_configs.get(node)
        if not cfg:
            return {}
        return {p["id"]: p for p in component_data_points(registry.get(cfg["component"]).manifest)}

    origin, receiver = capabilities(src), capabilities(dst)
    source, target = slots.get((src, read), {}), slots.get((dst, write), {})
    if (plan.node_configs.get(src, {}).get("task") != a or plan.node_configs.get(dst, {}).get("task") != b
            or not isinstance(sequence, str) or not isinstance(ready, str)
            or source.get("form") != "BULK" or target.get("form") != "BULK"
            or source.get("type") != "float" or target.get("type") != "float"
            or source["count"] != target["count"] or not target.get("double_bank")
            or kind_of(origin.get(read, {})) != "probe"
            or origin.get(read, {}).get("access") == "write"
            or receiver.get(write, {}).get("access", "read_write") != "read_write"
            or receiver.get(write, {}).get("readonly")
            or slots.get((src, sequence), {}).get("form") != "SCALAR"
            or slots.get((dst, ready), {}).get("form") != "SCALAR"
            or slots.get((src, sequence), {}).get("type") != "int"
            or kind_of(origin.get(sequence, {})) != "probe"
            or origin.get(sequence, {}).get("access") == "write"
            or slots.get((dst, ready), {}).get("type") != "bool"
            or kind_of(receiver.get(ready, {})) != "setting"
            or receiver.get(ready, {}).get("access", "read_write") != "read_write"
            or receiver.get(ready, {}).get("readonly")
            or receiver.get(ready, {}).get("update_policy") != "immediate"
            or (dst, write) in claimed or (dst, ready) in claimed):
        raise CompileError(f"{row['release']} 的 {direction} 快照任务、载荷、序号或就绪槽不匹配")
    claimed.update(((dst, write), (dst, ready)))
    return dict(src=src, read=read, dst=dst, write=write, sequence=sequence, ready=ready, count=source["count"])


def finish_deliveries(plan, rows, drives, registry):
    if not rows:
        return
    plan.model_releases = rows
    tasks = {t["source"]: t for t in plan.tasks}
    claimed = set()
    for row in rows:
        prefix = row["instance"] + ":"
        start, parent = drives[prefix + row["source"]]
        _, child = drives[prefix + row["target"]]
        sink, root = row["sink"], row["root"]
        row["steps"] = check_path(plan, start, sink, parent, child, registry)
        sender = plan.node_configs[sink]
        if sender["task"] != plan.node_configs[start]["task"]:
            raise CompileError(f"{sink} 释放源与实际任务不一致")
        sender["release_endpoint"] = row["endpoint"]
        target = tasks[root]
        row.update(source_task=sender["task"], target_task=target["id"], frames=target["block_size"])
        target["activation"] = {"kind": "model_release", "from": prefix + row["release"]}
        sender["release_task"] = target["id"]
        sender["release_policy"] = row["policy"]
        for key, spec in row.get("snapshots", {}).items():
            sender["snapshot_" + key] = bind_snapshot(plan, row, key, spec, claimed, registry)
        plan.node_configs[root]["released_entry"] = True
    roots = [t for t in plan.tasks if not t.get("activation")]
    if len(roots) == 1:
        plan.schedule["multi_clock"] = False
        plan.schedule["tick"] = roots[0]["schedule"]["tick"]
        for node in roots[0]["nodes"]:
            cfg = plan.node_configs[node]
            cfg["period"] = plan.schedule["periods"][node] = roots[0]["schedule"]["periods"][node]
            cfg["phase"] = roots[0]["schedule"].get("phases", {}).get(node, 0)
