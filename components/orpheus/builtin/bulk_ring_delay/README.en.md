# Array ring history

Component ID: `orpheus.builtin.bulk_ring_delay`.

## Overview

Each batch first writes bins full rows into each channel's independent ring pool, then reads bins rows from batch start-delay_elements. This is circular addressing after writing the full batch, not sample-wise audio delay or whole-frame FIFO. Index modulo capacity_elements, delay_elements may wrap multiple laps; not graph timeline frames. batches advance the same pool chronologically; changing delay does not reorder or clear old history. reset restores zero pool and cursor while keeping configuration; floating outputs still advance history; zero processed does not advance. Input/output overlap forbidden; validate outputs before writing pool; process only copies bit patterns, no memory allocation.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / bulk / f32 | param:channels ch × block_size param:bins*param:batches | Triggers processing when data arrives |
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / bulk / f32 | param:channels ch × block_size param:bins*param:batches | Delivered on outlet #1 |
| `delay_elements_slot` | input / bulk / i32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 1 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `bins` | Vector rows per batch / int | 129 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |
| `batches` | Sequential batch count / int | 1 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `capacity_elements` | Per-channel ring capacity (>= bins) / int | 2193 | range [1, 1048576] | Takes effect after restart/re-prepare |
| `delay_elements` | Ring read offset / int | 0 | range [0, 2147483647] | Block-boundary update |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

