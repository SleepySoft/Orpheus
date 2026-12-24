# Exponential gain ramp

Component ID: `orpheus.builtin.exponential_gain`.

## Overview

Exponential gain core with explicit target, per-sample multiplier and remaining call blocks; does not auto-convert milliseconds to request. All channels share one per-sample envelope.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives; Optional |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 (divide 1); Optional |
| `target_gain_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `ramp_coefficient_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `remaining_blocks_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `target_gain` | Target gain / float | 1.0 | per declaration and algorithm validation | Block-boundary update; bindable control target |
| `ramp_coefficient` | Per-sample exponential multiplier / float | 1.0 | per declaration and algorithm validation | Block-boundary update; bindable control target |
| `remaining_blocks` | Remaining call blocks / float | 0.0 | range [0.0, 16777216.0] | Block-boundary update; bindable control target; control source |
| `initial_gain` | Initial gain / float | 1.0 | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `min_gain` | Exponential start lower bound / float | 4.7315126e-07 | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `snap_threshold` | Target snap threshold / float | 1e-09 | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `remaining` | Remaining blocks / float | 0.0 | unit blocks; per declaration and algorithm validation | Block-boundary update; control source; read-only |
| `current_gain` | Current gain / float | 1.0 | per declaration and algorithm validation | Block-boundary update; control source; read-only |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

