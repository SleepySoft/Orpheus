"""Objective, offline-only acceptance for Stereo Clarity using the actual native host.

No playback device access, SciPy dependency or subjective listening claims. Run from
the repository's venv. All generated plans/WAVs/results stay in a fresh build folder.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import wave

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
MODEL = Path(__file__).resolve().parents[1]
RATE = 48000
EPS = 1e-12


def db(value):
    return float(20 * math.log10(max(float(value), EPS)))


def rms(x):
    return float(np.sqrt(np.mean(np.square(x, dtype=np.float64))))


def pcm(path, x):
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = np.rint(np.clip(x, -1, 32767 / 32768) * 32768).astype("<i2")
    with wave.open(str(path), "wb") as f:
        f.setnchannels(2)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes(raw.tobytes())
    return raw.astype(np.float64) / 32768


def read_pcm(path):
    with wave.open(str(path), "rb") as f:
        if f.getnchannels() != 2 or f.getframerate() != RATE or f.getsampwidth() != 2:
            raise RuntimeError("expected stereo 48 kHz PCM16")
        values = np.frombuffer(f.readframes(f.getnframes()), dtype="<i2").reshape(-1, 2)
    saturated = int(np.count_nonzero((values == 32767) | (values == -32768)))
    return values.astype(np.float64) / 32768, saturated


def synthetic():
    chunks = []
    segments = {}
    pos = 0

    def add(name, x):
        nonlocal pos
        segments[name] = (pos, pos + len(x))
        chunks.append(x)
        pos += len(x)

    def silence(seconds=0.12):
        return np.zeros((int(seconds * RATE), 2), dtype=np.float64)

    def tone(frequency, amplitude, side=False, seconds=0.5, phase=0):
        t = np.arange(int(seconds * RATE)) / RATE
        mono = amplitude * np.sin(2 * np.pi * frequency * t + phase)
        fade = np.linspace(0, 1, int(0.02 * RATE))
        mono[: len(fade)] *= fade
        mono[-len(fade):] *= fade[::-1]
        return np.column_stack((mono, -mono if side else mono))

    add("opening_silence", silence(0.2))
    impulse = silence(0.4)
    impulse[int(0.1 * RATE), :] = 0.25
    add("impulse", impulse)
    for f in (80, 250, 1000, 4000, 8000):
        add(f"center_{f}", tone(f, 0.13))
        add(f"pause_center_{f}", silence())
        add(f"side_{f}", tone(f, 0.13, side=True))
        add(f"pause_side_{f}", silence())
    t = np.arange(RATE // 2) / RATE
    mid = 0.12 * np.sin(2 * np.pi * 500 * t)
    side = 0.09 * np.sin(2 * np.pi * 3000 * t)
    add("mixed", np.column_stack((mid + side, mid - side)))
    add("pause_before_stress", silence(0.2))
    add("peak_center", tone(8000, 0.98, phase=np.pi / 2))
    add("pause_peak", silence(0.2))
    add("peak_side", tone(8000, 0.98, side=True, phase=np.pi / 2))
    add("closing_silence", silence(0.3))
    return np.concatenate(chunks), segments


def mid_side(stereo):
    return (stereo[:, 0] + stereo[:, 1]) / 2, (stereo[:, 0] - stereo[:, 1]) / 2


def amplitude(x, frequency):
    t = np.arange(len(x)) / RATE
    return float(abs(2 * np.mean(x * np.exp(-2j * np.pi * frequency * t))))


def safe_relative(root, relative):
    p = Path(relative)
    if p.is_absolute():
        raise ValueError(f"refusing absolute audio path: {relative}")
    result = (root / p).resolve()
    if root.resolve() not in result.parents:
        raise ValueError(f"refusing audio path outside isolated run: {relative}")
    return result


def run(cmd, cwd, log, env=None):
    result = subprocess.run([str(x) for x in cmd], cwd=cwd, capture_output=True,
                            text=True, encoding="utf-8", errors="replace", timeout=120, env=env)
    log.write_text(result.stdout + "\n" + result.stderr, encoding="utf-8")
    if result.returncode:
        raise RuntimeError(f"command failed ({result.returncode}): {result.stderr}; log={log}")
    return result


def measure(dry, wet, segments, saturated):
    frames = min(len(dry), len(wet))
    dry, wet = dry[:frames], wet[:frames]
    if frames < segments["peak_side"][1]:
        raise RuntimeError("output ended before stress segments")
    tone_stop = segments["mixed"][1]
    dry_rms = rms(dry[:tone_stop])
    wet_rms = rms(wet[:tone_stop])
    rms_match = dry_rms / max(wet_rms, EPS)
    result = {
        "sample_rate_hz": RATE,
        "compared_frames": frames,
        "output_peak_dbfs": db(np.max(np.abs(wet))),
        "pcm16_saturated_samples": saturated,
        "output_samples_finite": bool(np.all(np.isfinite(wet))),
        "finite_observation": "PCM16 endpoint only; cannot diagnose internal NaN before conversion",
        "normal_rms_dry_dbfs": db(dry_rms),
        "normal_rms_wet_dbfs": db(wet_rms),
        "rms_match_wet_adjust_db": db(rms_match),
        "rms_match_note": "RMS proxy, not integrated perceptual loudness or listening satisfaction",
        "tones": {},
    }

    def region(x, name, steady=True):
        a, b = segments[name]
        if steady:
            a += int(0.2 * RATE)
            b = a + int(0.2 * RATE)
        return x[a:b]

    for f in (80, 250, 1000, 4000, 8000):
        dmc, _ = mid_side(region(dry, f"center_{f}"))
        wmc, wsc = mid_side(region(wet, f"center_{f}"))
        _, dss = mid_side(region(dry, f"side_{f}"))
        wms, wss = mid_side(region(wet, f"side_{f}"))
        gm = db(amplitude(wmc, f) / max(amplitude(dmc, f), EPS))
        gs = db(amplitude(wss, f) / max(amplitude(dss, f), EPS))
        result["tones"][str(f)] = {
            "center_gain_db": gm,
            "side_gain_db": gs,
            "side_relative_center_db": gs - gm,
            "center_gain_rms_matched_db": gm + db(rms_match),
            "side_gain_rms_matched_db": gs + db(rms_match),
            "center_leak_to_side_db": db(rms(wsc) / max(rms(wmc), EPS)),
            "side_leak_to_mono_db": db(rms(wms) / max(rms(wss), EPS)),
        }
    dry_mid, dry_side = mid_side(region(dry, "mixed"))
    wet_mid, wet_side = mid_side(region(wet, "mixed"))
    result["mixed"] = {
        "dry_side_to_mid_db": db(rms(dry_side) / max(rms(dry_mid), EPS)),
        "wet_side_to_mid_db": db(rms(wet_side) / max(rms(wet_mid), EPS)),
        "mono_500_gain_db": db(amplitude(wet_mid, 500) / max(amplitude(dry_mid, 500), EPS)),
        "mono_leak_3000_db": db(amplitude(wet_mid, 3000) / max(amplitude(wet_side, 3000), EPS)),
        "dry_lr_correlation": float(np.corrcoef(region(dry, "mixed").T)[0, 1]),
        "wet_lr_correlation": float(np.corrcoef(region(wet, "mixed").T)[0, 1]),
    }
    for name in ("peak_center", "peak_side"):
        d = region(dry, name, False)
        w = region(wet, name, False)
        result[name] = {"dry_peak_dbfs": db(np.max(np.abs(d))), "wet_peak_dbfs": db(np.max(np.abs(w))),
                        "wet_rms_dbfs": db(rms(w))}
    a, b = segments["impulse"]
    source_impulse = a + int(0.1 * RATE)
    curve = np.max(np.abs(wet[a:b]), axis=1)
    onset = np.flatnonzero(curve > 2 / 32768)
    result["impulse"] = {
        "source_frame": source_impulse,
        "onset_delay_frames": int(a + onset[0] - source_impulse) if len(onset) else None,
        "peak_shift_frames": int(a + np.argmax(curve) - source_impulse),
        "onset_threshold_pcm16_lsb": 2,
        "peak_dbfs": db(np.max(curve)),
        "observation": "output onset/peak shift includes filter phase; not hardware end-to-end latency",
    }
    delay = result["impulse"]["onset_delay_frames"]
    if delay is not None and 0 <= delay < frames:
        n = min(tone_stop, frames-delay)
        d, w = dry[:n], wet[delay:delay+n]
        gain = float(np.sum(d*w)/max(float(np.sum(d*d)), EPS))
        residual = w-d*gain
        result["delay_aligned_normal_reference"] = {
            "best_fit_gain_db": db(abs(gain)),
            "residual_relative_rms_db": db(rms(residual)/max(rms(w), EPS)),
            "peak_residual_pcm16_lsb": float(np.max(np.abs(residual))*32768),
            "note": "Useful for dry A/B control: common pretrim+lookahead makes unaligned identity inappropriate",
        }
    result["dry_wet_max_difference_lsb"] = float(np.max(np.abs(wet-dry))*32768)
    result["basic_pass"] = bool(wet_rms > 1e-5 and saturated == 0 and np.all(np.isfinite(wet))
        and all(t["center_leak_to_side_db"] < -60 and t["side_leak_to_mono_db"] < -60
                for t in result["tones"].values()))
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--recipe", type=Path, default=MODEL / "recipe_offline.yaml")
    parser.add_argument("--package", type=Path, help="optional native ORPHTUNE/ORPHDUMP cold-start preset")
    parser.add_argument("--output-dir", type=Path, help="new exclusive result directory")
    args = parser.parse_args()
    recipe = args.recipe.resolve()
    if args.output_dir:
        work = args.output_dir.resolve()
        work.mkdir(parents=True)
    else:
        work = Path(tempfile.mkdtemp(prefix="stereo-clarity-validation-", dir=ROOT / "build"))
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT / "orpheus_core") + os.pathsep + env.get("PYTHONPATH", "")
    host = ROOT / "build" / ("orpheus_runtime.exe" if os.name == "nt" else "orpheus_runtime")
    plan = work / "host.plan.json"
    run([sys.executable, "-m", "orpheus_core.cli", "tuning-inspect", recipe, "--host-plan-output", plan],
        ROOT, work / "compile.log", env)
    compiled = json.loads(plan.read_text(encoding="utf-8"))
    nodes = compiled["node_configs"].values()
    sources = [x for x in nodes if x["component"] == "orpheus.builtin.wav_in"]
    sinks = [x for x in nodes if x["component"] == "orpheus.builtin.wav_out"]
    if len(sources) != 1 or len(sinks) != 1:
        raise RuntimeError("offline recipe must have exactly one WAV source and sink")
    source = safe_relative(work, sources[0]["params"]["file_path"])
    sink = safe_relative(work, sinks[0]["params"]["file_path"])
    sink.parent.mkdir(parents=True, exist_ok=True)
    signal, segments = synthetic()
    dry = pcm(source, signal)
    command = [host, plan, ROOT / "build/components"]
    if args.package:
        command += ["--load-tuning", args.package.resolve()]
    run(command, work, work / "runtime.log")
    wet, saturated = read_pcm(sink)
    metrics = measure(dry, wet, segments, saturated)
    metrics["input_frames"] = len(dry)
    metrics["output_frames"] = len(wet)
    metrics["input_sha256"] = hashlib.sha256(source.read_bytes()).hexdigest()
    metrics["output_sha256"] = hashlib.sha256(sink.read_bytes()).hexdigest()
    metrics["recipe"] = str(recipe)
    metrics["package"] = str(args.package.resolve()) if args.package else None
    metrics["result_dir"] = str(work)
    (work / "metrics.json").write_text(json.dumps(metrics, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(metrics, indent=2, ensure_ascii=False))
    if not metrics["basic_pass"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
