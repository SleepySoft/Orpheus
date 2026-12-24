# Audio delay and dry/wet mix

Component ID: `orpheus.builtin.delay`.

## Overview

Sets audio delay in milliseconds with the same delay for all channels; mix controls dry/wet blend. Storage model differs from per-channel independent delay and shared-pool delay.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 (divide 1) |
| `mix_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `delay_ms` | Delay time / float | 100.0 | unit ms; range [0.0, 5000.0] | Takes effect after restart/re-prepare |
| `mix` | Mix ratio / float | 0.5 | range [0.0, 1.0] | Smoothed update per implementation |
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

