# Multi-channel same-tick audio switcher

Component ID: `orpheus.builtin.same_tick_mux`.

## Overview

Candidate audio is stored per block; commit trigger selects a channel by same epoch and frame position and delivers once. Keeps current channel until new selection is ready; error if a channel already participating in output lacks a block.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × block_size param:frames × count param:inputs | Triggers processing when data arrives |
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × block_size param:frames | Delivered on outlet #1 |
| `select_slot` | input / bulk / i32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `inputs` | Candidate count / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `channels` | Channels per path / int | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `frames` | Frames per tick / int | 32 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |
| `base` | Start reference channel (1-based) / int | 1 | range [1, 32] | Takes effect after restart/re-prepare |
| `select` | Request channel (1-based) / int | 1 | range [1, 32] | Block-boundary update |
| `ramp_ms` | Crossfade duration (0 = hard switch) / float | 20 | unit ms; range [0, 1000] | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

