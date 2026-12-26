"""把教材生成器的信号链按示例声明拆成共享模型与独立环境。"""
from pathlib import Path

import yaml


def read(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def write(path, doc):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False, width=110),
                    encoding="utf-8", newline="\n")


def link(src, dst):
    return {"from": src, "to": dst}


def split_series(folder: Path):
    entry = folder / "project.yaml"
    source = read(entry)
    if "environment_files" in source:
        return
    number = int(folder.name[:2])
    model_id = f"example.s{number:02d}.model"
    rate, size = source["sample_rate"], source["block_size"]
    name = source["metadata"]["name"].split(" · ")[-1]
    if number == 12:
        name = "双平台均衡"
        source["metadata"].update(name="12 · 双平台部署与设备调音", description="同一增益和均衡模型，分别连接 Windows 声卡和 DSP 嵌入式边界。")
    # 教材生成器约定的边界实例。双任务和双平台各有两组入口。
    src, dst = {11: ("input", "output"), 12: ("in_pc", "out_pc")}.get(
        number, ("source", source["graph"]["nodes"][-1]["id"]))
    boundary = {src, dst, "in_dsp", "out_dsp", "producer", "consumer"}
    graph = source["graph"]
    nodes = {node["id"]: node for node in graph["nodes"]}
    internals = [n for key, n in nodes.items() if key not in boundary]
    edges, inputs, ticks, outputs = [], [], [], []
    for edge in graph["connections"] + source.get("drive_connections", []):
        start, end = edge["from"], edge["to"]
        if start.split(":")[0] not in boundary:
            if end == dst + ":in":
                outputs.append(start)
            else:
                edges.append(edge)
        elif start == src + ":out":
            inputs.append(end)
        elif end.split(":")[0] not in boundary:
            ticks.append(end)
    assert inputs and len(outputs) == 1, folder
    channels = nodes[src]["params"]["channels"]
    if len(inputs) > 1:
        # 只交付一次音频，保持原始扇出顺序。
        internals.insert(0, dict(id="fanout", component="orpheus.builtin.channel_router", label="原样分发",
                                 params=dict(channels_in=channels, channels_out=channels, indices="0,1"),
                                 position=dict(x=-120, y=120)))
        edges = [link("fanout:out", target) for target in inputs] + edges
        inputs = ["fanout:in"]
    if len(ticks) > 1:
        internals.append(dict(id="dispatch", component="orpheus.builtin.trigger_divider", label="同拍顺序触发",
                              params=dict(factor=1, phase=0), position=dict(x=60, y=640)))
        edges.extend(link("dispatch:out", target) for target in ticks)
        ticks = ["dispatch:in"]

    def audio(direction, endpoint, count, block):
        return dict(direction=direction, type="audio", sample_rate=rate, block_size=block,
                    channels=count, sample_format="f32", maps_to=endpoint,
                    model_port={"name": "输入" if direction == "input" else "输出"})

    def drive(label, endpoint, requires):
        return dict(direction="input", type="trigger", maps_to=endpoint,
                    model_port=dict(name=label, drive=dict(mode="active", kind="periodic", reference_rate=rate,
                                                           period_frames=size), requires=requires))

    interfaces = {"in": audio("input", inputs[0], channels, size),
                  "tick": drive("写入" if number == 11 else "处理",
                                ticks[0] if ticks and number != 11 else "@publish:inputs", ["in"]),
                  "out": audio("output", outputs[0], nodes[dst]["params"]["channels"], 32 if number == 10 else size)}
    if number == 11:
        interfaces["consume"] = drive("读取", ticks[0], [])
    # 按处理顺序留出接线空间，频谱和控制支路单独占一行。
    branches = {"dispatch": (0, 520), "weights": (460, 520), "control": (0, 520)}
    column = 0
    for node in internals:
        if node["id"] in branches:
            x, y = branches[node["id"]]
        else:
            x, y = column * 460, 80
            column += 1
        node["position"] = dict(x=x, y=y)
    model_file = "models/processing.component.yaml"
    write(folder / model_file, dict(id=model_id, name=name, version="1.0.0", abi_version=7,
                                    package_type="composite", category="示例模型", interfaces=interfaces,
                                    graph=dict(nodes=internals, connections=edges)))
    root = dict(version=source["version"], metadata=source["metadata"], models=[model_id],
                imports=[*source.get("imports", []), model_file], environment_files={})

    def environment(title, key, doc, dsp=False):
        path = f"environments/{key}.yaml"
        root["environment_files"][title] = path
        start, end = ("in_dsp", "out_dsp") if dsp else (src, dst)
        parts = []
        for n in doc["graph"]["nodes"]:
            if n["id"] not in boundary or (number == 12 and n["id"] not in (start, end)):
                continue
            node = {k: v for k, v in n.items() if k != "alters"}
            if number == 11:
                x, y = {"producer": (40, 40), "input": (620, 40),
                        "consumer": (40, 440), "output": (1500, 210)}[n["id"]]
                node["position"] = dict(x=x, y=y)
            else:
                node["position"] = dict(x=60 if n["id"] == start else 1050, y=120)
            parts.append(node)
        parts.append(dict(id="model", component=model_id, label=name,
                          position=dict(x=1060, y=210) if number == 11 else dict(x=540, y=120)))
        links = [link(start + ":out", "model:in"), link(start + ":out", "model:tick"),
                 link("model:out", end + ":in")]
        if number == 11:
            links.append(link("consumer:out", "model:consume"))
        settings = {k: doc[k] for k in ("sample_rate", "block_size", "target", "flow_mode", "tasks") if k in doc}
        if number == 12:
            settings["target"] = "dsp" if dsp else "win"
        routes = [e for e in doc.get("drive_connections", []) if e["to"].split(":")[0] in boundary]
        if routes:
            settings["drive_connections"] = routes
        write(folder / path, dict(**settings, graph=dict(nodes=parts, connections=links)))

    if number in (1, 2):
        environment("Windows 播放" if number == 1 else "Windows 声卡", "windows", source)
        recipe = folder / "recipe_offline.yaml"
        offline = read(recipe)
        environment("文件回归", "offline", offline)
        write(recipe, dict(root, metadata=offline["metadata"], active_environment="文件回归"))
    elif number == 11:
        environment("双任务宿主", "main", source)
        recipe = folder / "recipe_buffer_source.yaml"
        buffer = read(recipe)
        environment("Buffer 驱动", "buffer", buffer)
        write(recipe, dict(root, metadata=buffer["metadata"], active_environment="Buffer 驱动"))
    elif number == 12:
        environment("Windows 声卡", "windows", source)
        environment("DSP 嵌入式", "dsp", source, True)
    else:
        title = "扫频测量" if number == 6 else "文件回归"
        environment(title, "main", source)
    root["active_environment"] = next(iter(root["environment_files"]))
    write(entry, root)
