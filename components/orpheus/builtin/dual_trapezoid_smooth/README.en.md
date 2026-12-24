# Dual-coefficient trapezoid smoothing

Component ID: `orpheus.builtin.dual_trapezoid_smooth`.

## Overview

Two independent trapezoid recursions on the same real vector: y=(x+x_prev)*((1-alpha)*0.5)+y_prev*alpha. Preserves float32 rounding of add and two multiplies, no fused multiply-add or rewrite to ordinary exponential average. Input layout is (batch*bins+point)*channels+channel; each point/channel keeps independent history. batches advance the same history chronologically, not independent filters; state persists across process. The first valid call after cold start/reset fills initial into input and two output histories, defaulting to positive zero. initial must be finite and may update before first valid call; modifying initial/alpha after init neither clears history nor jumps. reset clears initialized flag and keeps configuration; NULL output still initializes and recurses; errors/zero processed do not initialize. fast/slow may each float but still advance state; zero processed does not advance; validate all before updating. Input/output and output-output overlap forbidden; history allocated only in prepare, not process.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / bulk / f32 | param:channels ch × block_size param:bins*param:batches | Triggers processing when data arrives |
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `fast` | output / bulk / f32 | param:channels ch × block_size param:bins*param:batches | Delivered on outlet #1 |
| `slow` | output / bulk / f32 | param:channels ch × block_size param:bins*param:batches | Delivered on outlet #2 |
| `fast_alpha_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `slow_alpha_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `initial_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 1 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `bins` | Vector points per batch / int | 129 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |
| `batches` | Sequential batch count / int | 1 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `fast_alpha` | First recursion history coefficient / float | 0.5 | range [0.0, 1.0] | Block-boundary update |
| `slow_alpha` | Second recursion history coefficient / float | 0.95 | range [0.0, 1.0] | Block-boundary update |
| `initial` | Initial input and output history / float | 0.0 | per declaration and algorithm validation | Block-boundary update |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

