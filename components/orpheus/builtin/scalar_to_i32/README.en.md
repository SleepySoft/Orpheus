# Float to 32-bit integer

Component ID: `orpheus.builtin.scalar_to_i32`.

## Overview

Finite f32 within int32 range truncated to i32 per C; stateless, no implicit truth test, errors on invalid values.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / bulk / f32 | 1 ch × block_size 1 | Triggers processing when data arrives |
| `out` | output / bulk / i32 | 1 ch × block_size 1 | Delivered on outlet #1 (divide 1) |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

