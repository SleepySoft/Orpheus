# Array ordered sum

Component ID: `orpheus.builtin.bulk_sum`.

## Overview

Each channel sums independently in element order, initialized from the first item, rounding each addition to f32 without reordering or adding initial zero. Outputs one item per channel; no broadcast, no FFT or cross-call accumulation; element count is independent of the call quantum. Input required; NULL output still validates input; input/output overlap forbidden. Single-item sum preserves original bit pattern.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / bulk / f32 | param:channels ch × block_size param:elements | Triggers processing when data arrives |
| `out` | output / bulk / f32 | param:channels ch × block_size 1 | Delivered on outlet #1 (divide 1) |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 1 | range [1, 128] | Takes effect after restart/re-prepare; changes port signature |
| `elements` | Elements per channel / int | 65 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

