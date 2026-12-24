# Channel group gain ramp

Component ID: `orpheus.builtin.gain_ramper`.

## Overview

Block-level dB request, explicit per-sample recursion or intra-frame power envelope, channel mapping and bypass/mute. Each real in arrival advances once; algorithm delivers out first, then optional gain0 end-of-block applied linear gain. 1×1 control payload does not change event time quantum; bypass gain is 1, mode 2 mute gain is 0.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |
| `gain` | output / control / f32 | 1 ch × block_size 1 × count param:gain_output | Delivered on outlet #2; Optional |
| `gain_db_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `freeze_slot` | input / bulk / i32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `gain_db` | Target gain / float | 0.0 | unit dB; range [-96.0, 24.0] | Smoothed update per implementation |
| `ramp_ms` | Ramp time / float | 30.0 | unit ms; range [0.0, 5000.0] | Takes effect after restart/re-prepare |
| `channels` | Channels / int | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `num_rampers` | Ramper count / int | 1 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `chan_map` | Channel mapping / string | "" | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `execution_mode` | Execution mode (0 block request, 1 per-sample recursion, 2 intra-frame power) / int | 0 | range [0, 2] | Takes effect after restart/re-prepare |
| `current_gains` | Current linear gain per group / string | "" | shape [param:num_rampers] | Takes effect after restart/re-prepare; array resource |
| `target_gains` | Target linear gain per group / string | "" | shape [param:num_rampers] | Takes effect after restart/re-prepare; array resource |
| `coefficients` | Per-sample multiplier per group / string | "" | shape [param:num_rampers] | Takes effect after restart/re-prepare; array resource |
| `remaining_blocks` | Remaining blocks per group / string | "" | shape [param:num_rampers] | Takes effect after restart/re-prepare; array resource |
| `freeze` | Freeze explicit envelope / bool | false | per declaration and algorithm validation | Block-boundary update |
| `gain_output` | Output end-of-block channel gain / int | 0 | range [0, 1] | Takes effect after restart/re-prepare; changes port signature |
| `gain_channel` | Observation channel (0-based) / int | 0 | range [0, 63] | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.
