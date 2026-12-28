"""ADR-0026 产品资源字典。旧槽表只作为执行与兼容后端，不按新编码解释旧 ID。"""
from collections import defaultdict
import hashlib
import json
import re

from .compiler import CompileError

KINDS = ("EXPORT", "TUNE", "PROBE", "MEMORY")
WIDTHS = {"float": 4, "int": 4, "bool": 1, "string": 1, "bytes": 1}


def build_resources(plan, registry, options, *, standalone=False):
    """按组紧凑布局。探针在正式接口布局完成后分配，不能改变标定偏移。"""
    if not isinstance(options, dict):
        raise CompileError("模型资源配置必须为映射")
    expose_memory = options.get("resource_memory", True)
    if type(expose_memory) is not bool:
        raise CompileError("resource_memory 必须是布尔值")
    groups = options.get("resource_groups", {})
    probes = options.get("resource_probes", [])
    if not isinstance(groups, dict) or not isinstance(probes, list):
        raise CompileError("resource_groups 必须为映射，resource_probes 必须为列表")
    nodes = {leaf["node"]: m["id"] for m in plan.modules for leaf in m["leaves"]
             if not standalone or leaf["node"].startswith("model__")}
    for node, group in groups.items():
        if node not in nodes or type(group) is not int or not 0 <= group <= 255:
            raise CompileError(f"资源分组须指定有效叶子实例和 0..255 的编号：{node}")
        nodes[node] = group
    entries, bases = [], []
    counters = defaultdict(int)
    slots = defaultdict(list)
    for item in plan.id_map:
        slots[item["node"]].append(item)
    protected = {(v["dst"], k) for cfg in plan.node_configs.values()
                 for name, v in cfg.items() if name in ("snapshot_request", "snapshot_response")
                 for k in (v["ready"], v["write"])}
    symbols = set()

    def add(kind, node, key, index=None, **kwargs):
        group = nodes[node]
        if index is None:
            index = counters[group, kind]
            counters[group, kind] += 1
        if index > 65535:
            raise CompileError(f"资源组 {group} 的 {kind} 条目超限")
        uid = KINDS.index(kind) << 28 | group << 16 | index
        symbol = re.sub("[^A-Za-z0-9_]", "_", "_".join(filter(None, (
            "ORPHEUS", kind, node if kind != "PROBE" else "", key)))).upper()
        if symbol in symbols:
            symbol += f"_{uid:08X}"
        if symbol in symbols:
            raise CompileError(f"资源符号冲突：{symbol}")
        symbols.add(symbol)
        entry = dict(id=uid, symbol=symbol, kind=kind, group=group, node=node, key=key, **kwargs)
        entries.append(entry)
        return entry

    cursor = 0
    counts = defaultdict(int)
    for node in sorted(nodes, key=lambda n: (nodes[n], n)):
        cfg = plan.node_configs[node]
        info = registry.get(cfg["component"])
        if not info:
            continue
        manifest = info.manifest
        if expose_memory and manifest.get("state_type"):
            add("MEMORY", node, "", type="bytes", access="read", source="memory", size=0)
        definitions = {p["id"]: p for p in manifest.get("parameters", [])}
        for binding in manifest.get("bulk_bindings", []):
            definitions[binding["slot_key"]] = {**definitions.get(binding["id"], {}), **binding}
        group = nodes[node]
        start = (cursor + 3) & ~3
        windows = {}
        for item in slots[node]:
            key = item["key"]
            spec = definitions.get(key, {})
            tune = spec.get("tune", False)
            if not tune and not spec.get("export", False):
                continue
            typ = item["type"]
            count = spec.get("capacity", 256) if typ == "string" else item["count"]
            size = count * WIDTHS[typ]
            if not 0 < size <= 0xffffffff:
                raise CompileError(f"资源大小无效：{node}:{key}")
            bulk = item["form"] == "BULK"
            access = spec.get("access", "read_write")
            if spec.get("kind") == "command":
                access = "write"
            if (item["kind"] in ("PROBE", "STATE") or spec.get("readonly")
                    or (node, key) in protected or spec.get("affects_signature")
                    or (not bulk and spec.get("update_policy") == "restart_required")):
                access = "read"
            attrs = dict(type=typ, count=count, size=size, access=access, source="slot",
                         bulk=bulk, name=item["name"])
            for meta in ("unit", "range", "update_policy"):
                if meta in spec:
                    attrs[meta] = spec[meta]
            if not tune:
                add("EXPORT", node, key, **attrs)
                continue
            cursor = max(start, (cursor + 3) & ~3)
            page, offset = divmod(cursor - start, 256)
            if page not in windows:
                if counts[group] == 256:
                    raise CompileError(f"资源组 {group} 的标定基址超过 256 项，请拆组：{node}")
                windows[page] = counts[group]
                bases.append(dict(group=group, index=counts[group], node=node, offset=start + page * 256))
                counts[group] += 1
            add("TUNE", node, key, windows[page] * 256 + offset, offset=cursor, **attrs)
            cursor += size
            if cursor > 0xffffffff:
                raise CompileError("标定区超过 uint32 字节范围")

    named = {(e["node"], e["key"]): e for e in entries}
    seen = set()
    for probe in probes:
        if not isinstance(probe, dict):
            raise CompileError("监测点必须为映射")
        key, node = probe.get("id"), probe.get("node")
        if (not isinstance(key, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key)
                or key in seen or not isinstance(node, str) or node not in nodes):
            raise CompileError(f"监测点名称重复或实例无效：{key}")
        seen.add(key)
        fields = set(probe) - {"id", "node"}
        if fields == {"key"} and isinstance(probe["key"], str):
            target = named.get((node, probe["key"]))
            if not target or target["access"] == "write" or target["source"] != "slot":
                raise CompileError(f"监测对象必须是可读导出项：{key}")
            add("PROBE", node, key, access="read", source="slot", target=target["key"],
                **{k: target[k] for k in ("type", "count", "size", "bulk")})
        elif fields == {"offset", "size"} and (node, "") in named:
            off, size = probe["offset"], probe["size"]
            if (type(off) is not int or type(size) is not int or off < 0
                    or size <= 0 or off + size > 0xffffffff):
                raise CompileError(f"内部监测范围无效：{key}")
            add("PROBE", node, key, type="bytes", access="read", source="slice", offset=off, size=size)
        elif fields in ({"port"}, {"port", "blocks"}) and isinstance(probe["port"], str):
            port = probe["port"]
            cfg = plan.node_configs[node]
            if (port not in cfg.get("output_drive_ports", {}) or port in cfg["trigger_output_ports"]
                    or cfg["output_port_sample_formats"].get(port) != "f32"):
                raise CompileError(f"端口监测须指定发布浮点数据的输出：{key}")
            count = cfg["output_port_block_sizes"][port] * cfg["output_port_channels"][port]
            blocks = probe.get("blocks", 1)
            if type(blocks) is not int or not 1 <= blocks <= 65535 or not 0 < count * 4 * blocks <= 0xffffffff:
                raise CompileError(f"监测点容量无效：{key}")
            add("PROBE", node, key, type="float", access="read", source="port", blocks=blocks,
                port=port, count=count, size=count * 4)
        else:
            raise CompileError(f"监测点须指定 key、port 或内部 offset 和 size：{key}")
    result = dict(version=2, tune_bytes=cursor, bases=bases, entries=sorted(entries, key=lambda e: e["id"]))
    result["fingerprint"] = hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
    return result
