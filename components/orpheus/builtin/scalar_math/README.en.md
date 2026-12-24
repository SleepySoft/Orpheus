# Scalar base operation

Component ID: `orpheus.builtin.scalar_math`.

## Overview

Single f32 BULK base operation: 0 min, 1 max, 2 greater, 3 not-equal, 4 select (a non-zero takes b else c), 5 pass a, 6 add, 7 subtract, 8 multiply, 9 divide, 10 abs, 11 log10. Each data input processes its current visible value per call; unconnected inputs use a_default/b_default/c_default. Explicit tick can trigger without data drive. Comparison outputs f32 0 or 1, preserving IEEE arithmetic without implicit clamping; NULL outputs still deliver, zero quantum does not.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `a` | input / bulk / f32 | 1 ch × block_size 1 | Triggers processing when data arrives |
| `b` | input / bulk / f32 | 1 ch × block_size 1 | Triggers processing when data arrives |
| `c` | input / bulk / f32 | 1 ch × block_size 1 | Triggers processing when data arrives |
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / bulk / f32 | 1 ch × block_size 1 | Delivered on outlet #1 |
| `operation_slot` | input / bulk / i32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `a_default_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `b_default_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `c_default_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `operation` | Operation (0 min / 1 max / 2 greater / 3 not-equal / 4 select / 5 pass / 6 add / 7 sub / 8 mul / 9 div / 10 abs / 11 log) / int | 5 | range [0, 11] | Block-boundary update |
| `a_default` | Value when a not connected / float | 0.0 | per declaration and algorithm validation | Block-boundary update |
| `b_default` | Value when b not connected / float | 0.0 | per declaration and algorithm validation | Block-boundary update |
| `c_default` | Value when c not connected / float | 0.0 | per declaration and algorithm validation | Block-boundary update |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

