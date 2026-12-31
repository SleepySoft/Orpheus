# Reproduce the four public EHC teaching presets using the native Runtime.
import argparse
from pathlib import Path
import json
import math
import struct
import sys
import wave

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from example_support import load, dynamic, GraphCompiler, checked, cmake
import yaml
from orpheus_core.server.observation import observation_targets, workbench_profile


def pcm(path):
    with wave.open(str(path)) as w:
        assert w.getsampwidth() == 2 and w.getnchannels() == 1 and w.getframerate() == 48000
        return [x[0] / 32768 for x in struct.iter_unpack("<h", w.readframes(w.getnframes()))]


def rms(samples):
    return math.sqrt(math.fsum(x * x for x in samples) / len(samples))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reuse-built", action="store_true", help="Reuse DLLs from a successful current-source dual-path run of example 19")
    parser.add_argument("--native-build", type=Path, help="Use a current-source native CMake build containing all EHC DLLs and both runners")
    args = parser.parse_args()
    reuse = args.reuse_built or args.native_build is not None
    project_file = ROOT / "examples/19_ehc_learning/project.yaml"
    env_files = yaml.safe_load(project_file.read_text(encoding="utf-8"))["environment_files"]
    offline_files = ("matched_850.yaml", "matched_3000.yaml", "disabled_850.yaml", "mismatch_850.yaml")
    names = [next(n for n, path in env_files.items() if Path(path).name == f) for f in offline_files]
    realtime_name = next(n for n, path in env_files.items() if Path(path).name == "realtime_850.yaml")
    work = ROOT / "build/ehc-learning-verification"
    native = args.native_build.resolve() if args.native_build else ROOT / "build"
    runner = native / "tests/example_series_runner.exe"
    hot_runner = native / "tests/ehc_learning_runner.exe"
    libraries = native / "components" if args.native_build else ROOT / "build/example-runs/19_ehc_learning-project/libraries"
    if not reuse:
        cmake(["cmake", "--build", ROOT / "build", "--target", "example_series_runner", "ehc_learning_runner"])
    results = []
    for idx, name in enumerate(names):
        out = work / str(idx)
        out.mkdir(parents=True, exist_ok=True)
        project, registry = load(project_file, out, environment=name)
        if idx == 0 and not reuse:
            plan, plan_path, libraries = dynamic(project, registry, out)
        else:
            plan = GraphCompiler(registry).compile(project, backend="dynamic")
            plan_path = out / "plan.json"
            plan_path.write_text(json.dumps(plan.__dict__, ensure_ascii=False, indent=2), encoding="utf-8")
        profile = yaml.safe_load((project_file.parent / env_files[name]).read_text(encoding="utf-8"))["workbench"]
        tracks = workbench_profile(plan, observation_targets(plan), profile, project.interface_bindings)["tracks"]
        assert len(tracks) >= 14 and any(t["reference"] == "rpm:out" and t["signal_type"] == "bulk" for t in tracks)
        rpm_signature = plan.node_configs["anc__reference"]["port_signatures"]["rpm"]
        assert rpm_signature["type"] == "bulk" and rpm_signature["channels"] == 1 and rpm_signature["frames"] == 1
        assert rpm_signature["semantic"] == "scalar" and rpm_signature["shape"] == [] and rpm_signature["unit"] == "rpm"
        for node, port in (("anc__reference", "frequency"), ("anc__weights", "frequency")):
            sig = plan.node_configs[node]["port_signatures"][port]
            assert (sig["semantic"], sig["shape"], sig["unit"]) == ("scalar", [], "Hz")
        for node, port in (("anc__demod", "out"), ("anc__weights", "baseband"),
                           ("anc__weights", "out"), ("anc__synth", "weight")):
            sig = plan.node_configs[node]["port_signatures"][port]
            assert (sig["logical_type"], sig["semantic"], sig["shape"]) == ("complex<f32>", "scalar", [])
            assert (sig["channels"], sig["frames"]) == (1, 2)
        for node, port in (("anc__reference", "out"), ("anc__demod", "reference"),
                           ("anc__synth", "reference"), ("disturbance_reference", "out")):
            sig = plan.node_configs[node]["port_signatures"][port]
            assert (sig["logical_type"], sig["semantic"], sig["shape"]) == ("complex<f32>", "scalar", [])
            assert (sig["channels"], sig["frames"]) == (2, 24)
        assert plan.node_configs["rpm"]["component"] == "orpheus.builtin.scalar_source"
        assert not {"pair", "split_pair"} & set(plan.node_configs)
        result = checked([runner, plan_path, libraries, "24", "12000",
                          "anc__weights", "weight_re", "anc__weights", "weight_im",
                          "anc__weights", "learning_ticks", "anc__weights", "limit_hits",
                          "mic_rms", "rms", "dry_rms", "rms"], cwd=out)
        observations = {}
        for line in result.stdout.splitlines():
            if line.startswith("RESULT 12000 "):
                _, _, node, key, value = line.split()
                observations[node + ":" + key] = float(value)
        d, e, y = [pcm(next(out.rglob(n + ".wav"))) for n in ("disturbance", "residual", "speaker")]
        assert len(d) == len(e) == len(y) == 288000
        assert not any(y[:192]), "Output is nonzero before first learning tick"
        err = max(abs(e[i] - d[i] - (.5 * y[i-36] if i >= 36 else 0)) for i in range(len(e)))
        assert err < 6e-5, "WAV does not agree with the causal acoustic loop"
        dry, residual, speaker = (rms(s[-48000:]) for s in (d, e, y))
        assert observations["anc__weights:learning_ticks"] == 1500
        if idx < 2:
            assert residual < dry * .001 and observations["anc__weights:limit_hits"] == 0
        elif idx == 2:
            assert e == d and not any(y)
        else:
            assert residual > dry * 2 and observations["anc__weights:limit_hits"] > 0
        metrics = dict(environment=name, dry_rms=dry, residual_rms=residual, speaker_rms=speaker,
                       residual_change_db=20 * math.log10(residual / dry) if residual else None,
                       closure_error_max=err, probes=observations)
        results.append(metrics)
        print(json.dumps(metrics, ensure_ascii=False))
    hot_dir = work / "hot"; hot_dir.mkdir(exist_ok=True)
    project, registry = load(project_file, hot_dir, environment=names[0])
    plan = GraphCompiler(registry).compile(project, backend="dynamic")
    plan_path = hot_dir / "plan.json"
    plan_path.write_text(json.dumps(plan.__dict__, ensure_ascii=False, indent=2), encoding="utf-8")
    print(checked([hot_runner, plan_path, libraries], cwd=hot_dir).stdout)
    realtime_dir = work / "realtime"; realtime_dir.mkdir(exist_ok=True)
    project, registry = load(project_file, realtime_dir, environment=realtime_name)
    plan = GraphCompiler(registry).compile(project, backend="dynamic")
    assert plan.node_configs["clock"]["params"]["duration_s"] == 300.0
    assert plan.node_configs["anc__weights"]["params"]["learning_enabled"] is False
    assert plan.node_configs["anc__weights"]["params"]["step_size"] == 0.002
    assert not any(cfg["component"] == "orpheus.builtin.wav_out" for cfg in plan.node_configs.values())
    for prefix in ("dry", "mic", "spk"):
        sig = plan.node_configs[prefix + "_observe_rate"]["port_signatures"]["out"]
        assert sig["sample_rate"] == 12000 and sig["frames"] == 6
        assert plan.node_configs[prefix + "_waveform"]["component"] == "orpheus.builtin.probe_waveform"
    profile = yaml.safe_load((project_file.parent / env_files[realtime_name]).read_text(encoding="utf-8"))["workbench"]
    assert len(workbench_profile(plan, observation_targets(plan), profile, project.interface_bindings)["tracks"]) >= 14
    print("Realtime preset graph and workbench profile verified (no WAV recording).")
    (work / "result.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
