"""重建场景化教学素材；不修改 workspace，不删除历史文件。

从仓库根运行：python scripts/build_example_series.py [--archive-legacy]
仅首次迁移使用 --archive-legacy。音频由标准库确定性合成，无外部版权素材。
"""
from __future__ import annotations

import argparse
import copy
import json
import math
from pathlib import Path
import random
import shutil
import struct
import wave

import yaml

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
ARCHIVE = EXAMPLES / "recycled" / "legacy-2026-12"
FAMILIES = [
    ("01_music_player", "单文件可调播放器"),
    ("02_system_equalizer", "系统音频调音台"),
    ("03_program_leveler", "节目音量均衡"),
    ("04_speaker_management", "多声道与音箱管理"),
    ("05_effects_workbench", "效果试听台"),
    ("06_measurement_workbench", "信号与测量工作台"),
    ("07_spectral_processing", "可展开频域处理"),
    ("08_adaptive_filter_lab", "自适应滤波实验室"),
    ("09_control_envelope", "控制与包络工作台"),
    ("10_rate_block_adaptation", "块长与采样率适配"),
    ("11_host_multitask", "宿主与双任务管线"),
    ("12_platform_deployment", "双平台部署与设备调音"),
]
CASES: list[dict] = []
AUDIO_BYTES: dict[str, bytes] = {}


def text(path: Path, content: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content.rstrip() + "\n", encoding="utf-8", newline="\n")


def dump(path: Path, document: dict):
    text(path, yaml.safe_dump(document, allow_unicode=True, sort_keys=False, width=105))


def node(id, component, label, **params):
    return dict(id=id, component=(component if "." in component else "orpheus.builtin." + component),
                label=label, params=params)


def edge(source, destination):
    return {"from": source, "to": destination}


def graph(nodes, connections=None, *, block=128, target=None, drives=None, controls=None):
    for i, n in enumerate(nodes):
        n.setdefault("position", {"x": 80 + (i % 6) * 290, "y": 120 + (i // 6) * 240})
    data = dict(version="0.1.0", sample_rate=48000, block_size=block,
                flow_mode="task_sequence", graph=dict(nodes=nodes, connections=connections or []))
    if target:
        data["target"] = target
    if drives:
        data["drive_connections"] = drives
    if controls:
        data["control_connections"] = controls
    return data


def chain(nodes, **kwargs):
    return graph(nodes, [edge(a["id"] + ":out", b["id"] + ":in") for a, b in zip(nodes, nodes[1:])], **kwargs)


def source(asset="music", channels=2, component="wav_in"):
    return node("source", component, "演示素材", channels=channels, file_path=f"assets/{asset}.wav")


def sink(channels=2, name="result", rate=48000):
    return node("output", "wav_out", "导出处理结果", channels=channels,
                file_path=f"outputs/{name}.wav", sample_rate=rate)


def composite(family, key, title, internal, ports, parameters=None):
    """图模块按用途组织；公开常用旋钮，原始节点仍可展开浏览。"""
    id = f"example.s{family:02d}.{key}"
    interfaces = {}
    for name, (direction, maps_to) in ports.items():
        interfaces[name] = dict(direction=direction, type="audio", maps_to=maps_to)
        if direction == "input":
            interfaces[name]["process"] = True
    for name, declaration in (parameters or {}).items():
        owner, parameter_key = declaration["maps_to"].split(":")
        owner_node = next(n for n in internal["graph"]["nodes"] if n["id"] == owner)
        manifest_path = ROOT / "components/orpheus/builtin" / owner_node["component"].rsplit(".", 1)[-1] / "component.yaml"
        if manifest_path.exists():
            actual = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))["interfaces"][parameter_key]
            declaration["update_policy"] = actual.get("update_policy", "immediate")
            for field in ("range","unit","widget","options","description"):
                if field in actual:
                    declaration.setdefault(field,copy.deepcopy(actual[field]))
        interfaces[name] = declaration
    declaration = dict(id=id, name=title, category="示例模块", version="1.0.0", abi_version=7,
                       package_type="composite", interfaces=interfaces, graph=internal["graph"])
    if internal.get("drive_connections"):
        declaration["graph"]["drive_connections"] = internal["drive_connections"]
    if internal.get("imports"):
        # 所有同级模块的 imports 仍相对于各自声明位置。
        declaration["imports"] = internal["imports"]
    path = EXAMPLES / FAMILIES[family - 1][0] / "components" / key / "component.yaml"
    dump(path, declaration)
    return id, f"components/{key}/component.yaml"


def param(name, value, maps_to, *, kind="float", restart=False):
    return dict(name=name, type=kind, default=value,
                update_policy="restart_required" if restart else "block_boundary", maps_to=maps_to)


def case(family, key, title, document, instructions, *, assets=(), imports=(), mode="offline"):
    directory = EXAMPLES / FAMILIES[family - 1][0]
    document = copy.deepcopy(document)
    document["metadata"] = dict(name=title, description=instructions.split("\n")[0])
    if imports:
        document["imports"] = list(imports)
    filename = "project.yaml" if key == "main" else f"recipe_{key}.yaml"
    dump(directory / filename, document)
    for asset in assets:
        audio(directory / "assets" / f"{asset}.wav", asset)
    CASES.append(dict(family=FAMILIES[family - 1][0], file=filename, title=title, mode=mode,
                      instructions=instructions))


def audio(path: Path, kind: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    if kind in AUDIO_BYTES:
        path.write_bytes(AUDIO_BYTES[kind])
        return
    rate = 48000
    seconds = 24 if kind == "music" else 6 if kind in ("levels", "wideband") else 2
    rng = random.Random(20261212)
    data = bytearray()
    notes = [261.6256, 329.6276, 391.9954, 523.2511, 440.0, 391.9954, 329.6276, 293.6648]
    for i in range(rate * seconds):
        t = i / rate
        if kind == "wideband":
            values = [rng.uniform(-0.22, 0.22), rng.uniform(-0.22, 0.22)]
        elif kind == "markers":
            values = [0.5 if i == 128 else 0.0, 0.5 if i == 256 else 0.0]
        else:
            beat = t % 0.5
            f = notes[int(t * 2) % len(notes)]
            envelope = min(1.0, beat / 0.012) * math.exp(-beat * 5)
            melody = (math.sin(2 * math.pi * f * t) + 0.18 * math.sin(4 * math.pi * f * t))
            bass = 0.07 * math.sin(2 * math.pi * notes[(int(t) // 2) % 8] / 2 * t)
            drum = 0.04 * rng.uniform(-1, 1) * math.exp(-beat * 45)
            scale = [0.18, 0.75, 0.0, 0.3, 0.9, 0.1][int(t) % 6] if kind == "levels" else 0.7
            values = [scale * (0.28 * melody * envelope + bass + drum),
                      scale * (0.24 * melody * envelope + bass - drum)]
        data.extend(struct.pack("<hh", *(round(max(-1, min(1, x)) * 32767) for x in values)))
    if kind=="roundtrip":
        # 两秒非零节目后留一帧移静音，真正冲洗 OLA 的最后 128 帧历史。
        data.extend(bytes(128*2*2))
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as output:
        output.setparams((2, 2, rate, 0, "NONE", "not compressed"))
        output.writeframes(data)
    AUDIO_BYTES[kind] = path.read_bytes()


def peak(fc, q, gain):
    a = 10 ** (gain / 40)
    w = 2 * math.pi * fc / 48000
    alpha = math.sin(w) / (2 * q)
    a0 = 1 + alpha / a
    return [(1 + alpha * a) / a0, -2 * math.cos(w) / a0, (1 - alpha * a) / a0,
            -2 * math.cos(w) / a0, (1 - alpha / a) / a0]


def csv(values):
    return ",".join(f"{x:.12g}" for x in values)


def player_and_equalizer():
    tone, tone_path = composite(1, "tone", "音色与左右平衡", chain([
        node("bass", "bass", "低音", channels=2, gain_db=0.0, fc=120.0),
        node("mid", "midrange", "中音", channels=2, gain_db=0.0, fc=1200.0, q=1.0),
        node("treble", "treble", "高音", channels=2, gain_db=0.0, fc=6000.0),
        node("balance", "balance", "左右平衡", channels=2, balance=0.0),
    ]), {"in": ("input", "bass:in"), "out": ("output", "balance:out")}, {
        "bass_db": param("低音 / dB", 0.0, "bass:gain_db"),
        "mid_db": param("中音 / dB", 0.0, "mid:gain_db"),
        "treble_db": param("高音 / dB", 0.0, "treble:gain_db"),
        "balance": param("左右平衡", 0.0, "balance:balance"),
    })
    playback, playback_path = composite(1, "playback", "音量、淡变与静音", chain([
        node("fade", "gain_ramper", "目标增益淡变", channels=2, gain_db=0.0, ramp_ms=250.0),
        node("volume", "gain", "主音量", channels=2, gain_db=-12.0),
        node("mute", "mute", "平滑静音", channels=2, mute=0.0),
    ]), {"in": ("input", "fade:in"), "out": ("output", "mute:out")}, {
        "volume_db": param("主音量 / dB", -12.0, "volume:gain_db"),
        "fade_db": param("淡变目标 / dB", 0.0, "fade:gain_db"),
        "ramp_ms": param("淡变时间 / ms", 250.0, "fade:ramp_ms"),
        "mute": param("静音：0 播放 / 1 静音", 0.0, "mute:mute"),
    })
    meter, meter_path = composite(1, "meter", "峰值控制与输出电平", chain([
        node("limit", "limiter", "峰值控制", channels=2, threshold_db=-3.0),
        node("rms", "probe_rms", "平均电平", channels=2),
        node("peak", "probe_peak", "峰值", channels=2),
    ]), {"in": ("input", "limit:in"), "out": ("output", "peak:out")})
    nodes = [source(), node("tone", tone, "音色与平衡"), node("playback", playback, "播放控制"),
             node("meter", meter, "输出观测"), node("output", "device_out", "耳机输出", channels=2, sample_rate=48000)]
    imports = [tone_path, playback_path, meter_path]
    instructions = "听一段自制旋律，理解音色、左右平衡、音量和淡变的分工。\n" \
        "1. 从示例新建工程，选择播放设备后运行；自带 24 秒立体声旋律，结束后停止并重新运行。\n" \
        "2. 将主音量从 -12 调到 -6 dB：幅值约加倍；低/中/高音先逐项调到 +3 dB 再恢复。\n" \
        "3. 左右平衡调到两端；静音设 1 后恢复 0；淡变目标改为 -30 dB 再回 0，观察渐变。\n" \
        "公开旋钮支持实时修改；频率、Q、通道数和文件路径需停止后修改。RMS 与峰值在展开的输出模块中。\n" \
        "淡变不是自动启动淡入；平衡不是恒功率 pan。这里只处理单文件，不提供播放列表、暂停或拖动进度。"
    case(1, "main", "01 · 单文件可调播放器", chain(nodes, target="win"), instructions, assets=["music"], imports=imports, mode="device")
    offline = copy.deepcopy(nodes)
    offline[-1] = sink()
    case(1, "offline", "播放器的文件验证", chain(offline),
         "复用完全相同的音色与播放模块，导出 outputs/result.wav。\n主音量 -12 dB、音色 0 dB、静音 0 为基线；与输入比较幅值和声道。",
         imports=imports)
    mp3 = copy.deepcopy(nodes)
    mp3[0] = source(component="mp3_in")
    mp3[0]["params"]["file_path"] = "assets/music.wav"
    mp3[-1] = sink(name="decoded")
    case(1, "decoder", "解码源替换", chain(mp3),
         "把输入替换为 mp3_in 解码器，其余处理不变。\n该解码器也接受 WAV；当前自带 WAV 验证解码路径并导出，可在界面中换成自己的 MP3。解码器准备期解码并重采样，WAV 源不自动重采样。", imports=imports)

    coefs = sum([peak(120, .707, -3), peak(1200, 1, -1), peak(5000, .8, 1)], [])
    eq_node = node("eq", "iir_bank", "三段温和补偿", channels=2, num_stages=3,
                   coefs=csv(coefs))
    eq, eq_path = composite(2, "equalizer", "净空、均衡与峰值控制", chain([
        node("headroom", "gain", "输入净空", channels=2, gain_db=-12.0), eq_node,
        node("limit", "limiter", "输出峰值控制", channels=2, threshold_db=-3.0),
    ]), {"in": ("input", "headroom:in"), "out": ("output", "limit:out")}, {
        "headroom_db": param("输入净空 / dB", -12.0, "headroom:gain_db")})
    eq_nodes = [node("source", "device_in", "系统播放采集（先配置路由）", channels=2, sample_rate=48000, source="loopback"),
                node("equalizer", eq, "三段 EQ"), node("rms", "probe_rms", "输出电平", channels=2),
                node("output", "device_out", "独立播放设备", channels=2, sample_rate=48000)]
    case(2, "main", "02 · 系统音频调音台", chain(eq_nodes, target="win"),
         "系统播放采集后做三段温和 EQ，保留输入净空。\n"
         "1. 采集选正在播放的设备；输出选另一路耳机或独立设备。先配置路由，默认同设备可能回授。\n"
         "2. 展开均衡模块查看三段 SOS；使用 assets/presets.json 的平直/低频收敛/语音清晰预设。\n"
         "3. 比较 RMS，改变输入净空；没有合适路由时先运行 recipe_offline.yaml。\n"
         "普通频率、Q、初始系数字符串需重启；活动 BULK 系数整组提交可热写。双 Bank 不保证切换无瞬态，任意系数也不保证稳定。",
         assets=["music"], imports=[eq_path], mode="device")
    offline = copy.deepcopy(eq_nodes)
    offline[0], offline[-1] = source(), sink()
    case(2, "offline", "同一 EQ 的文件验证", chain(offline), "不用声卡路由，复用同一 EQ 模块，导出文件比较频响和净空。", imports=[eq_path])
    presets = {name: sum([peak(*band) for band in bands], []) for name, bands in {
        "平直": [(120,.707,0),(1200,1,0),(5000,.8,0)],
        "低频收敛": [(120,.707,-3),(1200,1,-1),(5000,.8,1)],
        "语音清晰": [(120,.707,-4),(2200,1,2),(6000,.8,0)],
    }.items()}
    text(EXAMPLES / FAMILIES[1][0] / "assets/presets.json", json.dumps(dict(sample_rate=48000,
         layout="每段 b0,b1,b2,a1,a2；a0 已归一化；共享双声道", presets=presets), ensure_ascii=False, indent=2))
    for key, label, params in [
        ("biquad", "单段高通：去除超低频", dict(type="highpass", fc=100.0, q=.707)),
        ("biquad_bank", "固定双段：整组系数槽", dict(fc0=120.0,gain_db0=-3.0,fc1=2200.0,gain_db1=2.0)),
        ("fir", "五点移动平均：观察高频衰减和两帧延迟", dict(coefficients="0.2,0.2,0.2,0.2,0.2")),
        ("fir_bank", "共享短 FIR 系数库", dict(num_taps=5, coefs="0.2,0.2,0.2,0.2,0.2")),
        ("iir", "一阶低通的直接型对照", dict(order=1, coefs="0.1,0,-0.9")),
    ]:
        case(2, key, label, chain([source(), node("filter", key, label, channels=2, **params), sink(name=key)]),
             label + "。\n与原文件比较；此配方隔离一种滤波实现，不能把任意短 FIR 称作房间校正。系数/频率改变后重新准备。")
    case(2,"fir_banks","逐通道选择 FIR 系数集",chain([source(),node("filter","fir_bank","左路直通、右路五点平均",channels=2,
         num_taps=5,num_filters=2,coefs_mode="banked",initial_coefs_banked="1,0,0,0,0,0.2,0.2,0.2,0.2,0.2",filter_indices="0,1"),sink(name="banks")]),
         "左声道选择单位响应，右声道选择五点移动平均；比较右路两帧群延迟和高频衰减。\n运行中整组改 filter_indices_i32 可交换两路所用系数集；切换不清历史，不保证无声学瞬态。")
    left=peak(120,.707,-3)+[1,0,0,0,0]
    right=peak(2200,1,2)+peak(5000,.8,-2)
    case(2,"iir_channels","逐通道 SOS 与异构级数",chain([source(),node("filter","iir_bank","左一段、右两段",channels=2,
         num_stages=2,stages_per_channel="1,2",coefs_mode="per_channel",initial_coefs_per_channel=csv(left+right)),sink(name="channels")]),
         "左路一段低频收敛、右路两段语音频段补偿。\n初始化 CSV 每通道紧凑两段；活动 coefs_per_channel 每通道固定 80 项跨度，不能把 CSV 直接当热写 shape。")
    response=[]
    for frequency in (60,120,500,1200,5000,10000):
        z=complex(math.cos(2*math.pi*frequency/48000),-math.sin(2*math.pi*frequency/48000))
        h=complex(1)
        for offset in range(0,len(coefs),5):
            b0,b1,b2,a1,a2=coefs[offset:offset+5]
            h*=(b0+b1*z+b2*z*z)/(1+a1*z+a2*z*z)
        response.append(f"| {frequency} | {20*math.log10(abs(h)):.3f} |")
    text(EXAMPLES/FAMILIES[1][0]/"assets/PRESETS.md","# EQ 预设与更新\n\n系数由构建脚本的 RBJ peaking 公式生成，采样率 48 kHz，a0 归一化。\n\n"
         "低频收敛：120 Hz/Q=.707/-3 dB，1200 Hz/Q=1/-1 dB，5000 Hz/Q=.8/+1 dB。均衡模块另有 -12 dB 输入净空，下表不包含净空。\n\n"
         "| Hz | EQ 响应 / dB |\n|---:|---:|\n"+"\n".join(response)+"\n\n"
         "- presets.json 是三段紧凑 CSV 的来源；更换普通初值后重新准备。\n"
         "- iir_bank 活动 shared/coefs 为固定 80 个 f32（16×5），未使用节补单位节；per_channel 为通道×80。\n"
         "- biquad_bank 的 bq0.coefs / bq1.coefs 各 5 项；先读回，再整组写入并在块边界提交。\n"
         "- fir_bank 的 shared、per_channel、banked 槽互斥，数量分别为 taps、channels×taps、filters×taps。filter_indices_i32 为 channels 项。\n"
         "- GUI 中使用数组参数编辑器的活动资源；改变级数、抽头、模式、尺寸需重新准备。只试用这里提供的稳定预设，并保留净空。\n")


def leveler_and_speakers():
    leveler, path = composite(3, "leveler", "节目电平与峰值控制", chain([
        node("normalize", "loudness_normalizer", "RMS 节目电平器", channels=2, target_db=-20.0,
             max_gain_db=12.0, min_gain_db=-12.0, gate_db=-55.0),
        node("limit", "limiter", "峰值控制", channels=2, threshold_db=-3.0),
        node("rms", "probe_rms", "输出平均电平", channels=2),
    ]), {"in": ("input", "normalize:in"), "out": ("output", "rms:out")}, {
        "target_db": param("目标 RMS / dB", -20.0, "normalize:target_db"),
        "max_gain_db": param("最大提升 / dB", 12.0, "normalize:max_gain_db"),
        "gate_db": param("静音门 / dB", -55.0, "normalize:gate_db"),
    })
    case(3, "main", "03 · 节目音量均衡", chain([source("levels"), node("leveler", leveler, "大小声均衡"), sink()]),
         "让大小声交替的旋律更均匀，不把静音无限放大。\n"
         "1. 原素材六秒依次为小声、大声、静音、中声、更大声、很小声；先导出默认结果。\n"
         "2. 目标从 -20 改为 -16 dB，比较输出 RMS；最大提升从 12 改为 3 dB，注意小声段。\n"
         "3. 比较静音门 -55 与 -35 dB，观察安静段增益；展开检查电平器与峰值控制的职责。\n"
         "目标、增益上下限、门限可实时修改。它是 RMS 电平控制，不是 LUFS。默认导出 WAV，不直接操作系统混音器。",
         assets=["levels"], imports=[path])
    case(3, "detector", "峰值与平滑 RMS 对照", chain([source("levels"),
         node("detect", "level_detect", "观察统计 dB", channels=2), sink(name="detector")]),
         "用同一阶跃电平素材观察 level_detect 的统计量。\n改变 attack/release 比较响应速度；静音段与大声段的过渡最明显。")
    decomposed = chain([source("levels"),node("detect","probe_rms","本块线性 RMS",channels=2),
        node("control","loudness_gain_control","RMS 换算目标 dB",channels=2,target_db=-20.0),
        node("gain","gain","执行自动增益",channels=2),sink(name="decomposed")],
        controls=[edge("detect:rms","control:level"),edge("control:gain_db","gain:gain_db")])
    case(3, "decomposed", "展开控制链与调用时机", decomposed,
         "RMS → loudness_gain_control → gain 的分解对照。\n"
         "task_sequence 中生产者先于消费者，控制链为 before_call。比较检测平滑、目标平滑与应用增益的职责。\n"
         "不要认为它与推荐的一体化处理逐样本等价；不复制旧 dataflow 的块末延迟结论。")

    route, route_path = composite(4, "speaker", "四路上混与声道对齐", chain([
        node("mix", "matrix_mul", "前声保留、后声降六分贝", rows=4, cols=2,
             matrix="1,0,0,1,0.5,0,0,0.5"),
        node("delay", "delay_line", "后声组延迟 48 帧", channels=4, max_delay_samples=96,
             delays_samples="0,0,48,48"),
        node("level", "gain", "多声道净空", channels=4, gain_db=-6.0),
    ]), {"in": ("input", "mix:in"), "out": ("output", "level:out")})
    case(4, "main", "04 · 多声道与音箱管理", chain([source("markers"),
         node("speakers", route, "前左、前右、后左、后右"), sink(4)]),
         "以冲激标记验证 2→4 上混及后声组对齐，默认导出四声道文件。\n"
         "1. 输入左冲激在 128 帧、右冲激在 256 帧，检查输出前两路对应位置。\n"
         "2. 后两路应分别在 176、304 帧，幅值为前两路一半。\n"
         "3. 展开矩阵改变后组系数，再改变 delays_samples；通道、矩阵尺寸和延迟配置需重新准备。\n"
         "四声道文件不能直接假定可用普通立体声卡播放。这是前后声组，不是低/高频音箱分频。",
         assets=["markers"], imports=[route_path])
    case(4, "routing", "索引复制与矩阵混音的区别", chain([source("markers"),
         node("route", "channel_router", "交换左右并复制后组", channels_in=2, channels_out=4, indices="1,0,1,0"), sink(4, "routing")]),
         "索引路由只选择/复制，不相加；和主图的矩阵增益比较冲激位置与幅值。")
    case(4, "width", "双声道 M/S 宽度", chain([source("music"), node("width", "spatial_enhancer", "宽度试听", channels=2, width=1.5), sink(name="width")]),
         "width 从 1 改为 0 与 1.5 比较声像；合成素材的左右差异来自打击声。不要把宽度扩展当多声道解码。", assets=["music"])
    case(4, "pool", "共享延迟池的存储约束", chain([source("markers"),
         node("delay", "pool_delay", "池容量与独立声道延迟", channels=2, pool_size_samples=256,
              delays_i32=[0, 48] + [0] * 62), sink(name="pool")]),
         "共享池版本延迟右通道 48 帧；与主图独立 delay_line 对照实际冲激位置和池容量，不是普通回声效果。")


def effects_and_measurement():
    effect, path = composite(5, "effect", "回声与颤音", chain([
        node("echo", "delay", "120 ms 干湿回声", channels=2, delay_ms=120.0, mix=.25),
        node("tremolo", "sine_mod", "4 Hz 颤音", channels=2, freq_hz=4.0, depth=.35),
    ]), {"in": ("input", "echo:in"), "out": ("output", "tremolo:out")}, {
        "mix": param("回声湿比", .25, "echo:mix"),
        "depth": param("颤音深度", .35, "tremolo:depth"),
    })
    ab = graph([source(), node("effect", effect, "处理分支"),
        node("ab", "same_tick_mux", "1 原声 / 2 效果", channels=2, inputs=2, frames=128, select=2),
        node("rms", "probe_rms", "对照电平", channels=2), sink()], [
        edge("source:out", "ab:in0"), edge("source:out", "effect:in"), edge("effect:out", "ab:in1"),
        edge("source:tick", "ab:tick"), edge("ab:out", "rms:in"), edge("rms:out", "output:in")])
    case(5, "main", "05 · 效果试听台", ab,
         "同一音乐块的原声/效果候选先存块，源 tick 再提交一次。\n"
         "1. 默认导出效果版；select 设为 1 导出原声，比较长度应完全相同。\n"
         "2. 回声 mix 改为 0.5，再将颤音 depth 改为 0；分别判断空间重复与幅值起伏。\n"
         "3. 展开效果模块查看两个处理，展开 A/B 的接口理解提交时机。\n"
         "普通 n_way_mux/mixer 每次输入到达都可处理，不能替代同拍提交。文件尾只导出源时长，回声尾巴需额外静音输入冲洗。",
         assets=["music"], imports=[path])
    for key, title, params in [
        ("saturation", "硬软削波对照", dict(limit=.12, soft=0.0)),
        ("soft_clipper", "drive 的谐波代价", dict(drive_db=12.0)),
        ("noise_slew", "限制变化斜率的代价", dict(rise_rate=.003, fall_rate=.003)),
        ("switch", "平滑开关不是连续音量", dict(enable=0.0)),
        ("linear_gain", "线性 0.5 与约 -6 dB", dict(gain=.5)),
    ]:
        case(5, key, title, chain([source(), node("effect", key, title, channels=2, **params), sink(name=key)]),
             title + "。\n与输入文件对照波形、峰值和听感；一次只改变这一项，避免多项失真叠加掩盖原因。")

    measure, mp = composite(6, "measurement", "看时域、频域与扫频曲线", chain([
        node("wave", "probe_waveform", "波形", channels=2),
        node("spectrum", "probe_spectrum", "频谱", channels=2, window_size=1024),
        node("record", "sweep_record", "扫频 RMS 曲线", channels=2, start_freq=40.0,
             end_freq=16000.0, duration_s=4.0, log_scale=True),
    ]), {"in": ("input", "wave:in"), "out": ("output", "record:out")})
    main = chain([node("source", "sweep_gen", "四秒对数扫频", channels=2, sample_rate=48000,
                   start_freq=40.0, end_freq=16000.0, duration_s=4.0, amplitude=.2, log_scale=True),
         node("dut", "biquad", "1 kHz 低通被测系统", channels=2, type="lowpass", fc=1000.0, q=.707),
         node("measurement", measure, "响应观察"), node("output", "null_sink", "不送扬声器", channels=2)])
    case(6, "main", "06 · 信号与测量工作台", main,
         "对数扫频穿过低通，解释时域、频谱和随频率变化的 RMS。\n"
         "1. 运行四秒以上，展开观测模块查看三种探针；约 1 kHz 后幅度应下降。\n"
         "2. 停止后把低通改为高通，重新运行比较曲线；激励和记录的频率/时长必须一致。\n"
         "3. 频谱窗从 1024 改为 4096，比较分辨率与刷新延迟。\n"
         "频率、Q、分析窗需重新准备。扫频记录是 RMS 曲线，不是严格传递函数或相位仪；默认丢弃端不会发声。",
         imports=[mp], mode="observation")
    case(6, "sine", "正弦的波形与频谱", chain([
        node("source", "signal_gen", "1 kHz、幅值 0.2", channels=2, frequency=1000.0, amplitude=.2),
        node("scope", "probe_waveform", "周期约 48 帧", channels=2),
        node("spectrum", "probe_spectrum", "检查主峰与泄漏", channels=2), sink(name="sine")]),
         "48 kHz 下周期约 48 帧，峰值约 0.2、RMS 约 0.1414；改变窗长比较频谱分辨率。")
    case(6, "noise", "宽带与通道相干性", chain([source("wideband"),
        node("noise", "noise_detector", "平坦度与突刺", channels=2),
        node("coherence", "coherence_matrix", "独立左右通道的相干性", channels=2, fft_size=128), sink(name="noise")]),
         "固定种子独立左右噪声；观察平坦度与相干矩阵。复制一个声道后互相干应显著上升。观测器不执行去噪。", assets=["wideband"])
    mid,mp=monitor(6)
    energy=graph([node("source","constant_source","直流 0.25（禁止直接试听）",channels=2,value=.25),
        node("rms","probe_rms","原始 RMS=0.25",channels=2),node("square","square","逐样本平方 0.0625",channels=2),
        node("square_rms","probe_rms","平方后 RMS=0.0625",channels=2),node("discard","null_sink","不送耳机",channels=2),
        node("energy","frame_energy","128 帧、两通道平方和",channels=2,frames=128),
        node("observe",mid,"观察能量 16",channels=1,elements=1)],
        [edge("source:out","rms:in"),edge("rms:out","square:in"),edge("square:out","square_rms:in"),
         edge("square_rms:out","discard:in"),edge("rms:out","energy:in"),edge("energy:out","observe:in")])
    case(6, "energy", "幅值、平方与帧能量", energy,
         "恒定幅值 0.25：原始 RMS=0.25，逐样本平方后为 0.0625；128 帧×2 通道的原始总能量为 16。\n两条支路分别观察平方与总能量，不把平方串两次后的量误当原信号 RMS。",imports=[mp],mode="observation")


def monitor(family, *, integer=False):
    """教学专用只读数值观察器，保留在示例包，不扩充内置目录。"""
    from orpheus_core.component_codegen import generate_component
    key = "inspect_i32" if integer else "inspect"
    id = f"example.s{family:02d}.{key}"
    prefix = id.replace(".", "_")
    directory = EXAMPLES / FAMILIES[family-1][0] / "components" / key
    manifest = dict(id=id, name="教学数值观察器", version="1.0.0", abi_version=7, package_type="source",
        description="本系列私有观察器：记录数据数组的首尾、和与调用次数；不修改数据，不执行音频算法。",
        interfaces={
            "in": dict(direction="input", type="bulk", sample_format="i32" if integer else "f32",
                       channels="param:channels", block_size="param:elements", process=True),
            "channels": dict(type="int", name="通道数", default=1, range=[1,128], affects_signature=True, update_policy="restart_required"),
            "elements": dict(type="int", name="每通道元素数", default=1, range=[1,65536], affects_signature=True, update_policy="restart_required"),
            **{key:dict(name=title, type=kind, default=value, readback=True, access="read", kind="probe", persistent=False, update_policy="immediate")
               for key,title,kind,value in [("first","首项","float",0.0),("last","末项","float",0.0),
                                            ("sum","本次求和","float",0.0),("calls","交付次数","int",0)]}},
        execution=dict(realtime_safe=True, supports_inplace=False))
    dump(directory / "component.yaml", manifest)
    text(directory / "user/algorithm.c", f'''#include "component_state.h"
#include "component_api.h"

/* 教学观察器只记录当前数组的统计量，实时路径不分配或输出日志。 */
int {prefix}_algorithm({prefix}_State* s, {prefix}_IO* io, const OrpheusProcessContext* ctx) {{
    if (!ctx->frame_count) return ORPHEUS_OK;
    if (!io->in.buffer) return ORPHEUS_ERR_INVALID_ARG;
    size_t count = (size_t)s->channels * s->elements;
    s->first = (float)io->in.samples[0];
    s->last = (float)io->in.samples[count - 1];
    double sum = 0.0;
    for (size_t i = 0; i < count; ++i) sum += io->in.samples[i];
    s->sum = (float)sum;
    s->calls++;
    return ORPHEUS_OK;
}}''')
    generate_component(directory / "component.yaml")
    return id, f"components/{key}/component.yaml"


def numeric_recipe(family, key, title, process_nodes, inputs, links, result, expected, *, elements=1, channels=1, integer=False):
    """显式依次准备侧输入，最后才调用算子；结果从探针可读，不伪装成音频。"""
    mid, mp = monitor(family, integer=integer)
    constants = [node(f"data{i}", "bulk_constant", label, elements=len(values), values=csv(values))
                 for i, (label, values, destination) in enumerate(inputs)]
    connections = [dict(**edge(f"data{i}:out", destination), propagate_drive=False)
                   for i, (_, _, destination) in enumerate(inputs)]
    connections += [edge(*link) for link in links]
    connections.append(edge(result, "observe:in"))
    # 被测算子的显式 tick 只在所有输入写好后触发。
    drives = [edge("clock:out", f"data{i}:tick") for i in range(len(inputs))]
    manifest = yaml.safe_load((ROOT / "components/orpheus/builtin" / process_nodes[0]["component"].rsplit(".",1)[-1] / "component.yaml").read_text(encoding="utf-8"))
    trigger = "tick" if "tick" in manifest["interfaces"] else next(k for k,v in manifest["interfaces"].items() if v.get("direction")=="input" and v.get("process"))
    drives.append(edge("clock:out", process_nodes[0]["id"]+":"+trigger))
    doc = graph([node("clock","task_source","100 Hz 数值实验",frequency_hz=100), *constants, *process_nodes,
                 node("observe",mid,"读回首尾、求和、调用次数",elements=elements,channels=channels)], connections, block=480, drives=drives)
    case(family,key,title,doc,title+"。\n"+expected+"\n展开 observe 的探针读 first/last/sum/calls；每次源 tick 应只调用一次被测链。修改常量 CSV 后重新准备。",imports=[mp],mode="observation")


def additional_recipes():
    numeric_recipe(7,"band_energy","复功率、频带和 dB",[
        node("power","complex_power","三个已知复数",channels=1,bins=3,batches=1),
        node("slice","bulk_slice","取前两点功率",input_channels=1,input_elements=3,channels=1,elements=2,offset=0,stride=1),
        node("sum","bulk_sum","频带能量求和",channels=1,elements=2),
        node("db","bulk_db","功率 10log10",channels=1,elements=1,mode=0,quantity=0)],
        [("(3+4i)、(1+0i)、(0+2i)",[3,4,1,0,0,2],"power:in")],
        [("power:power","slice:in"),("slice:out","sum:in"),("sum:out","db:in")],"db:out",
        "功率应为 25、1、4；前两点和为 26，功率 dB 应约 14.1497。没有 FFT 归一化，不把它称作 PSD。")
    numeric_recipe(7,"weights","数组权重、缩放与互补",[
        node("math","bulk_math","两组权重相乘",channels=1,elements=3,operation=2),
        node("scale","bulk_scale","缩放一半",channels=1,elements=3),
        node("complement","complementary_coefficients","保留与 1-保留",channels=1,elements=3,total=1.0)],
        [("a",[.2,.4,.6],"math:a"),("b",[1,.5,0],"math:b"),("缩放",[.5],"scale:gain")],
        [("math:out","scale:in"),("scale:out","complement:in")],"complement:out",
        "乘法后为 0.2、0.2、0；缩放后 0.1、0.1、0。互补分组两组之和逐项为 1，总和应为 3。",elements=3,channels=2)
    numeric_recipe(7,"history","EMA 与整批历史",[
        node("ema","bulk_one_pole","每点独立 EMA",channels=1,elements=3,alpha=.5),
        node("history","bulk_ring_delay","延迟一个完整三点批次",channels=1,bins=3,batches=1,capacity_elements=9,delay_elements=3)],
        [("固定输入",[1,2,3],"ema:in")],[("ema:out","history:in")],"history:out",
        "首批历史为零；第二批看到上一批 EMA 的 0.5、1、1.5；重复调用渐近 1、2、3。延迟单位是数组元素，不是 PCM 帧。",elements=3)
    numeric_recipe(7,"array_layout","数组交错拆合与调用次数",[
        node("join","bulk_interleave","先备齐两路再显式调用",channels=2,elements=3),
        node("split","bulk_deinterleave","拆回左、右数组",channels=2,elements=3)],
        [("左",[1,2,3],"join:in0"),("右",[10,20,30],"join:in1")],
        [("join:out","split:in")],"split:out1",
        "合并为 1,10,2,20,3,30；右支应为 10,20,30，sum=60。若移除输入边的驱动阻断，每次到达都会执行，calls 会改变。",elements=3)

    numeric_recipe(9,"formula","标量公式与侧输入",[node("formula","scalar_math","a×b",operation=8)],
        [("a",[2],"formula:a"),("b",[3],"formula:b")],[],"formula:out",
        "2×3 应为 6；operation=8 表示乘法，改一个侧输入确认只在最终触发后计算。")
    numeric_recipe(9,"lookup","数据表与越界行为",[node("lookup","bulk_lookup","两点线性插值",points=2)],
        [("轴",[0,1],"lookup:axis"),("表值",[0,2],"lookup:values"),("查询",[.25],"lookup:x")],[],"lookup:out",
        "x=0.25 应输出 0.5；改 x=2 应输出 0，而参数型 interp_lut 会钳位端点。")
    numeric_recipe(9,"slew","每次调用的方向保持限速",[node("slew","bulk_guarded_slew","每次最多上升 0.1",channels=1,elements=1,attack=.1,decay=-.2,threshold=0.0)],
        [("目标",[1],"slew:in")],[],"slew:out",
        "从 0 起每次向 1 增加不超过 0.1；100 Hz 与 50 Hz 源每秒推进次数不同。不是按采样率折算的逐样本限速。")
    numeric_recipe(9,"trapezoid","双梯形平滑的首批与历史",[node("smooth","dual_trapezoid_smooth","快慢两条历史",channels=1,bins=1,batches=4,fast_alpha=.5,slow_alpha=.9)],
        [("四个顺序批次",[0,1,1,0],"smooth:in")],[],"smooth:fast",
        "initial=0，首批 fast 依次为 0、0.25、0.625、0.5625；跨调用保留历史，不是普通 EMA。",elements=4)
    numeric_recipe(9,"ratio","先平滑再求比",[node("ratio","trapezoid_ratio","分子分母分别平滑",channels=1,bins=1,batches=1,alpha=.5)],
        [("分子",[1],"ratio:numerator"),("分母",[2],"ratio:denominator")],[],"ratio:out",
        "固定输入比值为 0.5；把分母改为 0 比较 epsilon 的边界处理，不要把逐项比值再平滑当作相同公式。")
    numeric_recipe(9,"delta","正向增量与批次保持",[node("hold","delta_hold","阈值 1.5、保持 1 批",channels=1,batches=4,threshold=1.5,hold_ticks=1)],
        [("正跳、保持、下降",[0,2,2,0],"hold:in")],[],"hold:out",
        "冷启动首四批输出应为 0、1、1、0；下降不触发，等号也不触发。复位后才重新得到冷启动预期。",elements=4,integer=True)
    for key,component,params,title in [
        ("snapshot","audio_bulk_snapshot",dict(channels=2,elements=128),"同次音频快照"),
        ("sample","audio_sample",dict(channels=2,frames=128,frame=0),"指定帧取样不是 RMS"),
    ]:
        mid,mp=monitor(9)
        frames=128 if key=="snapshot" else 1
        document=chain([source("markers"),node("read",component,title,**params),
             node("observe",mid,"观察取样",channels=2 if key=="snapshot" else 1,elements=frames)])
        if key=="sample":
            document["graph"]["connections"][-1]["from"]="read:out0"
        case(9,key,title,document,
             title+"。\n标记脉冲在 128/256 帧；snapshot 保留整个交错块，audio_sample 只取所选的一帧/通道，不能当平均电平。",imports=[mp],assets=["markers"],mode="observation")
    case(9,"exponential","显式指数斜坡请求",chain([source("music"),node("ramp","exponential_gain","1→0.25，约 100 ms",channels=2,
         initial_gain=1.0,target_gain=.25,ramp_coefficient=math.exp(math.log(.25)/4864),remaining_blocks=38.0),sink(name="exponential")]),
         "38 次 ×128 帧 =4864 帧，指数乘数预先计算。\n观察 current_gain 与 remaining_blocks；这是显式请求，不会自动把毫秒转换成参数。",assets=["music"])
    case(3,"mapping","参数表的目标映射",chain([source("levels"),node("map","interp_lut","检测值到目标增益",channels=2,
         x_axis="-60,-30,-12",y_axis="0,6,-6",x=-30.0),sink(name="mapping")]),
         "参数型表对 x=-30 输出 y=6，越界钳位端点；音频保持透传。\n这是目标映射的独立观察配方，y 未自动接到音量，避免错误单位或无意义反馈。")
    ab=graph([source("wideband"),node("plant","fir","参考经过已知路径",channels=2,coefficients="0.5,0.25"),
        node("compare","noise_detector_ab","参考先到、被测后到",channels=2),sink(name="ab")],
        [edge("source:out","compare:ref"),edge("source:out","plant:in"),edge("plant:out","compare:in"),edge("compare:out","output:in")])
    case(6,"residual","双端相干残差",ab,"比较已知线性路径前后残差估计，再用非线性替换路径看变化。\n它不是标准 THD+N 仪，也不修改音频。",assets=["wideband"])
    # 一侧输入先缓存，另一侧输入再驱动；不使用普通合流器假装等待。
    split=graph([source("markers"),node("split","deinterleave","逐出口完成下游",channels=2),
        node("join","interleave","右路到达时才提交",channels=2),sink(name="channels")],
        [edge("source:out","split:in"),dict(**edge("split:out0","join:in0"),propagate_drive=False),
         edge("split:out1","join:in1"),edge("join:out","output:in")])
    case(4,"split_join","拆合声道的显式顺序",split,"左出口先缓存、右出口驱动合并，每源块应只输出一次。\n移除左边的 propagate_drive:false 会多一次合并，输出长度随之变化。")
    selector=graph([source("markers"),node("map","channel_router","交换左右作为 B",channels_in=2,channels_out=2,indices="1,0"),
        node("select","channel_selector","从 A/B 逻辑通道选择",channels_a=2,channels_b=2,channels_out=2,indices="0,3"),sink(name="selector")],
        [dict(**edge("source:out","select:a"),propagate_drive=False),edge("source:out","map:in"),
         edge("map:out","select:b"),edge("select:out","output:in")])
    case(4,"selector","双源逻辑通道选择",selector,"逻辑索引按 A 后 B 编号；0 与 3 对应 A 左与 B 右。\n先备好 A 再由 B 到达触发，两个输出应均来自原左声道标记。")
    mixer=graph([source("music"),node("quiet","linear_gain","湿路暂用一半幅值",channels=2,gain=.5),
        node("mix","mixer","加权干湿",channels=2,gain0=-6.020599913279624,gain1=-6.020599913279624),sink(name="mix")],
        [dict(**edge("source:out","mix:in0"),propagate_drive=False),edge("source:out","quiet:in"),edge("quiet:out","mix:in1"),edge("mix:out","output:in")])
    case(5,"mix","加权混音与触发次数",mixer,"先缓存干路，再由湿路调用混音；两个输入各 -6.02 dB，输出预期为输入的 0.75。\n增益单位为 dB；普通 mixer 没有隐式会合。")
    af=graph([source("wideband"),node("plant","fir","目标 d：已知短路径",channels=2,coefficients="0.5,0.25"),
        node("learn","adaptive_fir","单位次路模型的滤波参考",channels=2,filter_length=32,step_size=.05),sink(name="adaptive")],
        [edge("source:out","learn:deriv"),edge("source:out","plant:in"),edge("plant:out","learn:err"),
         dict(**edge("source:out","learn:x"),propagate_drive=False),edge("learn:out","output:in")],drives=[edge("source:tick","learn:x")])
    case(8,"adaptive","目标 d 与滤波参考的区别",af,"err 端口实际接目标 d，deriv 接单位次路模型的参考。\n缓存三路后由源 tick 调用 x；观察 conv_metric，与主实验的内部残差观测器比较。")
    freeze=chain([source("wideband"),node("learn","nlms","err 空缺时冻结权重",channels=2,filter_length=32,step_size=.05),sink(name="frozen")])
    freeze["graph"]["connections"][0]["to"]="learn:ref"
    case(8,"nlms_frozen","外部误差 NLMS 的冻结边界",freeze,"未接 err 时权重冻结，冷启动输出应为零；外部 err 必须是真实误差而不是期望 d。\n与 adaptive_fir 的 err 命名区别对照，避免把两种更新公式混用。")
    merge = graph([node("a","signal_gen","24 帧支路",channels=1,frequency=100.0,amplitude=.1,duration_s=2.0),
        node("b","signal_gen","32 帧支路",channels=1,frequency=100.0,amplitude=.1,duration_s=2.0),
        node("sync","rate_sync","LCM 96 帧合流",channels=1),sink(1,"merged")],
        [edge("a:out","sync:in0"),edge("b:out","sync:in1"),edge("sync:out","output:in")],block=24)
    merge["flow_mode"]="dataflow"
    merge["tasks"]=[dict(id="a",sample_rate=48000,block_size=24),dict(id="b",sample_rate=48000,block_size=32)]
    for n in merge["graph"]["nodes"]:
        n["task"]="b" if n["id"]=="b" else "a"
    case(10,"lcm","旧调度路径的 LCM 合流",merge,
         "明确使用 dataflow：两条同为 48 kHz 的支路按 24/32 帧交付，LCM=96，schedule.tick=8。\n"
         "这是受控的全图静态调度对照，不当作 task_sequence 的通用等齐器，也不跨 Task 调用模拟异步桥。")
    arrival=graph([source("music"),node("quiet","linear_gain","B 路一半幅值",channels=2,gain=.5),
        node("select","n_way_mux","每次到达执行（对照）",channels=2,inputs=2,select=1),sink(name="arrival")],
        [edge("source:out","select:in0"),edge("source:out","quiet:in"),edge("quiet:out","select:in1"),edge("select:out","output:in")])
    case(5,"arrival","普通选择器的逐到达语义",arrival,
         "有意保留两路驱动：每源块产生两次下游调用，导出长度应为源的两倍。\n对照推荐图的同拍候选提交；不要把这个时序反例当作可用播放器。")
    deploy=yaml.safe_load((EXAMPLES/FAMILIES[11][0]/"project.yaml").read_text(encoding="utf-8"))
    deploy["graph"]["nodes"] += [node("access","access_bridge","设备参数访问（非音频）",enabled=False,resource="uart0"),
        node("hook","platform_hook","待适配的板级资源",hook_name="board_controls",interface="generic",note="实现板级初始化与资源读写后才能部署")]
    case(12,"access","访问桥与平台资源声明",deploy,
         "访问桥默认禁用，先设置端口、协议与实际设备；无音频端口，不承担音频传输。\n"
         "生成后查看 board_controls 的 USER CODE，平台钩子只是待填充声明。调参、BULK 和探针往返需要真实 Bridge Endpoint，不能由模板存在推断已连设备。",mode="platform")


def advanced_series():
    # 频域权重使用单通道展示布局，再由输出保持单通道，避免把 bins 误作音频帧。
    analysis = chain([
        node("frames", "circular_buffer", "256 点、128 帧移", channels=1, frame_size=256, hop_size=128, num_frames=1),
        node("window", "window", "矩形分析窗（256 项全 1）", channels=1, window_size=256, coefficients=csv([1]*256)),
        node("fft", "rfft", "实数 FFT", channels=1, fft_size=256, batches=1, output_mode="halfcomplex"),
    ])
    analysis["graph"]["nodes"].append(node("decode", "halfcomplex_decode", "129 个 Re/Im 点", channels=1, fft_size=256, batches=1, bins=129))
    analysis["graph"]["connections"].append(edge("fft:spectrum", "decode:spectrum"))
    aid, ap = composite(7, "analysis", "分帧、窗与频谱布局", analysis,
                         {"in": ("input", "frames:in"), "out": ("output", "decode:out")})
    apath = EXAMPLES / FAMILIES[6][0] / ap
    declaration = yaml.safe_load(apath.read_text(encoding="utf-8"))
    declaration["interfaces"]["out"]["type"] = "bulk"
    dump(apath, declaration)
    synthesis = graph([
        node("encode", "halfcomplex_encode", "打包半复数", channels=1, fft_size=256, batches=1, bins=129),
        node("ifft", "ifft", "IFFT 内含 1/N", channels=1, fft_size=256, batches=1),
        node("ola", "overlap_add", "重叠相加", channels=1, frame_size=256, hop_size=128, num_frames=1),
        node("normalize", "gain", "矩形窗重叠归一化", channels=1, gain_db=-6.020599913279624, smoothing_ms=0.0),
    ], [edge("encode:spectrum", "ifft:spectrum"), edge("ifft:out", "ola:in"), edge("ola:out", "normalize:in")])
    sid, sp = composite(7, "synthesis", "频谱重建与 OLA", synthesis,
                        {"in": ("input", "encode:in"), "out": ("output", "normalize:out")})
    spath = EXAMPLES / FAMILIES[6][0] / sp
    declaration = yaml.safe_load(spath.read_text(encoding="utf-8"))
    declaration["interfaces"]["in"]["type"] = "bulk"
    dump(spath, declaration)
    weights = [1.0 if k * 48000 / 256 < 2000 else .25 for k in range(129)]
    spectral = graph([source("music"), node("mono", "channel_router", "左声道算法实验", channels_in=2, channels_out=1, indices="0"),
        node("analysis", aid, "分析"), node("weights", "bulk_constant", "2 kHz 以上衰减十二分贝", elements=129, values=csv(weights)),
        node("split", "complex_gain_split", "保留谱与差值谱", channels=1, elements=129),
        node("synthesis", sid, "重建"), sink(1)], [edge("source:out", "mono:in"), edge("mono:out", "analysis:in"),
        {**edge("analysis:out", "split:in"), "propagate_drive": False}, edge("weights:out", "split:gain"),
        edge("source:tick", "weights:tick"),edge("source:tick", "split:tick"),
        edge("split:reverb", "synthesis:in"), edge("synthesis:out", "output:in")])
    case(7, "main", "07 · 可展开频域处理", spectral,
         "频带衰减后重建，逐层看清 FFT 布局、权重和重叠相加。\n"
         "1. 默认只处理左声道；2 kHz 以上乘 0.25，听高频变暗并比较频谱。\n"
         "2. 运行 recipe_roundtrip.yaml 的全 1 权重，核对 128 帧延迟、初始历史和尾部冲洗。\n"
         "3. 展开分析与重建；权重长度为 129，复数布局是逐点 Re/Im，不是探针显示数组。\n"
         "N=256、hop=128、batch=1；窗显式给足 256 项全 1（单个 1 不会广播）。矩形窗与 0.5 归一化配套；非矩形窗不能沿用该归一化。窗口或尺寸需重新准备。",
         assets=["music"], imports=[ap, sp])
    baseline = copy.deepcopy(spectral)
    next(n for n in baseline["graph"]["nodes"] if n["id"] == "weights")["params"]["values"] = csv([1] * 129)
    next(n for n in baseline["graph"]["nodes"] if n["id"]=="source")["params"]["file_path"]="assets/roundtrip.wav"
    case(7, "roundtrip", "单位权重与群延迟基线", baseline,
         "全部权重为 1；输出对齐输入左声道后比较误差。\n自带两秒节目加 128 帧静音；前 128 帧为启动历史，末尾静音用于冲洗历史。\n"
         "运行 python scripts/run_example.py 07_spectral_processing/recipe_roundtrip.yaml --blocks 751；输出从第 128 帧起对应输入节目，最后有效样本不能丢。", imports=[ap, sp],assets=["roundtrip"])

    adaptive = graph([source("wideband"), node("plant", "fir", "已知四抽头虚拟路径", channels=2, coefficients="0,0.5,-0.2,0.1"),
        node("learn", "noise_detector_nlms", "学习路径并观测残差", channels=2, filter_length=32, step_size=.15), sink()],
        [edge("source:out", "learn:ref"), edge("source:out", "plant:in"), edge("plant:out", "learn:in"), edge("learn:out", "output:in")])
    case(8, "main", "08 · 自适应滤波实验室", adaptive,
         "固定种子宽带激励通过已知 FIR，学习器内部计算误差。\n"
         "1. 运行六秒，观察 erle_db 上升、residue_db 下降；out 是音频透传，不能把导出文件误认为残差信号。\n"
         "2. 把 filter_length 从 32 改为 2，再运行，路径超出长度应形成残差平台。\n"
         "3. 改变 FIR 第四项，重新观察收敛；ref 先到、被测 in 后到才触发。\n"
         "这是软件系统辨识，不是可直接使用的声学 ANC。端口名 err 在 nlms 与 adaptive_fir 中含义不同。",
         assets=["wideband"])
    case(8, "cancel", "已知路径的符号对照", chain([source("wideband"),
         node("plant", "fir", "已知路径", channels=2, coefficients="0,0.5,-0.2,0.1"),
         node("negative", "negate", "反号不等于自动抵消", channels=2), sink(name="negative")]),
         "导出路径的负值，与同一延迟路径逐样本相加应为零。真实抵消还必须对齐路径和时序，不能把反号本身称作 ANC。")

    envelope = graph([source("music"), node("mono", "channel_router", "单声道包络实验", channels_in=2, channels_out=1, indices="0"),
        node("target", "bulk_constant", "目标线性增益 0.25", elements=1, values="0.25"),
        node("alpha", "bulk_constant", "约 20 ms 时间常数", elements=1, values=csv([math.exp(-1/(48000*.02))])),
        node("gate", "bulk_constant", "冻结请求 0 或 1", elements=1, values="0"),
        node("freeze", "scalar_to_i32", "显式冻结门（0）"),
        node("state", "scalar_memory", "先读前值、下游完成后保存末值", initial_value=0.0, write_after_call=True),
        node("envelope", "one_pole_envelope", "逐样本向目标靠近", channels=1),
        node("product", "sample_product", "音频乘包络", channels=1), sink(1)], [
            edge("source:out", "mono:in"), {**edge("mono:out", "envelope:in"), "propagate_drive": False},
            edge("source:tick", "target:tick"), edge("target:out", "envelope:target"),
            edge("alpha:out", "envelope:alpha"), edge("freeze:out", "envelope:freeze"),
            edge("gate:out", "freeze:in"),
            edge("state:out", "envelope:start"), edge("envelope:gains", "state:in"),
            edge("envelope:out", "product:gain"), edge("envelope:audio", "product:in"), edge("product:out", "output:in")],
        drives=[edge("target:last", "alpha:tick"), edge("alpha:last", "gate:tick"), edge("freeze:out", "state:tick")])
    controls={"target","alpha","gate","freeze","state"}
    inner=graph([node("sequence","trigger_divider","按声明顺序准备侧输入再调用状态",factor=1,phase=0),
                 *[n for n in envelope["graph"]["nodes"] if n["id"] in controls]],
                [e for e in envelope["graph"]["connections"] if e["from"].split(":")[0] in controls and e["to"].split(":")[0] in controls],
                drives=[edge("sequence:out",destination) for destination in ["target:tick","alpha:tick","gate:tick","freeze:in","state:tick"]])
    for e in inner["graph"]["connections"]:
        e["propagate_drive"]=False
    cid,cp=composite(9,"control_state","目标、冻结与跨块状态",inner,{}, {
        "target_values":param("目标线性增益", "0.25", "target:values",kind="string",restart=True),
        "alpha_values":param("每样本历史系数",csv([math.exp(-1/(48000*.02))]),"alpha:values",kind="string",restart=True),
        "freeze_values":param("冻结：0 跟随 / 1 保持","0","gate:values",kind="string",restart=True),
    })
    control_path=EXAMPLES/FAMILIES[8][0]/cp
    declaration=yaml.safe_load(control_path.read_text(encoding="utf-8"))
    for key,direction,kind,mapping in [("tick","input","trigger","sequence:in"),("target","output","bulk","target:out"),
        ("alpha","output","bulk","alpha:out"),("freeze","output","bulk","freeze:out"),
        ("start","output","bulk","state:out"),("next","input","bulk","state:in")]:
        declaration["interfaces"][key]=dict(direction=direction,type=kind,maps_to=mapping)
        if key=="tick":declaration["interfaces"][key]["process"]=True
        if key=="next":declaration["interfaces"][key].update(process=False,timing="latest")
        if key=="freeze":declaration["interfaces"][key]["sample_format"]="i32"
    dump(control_path,declaration)
    envelope=graph([source("music"),node("mono","channel_router","左声道包络实验",channels_in=2,channels_out=1,indices="0"),
        node("control",cid,"目标与状态"),node("envelope","one_pole_envelope","逐样本向目标靠近",channels=1),
        node("product","sample_product","音频乘包络",channels=1),sink(1)],
        [edge("source:out","mono:in"),dict(**edge("mono:out","envelope:in"),propagate_drive=False),edge("source:tick","control:tick"),
         edge("control:target","envelope:target"),edge("control:alpha","envelope:alpha"),edge("control:freeze","envelope:freeze"),
         edge("control:start","envelope:start"),edge("envelope:gains","control:next"),dict(**edge("envelope:out","product:gain"),propagate_drive=False),
         edge("envelope:audio","product:in"),edge("product:out","output:in")])
    case(9, "main", "09 · 控制与包络工作台", envelope,
         "显式保存每块末值，生成逐样本平滑包络再施加到音频。\n"
         "1. 默认从 0 靠近 0.25，约 20 ms 达到目标变化的 63%；波形不应每块重新起坡。\n"
         "2. 目标改 1 后重新运行，或改变 alpha 比较过渡；alpha=exp(-1/(48000×秒))。\n"
         "3. 冻结请求默认 0，经 scalar_to_i32 显式转换；设为 1 并重新准备可比较保持。\n"
         "先缓存音频，源 tick 准备目标/alpha/门，再读状态触发包络；gains 回写状态发生在下游调用返回后。\n"
         "包络自身不记忆跨块状态。常量 CSV 是准备期参数；状态反馈不是控制参数的一块延迟链。",
         assets=["music"],imports=[cp])
    relay = yaml.safe_load((ARCHIVE / "task_sequence_demo.yaml").read_text(encoding="utf-8"))
    case(9, "relay", "数组控制交付与二分频", relay,
         "100 Hz 发布四个控制值，二分频后 50 Hz 消费。\n在 values 的活动 BULK 数组中修改一组数，consumer 应在调用前收到相同数组；检查 delivery=before_call。", mode="observation")

    reblock = yaml.safe_load((ARCHIVE / "wav_reblock_24_to_32.yaml").read_text(encoding="utf-8"))
    reblock["graph"]["nodes"][0]["params"]["file_path"] = "assets/markers.wav"
    case(10, "main", "10 · 块长与采样率适配", reblock,
         "24→32 帧重分块，0111 选拍，每四次写入交付三块。\n"
         "1. 检查输出仍是 48 kHz，采样值顺序与输入一致。\n"
         "2. 展开 audio_reblock 查看选择器与 FIFO；读取必须排在本拍写入之后。\n"
         "3. 比较 recipe_resample.yaml 的 48→16 kHz；它改变采样网格，选拍与重分块则不改变 PCM。\n"
         "拍型、块长和容量需重新准备。不能通过改 Task 节拍冒充局部块长适配。", assets=["markers"])
    case(10, "resample", "多相 FIR 的 48→16 kHz", chain([source("wideband"),
         node("convert", "rational_resample", "低通后降采样", channels=2, up=1, down=3, taps=96, input_frames=384),
         sink(2, "resampled", 16000)], block=384),
         "输入 384 帧对应输出 128 帧，时长保持不变；用宽带素材比较高频折叠。多相 FIR 有启动延迟，不能逐样本直接与选点法相减。", assets=["wideband"])
    integer = graph([source("wideband"), node("convert", "resample", "三点平均与选点对照", channels=2, factor=3,
        input_frames=384, output_frames=128, mode=0), sink(2, "integer", 16000)],
        [edge("source:out", "convert:in"), edge("source:tick", "convert:tick"), edge("convert:out", "output:in")], block=384)
    case(10, "integer", "整数平均与独立读取", integer,
         "每块先写 384 帧，再读 128 帧；mode=0 平均、1 选点。三点平均只提供有限抗混叠，不能替代多相 FIR。")

    host = graph([node("producer", "task_source", "生产 Task：1500 Hz", frequency_hz=1500),
        node("input", "host_audio", "宿主提交 32 帧后触发", channels=2, mode=0),
        node("bridge", "async_bridge", "SPSC：容量 128 帧", channels=2, capacity_frames=128),
        node("consumer", "task_source", "消费 Task：1500 Hz", frequency_hz=1500),
        node("output", "host_audio", "读取一次有效输出", channels=2, mode=1)],
        [edge("input:out", "bridge:in"), edge("bridge:out", "output:in")], block=32,
        drives=[edge("producer:out", "input:tick"), edge("consumer:out", "bridge:tick")])
    case(11, "main", "11 · 宿主与双任务管线", host,
         "宿主提交、推进生产 Task、推进消费 Task、读取；双 Task 不会自动创建线程。\n"
         "1. 在仓库根运行 python scripts/run_example_host.py，编译并运行本目录 host.c。\n"
         "2. 程序逐块比较输入/输出，并检查重复读取报错。\n"
         "3. 修改宿主调度顺序观察欠载；连续生产超过容量观察溢出计数。\n"
         "本例需要外部供数，不能点击普通运行就认为有输入。供数和处理之间不得并发改写同一块。", mode="host")
    buffer = copy.deepcopy(host)
    buffer["graph"]["nodes"] = [n for n in buffer["graph"]["nodes"] if n["id"] != "producer"]
    n = next(n for n in buffer["graph"]["nodes"] if n["id"] == "input")
    n["component"], n["params"] = "orpheus.builtin.buffer_source", dict(channels=2)
    buffer["drive_connections"] = [edge("consumer:out", "bridge:tick")]
    case(11, "buffer_source", "源组件与纯 Buffer 的区别", buffer,
         "buffer_source 自己是源：写 samples、置 ready，再推进它自己的 Task。\n运行 python scripts/run_example_host.py --buffer-source 使用同一宿主对照；不能把未更新的数据反复当作新块。", mode="host")

    deploy = yaml.safe_load((ARCHIVE / "pc_dsp_dual_target.yaml").read_text(encoding="utf-8"))
    deploy["flow_mode"] = "task_sequence"
    for n in deploy["graph"]["nodes"]:
        n["label"] = {"in_pc":"PC 线路输入", "in_dsp":"DSP 采集边界", "gain":"可调净空", "out_pc":"PC 耳机输出", "out_dsp":"DSP 播放边界"}[n["id"]]
        if n["id"]=="gain":n["params"]["smoothing_ms"]=0.0
    deploy["graph"]["nodes"][3:3]=[
        node("eq","biquad_bank","两段参数/BULK 均衡",channels=2),node("rms","probe_rms","部署侧输出电平",channels=2)]
    deploy["graph"]["connections"]=[edge("in_pc:out","gain:in"),edge("gain:out","eq:in"),edge("eq:out","rms:in"),edge("rms:out","out_pc:in")]
    for n in deploy["graph"]["nodes"]:
        column={"in_pc":0,"in_dsp":0,"gain":1,"eq":2,"rms":3,"out_pc":4,"out_dsp":4}[n["id"]]
        n["position"]={"x":80+column*290,"y":320 if n["id"].endswith("dsp") else 120}
    case(12, "main", "12 · 双平台部署与设备调音", deploy,
         "同一增益和均衡模型，分别连接 Windows 声卡和 DSP 嵌入式边界。\n"
         "1. Win 目标选择采集/播放设备，先以 -6 dB 验证音频。\n"
         "2. 在工具栏选择活动环境「DSP 嵌入式」并保存，再生成图静态库与平台适配骨架；提交采集块后推进 Task，读取有效输出。\n"
         "3. python scripts/run_example_host.py --deployment 用模拟宿主验证参数写入、BULK 系数提交、输出与 RMS 读回。\n"
         "对照 SPORT 扩展的 slot、时钟域和触发组，接入真实 DMA 前先检查生成代码。\n"
         "平台骨架和访问桥需要实际宿主/设备适配，不代表已经上板。缺输入必须报错，不能填零冒充采集成功。", mode="platform")
    sport = yaml.safe_load((ARCHIVE / "adsp21593_sport_gain.yaml").read_text(encoding="utf-8"))
    case(12, "sport", "SPORT TDM 硬件扩展", sport,
         "完整 SPORT 绑定示例，目标 adsp21593。\n仅承诺生成与软件模拟：核对 slot、字长、clock_domain、trigger_group 后再接 DMA；没有真实硬件时不要标注已试听。", mode="hardware")
    placeholder = yaml.safe_load((ARCHIVE / "placeholder_demo.yaml").read_text(encoding="utf-8"))
    case(12, "placeholder", "保留接口后逐块替换实现", placeholder,
         "占位图用于讨论接口与 TODO；逐个替换真实算法。\n占位可编译不代表算法或平台 IO 已实现。", mode="observation")


def archive_legacy():
    if ARCHIVE.exists():
        raise FileExistsError(f"已有历史归档，不重复迁移：{ARCHIVE}")
    roots = list(EXAMPLES.glob("*.yaml")) + [EXAMPLES / n for n in ("anc_fxlms_teaching", "headphone_music_player")]
    roots += list(EXAMPLES.glob("*.notes.md"))
    for path in roots:
        if not path.exists():
            continue
        assert path.resolve().is_relative_to(EXAMPLES.resolve())
        target = ARCHIVE / path.name
        assert target.resolve().is_relative_to(EXAMPLES.resolve())
        if target.exists():
            raise FileExistsError(f"归档目标已存在：{target}")
        ARCHIVE.mkdir(parents=True, exist_ok=True)
        shutil.move(str(path), str(target))
    for name in ("test_input.wav", "test_input.mp3"):
        shutil.copy2(EXAMPLES / name, ARCHIVE / name)
    text(ARCHIVE / "README.md", "# 2026-12 示例归档\n\n29 个旧入口与私有组件的原样副本。保留为历史参考和精确结构回归 fixture，不列入推荐入口。\n\n"
         "旧工程中的设备路由、过时参数和调用语义没有借归档悄悄修复；drive_source_preview 包含已禁止的接口级 every/phase。\n"
         "根目录测试素材继续保留，归档中另带副本，避免旧相对路径悬空。新内容见 ../../README.md。")


def speaker_workbench_recipes():
    """04B–D 以独立配方为准。重建教学目录时不要覆盖设计工具导出的滤波器。"""
    family = FAMILIES[3][0]
    for key, mode, guide in (
        ("crossover_lr4", "offline",
         "运行 `python scripts/run_example.py 04_speaker_management/recipe_crossover_lr4.yaml --blocks 32`，"
         "检查 `crossover_lr4.wav`。用复数相加验证同相重构，不要把两个 dB 读数相加。"),
        ("linked_dynamics", "offline",
         "运行 `python scripts/run_example.py 04_speaker_management/recipe_linked_dynamics.yaml --blocks 750`，"
         "检查 `linked_dynamics.wav` 和增益衰减读回。前 48 帧为静音，结束仍需送入至少 48 帧零以排空；"
         "这是样本峰值限幅，不是真峰值或硬件保护。"),
        ("measurement", "device",
         "此图只采集，不播放。先用 [合成测量与分析步骤](measurement/README.md) 验证脚本；"
         "没有同一设备的两路同步输入时不要使用采集图。"),
    ):
        filename = f"recipe_{key}.yaml"
        document = yaml.safe_load((EXAMPLES / family / filename).read_text(encoding="utf-8"))
        metadata = document["metadata"]
        CASES.append(dict(family=family, file=filename, title=metadata["name"], mode=mode,
                          instructions=metadata["description"] + "\n\n" + guide))


def write_guides():
    catalog = []
    for family, title in FAMILIES:
        cases = [c for c in CASES if c["family"] == family]
        if not cases:
            continue
        intro = cases[0]["instructions"]
        content = f"# {title}\n\n{intro}\n\n## 开始\n\n从工程树打开模型或环境。双击环境里的模型盒子可查看内部处理链。工具栏「活动环境」决定运行与完整工程生成的目标，切换编辑页不会改变它。\n\n"
        content += "推荐入口为 `project.yaml`。以下配方复用同目录模块和素材；不要单独上传依赖它们的裸 YAML。\n\n"
        if len(cases)>1:
            content += "要在界面中打开配方，在仓库根运行 `python scripts/materialize_example_recipe.py " + family + "/" + cases[1]["file"] + " workspace/learn_" + family[:2] + "`，随后刷新工程列表。脚本复制完整系列并切换推荐入口，不覆盖已有目录；其它配方替换 YAML 路径即可。\n\n"
        if family == "04_speaker_management":
            content += ("原 `project.yaml` 是 04A 声道对齐基线。04B 分频、04C 联动动态处理、04D 同钟测量"
                        "是三个独立实验，未串接到默认图。\n\n")
        content += "## 替换与对照\n\n"
        for c in cases[1:]:
            content += f"### [{c['title']}]({c['file']})\n\n{c['instructions']}\n\n"
        content += "## 执行与边界\n\n文件输出写入 `outputs/`。离线运行按素材时长限制块数；纯信号源也需指定时长。不要把编译成功视为已经试听或上板。\n\n"
        if not family.startswith(("11_","12_")):
            content += "文件实验默认可全速完成。想观察探针随时间变化或边运行边调参，在“构建与运行”菜单打开“按现实时间推进”；这是主动推进的 pacing 配置，不改变算法和执行实现。\n\n"
        software=next((c for c in cases if c["mode"] in ("offline","observation")),None)
        if family.startswith(("11_","12_")):
            content += "宿主验证在仓库根运行 `python scripts/run_example_host.py" + (" --deployment" if family.startswith("12_") else "") + "`；真实设备接入与此软件模拟分开验收。\n\n"
        elif software:
            entry=family if software["file"]=="project.yaml" else family+"/"+software["file"]
            blocks={"03":2250,"06":1500,"10":4000}.get(family[:2],750)
            content += "软件配方可在仓库根运行 `python scripts/run_example.py " + entry + " --blocks " + str(blocks) + "`；其它配方替换为对应 YAML 路径。该工具比较动态/生成输出，结果留在 `build/example-runs/`；设备入口请按上文专用步骤运行。\n\n"
        content += "在仓库根运行 `python scripts/validate_example_series.py --generate` 可复查导入、引用、参数、双后端图编译及 C 工程生成。素材为脚本确定性合成的 48 kHz/16-bit/双声道信号；WAV 导出为 PCM16，数值对照需计入截断量化。它们不是语音录音或实测声学响应。\n"
        text(EXAMPLES / family / "README.md", content)
        text(EXAMPLES / family / "notes.md", f"# {title}\n\n{intro}")
        catalog.append(dict(id=family, name=title, cases=[{k:v for k,v in c.items() if k != "instructions"} for c in cases]))
    # Preserve checked-in, hand-authored series that this generator does not own.
    manual_series = []
    catalog_path = EXAMPLES / "catalog.json"
    if catalog_path.is_file():
        owned = {family for family, _ in FAMILIES}
        previous = json.loads(catalog_path.read_text(encoding="utf-8"))
        for series in previous["series"]:
            family = series["id"]
            if family in owned:
                continue
            files = ["README.md", *[case["file"] for case in series["cases"]]]
            if all((EXAMPLES / family / name).is_file() for name in files):
                manual_series.append(series)
    catalog.extend(manual_series)
    text(EXAMPLES / "catalog.json", json.dumps(dict(version=1, series=catalog), ensure_ascii=False, indent=2))
    text(EXAMPLES / "README.md", f"# 场景化示例\n\n编号 01–18 的推荐入口均采用模型与环境分图。从工程树打开模型或环境。双击环境里的模型盒子可查看内部处理链。工具栏「活动环境」决定运行与完整工程生成的目标，切换编辑页不会改变它。\n\n01、02、16、17 可切换 Windows 和文件回归环境。11 可切换双任务宿主与 Buffer 驱动。12 可切换 Windows 声卡和 DSP 嵌入式。18 演示同一分频链在直接调用与外部调度环境间切换。独立对照配方保留各自的实验图。另见[模型端口入门](model_ports/project.yaml)和[时钟树入口接线练习](clock_tree_task_release/README.md)。后者专门演示子图 Task 入口，保留原有接线方式。\n\n"
         + "\n".join(f"{i:02d}. [{title}]({family}/README.md)" for i,(family,title) in enumerate(FAMILIES,1))
         + "\n\n01–03 从播放、EQ、节目电平入门；04–08 学习通道、效果、测量、频域和自适应；09–12 学习控制、节拍、宿主和部署。\n\n"
         + "".join(f"{s['id'][:2]}. [{s['name']}]({s['id']}/README.md)\n\n" for s in manual_series)
         + "## 音频调试示例\n\n"
         "13. [双路宿主单步调试](13_host_replay_debug/README.md)\n"
         "14. [同拍 FIFO 跟块调试](14_fifo_step_debug/README.md)\n"
         "15. [基础组件参数调试](15_parameter_slots_debug/README.md)\n\n"
         "这三个入口都通过音频调试工作台操作，不打开声卡，也不需要配套宿主程序；不计入教学配方目录。\n\n"
         "每个系列的 README 给出操作、预期与限制。recipe_*.yaml 是有独立目标的替换实验，不增加新建菜单项目。用 [配方复制工具](../scripts/materialize_example_recipe.py) 创建完整 workspace 工程后可在界面打开；不要单独上传依赖素材/本地组件的裸 YAML。设备采集/播放需配置路由；宿主例必须使用配套程序，硬件边界不承诺自动接通。\n\n"
         "素材和预设由 [构建脚本](../scripts/build_example_series.py) 生成；[验证脚本](../scripts/validate_example_series.py) 检查迁入独立工程后的完整性。\n\n"
         "旧 29 个入口在 [recycled/legacy-2026-12](recycled/legacy-2026-12/README.md) 原样保留；已有 recycled 内容保持原位。根目录 test_input.* 是兼容回归资产。\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive-legacy", action="store_true")
    args = parser.parse_args()
    if args.archive_legacy:
        archive_legacy()
    player_and_equalizer()
    leveler_and_speakers()
    effects_and_measurement()
    advanced_series()
    additional_recipes()
    speaker_workbench_recipes()
    if __package__:
        from .example_models import split_series
    else:
        from example_models import split_series
    for family, _ in FAMILIES:
        split_series(EXAMPLES / family)
    write_guides()
    print(f"已生成 {len(FAMILIES)} 个系列、{len(CASES)} 个主实验/配方")


if __name__ == "__main__":
    main()
