"""正式教学包：独立导入、实际准备、双路径与独立数值预期。"""
import cmath
import json
import hashlib
import math
from pathlib import Path
import struct
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from run_example import run
from run_example_host import run as run_host, deployment
from validate_example_series import validate
from materialize_example_recipe import materialize

CATALOG = json.loads((ROOT / "examples/catalog.json").read_text(encoding="utf-8"))
SOFTWARE = [(s["id"], c["file"]) for s in CATALOG["series"] for c in s["cases"]
            if c["mode"] in ("offline", "observation")]


def wav(path):
    data = Path(path).read_bytes()
    assert data[:4] == b"RIFF" and data[8:12] == b"WAVE"
    position, payload, fmt = 12, None, None
    while position+8 <= len(data):
        key, size = struct.unpack_from("<4sI", data, position)
        chunk = data[position+8:position+8+size]
        if key == b"fmt ":
            fmt = struct.unpack_from("<HHIIHH", chunk)
        if key == b"data":
            payload = chunk
        position += 8 + size + size%2
    assert fmt and payload is not None
    kind, channels, rate, _, _, bits = fmt
    if kind == 3 and bits == 32:
        values = struct.unpack("<"+"f"*(len(payload)//4), payload)
    elif kind == 1 and bits == 16:
        values = [v/32768 for v in struct.unpack("<"+"h"*(len(payload)//2), payload)]
    else:
        raise AssertionError(f"不支持的 WAV：{fmt}")
    return channels, rate, values


def probes(report, key, node="observe"):
    return [(int(words[1]),float(words[4])) for line in report["observations"]
            if (words:=line.split())[2:4] == [node,key]]


def test_series_are_self_contained_and_generate():
    series_ids = [series["id"] for series in CATALOG["series"]]
    assert len(series_ids) == len(set(series_ids))
    assert series_ids == sorted(series_ids)
    assert {"01_music_player", "12_platform_deployment", "16_stereo_clarity", "17_stereo_clarity_pro"} <= set(series_ids)
    assert all((ROOT / "examples" / name / "project.yaml").is_file() for name in series_ids)
    assert not list((ROOT / "examples").glob("*.yaml"))
    report = validate(generate=True)
    assert not report["failures"]
    assert len(report["cases"]) == sum(len(s["cases"]) for s in CATALOG["series"])
    assert len(report["builtin_components"]) >= 113
    assert "orpheus.builtin.same_tick_mux" in report["builtin_components"]
    assert "orpheus.builtin.linked_dynamics" in report["builtin_components"]
    speaker = next(s for s in CATALOG["series"] if s["id"] == "04_speaker_management")
    modes = {c["file"]: c["mode"] for c in speaker["cases"]}
    assert modes["recipe_crossover_lr4.yaml"] == "offline"
    assert modes["recipe_linked_dynamics.yaml"] == "offline"
    assert modes["recipe_measurement.yaml"] == "device"


def test_archived_sources_are_preserved():
    archive_path = ROOT/"examples/recycled/legacy-2026-12/archive.json"
    if not archive_path.is_file():
        pytest.skip("historical archive is not part of this distribution")
    archive=json.loads(archive_path.read_text(encoding="utf-8"))
    assert len(archive["files"])==53
    for item in archive["files"]:
        assert hashlib.sha256((ROOT/item["archived"]).read_bytes()).hexdigest()==item["sha256"]


def test_materialized_recipe_preserves_local_components_and_assets(tmp_path):
    from orpheus_core.compiler import GraphCompiler
    from orpheus_core.project import ProjectLoader
    from orpheus_core.registry import Registry
    from orpheus_core.subgraph import flatten_project
    output=materialize("01_music_player/recipe_offline.yaml",tmp_path/"播放器对照")
    assert (output/"assets/music.wav").is_file()
    registry=Registry([ROOT/"components"]);registry.scan()
    project=ProjectLoader(registry).load(output/"project.yaml")
    assert project.graph.nodes["output"].component=="orpheus.builtin.wav_out"
    assert project.registry.get("example.s01.tone").root_dir.is_relative_to(output)
    flat=flatten_project(project,project.registry)
    for backend in ("dynamic","generated"):
        GraphCompiler(project.registry).compile(flat,backend=backend)
    with pytest.raises(FileExistsError):
        materialize("01_music_player/recipe_offline.yaml",output)


@pytest.mark.parametrize("family,filename", SOFTWARE, ids=[f+"/"+p for f,p in SOFTWARE])
def test_software_examples_have_real_dual_path_results(family, filename):
    # 初次及跨块行为必须真实准备、执行，不能只用编译通过代替。
    number = int(family[:2])
    blocks = 4
    if filename in ("project.yaml", "recipe_offline.yaml", "recipe_roundtrip.yaml"):
        blocks = 2250 if number in (3,8) else 4000 if number == 10 else 750
    if filename in ("recipe_mix.yaml", "recipe_arrival.yaml", "recipe_split_join.yaml", "recipe_selector.yaml"):
        blocks = 8
    if filename=="recipe_lcm.yaml":
        blocks=120
    if number==16 and filename=="recipe_offline.yaml":
        blocks=751
    if number==7 and filename=="recipe_roundtrip.yaml":
        blocks=751
    if number==6 and filename=="project.yaml":
        blocks=1500
    if number == 4 and filename in ("recipe_crossover_lr4.yaml", "recipe_linked_dynamics.yaml"):
        blocks = 32 if filename == "recipe_crossover_lr4.yaml" else 750
    report, directory = run(f"{family}/{filename}",blocks=blocks)
    for name in report["files"]:
        channels,rate,values=wav(directory/name)
        assert values and all(math.isfinite(v) for v in values)
        assert channels>0 and rate>0
    if number==20 and filename=="project.yaml":
        channels, rate, dry = wav(directory/"disturbance.wav")
        _, _, residual = wav(directory/"residual.wav")
        _, _, speaker = wav(directory/"speaker.wav")
        assert (channels, rate, len(dry)) == (2, 2000, blocks*2)
        assert len(residual) == len(speaker) == len(dry)
        assert not any(speaker[:4])
        tail = slice(blocks, blocks*2)
        assert sum(x*x for x in residual[tail]) < .65**2 * sum(x*x for x in dry[tail])
        assert probes(report,"updates","anc__weights")[-1][1] > 0
        assert probes(report,"limit_hits","anc__weights")[-1][1] == 0
    if number==4 and filename=="project.yaml":
        channels,rate,values=wav(directory/"result.wav")
        assert (channels,rate,len(values))==(4,48000,750*128*4)
        for channel,index,gain in [(0,128,1),(1,256,1),(2,176,.5),(3,304,.5)]:
            nonzero=[(i,values[i*4+channel]) for i in range(len(values)//4) if abs(values[i*4+channel])>1e-7]
            assert len(nonzero)==1 and nonzero[0][0]==index
            assert nonzero[0][1]==pytest.approx(.5*gain*10**(-6/20),abs=1/32768)
    if number == 4 and filename == "recipe_crossover_lr4.yaml":
        channels, rate, values = wav(directory / "crossover_lr4.wav")
        assert (channels, rate, len(values)) == (4, 48000, blocks * 128 * 4)
        # 独立于设计器，从实际 PCM16 脉冲恢复复频响。左、右标记各为半幅。
        for side, start in enumerate((128, 256)):
            low, high = values[side::4], values[side + 2::4]
            assert not any(low[:start]) and not any(high[:start])
            assert low[start] != 0 and high[start] != 0

            def response(samples, hz):
                return 2 * sum(x * cmath.exp(-2j * math.pi * hz * n / rate)
                               for n, x in enumerate(samples[start:]))

            def db(value):
                return 20 * math.log10(abs(value))

            lo, hi = response(low, 2000), response(high, 2000)
            assert abs(cmath.phase(lo / hi)) < 0.02
            assert db(lo / (lo + hi)) == pytest.approx(-6.0206, abs=0.10)
            assert db(hi / (lo + hi)) == pytest.approx(-6.0206, abs=0.10)
            assert db(response(low, 1000) + response(high, 1000)) == pytest.approx(-3, abs=0.10)
            assert abs(response(low, 200)) > 20 * abs(response(high, 200))
            assert abs(response(high, 8000)) > 20 * abs(response(low, 8000))
    if number == 4 and filename == "recipe_linked_dynamics.yaml":
        channels, rate, values = wav(directory / "linked_dynamics.wav")
        assert (channels, rate, len(values)) == (2, 48000, blocks * 128 * 2)
        original = wav(ROOT / "examples" / family / "assets/music.wav")[2]
        assert not any(values[:48 * channels])
        ceiling = 10 ** (-18 / 20)
        assert max(map(abs, values)) == pytest.approx(ceiling, abs=2 / 32768)
        peak = probes(report, "peak_reduction_db", "dynamics")
        total = probes(report, "gain_reduction_db", "dynamics")
        # example_series_runner 只采首、中、末块；最大峰在其它位置，另从 PCM 校验。
        observed = [1, blocks // 2 + 1, blocks]
        assert [n for n, _ in peak] == [n for n, _ in total] == observed
        assert max(value for _, value in peak) > 0
        delay = 48 * channels
        index = max(range(len(values) - delay), key=lambda i: abs(original[i]))
        assert abs(original[index]) > ceiling * 10 ** (5 / 20)
        assert abs(values[index + delay]) <= ceiling + 1 / 32768
        assert all(t >= p >= 0 for (_, t), (_, p) in zip(total, peak))
        # 延迟对齐后，联动增益应保持每帧左右比例。用叉积避免近零声道相除。
        for n in range(0, len(values) - 48 * channels, channels):
            source_left, source_right = original[n:n + channels]
            start = n + 48 * channels
            left, right = values[start:start + channels]
            error = abs(source_left * right - source_right * left)
            assert error <= (abs(source_left) + abs(source_right)) / 32768 + 1e-6
    if number==3 and filename=="project.yaml":
        output=wav(directory/"result.wav")[2]
        original=wav(ROOT/"examples"/family/"assets/levels.wav")[2]
        def rms(values):
            return math.sqrt(sum(v*v for v in values)/len(values))
        assert all(v==0 for v in output[2*96000:3*96000])
        for second in (0,1):
            section=slice(second*96000,(second+1)*96000)
            assert abs(rms(output[section])-.1)<abs(rms(original[section])-.1)
    if number==5 and filename=="project.yaml":
        assert len(wav(directory/"result.wav")[2])==blocks*128*2
    if number==5 and filename=="recipe_arrival.yaml":
        assert len(wav(directory/"arrival.wav")[2])==blocks*128*2*2
    if number==5 and filename=="recipe_mix.yaml":
        output=wav(directory/"mix.wav")[2]
        original=wav(ROOT/"examples"/family/"assets/music.wav")[2]
        assert len(output)==blocks*128*2
        assert max(abs(x-.75*y) for x,y in zip(output,original))<1/32768+1e-6
    if number==6 and filename=="project.yaml":
        assert probes(report,"progress","source")[-1][1]>.99
        assert probes(report,"current_freq","source")[-1][1]>15000
    if number==16 and filename=="recipe_offline.yaml":
        blocks=751
    if number==7 and filename=="recipe_roundtrip.yaml":
        output=wav(directory/"result.wav")[2]
        original=wav(ROOT/"examples"/family/"assets/roundtrip.wav")[2][::2]
        assert len(output)==blocks*128
        assert max(abs(v) for v in output[:128])==0
        # 文件边界还包含 PCM16 的截断量化；FFT 本身的 f32 基线另有组件一致性测试。
        assert max(abs(x-y) for x,y in zip(output[128:],original[:-128]))<4e-5
    if number==8 and filename=="project.yaml":
        erle=probes(report,"erle_db","model__learn")
        assert erle[-1][1]>erle[0][1]+20
    if number==8 and filename=="recipe_nlms_frozen.yaml":
        assert all(value==0 for value in wav(directory/"frozen.wav")[2])
    if number==9 and filename=="project.yaml":
        output=wav(directory/"result.wav")[2]
        assert len(output)==blocks*128
        original=wav(ROOT/"examples"/family/"assets/music.wav")[2][::2]
        alpha=math.exp(-1/(48000*.02))
        # 逐样本独立公式同时检查块边界 127→128 没有重新起坡。
        for frame in (20,127,128,129,1000):
            assert output[frame]==pytest.approx(original[frame]*.25*(1-alpha**(frame+1)),abs=1/32768+1e-6)
    if number==10 and filename=="project.yaml":
        output=wav(directory/"reblocked.wav")[2]
        original=wav(ROOT/"examples"/family/"assets/markers.wav")[2]
        assert len(output)==len(original)==4000*24*2
        expected=[math.trunc(y*32767)/32768 for y in original]
        assert output==expected
    if number==10 and filename in ("recipe_resample.yaml","recipe_integer.yaml"):
        path=directory/("resampled.wav" if filename=="recipe_resample.yaml" else "integer.wav")
        channels,rate,values=wav(path)
        assert (channels,rate,len(values))==(2,16000,blocks*128*2)
        assert (len(values)/channels)/rate==blocks*384/48000
    if filename=="recipe_lcm.yaml":
        assert len(wav(directory/"merged.wav")[2])==120*8
    expected={
        "recipe_band_energy.yaml":(14.14973348,14.14973348,14.14973348),
        "recipe_weights.yaml":(.1,1,3),
        "recipe_array_layout.yaml":(10,30,60),
        "recipe_formula.yaml":(6,6,6),
        "recipe_lookup.yaml":(.5,.5,.5),
        "recipe_ratio.yaml":(.5,.5,.5),
        "recipe_energy.yaml":(16,16,16),
    }
    if filename in expected:
        first,last,total=expected[filename]
        assert probes(report,"first")[0][1]==pytest.approx(first,abs=3e-5)
        assert probes(report,"last")[0][1]==pytest.approx(last,abs=3e-5)
        assert probes(report,"sum")[0][1]==pytest.approx(total,abs=3e-5)
        assert probes(report,"calls")[-1][1]==blocks
    if filename=="recipe_delta.yaml":
        assert probes(report,"sum")[0][1]==2
        assert probes(report,"last")[0][1]==0
    if filename=="recipe_trapezoid.yaml":
        assert probes(report,"sum")[0][1]==pytest.approx(1.4375)
        assert probes(report,"last")[0][1]==pytest.approx(.5625)
    if filename=="recipe_history.yaml":
        assert probes(report,"sum")[0][1]==0
        assert probes(report,"sum")[-1][1]==pytest.approx(5.25)
    if filename=="recipe_slew.yaml":
        assert probes(report,"sum")[0][1]==pytest.approx(.1)
        assert probes(report,"sum")[-1][1]==pytest.approx(.4)


@pytest.mark.parametrize("buffer_source",[False,True])
def test_host_examples_submit_read_and_bridge_statistics(buffer_source):
    assert "通过" in run_host(buffer_source).stdout


def test_deployment_parameter_bulk_and_probe_roundtrip():
    assert "通过" in deployment().stdout



@pytest.mark.parametrize("series_id", ["16_stereo_clarity", "17_stereo_clarity_pro"])
def test_handwritten_stereo_catalog_survives_guide_regeneration(tmp_path, monkeypatch, series_id):
    import build_example_series as builder
    import shutil
    shutil.copytree(ROOT / "examples" / series_id, tmp_path / series_id)
    shutil.copy2(ROOT / "examples/catalog.json", tmp_path / "catalog.json")
    model = next((tmp_path / series_id / "components").rglob("component.yaml"))
    original = model.read_bytes()
    monkeypatch.setattr(builder, "EXAMPLES", tmp_path)
    monkeypatch.setattr(builder, "FAMILIES", [])
    monkeypatch.setattr(builder, "CASES", [])
    builder.write_guides()
    regenerated = json.loads((tmp_path / "catalog.json").read_text(encoding="utf-8"))
    assert regenerated["series"] == [series for series in CATALOG["series"] if series["id"] == series_id]
    assert f"{series_id}/README.md" in (tmp_path / "README.md").read_text(encoding="utf-8")
    assert model.read_bytes() == original
