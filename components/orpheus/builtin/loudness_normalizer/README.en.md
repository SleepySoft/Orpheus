# RMS loudness leveling

Component ID: `orpheus.builtin.loudness_normalizer`.

## Overview

RMS program-level auto leveling (not standard LUFS): slowly raises quiet material, quickly lowers loud material, with silence gate and gain limits

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |
| `target_db_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `min_gain_db_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `max_gain_db_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `gate_db_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `detector_attack_ms_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `detector_release_ms_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `gain_attack_ms_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `gain_release_ms_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `target_db` | Target RMS level / float | -20.0 | unit dBFS; range [-36.0, -6.0] | Smoothed update per implementation |
| `min_gain_db` | Max attenuation / float. Minimum applicable gain; negative means attenuation | -12.0 | unit dB; range [-36.0, 0.0] | Smoothed update per implementation |
| `max_gain_db` | Max boost / float | 12.0 | unit dB; range [0.0, 24.0] | Smoothed update per implementation |
| `gate_db` | Silence gate / float. Below this input level the current gain is held, avoiding noise floor amplification | -55.0 | unit dBFS; range [-96.0, -24.0] | Smoothed update per implementation |
| `detector_attack_ms` | Detector attack time / float | 80.0 | unit ms; range [5.0, 1000.0] | Smoothed update per implementation |
| `detector_release_ms` | Detector release time / float | 600.0 | unit ms; range [20.0, 5000.0] | Smoothed update per implementation |
| `gain_attack_ms` | Release time (gain decrease) / float. How fast gain decreases on loud content | 80.0 | unit ms; range [5.0, 1000.0] | Smoothed update per implementation |
| `gain_release_ms` | Attack release time (rise) / float. How fast gain increases on quiet content; slower reduces pumping | 1200.0 | unit ms; range [50.0, 10000.0] | Smoothed update per implementation |
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `input_db` | Current input RMS / float | -120.0 | unit dBFS; per declaration and algorithm validation | Immediate update; read-only |
| `gain_db` | Current automatic gain / float | 0.0 | unit dB; per declaration and algorithm validation | Immediate update; read-only |
| `output_db` | Estimated output RMS / float | -120.0 | unit dBFS; per declaration and algorithm validation | Immediate update; read-only |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

