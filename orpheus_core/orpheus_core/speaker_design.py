"""离线设计 PEQ 和同相 LR4 两分频；输出完整工程，不逐个热写系数槽。"""

from __future__ import annotations

import argparse
import cmath
import math
import os
import struct
import tempfile
import wave
from pathlib import Path

import yaml


# iir_bank 使用 [b0, b1, b2, a1, a2]，分母 1 + a1 z^-1 + a2 z^-2。
Section = tuple[float, float, float, float, float]
Filter = tuple[Section, ...]
IDENTITY: Section = (1.0, 0.0, 0.0, 0.0, 0.0)


def _check_rate(sample_rate: int) -> None:
    if not isinstance(sample_rate, int) or not 8000 <= sample_rate <= 192000:
        raise ValueError("采样率应为 8000 到 192000 Hz 的整数")


def _frequency(sample_rate: int, hz: float) -> None:
    _check_rate(sample_rate)
    if not 0 < hz < sample_rate / 2:
        raise ValueError(f"频率 {hz} Hz 必须大于零且低于本地奈奎斯特频率 {sample_rate / 2:g} Hz")


def _f32(x: float) -> float:
    return struct.unpack("<f", struct.pack("<f", x))[0]


def _section(sample_rate: int, hz: float, numerator, denominator) -> Section:
    """预畸变的双线性变换。模拟多项式按 s²、s、1 排列。"""
    _frequency(sample_rate, hz)
    k = math.tan(math.pi * hz / sample_rate)

    def transform(p):
        a, b, c = p
        return a + b*k + c*k*k, 2*(c*k*k - a), a - b*k + c*k*k

    a0, a1, a2 = transform(denominator)
    values = tuple(_f32(v / a0) for v in (*transform(numerator), a1, a2))
    _, _, _, a1, a2 = values
    # 以双精度检查实际下发的 f32；直接在 f32 上求和会掩盖边界。
    if not (all(map(math.isfinite, values)) and abs(a2) < 1
            and 1 + a1 + a2 > 0 and 1 - a1 + a2 > 0):
        raise ValueError(f"{hz:g} Hz 节量化到 f32 后不稳定，请调整频率、Q 或采样率")
    return values


def response(sections: Filter, sample_rate: int, hz: float) -> complex:
    """量化后各节的复数传递函数，含相位。"""
    z = cmath.exp(-2j * math.pi * hz / sample_rate)
    h = 1 + 0j
    for b0, b1, b2, a1, a2 in sections:
        h *= (b0 + z * (b1 + z * b2)) / (1 + z * (a1 + z * a2))
    return h


def _verify_gain(h: complex, expected_db: float, label: str) -> None:
    magnitude = abs(h)
    if not math.isfinite(magnitude) or magnitude == 0 or abs(20 * math.log10(magnitude) - expected_db) > 0.05:
        raise ValueError(f"{label} 量化误差超过 0.05 dB，请调整频率、Q 或采样率")


def design_peq(sample_rate: int, peaks=(), *, low_shelf=None, high_shelf=None) -> Filter:
    """最多 16 节：低架、依输入顺序的峰谷、高架。架式固定 S=1。"""
    _check_rate(sample_rate)
    sections = []

    def add(hz, db, mode, q=None):
        _frequency(sample_rate, hz)
        if not -24 <= db <= 24:
            raise ValueError("每节增益应在 −24 到 +24 dB 之间")
        a = 10 ** (db / 40)
        if mode == "peak":
            if not 0.1 <= q <= 20:
                raise ValueError("峰谷 Q 应在 0.1 到 20 之间")
            num, den = (1, a / q, 1), (1, 1 / (a * q), 1)
            levels = (0, db, 0)
        else:
            b = math.sqrt(2 * a)
            num, den = (1, b, a), (a, b, 1)
            if mode == "high":
                num, den = den, num
            num = tuple(a * v for v in num)
            levels = (db, db / 2, 0) if mode == "low" else (0, db / 2, db)
        row = _section(sample_rate, hz, num, den) if db else IDENTITY
        for f, level in zip((0, hz, sample_rate / 2), levels):
            _verify_gain(response((row,), sample_rate, f), level, f"PEQ {hz:g} Hz")
        sections.append(row)

    if low_shelf is not None:
        add(*low_shelf, "low")
    for hz, q, db in peaks:
        add(hz, db, "peak", q)
    if high_shelf is not None:
        add(*high_shelf, "high")
    if len(sections) > 16:
        raise ValueError("iir_bank 最多支持 16 节 PEQ（包含架式）")
    return tuple(sections) or (IDENTITY,)


def design_lr4(sample_rate: int, crossover: float) -> tuple[Filter, Filter]:
    """每支两节二阶 Butterworth；低、高均为正极性，不翻转高音。"""
    den = (1, math.sqrt(2), 1)
    low = (_section(sample_rate, crossover, (0, 0, 1), den),) * 2
    high = (_section(sample_rate, crossover, (1, 0, 0), den),) * 2
    for branch in (low, high):
        at_fc = response(branch, sample_rate, crossover)
        if abs(at_fc + 0.5) > 0.002:
            raise ValueError("LR4 量化后分频点偏离同相 −6.02 dB 要求，请调整频率或采样率")
    for hz in (0, crossover / 2, crossover, (crossover + sample_rate / 2) / 2, sample_rate / 2):
        total = response(low, sample_rate, hz) + response(high, sample_rate, hz)
        _verify_gain(total, 0, "LR4 复数和")
    return low, high


def _csv(rows: Filter) -> str:
    # 二进制 f32 的九位有效数字足以让 strtof 回读相同值。
    return ",".join(format(x, ".9g") for row in rows for x in row)


def design_recipe(sample_rate: int, crossover: float, peaks=(), *,
                  low_shelf=None, high_shelf=None, markers=False) -> dict:
    """返回可直接创建工程的完整图；只支持整图重新准备，而非实时调音。"""
    if markers and sample_rate != 48000:
        raise ValueError("04 系列标记素材仅支持 48000 Hz，请去掉 --markers 改用合成扫频")
    low, high = design_lr4(sample_rate, crossover)
    peaks = tuple(peaks)
    peq = design_peq(sample_rate, peaks, low_shelf=low_shelf, high_shelf=high_shelf)

    bands = []
    if low_shelf:
        bands.append(f"低架 {low_shelf[0]:g} Hz {low_shelf[1]:g} dB")
    bands.extend(f"{hz:g} Hz Q={q:g} {db:g} dB" for hz, q, db in peaks)
    if high_shelf:
        bands.append(f"高架 {high_shelf[0]:g} Hz {high_shelf[1]:g} dB")
    if markers:
        source = "wav_in", "左右标记脉冲", dict(channels=2, file_path="assets/markers.wav")
    else:
        source = "sweep_gen", "5 秒对数扫频", dict(
            channels=2, sample_rate=sample_rate, start_freq=20.0,
            end_freq=min(20000.0, sample_rate * 0.45), amplitude=0.1, duration_s=5.0,
        )

    nodes = []

    def node(key, kind, label, params):
        nodes.append(dict(id=key, component="orpheus.builtin." + kind, label=label,
                          params=params, position=dict(x=80 + len(nodes) * 290, y=120)))

    node("source", *source)
    node("peq", "iir_bank", f"共享 PEQ · {len(peq)} 节", dict(
        channels=2, num_stages=len(peq), coefs_mode="shared", coefs=_csv(peq)))
    node("split", "channel_router", "左右复制为两组", dict(
        channels_in=2, channels_out=4, indices="0,1,0,1"))
    # 单次输入驱动整组交付，避免两支先后到达时错误混用新旧音频块。
    node("lr4", "iir_bank", f"LR4 · {crossover:g} Hz", dict(
        channels=4, num_stages=2, coefs_mode="per_channel",
        initial_coefs_per_channel=_csv(low + low + high + high)))
    node("output", "wav_out", "低左、低右、高左、高右", dict(
        channels=4, file_path="outputs/crossover_lr4.wav", sample_rate=sample_rate))
    edges = [{"from": a["id"] + ":out", "to": b["id"] + ":in"}
             for a, b in zip(nodes, nodes[1:])]
    description = (
        f"{sample_rate} Hz，PEQ：{'、'.join(bands) or '直通'}。"
        f"LR4 分频点 {crossover:g} Hz，两路相对 PEQ 输出各约 −6.02 dB，同相，复数和幅度约 0 dB。"
        "四声道依次为低左、低右、高左、高右。变更采样率或设计参数时须整组重新生成、准备。"
    )
    return dict(version="0.1.0", sample_rate=sample_rate, block_size=128, flow_mode="task_sequence",
                graph=dict(nodes=nodes, connections=edges),
                metadata=dict(name="04B · 参数均衡与 LR4 两分频", description=description))


def _check_markers(path: Path) -> None:
    if not path.is_file():
        raise ValueError("--markers 需要在目标目录下已有 04 系列的 assets/markers.wav")
    with wave.open(str(path), "rb") as wav:
        if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (48000, 2, 2):
            raise ValueError("标记文件必须是 48000 Hz 双声道 PCM16")


def _readout(recipe: dict, frequency: float) -> str:
    """读回将要保存的紧凑 CSV，以 f32 值计算分频点，不把理论目标冒充测量。"""
    params = {node["id"]: node["params"] for node in recipe["graph"]["nodes"]}

    def rows(text):
        values = [_f32(float(v)) for v in text.split(",")]
        return tuple(tuple(values[i:i + 5]) for i in range(0, len(values), 5))

    fs = recipe["sample_rate"]
    eq = response(rows(params["peq"]["coefs"]), fs, frequency)
    lr = rows(params["lr4"]["initial_coefs_per_channel"])
    low = response(lr[:2], fs, frequency)
    high = response(lr[4:6], fs, frequency)
    phase = math.degrees(cmath.phase(low / high))

    def db(h):
        return 20 * math.log10(abs(h)) if h else -math.inf

    return (f"{frequency:g} Hz 系数预测（非实测）：相对 PEQ 输出，低 {db(low):.4f} dB，"
            f"高 {db(high):.4f} dB，相差 {phase:.4f}°，复数和 {db(low+high):.4f} dB；"
            f"相对原输入，复数和 {db(eq * (low+high)):.4f} dB。")


def _fields(text: str, count: int) -> tuple[float, ...]:
    values = tuple(float(v) for v in text.split(","))
    if len(values) != count:
        raise ValueError(f"{text!r} 应提供 {count} 个逗号分隔的数值")
    return values


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sample-rate", type=int, default=48000, help="采样率 Hz，默认 48000")
    parser.add_argument("--crossover", type=float, default=2000, help="LR4 分频点 Hz，默认 2000")
    parser.add_argument("--peak", action="append", default=[], metavar="Hz,Q,dB",
                        help="峰谷均衡，可重复，例：--peak 1000,1,-3")
    parser.add_argument("--low-shelf", metavar="Hz,dB", help="低频搁架，S=1")
    parser.add_argument("--high-shelf", metavar="Hz,dB", help="高频搁架，S=1")
    parser.add_argument("--markers", action="store_true", help="改用 04 系列 48 kHz 标记素材")
    parser.add_argument("--output", required=True, type=Path, help="新 YAML 路径，不覆盖已有文件")
    args = parser.parse_args(argv)
    try:
        recipe = design_recipe(
            args.sample_rate, args.crossover, [_fields(p, 3) for p in args.peak],
            low_shelf=_fields(args.low_shelf, 2) if args.low_shelf is not None else None,
            high_shelf=_fields(args.high_shelf, 2) if args.high_shelf is not None else None,
            markers=args.markers,
        )
        if args.output.suffix.lower() not in {".yaml", ".yml"}:
            raise ValueError("输出必须是 .yaml 或 .yml 文件")
        if args.markers:
            _check_markers(args.output.parent / "assets/markers.wav")
        readout = _readout(recipe, args.crossover)
        content = yaml.safe_dump(recipe, allow_unicode=True, sort_keys=False, width=105)
        if args.output.exists():
            raise ValueError(f"目标文件已存在，不会覆盖：{args.output}")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        # 先写完临时文件，再无覆盖发布；并发同名设计只允许一个成功。
        with tempfile.TemporaryDirectory(dir=args.output.parent) as temporary:
            staged = Path(temporary) / "design.yaml"
            staged.write_text(content, encoding="utf-8", newline="\n")
            (args.output.parent / "outputs").mkdir(exist_ok=True)
            if os.name == "nt":
                staged.rename(args.output)  # Windows 的 rename 拒绝已存在目标
            else:
                os.link(staged, args.output)  # POSIX rename 会覆盖，改用原子硬链接
    except (ValueError, OSError, EOFError, wave.Error) as exc:
        parser.error(str(exc))
    print(recipe["metadata"]["description"])
    print(readout)
    print(f"已生成 {args.output}。输出为 PCM16，正增益叠加时须单独检查削波余量。")


if __name__ == "__main__":
    main()
