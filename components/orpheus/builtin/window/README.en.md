# Window function

Component ID: `orpheus.builtin.window`.

## Overview

Each delivery weights samples sequentially from the start of the coefficient array; single mode multiplies the part beyond window length by 1, repeat mode repeats with period window_size. Initial coefficients may be shorter than window, remainder zero-filled; empty list uses first 1, rest 0. Supports in-place, rejects partial overlap; coefficients may update as a whole via BULK.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 (divide 1) |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `window_size` | Window length / int | 256 | range [2, 4096] | Takes effect after restart/re-prepare; changes port signature |
| `coefficients` | Coefficient / string | 1.0 | shape [param:window_size] | Takes effect after restart/re-prepare; array resource |
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `mode` | Mode / string | single | per declaration and algorithm validation | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

