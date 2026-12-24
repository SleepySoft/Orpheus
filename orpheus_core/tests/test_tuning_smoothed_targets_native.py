"""Native regression: persisted target is distinct from a smoothed current-value read."""
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys

import pytest

from orpheus_core.tuning_dump import decode_runtime_dump
from orpheus_core.tuning_package import encode_binary, parse_package

ROOT = Path(__file__).resolve().parents[2]
PROJECT = ROOT / "examples/16_stereo_clarity/recipe_offline.yaml"


def run(args, cwd, *, success=True):
    result = subprocess.run(
        [str(a) for a in args], cwd=cwd, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=90,
    )
    assert (result.returncode == 0) == success, result.stdout + "\n" + result.stderr
    return result


def workdir(path):
    path.mkdir()
    (path / "assets").mkdir()
    (path / "outputs").mkdir()
    shutil.copy2(PROJECT.parent / "assets/test_stereo.wav", path / "assets/test_stereo.wav")
    return path


def f32bits(value):
    return struct.pack("<f", value)


def test_stereo_clarity_target_roundtrip_does_not_fake_effective_readback(tmp_path):
    host = ROOT / "build" / ("orpheus_runtime.exe" if os.name == "nt" else "orpheus_runtime")
    components = ROOT / "build/components"
    if not host.is_file() or not components.is_dir():
        pytest.skip("native host and component libraries not built")
    plan_path = tmp_path / "stereo.plan.json"
    run([sys.executable, "-m", "orpheus_core.cli", "tuning-inspect", PROJECT,
         "--host-plan-output", plan_path], ROOT)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    manifest = plan["tuning_binding"]
    wanted = {
        "mud": (-2.5, -1.8),     # midrange
        "air": (1.234567, 0.6),  # treble: not exactly representable after pow/log roundtrip
        "side_low": (-3.125, -4.0),  # bass
        "side_high": (3.2, 2.0),    # treble
    }
    targets = {
        row["instance_path"][-1]: row
        for row in manifest["slots"]
        if row["host_candidate"] and row["slot"] == "gain_db"
        and row["instance_path"][-1] in wanted
    }
    assert set(targets) == set(wanted)
    fc = next(row for row in manifest["slots"]
              if row["slot"] == "fc" and row["instance_path"][-1] == "air")
    assert not fc["host_candidate"]  # actual setter only accepts gain_db after prepare
    linear = next(row for row in manifest["slots"]
                  if row["slot"] == "gain_linear" and row["instance_path"][-1] == "headroom")
    assert not linear["host_candidate"]
    assert linear["replay_when"] == {"gain_mode": 1}
    entries = []
    for name, (target, _) in wanted.items():
        row = targets[name]
        assert row["dtype"] == "f32" and row["shape"] == []
        entries.append({"instance_path": row["instance_path"], "slot": "gain_db",
                        "dtype": "f32", "shape": [], "value": target})

    def write_package(path, values):
        package = parse_package({
            "version": 1, "compatibility": manifest["compatibility"],
            "groups": [{"id": "smooth", "name": "Smoothed targets",
                        "metadata": {"fixture": "StereoClarity"}, "entries": values}],
        })
        path.write_bytes(encode_binary(package))

    def check_dump(path):
        snapshot = decode_runtime_dump(path.read_bytes(), plan)
        group = snapshot.groups[0]
        assert group.metadata["scalar_semantics"] == "target_when_persistent"
        assert group.metadata["target_reads"] >= len(wanted)
        assert group.metadata["nonreplayable"] > 0
        actual = {(entry.instance_path, entry.slot): entry for entry in group.entries}
        assert (tuple(fc["instance_path"]), "fc") not in actual
        assert (tuple(linear["instance_path"]), "gain_linear") not in actual
        for name, (target, _) in wanted.items():
            entry = actual[(tuple(targets[name]["instance_path"]), "gain_db")]
            assert f32bits(entry.value) == f32bits(target), name

    package = tmp_path / "smooth.ophtune"
    write_package(package, entries)
    prefix = [host, plan_path, components]
    first = tmp_path / "first.opdump"
    loaded = workdir(tmp_path / "loaded")
    # Native read_id must retain the old effective value until actual audio processing.
    air = targets["air"]
    result = run(prefix + ["--load-tuning", package, "--dump-tuning", first,
                           "--dump-category", "all", "--rr", air["data_id"]], loaded)
    assert "target_readbacks=4" in result.stderr
    fields = next(line.split() for line in result.stdout.splitlines()
                  if line.startswith("RVALUE "))
    assert int(fields[1], 0) == air["data_id"]
    assert math.isclose(float(fields[2]), wanted["air"][1], abs_tol=2e-5)
    assert not math.isclose(float(fields[2]), wanted["air"][0], abs_tol=1e-3)
    # Native cold readback did not run any frame.
    out = loaded / "outputs/stereo_clarity.wav"
    assert not out.exists() or out.stat().st_size <= 44
    check_dump(first)
    for name in ("mud", "side_low", "side_high"):
        target, initial = wanted[name]
        row = targets[name]
        rr = run(prefix + ["--load-tuning", package, "--rr", row["data_id"]],
                 workdir(tmp_path / ("current-" + name)))
        line = next(x.split() for x in rr.stdout.splitlines() if x.startswith("RVALUE "))
        assert math.isclose(float(line[2]), initial, abs_tol=2e-5), name
        assert not math.isclose(float(line[2]), target, abs_tol=1e-3), name

    second = tmp_path / "second.opdump"
    reloaded = workdir(tmp_path / "reloaded")
    run(prefix + ["--load-tuning", first, "--dump-tuning", second,
                  "--dump-category", "all", "--rr", air["data_id"]], reloaded)
    check_dump(second)
    assert first.read_bytes() == second.read_bytes()

    # Both portable input and immutable dump reproduce the same delayed smoothing DSP output.
    a = workdir(tmp_path / "audio-a")
    b = workdir(tmp_path / "audio-b")
    post = tmp_path / "post.opdump"
    run(prefix + ["--load-tuning", package, "--snapshot-end", post, "--dump-category", "all"], a)
    check_dump(post)
    run(prefix + ["--load-tuning", first], b)
    output = "outputs/stereo_clarity.wav"
    assert (a / output).stat().st_size > 44
    assert (a / output).read_bytes() == (b / output).read_bytes()

    # Invalid native-range target still fails before publication; no tolerance bypass.
    bad = tmp_path / "bad.ophtune"
    invalid_entries = [dict(entry) for entry in entries]
    invalid_entries[1]["value"] = 13.0
    write_package(bad, invalid_entries)
    never = tmp_path / "never.opdump"
    invalid = workdir(tmp_path / "bad")
    run(prefix + ["--load-tuning", bad, "--dump-tuning", never], invalid, success=False)
    assert not never.exists()
    assert not (invalid / output).exists() or (invalid / output).stat().st_size <= 44

    # A stale or overbroad binding must independently fail at actual runtime discovery.
    fc["host_candidate"] = True
    stale_plan = tmp_path / "stale.plan.json"
    stale_plan.write_text(json.dumps(plan), encoding="utf-8")
    forbidden = tmp_path / "restart-required.ophtune"
    write_package(forbidden, [{"instance_path": fc["instance_path"], "slot": "fc",
                               "dtype": "f32", "shape": [], "value": 5000.0}])
    fail = run([host, stale_plan, components, "--load-tuning", forbidden],
               workdir(tmp_path / "forbidden"), success=False)
    assert "write failed core__air/fc" not in fail.stderr  # excluded before dispatch
    assert "TUNING startup failed" in fail.stderr


    # The actual registered flags independently reject a stale binding for inactive gain_mode 0.
    linear["host_candidate"] = True
    inactive_plan = tmp_path / "inactive.plan.json"
    inactive_plan.write_text(json.dumps(plan), encoding="utf-8")
    inactive = tmp_path / "inactive.ophtune"
    write_package(inactive, [{"instance_path": linear["instance_path"], "slot": "gain_linear",
                              "dtype": "f32", "shape": [], "value": 0.7}])
    fail = run([host, inactive_plan, components, "--load-tuning", inactive],
               workdir(tmp_path / "inactive"), success=False)
    assert "write failed core__headroom/gain_linear" not in fail.stderr
    assert "TUNING startup failed" in fail.stderr


@pytest.mark.parametrize("mode,slot_name,value,shape", [
    (1, "gain_linear", 0.75321, []),
    (2, "gains", [0.61, 0.73], [2]),
])
def test_gain_modes_only_admit_prepared_active_slots(tmp_path, mode, slot_name, value, shape):
    """Use an isolated copy of the real StereoClarity model with a different prepared gain mode."""
    import yaml
    host = ROOT / "build" / ("orpheus_runtime.exe" if os.name == "nt" else "orpheus_runtime")
    components = ROOT / "build/components"
    if not host.is_file() or not components.is_dir():
        pytest.skip("native host and component libraries not built")
    model = workdir(tmp_path / "model")
    shutil.copy2(PROJECT, model / PROJECT.name)
    shutil.copytree(PROJECT.parent / "components", model / "components")
    comp = model / "components/stereo_core/component.yaml"
    doc = yaml.safe_load(comp.read_text(encoding="utf-8"))
    node = next(n for n in doc["graph"]["nodes"] if n["id"] == "headroom")
    node["params"]["gain_mode"] = mode
    comp.write_text(yaml.safe_dump(doc, allow_unicode=True, sort_keys=False), encoding="utf-8")
    model_file = model / PROJECT.name
    plan_path = tmp_path / "mode.plan.json"
    run([sys.executable, "-m", "orpheus_core.cli", "tuning-inspect", model_file,
         "--host-plan-output", plan_path], ROOT)
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    manifest = plan["tuning_binding"]
    rows = {row["slot"]: row for row in manifest["slots"]
            if row["instance_path"][-1] == "headroom"}
    assert not rows["gain_db"]["host_candidate"]
    assert rows["gain_linear"]["host_candidate"] == (mode == 1)
    chosen = rows[slot_name]
    assert chosen["host_candidate"] and chosen["shape"] == shape
    package = tmp_path / "mode.ophtune"
    package.write_bytes(encode_binary(parse_package({
        "version": 1, "compatibility": manifest["compatibility"],
        "groups": [{"id": "mode", "name": "mode target", "metadata": {},
                    "entries": [{"instance_path": chosen["instance_path"], "slot": slot_name,
                                 "dtype": "f32", "shape": shape, "value": value}]}],
    })))
    first = tmp_path / "mode.opdump"
    second = tmp_path / "mode-roundtrip.opdump"
    run([host, plan_path, components, "--load-tuning", package,
         "--dump-tuning", first, "--dump-category", "all"], model)
    snapshot = decode_runtime_dump(first.read_bytes(), plan)
    found = {e.slot: e for e in snapshot.groups[0].entries
             if e.instance_path == tuple(chosen["instance_path"])}
    assert set(found) == {slot_name}
    actual = found[slot_name].value
    if shape:
        assert [f32bits(x) for x in actual] == [f32bits(x) for x in value]
    else:
        assert f32bits(actual) == f32bits(value)
    run([host, plan_path, components, "--load-tuning", first,
         "--dump-tuning", second, "--dump-category", "all"], workdir(tmp_path / "mode-reload"))
    assert first.read_bytes() == second.read_bytes()

    # Existing normal Data ID read remains available for inactive settings.
    read = run([host, plan_path, components, "--rr", rows["gain_db"]["data_id"]],
               workdir(tmp_path / "ordinary-read"))
    assert "RVALUE " in read.stdout
