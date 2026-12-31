"""模型端口声明、环境对接和独立模型编译。"""
from __future__ import annotations

import math
import re
from copy import deepcopy
from dataclasses import replace

from .compiler import CompileError, GraphCompiler
from .model_drives import prepare_delivery, snapshot_specs, validate_drives
from .project import Connection, Graph, Node, PortRef, Project, Task
from .port_metadata import resolve_port_metadata

# 纯音频算法无需显式摆放一个空的处理节点。该入口只负责发布已准备的数据。
ENTRY = "@entry:in"


def resolve_entry(sub):
    virtual = [p for p in sub.ports if p.model_port is not None and p.maps_to in (ENTRY, "@publish:inputs")]
    if not virtual:
        return sub
    graph = replace(sub.graph, nodes=dict(sub.graph.nodes))
    ports = list(sub.ports)
    for port in virtual:
        name = f"entry_{port.id}"
        if name in graph.nodes or port.signature.get("type") != "trigger" or port.direction != "input":
            raise CompileError(f"模型端口 {sub.id}:{port.id} 无法创建驱动入口 {name}")
        graph.nodes[name] = Node(name, "orpheus.builtin.trigger_divider", params={"factor": 1, "phase": 0})
        ports[ports.index(port)] = replace(port, maps_to=f"{name}:in", virtual_entry=True)
    return replace(sub, graph=graph, ports=ports)


def contract(instance, bindings):
    """规格解析不读取环境设备，按声明顺序构建本实例的端口目录。"""
    ports = {}
    for b in bindings:
        key = b["origin"].split(":")[-1]
        m, sig = b["model_port"], b["signature"]
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key) or key in ports or not isinstance(m, dict):
            raise CompileError(f"模型端口 {instance}:{key} 声明非法或重复")
        kind = sig.get("type")
        if b["direction"] == "input" and any(
                p["direction"] == "input" and p["endpoint"] == b["endpoint"]
                for p in ports.values()) and b["endpoint"] not in (ENTRY, "@publish:inputs"):
            raise CompileError(f"模型端口 {instance}:{key} 重复映射同一输入 {b['endpoint']}")
        port = {"id": key, "direction": b["direction"], "type": kind,
                "endpoint": b["endpoint"], "name": m.get("name", key)}
        if "release" in m:
            if kind != "trigger" or port["direction"] != "output":
                raise CompileError(f"{instance}:{key} 任务释放必须是触发输出")
            port["release"] = m["release"]
        if kind == "audio":
            for field, limit in (("sample_rate", 192000), ("channels", 64), ("block_size", 8192)):
                v = sig.get(field)
                if type(v) is not int or not 1 <= v <= limit:
                    raise CompileError(f"模型端口 {instance}:{key} 的 {field} 必须是 1 到 {limit} 的整数")
                port[field] = v
            if sig.get("sample_format", "f32") != "f32" or port["channels"] * port["block_size"] > 8192:
                raise CompileError(f"模型端口 {instance}:{key} 需要交错 f32，每块不超过 8192 个样本")
            port.update(sample_format="f32", samples=port["channels"] * port["block_size"])
            if sig.get("logical_layout") is not None:
                raise CompileError(f"Model audio port {instance}:{key}: whole-block layouts are not yet supported")
            try:
                # A model audio boundary has fixed numerical channel/rate
                # extents. Its logical shape must be fixed as well.
                metadata = resolve_port_metadata(sig, lambda x: x, port["channels"])
            except ValueError as exc:
                raise CompileError(f"Model audio port {instance}:{key}: {exc}") from exc
            port.update(metadata)
        elif kind == "bulk":
            if sig.get("logical_type", "f32") != "f32" or sig.get("logical_layout") is not None:
                raise CompileError(f"Model state port {instance}:{key}: {sig.get('logical_type')} state is not yet supported")
            # A value payload has storage extents, not a sampling cadence. The
            # consumer's task determines when it reads the latest publication.
            for field, limit in (("channels", 128), ("block_size", 1024)):
                v = sig.get(field)
                if type(v) is not int or not 1 <= v <= limit:
                    raise CompileError(f"模型状态端口 {instance}:{key} 的 {field} 必须为 1 到 {limit} 的整数")
                port[field] = v
            count = port["channels"] * port["block_size"]
            if sig.get("sample_format", "f32") != "f32" or count > 1024 or "sample_rate" in sig:
                raise CompileError(f"模型状态端口 {instance}:{key} 需要 f32、至多 1024 个元素且不声明采样率")
            semantic, shape = sig.get("semantic"), sig.get("shape")
            rank = {"scalar": 0, "vector": 1, "matrix": 2}.get(semantic)
            if (rank is None or not isinstance(shape, list) or len(shape) != rank
                    or any(type(x) is not int or x < 1 for x in shape)
                    or math.prod(shape) != count):
                raise CompileError(f"模型状态端口 {instance}:{key} 需要明确 semantic/shape，且元素数量匹配存储")
            if semantic == "scalar" and (port["channels"], port["block_size"]) != (1, 1):
                raise CompileError(f"模型状态端口 {instance}:{key} 标量存储必须为 1×1")
            port.update(sample_format="f32", samples=count, semantic=semantic, shape=shape)
            if "unit" in sig:
                port["unit"] = sig["unit"]
            if "logical_type" in sig:
                port["logical_type"] = sig["logical_type"]
            if "axes" in sig:
                port["axes"] = sig["axes"]
            if port["direction"] == "input":
                if sig.get("timing") != "latest" or sig.get("process") is not False:
                    raise CompileError(f"模型状态输入 {instance}:{key} 必须是非驱动 latest")
                initial = m.get("initial")
                values = [initial] if semantic == "scalar" else initial
                if (not isinstance(values, list) or len(values) != count
                        or any(type(x) not in (float, int) or not -3.4028234663852886e38 <= x <= 3.4028234663852886e38
                               for x in values)):
                    raise CompileError(f"模型状态输入 {instance}:{key} 需要数量匹配的有限 f32 initial")
                port.update(timing="latest", process=False, initial=initial)
                if "owner" in m:
                    port["owner"] = m["owner"]
            elif sig.get("timing", "sync") != "sync":
                raise CompileError(f"模型状态输出 {instance}:{key} 必须显式发布，不声明 latest")
        elif kind == "trigger":
            if b["direction"] == "input":
                drive = m.get("drive", {})
                if (not isinstance(drive, dict) or drive.get("kind") not in ("periodic", "event")
                        or any(type(drive.get(k)) is not int or not 1 <= drive[k] <= 192000
                               for k in ("reference_rate", "period_frames"))):
                    raise CompileError(f"模型端口 {instance}:{key} 需要驱动类型、参考速率和帧长")
                drive = {"mode": "active", **drive}
                if drive["mode"] not in ("active", "triggered"):
                    raise CompileError(f"{instance}:{key} 驱动来源无效")
                if (b.get("virtual_entry") or b["endpoint"] in (ENTRY, "@publish:inputs")) and not m.get("requires"):
                    raise CompileError(f"{instance}:{key} 必须指定内部接点或要发布的音频")
                port["drive"] = drive
                port["requires"] = m.get("requires", [])
        else:
            raise CompileError(f"模型端口 {instance}:{key} 只支持音频或驱动")
        ports[key] = port

    inputs = {k for k, p in ports.items() if p["type"] == "audio" and p["direction"] == "input"}
    used = set()
    drives = [p for p in ports.values() if "drive" in p]
    if not drives:
        raise CompileError(f"模型 {instance} 缺少驱动输入")
    for tick in drives:
        keys = tick["requires"]
        if not isinstance(keys, list):
            raise CompileError(f"模型 {instance} 驱动依赖必须是有序列表")
        for key in keys:
            if not isinstance(key, str) or key not in inputs or key in used:
                raise CompileError(f"模型 {instance} 驱动 {tick['id']} 的音频依赖 {key} 无效或重复")
            p = ports[key]
            if (p["sample_rate"], p["block_size"]) != (
                    tick["drive"]["reference_rate"], tick["drive"]["period_frames"]):
                raise CompileError(f"模型端口 {instance}:{key} 与驱动 {tick['id']} 的参考速率或块长不符")
            used.add(key)
    if inputs - used:
        raise CompileError(f"模型 {instance} 音频输入未指定驱动：{sorted(inputs - used)}")
    for key, port in ports.items():
        if port["type"] != "bulk" or port["direction"] != "input":
            continue
        owner = port.get("owner", drives[0]["id"] if len(drives) == 1 else None)
        if not isinstance(owner, str) or owner not in {p["id"] for p in drives}:
            raise CompileError(f"模型状态输入 {instance}:{key} 需要指定有效 owner Task")
        port["owner"] = owner
    validate_drives(instance, ports)
    return ports


def bind_environment(project, *, host_replay=False):
    """将端口关系编译为普通的同拍检查链，保持原图及预览端点不变。"""
    groups = {}
    for b in project.interface_bindings:
        if b.get("model_port") is not None:
            groups.setdefault(b["instance"], []).append(b)
    pending = {}
    for item in project.extra.get("model_deliveries", []):
        if not item.get("from") or item["from"] in pending:
            raise CompileError("任务释放交付缺少来源或重复配置")
        pending[item["from"]] = item
    if not groups and not pending:
        return project, [], [], {}
    if project.flow_mode != "task_sequence":
        raise CompileError("模型端口需要显式任务顺序（task_sequence）")
    graph = deepcopy(project.graph)
    entries, deliveries, adapter_sources = [], [], {}
    tasks = dict(project.tasks)
    for index, (instance, bindings) in enumerate(groups.items()):
        ports = contract(instance, bindings)
        deliveries.extend(prepare_delivery(instance, ports, graph, tasks, pending, index))
        incoming = {}
        for key, port in ports.items():
            endpoint = port["endpoint"]
            if port["direction"] == "output":
                if "release" in port and sum(str(c.from_ref) == endpoint for c in graph.connections) != 1:
                    raise CompileError(f"{instance}:{key} 任务释放只能通过环境调度交付")
                if not any(str(c.from_ref) == endpoint for c in graph.connections):
                    raise CompileError(f"模型端口 {instance}:{key} 缺少接收端")
                continue
            # 旧的独立执行边会绕过就绪检查，模型入口只能通过具名接口调用。
            if any(str(c.to_ref) == endpoint for c in project.drive_connections):
                raise CompileError(f"模型端口 {instance}:{key} 不允许额外的执行边，请绑定具名接口")
            links = [c for c in graph.connections if str(c.to_ref) == endpoint]
            if len(links) != 1:
                raise CompileError(f"模型端口 {instance}:{key} 必须且只能绑定一个来源")
            if port["type"] == "bulk":
                # State changes never invoke the model; an explicit trigger
                # remains the only task entry. Existing latest task safety
                # checks still prohibit direct cross-Task connections.
                graph.drive_barriers.add((str(links[0].from_ref), endpoint))
            elif (str(links[0].from_ref), endpoint) in graph.drive_barriers:
                raise CompileError(f"模型端口 {instance}:{key} 不允许关闭交付")
            incoming[key] = links[0]
        for key, tick in ports.items():
            if "drive" not in tick:
                continue
            trigger = incoming[key]
            entries.append((trigger.to_ref.node_id, f"{instance}:{key}", tick["drive"]))
            source = trigger.from_ref
            # 同一个源的音频输出也可以显式绑定为触发，先完成该路准备。
            automatic = [k for k in tick["requires"] if incoming[k].from_ref == source]
            if automatic and trigger.call_order is not None:
                raise CompileError(f"call_order on {trigger.from_ref} -> {trigger.to_ref} is ambiguous: "
                                   "the model audio input and trigger share an outlet and are lowered into one call. "
                                   "Rank the audio publication or separate the trigger outlet instead.")
            if len(automatic) > 1:
                raise CompileError(f"驱动 {instance}:{key} 的音频触发来源重复")
            # 唯一的音频发布本身就是这次驱动，且入口没有附加动作。
            # 原音频边已同步完成一次交付，无需临时宿主槽或空的分频节点。
            if (automatic and automatic == tick["requires"]
                    and any(b.get("virtual_entry") and b["endpoint"] == tick["endpoint"] for b in bindings)):
                graph.connections.remove(trigger)
                del graph.nodes[trigger.to_ref.node_id]
                entries[-1] = (incoming[automatic[0]].to_ref.node_id, f"{instance}:{key}", tick["drive"])
                continue
            # 回放宿主整拍预置所有输入。仅当同一根明确先发给供数端再调用入口时复用原顺序。
            # 回放校验器仍会校验供数端、唯一根及所有调用边。
            if host_replay and len(tick["requires"]) == 1:
                provider = incoming[tick["requires"][0]].from_ref.node_id
                siblings = [c for c in graph.connections if c.from_ref == source]
                # The replay shortcut uses the same authored outlet ordering.
                # Unranked graphs retain the old connection-list order.
                from .task_flow import validate_call_order
                for sibling in siblings:
                    validate_call_order(sibling)
                siblings.sort(key=lambda c: (c.call_order is None, c.call_order or 0))
                if any(c.to_ref.node_id == provider for c in siblings[:siblings.index(trigger)]):
                    continue
            releases = {}
            for audio in automatic + [k for k in tick["requires"] if k not in automatic]:
                port = ports[audio]
                link = incoming[audio]
                old = link.to_ref
                gate, reader = f"mp{index}_check_{audio}", f"mp{index}_read_{audio}"
                if gate in graph.nodes or reader in graph.nodes:
                    raise CompileError(f"模型端口 {instance}:{audio} 的适配节点与已有节点重名")
                # 记录实际插入的节点，避免标定系统从编号或组件类型反推所属端口。
                adapter_sources[gate] = [instance, "@port/" + audio, "check"]
                adapter_sources[reader] = [instance, "@port/" + audio, "read"]
                graph.nodes[gate] = Node(gate, "orpheus.builtin.audio_checkpoint",
                                         params={"channels": port["channels"], "self_tick": audio in automatic})
                graph.nodes[reader] = Node(reader, "orpheus.builtin.host_audio",
                                           params={"channels": port["channels"], "mode": 0})
                link.to_ref = PortRef(gate, "in")
                if audio not in automatic:
                    graph.connections.append(Connection(source, PortRef(gate, "tick"),
                        call_order=trigger.call_order if source == trigger.from_ref else None))
                source = PortRef(gate, "ready")
                graph.connections.append(Connection(PortRef(gate, "stored"), PortRef(reader, "in")))
                graph.drive_barriers.add((f"{gate}:stored", f"{reader}:in"))
                graph.connections.append(Connection(PortRef(reader, "out"), old))
                releases[audio] = reader
            if releases:
                graph.connections.remove(trigger)
                for audio in tick["requires"]:
                    graph.connections.append(Connection(source, PortRef(releases[audio], "tick")))
                graph.connections.append(Connection(source, trigger.to_ref))
    if pending:
        raise CompileError(f"任务释放交付已失效：{list(pending)}")
    return replace(project, graph=graph, tasks=tasks), entries, deliveries, adapter_sources


def validate_state_bindings(project, task_flow, model_entries):
    """Validate ownership and startup order after Task assignment.

    Latest permits differing publication cadences, not shared memory races or
    reading a value that has never been published. The environment is
    responsible for the first valid publication; task order must allow it.
    """
    groups = {}
    for binding in project.interface_bindings:
        if binding.get("model_port") is not None:
            groups.setdefault(binding["instance"], []).append(binding)
    entries = {key: node for node, key, _ in model_entries}
    for instance, bindings in groups.items():
        for port in contract(instance, bindings).values():
            if port["type"] != "bulk" or port["direction"] != "input":
                continue
            target = PortRef.parse(port["endpoint"]).node_id
            owner = entries.get(f"{instance}:{port['owner']}")
            if (not task_flow or owner not in task_flow.roots or target not in task_flow.roots
                    or task_flow.roots[owner] != task_flow.roots[target]):
                raise CompileError(f"模型状态输入 {instance}:{port['id']} 与 owner Task 不一致")
            link = next(c for c in project.graph.connections if str(c.to_ref) == port["endpoint"])
            source = link.from_ref.node_id
            if source not in task_flow.roots or task_flow.roots[source] != task_flow.roots[target]:
                raise CompileError(f"模型状态输入 {instance}:{port['id']} 不支持隐式跨 Task")
            # Enforce preparation before the first read. Latest publications
            # after that point need not match the task's cadence.
            if task_flow.cadences[source][1] > task_flow.cadences[target][1]:
                raise CompileError(f"模型状态输入 {instance}:{port['id']} 首次发布晚于首次读取")
            task_flow.require_before(source, target)


def compile_model_plan(project, model_id, target="auto", *, paths=None):
    """只用模型定义及其依赖构造独立调用入口，不继承当前环境节点和时钟。"""
    from .subgraph import _flatten_project
    sub = next((s for s in project.subcomponents if s.id == model_id), None)
    if not sub:
        raise CompileError(f"没有找到模型 {model_id}")
    bindings = [{"origin": p.id, "endpoint": p.maps_to, "direction": p.direction,
                 "signature": p.signature, "model_port": p.model_port}
                for p in sub.ports if p.model_port is not None]
    ports = contract(model_id, bindings)
    drives = [p for p in ports.values() if "drive" in p]
    first = drives[0]["drive"]
    graph = Graph(nodes={"model": Node("model", model_id)})
    tasks = {}
    for tick in drives:
        root = "drive_" + tick["id"]
        spec = tick["drive"]
        tasks[root] = Task(root, root, spec["reference_rate"], spec["period_frames"])
        graph.nodes[root] = Node(root, "orpheus.builtin.task_source", task=root,
                                 params={"period_frames": spec["period_frames"]})
        for key, port in ports.items():
            if port.get("owner") != tick["id"] or port["type"] != "bulk":
                continue
            name = "supply_" + key
            if port["semantic"] == "scalar":
                component = "orpheus.builtin.scalar_source"
                params = {"value": port["initial"]}
            else:
                component = "orpheus.builtin.state_array_source"
                params = {"channels": port["channels"], "elements": port["block_size"],
                          "initial_values": ",".join(str(x) for x in port["initial"])}
            graph.nodes[name] = Node(name, component, task=root, params=params)
            graph.connections.extend([Connection(PortRef(root, "out"), PortRef(name, "tick")),
                                      Connection(PortRef(name, "out"), PortRef("model", key))])
        for key in tick["requires"]:
            name = "supply_" + key
            graph.nodes[name] = Node(name, "orpheus.builtin.host_audio", task=root,
                                     params={"channels": ports[key]["channels"], "mode": 0})
            graph.connections.extend([Connection(PortRef(root, "out"), PortRef(name, "tick")),
                                      Connection(PortRef(name, "out"), PortRef("model", key))])
        graph.connections.append(Connection(PortRef(root, "out"), PortRef("model", tick["id"])))
    for key, port in ports.items():
        if port["direction"] != "output":
            continue
        name = "capture_" + key
        if port["type"] == "audio":
            graph.nodes[name] = Node(name, "orpheus.builtin.host_audio",
                                     params={"channels": port["channels"], "mode": 1})
        elif port["type"] == "bulk":
            graph.nodes[name] = Node(name, "orpheus.builtin.probe_bulk",
                                     params={"channels": port["channels"], "elements": port["block_size"]})
        else:
            graph.nodes[name] = Node(name, "orpheus.builtin.trigger_divider", params={"factor": 1, "phase": 0})
        graph.connections.append(Connection(PortRef("model", key), PortRef(name, "in")))
    available = {s.id: s for s in project.subcomponents}
    needed = {}

    def include(s):
        if s.id in needed:
            return
        needed[s.id] = s
        for node in s.graph.nodes.values():
            child = available.get(node.component.removeprefix("sub:"))
            if child:
                include(child)

    include(sub)
    isolated = Project(graph=graph, flow_mode="task_sequence", registry=project.registry,
                       tasks=tasks, subcomponents=list(needed.values()), target=target or "auto",
                       sample_rate=first["reference_rate"], block_size=first["period_frames"],
                       root_dir=project.root_dir)
    flat = _flatten_project(isolated, project.registry, paths, scope="standalone")
    # 独立 C 入口已在调用 Task 前统一检查整组输入。只消去最外层环境适配，
    # 保留叶端口签名检查及模型内部嵌套实例的交付约束。
    for binding in flat.interface_bindings:
        if binding.get("instance") == "model":
            binding.pop("model_port", None)
    plan = GraphCompiler(project.registry).compile(flat, backend="generated")
    from .model_drives import finish_deliveries
    rows = []
    for key, port in ports.items():
        if "release" in port:
            target = port["release"]["target"]
            rows.append(dict(instance="model", source=port["release"]["source"], target=target,
                             release=key, sink="capture_" + key, root="drive_" + target,
                             snapshots=snapshot_specs(port["release"]),
                             policy="external", endpoint=key, busy="reject", outlet=port["endpoint"]))
    anchors = {"model:" + p["id"]: (next((b["endpoint"].split(":")[0] for b in flat.interface_bindings
                if b["origin"] == "model:" + p["id"]), "drive_" + p["id"]), p["drive"]) for p in drives}
    finish_deliveries(plan, rows, anchors, project.registry)
    return flat, plan, ports


def isolated_model(project, model_id, target="auto"):
    _, plan, ports = compile_model_plan(project, model_id, target)
    from .model_resources import build_resources
    selections = project.extra.get("model_resources", {})
    if not isinstance(selections, dict):
        raise CompileError("model_resources 必须按模型 ID 配置")
    options = selections.get(model_id, {})
    plan.resources = build_resources(plan, project.registry, options, standalone=True)
    from .bridge.identity import build_identity
    plan.bridge_identity = build_identity(plan)
    return plan, ports
