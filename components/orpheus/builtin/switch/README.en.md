# On/off fade

Component ID: `orpheus.builtin.switch`.

## Overview

Audio switch: enable>=0.5 on, <0.5 off; advances the original exponential ramp per interleaved sample. Computes on in arrival and explicitly delivers out #1; supports exact in-place, rejects partial overlap. reset restores enable and unity gain while keeping original ramp coefficients.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 (divide 1) |
| `enable_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `enable` | Enable / float | 1.0 | range [0.0, 1.0] | Smoothed update per implementation |
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `ramp_ms` | Ramp time / float | 20.0 | unit ms; range [0.0, 1000.0] | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

