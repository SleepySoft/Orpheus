# Complement coefficient expand

Component ID: `orpheus.builtin.complementary_coefficients`.

## Overview

For each row of N channel coefficients x, outputs [x, total-x]; first N channels copy the original bit pattern, last N do one float32 subtraction. Default total=1, for complementary mix weights, remaining coefficients and crossfades; input is not restricted to 0..1, no clipping or smoothing. IEEE special values propagate via native float32 subtraction; total must be finite. Row count is data size, not upstream timeline. No persistent algorithm state or runtime allocation; zero processed does not write output, unconnected output may be NULL, memory overlap forbidden.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / bulk / f32 | param:channels ch × block_size param:elements | Triggers processing when data arrives |
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / bulk / f32 | param:channels*2 ch × block_size param:elements | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Input channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `elements` | Elements per channel / int | 129 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |
| `total` | Complement total / float | 1.0 | per declaration and algorithm validation | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

