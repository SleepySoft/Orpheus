# Data table linear interpolation

Component ID: `orpheus.builtin.bulk_lookup`.

## Overview

On each f32 scalar x delivery reads current axis/values table; the axis and value tables themselves do not trigger computation. axis must be finite and strictly monotonic, ascending or descending; out-of-range or NaN x outputs positive zero. Endpoints take exact table values, flat segments skip extra arithmetic, other points use (1-t)*left+t*right. No implicit x clipping, persistent history or process allocation; NULL output still validates and delivers, zero quantum does not deliver, output/input overlap forbidden.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `x` | input / bulk / f32 | 1 ch × block_size 1 | Triggers processing when data arrives |
| `axis` | input / bulk / f32 | 1 ch × block_size param:points | Latest-value input (does not drive processing) |
| `values` | input / bulk / f32 | 1 ch × block_size param:points | Latest-value input (does not drive processing) |
| `out` | output / bulk / f32 | 1 ch × block_size 1 | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `points` | Table points / int | 2 | range [2, 2048] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

