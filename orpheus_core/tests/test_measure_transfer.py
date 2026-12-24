"""04D：仅合成双通道数据、真实脚本入口及图编译；本文件不会打开声卡。"""
import json
import runpy
import struct
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[2]
CLI = ROOT / "scripts/measure_transfer.py"
FAMILY = ROOT / "examples/04_speaker_management"
FIXTURE = FAMILY / "measurement/make_fixture.py"
measure = runpy.run_path(str(CLI))["measure"]


def run(*args, status=0):
    proc = subprocess.run([sys.executable, "-B", *map(str, args)], text=True,
                          encoding="utf-8", capture_output=True)
    assert proc.returncode == status, proc.stdout + proc.stderr
    return proc.stdout


def save_pcm(path, x, y, rate=44100):
    with wave.open(str(path), "wb") as out:
        out.setparams((2, 2, rate, 0, "NONE", "not compressed"))
        out.writeframes(np.column_stack((x, y)).astype("<i2").tobytes())
    return path


def noise(size=32768, seed=0):
    return 2 * np.random.default_rng(seed).integers(-9000, 9000, size)


def test_04d_real_cli_delay_gain_phase_and_impulse(tmp_path):
    path, result = tmp_path / "pair.wav", tmp_path / "transfer.json"
    run(FIXTURE, path)
    run(CLI, path, "--synchronous", "--expected-frames", 48000, "--output", result)
    r = json.loads(result.read_text(encoding="utf-8"))
    assert r["valid"] and r["reason"] is None
    assert r["sample_rate_hz"] == 48000 and r["delay_samples"] == 37
    assert r["delay_ms"] == pytest.approx(37 / 48)
    assert r["valid_bins"] == 1025 and min(r["coherence"]) > 0.999999
    assert r["frequency_hz"][64] == pytest.approx(1500)
    np.testing.assert_allclose(r["magnitude_db"], 20 * np.log10(0.5), atol=1e-8)
    np.testing.assert_allclose(r["aligned_phase_deg"], 0, atol=1e-8)
    np.testing.assert_allclose(np.exp(1j * np.deg2rad(r["phase_deg"])),
                               np.exp(-2j * np.pi * np.arange(1025) * 37 / 2048), atol=1e-8)
    expected = np.zeros(2048)
    expected[37] = 0.5
    np.testing.assert_allclose(r["impulse_response"], expected, atol=1e-8)
    # 不覆盖已有输出或输入。
    run(CLI, path, "--synchronous", "--output", result, status=2)
    assert json.loads(result.read_text(encoding="utf-8")) == r


def test_measurement_requires_attested_clock_and_frame_count(tmp_path):
    path = tmp_path / "pair.wav"
    run(FIXTURE, path)
    r = json.loads(run(CLI, path, status=1))
    assert r["reason"] == "synchronization_not_confirmed"
    assert r["delay_samples"] is None and r["phase_deg"] is None
    r = json.loads(run(CLI, path, "--synchronous", "--expected-frames", 48128, status=1))
    assert r["reason"] == "frame_count_mismatch"
    assert measure(path, synchronous=True, measured=1)["reason"].startswith("need_distinct")
    path.write_bytes(path.read_bytes()[:-128])
    r = measure(path, synchronous=True)
    assert r["reason"] == "bad_riff_length" and r["impulse_response"] is None


@pytest.mark.parametrize("case", ["silent", "no_response", "unrelated", "one_window", "clock_jump", "tone"])
def test_no_false_precision(tmp_path, case):
    x = noise()
    y = x.copy()
    if case == "silent":
        x[:] = 0
    elif case == "no_response":
        y[:] = 0
    elif case == "unrelated":
        y = noise(seed=91)
    elif case == "one_window":
        x, y = x[:2048], y[:2048]
    elif case == "clock_jump":
        y[len(x) // 2:] = np.roll(x, 53)[len(x) // 2:]
    else:
        x = y = np.rint(12000 * np.sin(2 * np.pi * np.arange(len(x)) / 64))
    r = measure(save_pcm(tmp_path / "bad.wav", x, y), synchronous=True)
    assert not r["valid"] and r["reason"]
    for key in ["delay_samples", "delay_ms", "impulse_response", "magnitude_db", "phase_deg"]:
        assert r[key] is None
    json.dumps(r, allow_nan=False)


def test_delay_boundary_and_reverse_channels(tmp_path):
    x = noise()
    y = np.roll(x, 37) // 2
    path = save_pcm(tmp_path / "edge.wav", x, y)
    r = measure(path, synchronous=True, max_delay=37)
    assert r["reason"] == "delay_outside_open_search_range"
    r = measure(path, synchronous=True, reference=2, measured=1, max_delay=38)
    assert r["delay_samples"] == -37 and r["sample_rate_hz"] == 44100
    assert r["delay_ms"] == pytest.approx(-37000 / 44100)
    assert r["impulse_response"][-37] == pytest.approx(2.0)


def test_frequency_mask_and_no_fake_full_band_impulse(tmp_path):
    # 零均值且去掉相邻两个频点，周期 Hann 窗后 DC 仍无有效参考。
    x = noise().reshape(-1, 2048)
    spectrum = np.fft.rfft(x)
    spectrum[:, :4] = 0
    x = np.rint(np.fft.irfft(spectrum)).ravel()
    r = measure(save_pcm(tmp_path / "notch.wav", x, x), synchronous=True)
    assert r["valid"] and r["bin_reason"][0] == "weak_reference"
    assert r["magnitude_db"][0] is r["phase_deg"][0] is r["coherence"][0] is None
    assert r["impulse_response"] is None and r["impulse_reason"] == "incomplete_spectrum"


def test_real_averaging_rejects_uncorrelated_band(tmp_path):
    # 共同宽带路径上叠加独立窄带噪声：可测时差，但噪声带不能输出可信增益。
    x = noise() // 4
    rng = np.random.default_rng(411)
    phase = rng.uniform(-np.pi, np.pi, (16, 1))
    tone = np.cos(2 * np.pi * 170 * np.arange(2048) / 2048 + phase)
    y = x + np.rint(3000 * tone).ravel()
    r = measure(save_pcm(tmp_path / "noisy.wav", x, y), synchronous=True)
    assert r["valid"] and r["delay_samples"] == 0
    assert r["coherence"][170] < 0.4 and r["bin_reason"][170] == "low_coherence"
    assert r["magnitude_db"][170] is None and r["phase_deg"][170] is None
    assert r["magnitude_db"][32] == pytest.approx(0.0, abs=0.01)


@pytest.mark.parametrize("codec,bits", [(1, 24), (1, 32), (3, 32)])
def test_interleaved_word_formats_and_nonfinite_audio(tmp_path, codec, bits):
    path = tmp_path / "test.wav"
    x = noise()
    pair = np.column_stack((x, x, x // 2))
    stride = 3 * bits // 8
    if codec == 3:
        raw = (pair / 32768.0).astype("<f4").tobytes()
    else:
        words = (pair << (bits - 16)).astype("<i4")
        raw = words.view(np.uint8).reshape(-1, 4)[:, :bits // 8].tobytes()
    fmt = struct.pack("<HHIIHH", codec, 3, 32000, stride * 32000, stride, bits)
    header = (b"RIFF" + struct.pack("<I", 36 + len(raw)) + b"WAVEfmt "
              + struct.pack("<I", 16) + fmt + b"data" + struct.pack("<I", len(raw)))
    path.write_bytes(header + raw)
    r = measure(path, synchronous=True, measured=3)
    assert r["valid"] and r["delay_samples"] == 0
    assert r["magnitude_db"][3] == pytest.approx(-6.02059991, abs=1e-6)
    if codec == 3:
        path.write_bytes(header + struct.pack("<f", float("nan")) + raw[4:])
        assert measure(path, synchronous=True, measured=3)["reason"] == "nonfinite_audio"


def test_capture_recipe_compiles_for_both_paths_without_hardware(tmp_path):
    from orpheus_core.compiler import GraphCompiler
    from orpheus_core.generator import CodeGenerator
    from orpheus_core.project import ProjectLoader
    from orpheus_core.registry import Registry
    from orpheus_core.subgraph import flatten_project

    registry = Registry([ROOT / "components"])
    registry.scan()
    recipe = FAMILY / "recipe_measurement.yaml"
    project = ProjectLoader(registry).load(recipe)
    local = project.registry or registry
    assert project.graph.nodes["source"].params["channels"] == 2
    assert project.graph.nodes["output"].params["channels"] == 2
    for backend in ("dynamic", "generated"):
        graph = flatten_project(project, local)
        plan = GraphCompiler(local).compile(graph, target="win", backend=backend)
        assert list(plan.execution_order) == ["source", "output"]
        if backend == "generated":
            CodeGenerator(local, ROOT).generate(plan, tmp_path / "generated")
            assert (tmp_path / "generated" / "src" / "host_win.c").is_file()
