"""对同一时钟、同一文件中的参考和被测声道做离线 H1 测量。详见示例 04D。"""
from __future__ import annotations

import argparse
import json
import os
import struct
import sys
from pathlib import Path
from typing import BinaryIO

import numpy as np


MIN_WINDOWS = 8
POWER_FLOOR = 1e-10  # 单边频点功率，FS²
COHERENCE_MIN = 0.8


class InvalidMeasurement(ValueError):
    """数据不支持测量；理由写入 JSON，禁止回填看似可信的零。"""


class Capture:
    """有界读取交错 RIFF WAV（Orpheus PCM16 或外部录音），不整体加载录音。"""

    def __init__(self, file: BinaryIO, channels: tuple[int, int]):
        self.file = file
        header = file.read(12)
        if len(header) != 12 or header[:4] != b"RIFF" or header[8:] != b"WAVE":
            raise InvalidMeasurement("not_riff_wave")
        end = struct.unpack_from("<I", header, 4)[0] + 8
        if end != os.fstat(file.fileno()).st_size:
            raise InvalidMeasurement("bad_riff_length")
        fmt = data = None
        while file.tell() < end:
            chunk = file.read(8)
            if len(chunk) != 8:
                raise InvalidMeasurement("short_chunk_header")
            tag, size = struct.unpack("<4sI", chunk)
            offset = file.tell()
            next_offset = offset + size + size % 2
            if next_offset > end:
                raise InvalidMeasurement("truncated_chunk")
            if tag == b"fmt ":
                if fmt is not None or size < 16:
                    raise InvalidMeasurement("bad_format_chunk")
                fmt = file.read(min(40, size))
            elif tag == b"data":
                if data is not None:
                    raise InvalidMeasurement("multiple_audio_chunks")
                data = offset, size
            file.seek(next_offset)
        if fmt is None or data is None:
            raise InvalidMeasurement("missing_format_or_audio")
        self.offset, size = data
        codec, self.channels, self.rate, byte_rate, self.stride, self.bits = struct.unpack_from(
            "<HHIIHH", fmt
        )
        if codec == 0xFFFE:  # WAVEFORMATEXTENSIBLE，仅支持有效位等于容器位宽
            if (len(fmt) != 40 or struct.unpack_from("<H", fmt, 16)[0] < 22
                    or struct.unpack_from("<H", fmt, 18)[0] != self.bits
                    or fmt[28:] != bytes.fromhex("00001000800000aa00389b71")):
                raise InvalidMeasurement("unsupported_extensible_format")
            codec = struct.unpack_from("<I", fmt, 24)[0]
        if (codec, self.bits) not in {(1, 16), (1, 24), (1, 32), (3, 32)}:
            raise InvalidMeasurement("unsupported_wave_encoding")
        if not (2 <= self.channels <= 64 and 0 <= min(channels) <= max(channels) < self.channels
                and channels[0] != channels[1]):
            raise InvalidMeasurement("need_distinct_reference_and_measured_channels")
        if (not self.rate or self.stride != self.channels * (self.bits // 8)
                or byte_rate != self.rate * self.stride or size % self.stride):
            raise InvalidMeasurement("bad_frame_layout")
        self.frames = size // self.stride
        self.pair = channels
        self.floating = codec == 3

    def read(self, start: int, count: int) -> np.ndarray:
        self.file.seek(self.offset + start * self.stride)
        raw = self.file.read(count * self.stride)
        if len(raw) != count * self.stride:
            raise InvalidMeasurement("short_read")
        if self.bits == 24:
            b = np.frombuffer(raw, dtype=np.uint8).reshape(count, self.channels, 3)
            b = b[:, self.pair, :].astype(np.int32)
            words = b[:, :, 0] | (b[:, :, 1] << 8) | (b[:, :, 2] << 16)
            samples = (words ^ 0x800000) - 0x800000
        else:
            dtype = "<f4" if self.floating else ("<i2" if self.bits == 16 else "<i4")
            samples = np.frombuffer(raw, dtype=dtype).reshape(count, self.channels)[:, self.pair]
        pair = samples.astype(np.float64)
        if self.floating:
            if not np.all(np.isfinite(pair)):
                raise InvalidMeasurement("nonfinite_audio")
        else:
            pair /= 2 ** (self.bits - 1)
        return pair.T


def _delay(capture: Capture, n: int, max_delay: int, report: dict) -> int:
    """线性互相关，正滞后表示被测落后；按重叠段能量归一化，前后半段交叉核验。"""
    lag = np.arange(-n // 2, n // 2 + 1)
    a, b = np.maximum(0, -lag), np.minimum(n, n - lag)
    terms = np.zeros((2, 3, lag.size))
    count = capture.frames // n
    if count < MIN_WINDOWS:
        raise InvalidMeasurement("too_few_windows")
    for i in range(count):
        x, y = capture.read(i * n, n)
        x -= x.mean()
        y -= y.mean()
        # 补零到 2N，避免循环相关把块尾误识别为负延迟。
        cross = np.fft.rfft(x, 2 * n).conj() * np.fft.rfft(y, 2 * n)
        xx = np.r_[0.0, np.cumsum(x * x)]
        yy = np.r_[0.0, np.cumsum(y * y)]
        group = terms[int(i >= count // 2)]
        group[0] += np.fft.irfft(cross, 2 * n)[lag]
        group[1] += xx[b] - xx[a]
        group[2] += yy[b + lag] - yy[a + lag]

    def peak(stats: np.ndarray) -> tuple[int, float]:
        xy, xx, yy = stats
        denom = np.sqrt(xx * yy)
        score = np.divide(np.abs(xy), denom, out=np.zeros_like(xy), where=denom > 0)
        best = int(np.argmax(score))
        d = int(lag[best])
        if score[best] < 0.2:
            raise InvalidMeasurement("weak_correlation")
        if abs(d) >= max_delay:
            raise InvalidMeasurement("delay_outside_open_search_range")
        if np.max(score[np.abs(lag - d) > 2]) >= 0.99 * score[best]:
            raise InvalidMeasurement("ambiguous_delay")
        return d, float(min(1.0, score[best]))

    total = terms.sum(axis=0)
    if total[1, n // 2] <= POWER_FLOOR * count * n:
        raise InvalidMeasurement("weak_reference")
    if total[2, n // 2] <= POWER_FLOOR * count * n:
        raise InvalidMeasurement("weak_response")
    delay, score = peak(total)
    report["correlation_peak_abs"] = score
    if any(abs(peak(group)[0] - delay) > 1 for group in terms):
        raise InvalidMeasurement("inconsistent_delay")
    return delay


def _masked(values: np.ndarray, valid: np.ndarray) -> list[float | None]:
    return [float(v) if ok else None for v, ok in zip(values, valid)]


def _spectra(capture: Capture, n: int, delay: int, report: dict) -> None:
    """先时移对齐，避免时间窗截断纯延迟；最后恢复原始传函的线性相位。"""
    windows = (capture.frames - abs(delay)) // n
    report["windows"] = windows
    report["tail_frames"] = (capture.frames - abs(delay)) % n
    if windows < MIN_WINDOWS:
        raise InvalidMeasurement("too_few_aligned_windows")
    win = np.hanning(n + 1)[:-1]
    size = n // 2 + 1
    xx, yy = np.zeros((2, size))
    xy = np.zeros(size, dtype=np.complex128)
    active = np.zeros(size, dtype=np.int64)
    scale = np.full(size, 2.0 / (n * np.dot(win, win)))
    scale[[0, -1]] *= 0.5
    for i in range(windows):
        x, y = capture.read(i * n, n + abs(delay))
        x0, y0 = max(0, -delay), max(0, delay)
        x, y = x[x0:x0 + n], y[y0:y0 + n]
        xf, yf = np.fft.rfft(x * win), np.fft.rfft(y * win)
        power = np.abs(xf) ** 2
        active += (power * scale > POWER_FLOOR)
        xx += power
        yy += np.abs(yf) ** 2
        xy += xf.conj() * yf
    reference = xx * scale / windows
    excited = (reference > POWER_FLOOR) & (active >= 4)
    measurable = excited & (yy * scale / windows > POWER_FLOOR)
    coherence = np.divide(np.abs(xy) ** 2, xx * yy, out=np.zeros(size), where=measurable)
    coherence = np.clip(coherence, 0.0, 1.0)
    valid = measurable & (coherence >= COHERENCE_MIN)
    report.update(
        frequency_hz=np.fft.rfftfreq(n, 1.0 / capture.rate).tolist(),
        reference_power_fs2=reference.tolist(),
        coherence=_masked(coherence, measurable),
        bin_reason=[("weak_reference" if not ref else "weak_response" if not both
                     else "low_coherence" if not ok else None)
                    for ref, both, ok in zip(excited, measurable, valid)],
        valid_bins=int(valid.sum()),
    )
    if not valid.any():
        raise InvalidMeasurement("no_reliable_bins")
    aligned = np.divide(xy, xx, out=np.zeros_like(xy), where=valid)
    h1 = aligned * np.exp(-2j * np.pi * np.arange(size) * delay / n)
    db = np.zeros(size)
    db[valid] = 20.0 * np.log10(np.abs(h1[valid]))
    report.update(
        valid=True, delay_samples=delay, delay_ms=1000.0 * delay / capture.rate,
        magnitude_db=_masked(db, valid), phase_deg=_masked(np.angle(h1, deg=True), valid),
        aligned_phase_deg=_masked(np.angle(aligned, deg=True), valid),
    )
    if valid.all():
        report["impulse_response"] = np.fft.irfft(h1, n).tolist()
        report["impulse_reason"] = None
    else:
        report["impulse_reason"] = "incomplete_spectrum"


def measure(path: Path, *, synchronous: bool = False, reference: int = 1, measured: int = 2,
            fft_size: int = 2048, max_delay: int | None = None,
            expected_frames: int | None = None) -> dict:
    """声道编号从 1 开始；输入为一个交错 WAV，不接受两台设备的独立时间轴。"""
    if max_delay is None:
        max_delay = fft_size // 2
    report = dict(
        schema="orpheus.transfer.v1", valid=False, reason=None,
        synchronous_declared=synchronous, reference_channel=reference, measured_channel=measured,
        fft_size=fft_size, max_delay_exclusive=max_delay, window="periodic_hann",
        hop_samples=fft_size, min_windows=MIN_WINDOWS, min_coherence=COHERENCE_MIN,
        min_power_fs2=POWER_FLOOR, expected_frames=expected_frames,
        sample_rate_hz=None, frames=None, delay_samples=None, delay_ms=None,
        frequency_hz=None, reference_power_fs2=None, magnitude_db=None, phase_deg=None,
        aligned_phase_deg=None, coherence=None, bin_reason=None, valid_bins=0,
        impulse_response=None, impulse_reason=None, impulse_layout="circular",
    )
    try:
        if not 128 <= fft_size <= 65536 or fft_size & (fft_size - 1):
            raise InvalidMeasurement("invalid_fft_size")
        if not 1 <= max_delay <= fft_size // 2:
            raise InvalidMeasurement("invalid_delay_range")
        with path.open("rb") as file:
            capture = Capture(file, (reference - 1, measured - 1))
            report.update(sample_rate_hz=capture.rate, frames=capture.frames)
            if not synchronous:
                raise InvalidMeasurement("synchronization_not_confirmed")
            if expected_frames is not None and expected_frames != capture.frames:
                raise InvalidMeasurement("frame_count_mismatch")
            delay = _delay(capture, fft_size, max_delay, report)
            _spectra(capture, fft_size, delay, report)
    except InvalidMeasurement as exc:
        report["reason"] = report["impulse_reason"] = str(exc)
    return report


def main() -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("path", type=Path, help="一个同钟录制的交错 WAV")
    cli.add_argument("--reference", type=int, default=1, help="参考声道编号，默认 1")
    cli.add_argument("--measured", type=int, default=2, help="被测声道编号，默认 2")
    cli.add_argument("--synchronous", action="store_true", help="确认两路同钟、同期连续录制且无丢块")
    cli.add_argument("--expected-frames", type=int, help="独立获知的应录帧数，用于检查缺块")
    cli.add_argument("--fft-size", type=int, default=2048, help="非重叠 Hann 窗长，128 至 65536 的 2 次幂")
    cli.add_argument("--max-delay", type=int, help="允许的绝对延迟上界（不含），默认半窗，单位帧")
    cli.add_argument("--output", type=Path, help="另存 JSON（不覆盖已有文件），默认输出到 stdout")
    args = vars(cli.parse_args())
    output = args.pop("output")
    try:
        report = measure(**args)
        payload = json.dumps(report, allow_nan=False, separators=(",", ":"))
        if output:
            with output.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(payload + "\n")
            print(f"valid={report['valid']} reason={report['reason']} "
                  f"delay_samples={report['delay_samples']} valid_bins={report['valid_bins']}")
        else:
            print(payload)
    except OSError as exc:
        print(exc, file=sys.stderr)
        return 2
    return 0 if report["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
