# Peak gain limiter

Component ID: `orpheus.builtin.limiter`.

## Overview

Shared/per-channel peak envelope, or per-channel feedback-gain limiting for two-parameter groups

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |
| `threshold_db_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `attack_ms_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `release_ms_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `parameter_set_slot` | input / bulk / i32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `disabled_slot` | input / bulk / i32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `mode` | Mode / string | shared | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `threshold_db` | Threshold / float | -6.0 | unit dB; range [-96.0, 24.0] | Smoothed update per implementation |
| `attack_ms` | Attack time / float | 5.0 | unit ms; range [0.1, 1000.0] | Smoothed update per implementation |
| `release_ms` | Release time / float | 100.0 | unit ms; range [1.0, 5000.0] | Smoothed update per implementation |
| `attack_coeffs` | Per-channel start coefficient / string | 0.0237 | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `release_coeffs` | Per-channel release coefficient / string | 1.00024 | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `k1` | Per-channel k1 / string | 0.01185 | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `max_attack` | Max attenuation per channel / string | 0.31623 | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `parameter_set` | Feedback parameter group / int | 1 | range [1, 2] | Block-boundary update |
| `disabled` | Feedback limiter bypass / bool | false | per declaration and algorithm validation | Block-boundary update |
| `feedback_attack` | Feedback attack coefficient (two groups) / string | "" | shape [2, param:channels] | Takes effect after restart/re-prepare; array resource |
| `feedback_release` | Feedback release multiplier (two groups) / string | "" | shape [2, param:channels] | Takes effect after restart/re-prepare; array resource |
| `feedback_k1` | Feedback detector coefficient (two groups) / string | "" | shape [2, param:channels] | Takes effect after restart/re-prepare; array resource |
| `feedback_min_factor` | Feedback minimum multiplier (two groups) / string | "" | shape [2, param:channels] | Takes effect after restart/re-prepare; array resource |
| `active_mask` | Limiter channel bitmap this block / int | 0 | per declaration and algorithm validation | Immediate update; control source; read-only |
| `gain` | Last channel current gain / float | 1.0 | per declaration and algorithm validation | Immediate update; control source; read-only |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

