"""PEQ / LR4：独立模拟原型、最终 f32 文本、CLI 与两条执行路径。"""

import cmath
import math
from pathlib import Path
import struct
import subprocess
import sys
import wave

import pytest
import yaml

from orpheus_core.compiler import GraphCompiler
from orpheus_core.generator import CodeGenerator
from orpheus_core.project import ProjectLoader
from orpheus_core.registry import Registry
from orpheus_core.speaker_design import design_lr4, design_peq, design_recipe, response
from orpheus_core.subgraph import flatten_project


ROOT = Path(__file__).resolve().parents[2]
RECIPE = ROOT / "examples/04_speaker_management/recipe_crossover_lr4.yaml"


def _prototype(fs, fc, hz):
    # 直接求模拟原型在预畸变频率上的复响应，不使用设计器的系数或 DF2T 实现。
    x = math.tan(math.pi * hz / fs) / math.tan(math.pi * fc / fs)
    denominator = (1 - x*x + 1j * math.sqrt(2) * x) ** 2
    return 1 / denominator, x**4 / denominator


def _peak(fs, fc, q, db, hz):
    x = math.tan(math.pi * hz / fs) / math.tan(math.pi * fc / fs)
    a = 10 ** (db / 40)
    return (1 - x*x + 1j*x*a/q) / (1 - x*x + 1j*x/(a*q))


def _read_sections(csv):
    numbers = [struct.unpack("<f", struct.pack("<f", float(s)))[0] for s in csv.split(",")]
    assert len(numbers) % 5 == 0
    rows = [tuple(numbers[i:i+5]) for i in range(0, len(numbers), 5)]
    for _, _, _, a1, a2 in rows:
        # 与生产实现的 Schur 检查独立：求根验证。
        delta = cmath.sqrt(a1*a1 - 4*a2)
        assert max(abs((-a1 + delta) / 2), abs((-a1 - delta) / 2)) < 1
    return rows


@pytest.mark.parametrize("fs,fc", [(16000, 600), (44100, 1800), (48000, 2000), (96000, 4000)])
def test_lr4_complex_reference(fs, fc):
    low, high = design_lr4(fs, fc)
    for hz in (0, fc / 4, fc / 2, fc, fc * 2, fs * 0.45):
        l, h = response(low, fs, hz), response(high, fs, hz)
        assert (l, h) == pytest.approx(_prototype(fs, fc, hz), abs=1e-5)
        assert abs(l + h) == pytest.approx(1.0, abs=1e-5)
        if hz == fc:
            assert 20 * math.log10(abs(l)) == pytest.approx(-6.0206, abs=0.0002)
            assert 20 * math.log10(abs(h)) == pytest.approx(-6.0206, abs=0.0002)
            assert abs(cmath.phase(l / h)) < 1e-5
            assert l + h == pytest.approx(-1 + 0j, abs=1e-5)


def test_peq_cascade_and_shelves():
    fs = 48000
    peaks = [(1000, 1, -3), (3500, 4, 9)]
    eq = design_peq(fs, peaks)
    for hz in (100, 1000, 2000, 3500, 20000):
        expected = math.prod(_peak(fs, *band, hz) for band in peaks)
        assert response(eq, fs, hz) == pytest.approx(expected, abs=2e-5)
    for params, levels in [({"low_shelf": (2000, 6)}, (6, 3, 0)),
                           ({"high_shelf": (2000, -6)}, (0, -3, -6))]:
        sections = design_peq(fs, **params)
        for hz, target in zip((0, 2000, fs/2), levels):
            assert 20 * math.log10(abs(response(sections, fs, hz))) == pytest.approx(target, abs=0.001)


def test_bundled_recipe_actual_csv():
    recipe = yaml.safe_load(RECIPE.read_text(encoding="utf-8"))
    assert recipe == design_recipe(48000, 2000, [(1000, 1, -3)], markers=True)
    params = {n["id"]: n["params"] for n in recipe["graph"]["nodes"]}
    assert params["split"]["indices"] == "0,1,0,1"
    eq = _read_sections(params["peq"]["coefs"])
    rows = _read_sections(params["lr4"]["initial_coefs_per_channel"])
    assert len(rows) == 8
    assert rows[:2] == rows[2:4] and rows[4:6] == rows[6:]
    for hz in (125, 1000, 2000, 4000, 16000):
        branches = _prototype(48000, 2000, hz)
        reference = _peak(48000, 1000, 1, -3, hz)
        actual = [response(eq + branch, 48000, hz) for branch in (rows[:2], rows[4:6])]
        assert actual == pytest.approx([reference * h for h in branches], abs=2e-5)
        assert abs(sum(actual)) == pytest.approx(abs(reference), abs=2e-5)


def test_reject_after_f32_rounding():
    # 高精度原型稳定；舍入后 a1=-1.999814868、a2=0.999814868，极点落在 1。
    with pytest.raises(ValueError, match="f32"):
        design_lr4(48000, 1)


@pytest.mark.parametrize("fs,fc", [(16000, 8000), (48000, math.nan), (48000, math.inf),
                                   (48000, -10), (0, 800), (192001, 800)])
def test_invalid_rate_or_corner(fs, fc):
    with pytest.raises(ValueError):
        design_lr4(fs, fc)


@pytest.mark.parametrize("bands", [[(8000, 1, 3)], [(400, math.nan, 3)], [(400, 0, 3)],
                                   [(400, 1, math.inf)], [(400, 1, 30)], [(400, 1, 2)] * 17])
def test_peq_domain(bands):
    with pytest.raises(ValueError):
        design_peq(16000, bands)


def _cli(out, *args):
    return subprocess.run([sys.executable, "-B", "-m", "orpheus_core.speaker_design",
                           "--output", str(out), *args], cwd=ROOT, capture_output=True)


def test_cli_roundtrip_and_both_backends(tmp_path):
    out = tmp_path / "自定义" / "project.yaml"
    result = _cli(out, "--sample-rate", "44100", "--crossover", "1600",
                  "--peak", "800,1,-3", "--peak", "3600,2,1",
                  "--low-shelf", "300,2", "--high-shelf", "8000,-1")
    assert result.returncode == 0, result.stderr
    assert (out.parent / "outputs").is_dir()
    raw = out.read_bytes()
    assert _cli(out).returncode != 0 and out.read_bytes() == raw
    document = yaml.safe_load(raw)
    params = {n["id"]: n["params"] for n in document["graph"]["nodes"]}
    assert params["source"]["sample_rate"] == params["output"]["sample_rate"] == 44100
    assert params["peq"]["num_stages"] == 4
    for path in (RECIPE, out):
        registry = Registry([ROOT / "components"])
        registry.scan()
        project = ProjectLoader(registry).load(path)
        local = project.registry or registry
        flat = flatten_project(project, local)
        for backend in ("dynamic", "generated"):
            plan = GraphCompiler(local).compile(flat, backend=backend)
            assert plan.schedule["tick"] == 128
            if backend == "generated":
                CodeGenerator(local, ROOT).generate(plan, tmp_path / ("generated_" + path.stem))


def test_cli_bad_design_does_not_publish_partial_graph(tmp_path):
    out = tmp_path / "invalid.yaml"
    for args in [("--crossover", "1"), ("--peak", "1000,1"), ("--markers",),
                 ("--sample-rate", "16000", "--markers"), ("--peak", "1000,1,nan")]:
        assert _cli(out, *args).returncode != 0
        assert not out.exists()

def test_markers_rate_guard_and_readout(tmp_path, capsys):
    from orpheus_core.speaker_design import main

    out = tmp_path / "project.yaml"
    args = ["--output", str(out), "--markers", "--peak", "1000,1,-3"]
    (tmp_path / "assets").mkdir()
    asset = tmp_path / "assets/markers.wav"
    with wave.open(str(asset), "wb") as wav:
        wav.setparams((2, 2, 44100, 1, "NONE", ""))
        wav.writeframes(bytes(4))
    with pytest.raises(SystemExit):
        main(args)
    assert not out.exists()
    asset.write_bytes((RECIPE.parent / "assets/markers.wav").read_bytes())
    main(args)
    assert yaml.safe_load(out.read_bytes()) == yaml.safe_load(RECIPE.read_bytes())
    printed = capsys.readouterr().out
    assert "-6.0206 dB" in printed and "-0.9188 dB" in printed
