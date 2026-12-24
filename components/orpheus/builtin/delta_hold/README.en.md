# Increment trigger hold

Component ID: `orpheus.builtin.delta_hold`.

## Overview

Compares current and previous value per channel; strictly greater than threshold outputs i32 1 and clears count. Otherwise only if previous state was 1 and counter<hold_ticks, continues outputting 1 and increments count; else outputs 0. Beyond trigger calls can hold at most hold_ticks following batches; not timed by audio frames. Records current input/output state at end of each batch, batches advance chronologically, state persists across calls. Initial previous/state/count are zero; reset restores cold start while keeping configuration; parameter changes do not clear history. NaN comparison is false but still advances hold rule; no abs, smoothing or amplitude clipping. Input f32, output i32, no implicit conversion or memory overlap; NULL output still advances state.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / bulk / f32 | param:channels ch × block_size param:batches | Triggers processing when data arrives |
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / bulk / i32 | param:channels ch × block_size param:batches | Delivered on outlet #1 |
| `threshold_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `hold_ticks_slot` | input / bulk / i32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 1 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `batches` | Sequential batch count / int | 1 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `threshold` | Strict increment threshold / float | 1.5 | per declaration and algorithm validation | Block-boundary update |
| `hold_ticks` | Max hold batches after trigger / int | 18 | range [0, 2147483647] | Block-boundary update |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

