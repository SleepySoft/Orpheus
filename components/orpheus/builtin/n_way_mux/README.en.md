# Multi-channel audio selection

Component ID: `orpheus.builtin.n_way_mux`.

## Overview

Each input arrival selects the current visible candidate at current position and delivers immediately downstream without waiting or merging entries; zero-ramp copies bit-for-bit, selection request clamps to actual input count.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config × count param:inputs | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |
| `select_slot` | input / bulk / i32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `select_index_slot` | input / bulk / i32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `inputs` | Input count / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `channels` | Channels / int | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `select` | Select input (1-based, clamped to actual channels) / int | 1 | per declaration and algorithm validation | Smoothed update per implementation |
| `select_index` | Select input index (0-based, negative config uses select) / int | -1 | per declaration and algorithm validation | Smoothed update per implementation |
| `ramp_ms` | Crossfade duration between adjacent channels / float | 20.0 | unit ms; range [0.0, 1000.0] | Takes effect after restart/re-prepare |
| `select_pos` | Current selection position (0-based) / float | 0.0 | per declaration and algorithm validation | Immediate update; read-only |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

