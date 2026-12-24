# Array exponential smoothing

Component ID: `orpheus.builtin.bulk_one_pole`.

## Overview

Each element independently recurses y=(1-alpha)*x+alpha*y_prev; each of two multiplies rounds separately, no fused multiply-add. absolute_input may take abs first. Optional i32 scalar update holds all history when zero; unconnected updates every call. Cold start/reset is positive zero; changing alpha or abs switch does not clear history; NULL output still advances. Element count independent of call quantum; input required; validate all buffers; input/output overlap forbidden; history allocated only in prepare.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / bulk / f32 | param:channels ch × block_size param:elements | Triggers processing when data arrives |
| `update` | input / bulk / i32 | 1 ch × block_size 1 | Latest-value input (does not drive processing) |
| `out` | output / bulk / f32 | param:channels ch × block_size param:elements | Delivered on outlet #1 (divide 1) |
| `alpha_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `absolute_input_slot` | input / bulk / i32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 1 | range [1, 128] | Takes effect after restart/re-prepare; changes port signature |
| `elements` | Elements per channel / int | 1 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |
| `alpha` | History coefficients / float | 0.5 | range [0.0, 1.0] | Block-boundary update |
| `absolute_input` | Input abs first / bool | false | per declaration and algorithm validation | Block-boundary update |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

