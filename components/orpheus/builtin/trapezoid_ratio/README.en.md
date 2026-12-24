# Two-way trapezoid smoothing ratio

Component ID: `orpheus.builtin.trapezoid_ratio`.

## Overview

Trapezoid-smooths numerator and denominator arrays separately, then computes smoothed numerator/(smoothed denominator+epsilon); optional direct division or reciprocal-then-multiply. Each element keeps independent history; no resampling.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `numerator` | input / bulk / f32 | param:channels ch × block_size param:bins*param:batches | Triggers processing when data arrives |
| `denominator` | input / bulk / f32 | param:channels ch × block_size param:bins*param:batches | Triggers processing when data arrives |
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / bulk / f32 | param:channels ch × block_size param:bins*param:batches | Delivered on outlet #1 |
| `alpha_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `epsilon_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `division_mode_slot` | input / bulk / i32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 1 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `bins` | Vector rows per batch / int | 129 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |
| `batches` | Sequential batch count / int | 1 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `alpha` | History coefficients / float | 0.9 | range [0.0, 1.0] | Block-boundary update |
| `epsilon` | Denominator addend / float | 2.22044605e-16 | range [0.0, 3.4028234663852886e+38] | Block-boundary update |
| `division_mode` | Ratio order (0 direct divide / 1 reciprocal then multiply) / int | 0 | range [0, 1] | Block-boundary update |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

