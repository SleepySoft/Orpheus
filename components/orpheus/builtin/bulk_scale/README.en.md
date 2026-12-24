# Array scalar scaling

Component ID: `orpheus.builtin.bulk_scale`.

## Overview

Same-shape real vector times one explicit scalar. gain is f32, integer_gain is i32; exactly one must be connected. Integer is converted to f32 per C then multiplied, not treated as non-zero truth or turned into a zero-select; preserves NaN*0 and signed zero semantics. Scalar inputs explicitly use latest and keep the latest data when producer did not trigger; same trigger still consumes in data-dependency order. Not an end-of-block parameter control link and adds no block delay. No broadcast output or algorithm history; NULL output still validates input, zero processed does not write.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / bulk / f32 | param:channels ch × block_size param:elements | Triggers processing when data arrives |
| `gain` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing) |
| `integer_gain` | input / bulk / i32 | 1 ch × block_size 1 | Latest-value input (does not drive processing) |
| `out` | output / bulk / f32 | param:channels ch × block_size param:elements | Delivered on outlet #1 (divide 1) |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 1 | range [1, 128] | Takes effect after restart/re-prepare; changes port signature |
| `elements` | Elements per channel / int | 1 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

