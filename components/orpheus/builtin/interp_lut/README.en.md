# Parameter table interpolation

Component ID: `orpheus.builtin.interp_lut`.

## Overview

Parameter x is linearly interpolated in the component's x_axis/y_axis table; result y is readable and shows history; audio is pass-through only. Use bulk_lookup when the lookup table must come through data ports.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |
| `x_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `x_axis` | X axis / string | 0, 1 | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `y_axis` | Y axis / string | 0, 1 | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `x` | Input value / float | 0.0 | range [-1000000000.0, 1000000000.0] | Immediate update |
| `y` | Output value / float | 0.0 | per declaration and algorithm validation | Immediate update; read-only |
| `history` | Output history / string | [] | per declaration and algorithm validation | Immediate update; read-only |
| `channels` | Channels / int | 1 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

