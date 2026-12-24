# Array element-wise operation

Component ID: `orpheus.builtin.bulk_math`.

## Overview

Element-wise operation on same-shape arrays, no history or broadcast. operation 0 add, 1 subtract, 2 multiply, 3 divide, 4 robust norm. Each data input operates on actual arrival without waiting for the other; unconnected a/b use a_default/b_default; explicit tick can trigger if both unconnected. No implicit size fixing; input/output overlap forbidden. Norm preserves the existing order: scale by abs branch then sqrtf, multiplying by single-precision sqrt(2) when equal.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `a` | input / bulk / f32 | param:channels ch × block_size param:elements | Triggers processing when data arrives |
| `b` | input / bulk / f32 | param:channels ch × block_size param:elements | Triggers processing when data arrives |
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / bulk / f32 | param:channels ch × block_size param:elements | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 1 | range [1, 128] | Takes effect after restart/re-prepare; changes port signature |
| `elements` | Element count / int | 387 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |
| `operation` | Operation / int | 2 | range [0, 4] | Takes effect after restart/re-prepare |
| `a_default` | Value when a not connected / float | 0.0 | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `b_default` | Value when b not connected / float | 0.0 | per declaration and algorithm validation | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

