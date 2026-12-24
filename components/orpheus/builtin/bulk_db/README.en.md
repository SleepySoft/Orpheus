# Linear and dB conversion

Component ID: `orpheus.builtin.bulk_db`.

## Overview

Power/amplitude dB conversion for same-shape real data. mode=0 computes log10f(x+epsilon)*factor; mode=1 computes expf((x*2.30258512F)/factor), not rewritten to powf. quantity=0 sets factor=10 (power), 1 sets 20 (amplitude). epsilon only used for forward conversion. No abs, clamp or hiding NaN/Inf; addition, multiplication and division each round. No broadcast, history or tempo change; NULL output still checks input, zero processed does not write.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / bulk / f32 | param:channels ch × block_size param:elements | Triggers processing when data arrives |
| `out` | output / bulk / f32 | param:channels ch × block_size param:elements | Delivered on outlet #1 (divide 1) |
| `mode_slot` | input / bulk / i32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `quantity_slot` | input / bulk / i32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `epsilon_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 1 | range [1, 128] | Takes effect after restart/re-prepare; changes port signature |
| `elements` | Elements per channel / int | 1 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |
| `mode` | Conversion direction / int | 0 | range [0, 1] | Block-boundary update |
| `quantity` | Physical quantity / int | 0 | range [0, 1] | Block-boundary update |
| `epsilon` | Non-negative offset for forward log / float | 2.22044605e-16 | range [0, 3.4028234663852886e+38] | Block-boundary update |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

