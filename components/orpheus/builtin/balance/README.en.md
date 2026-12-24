# Left/right balance

Component ID: `orpheus.builtin.balance`.

## Overview

Left/right balance gain ramp (even channels=left, odd=right); balance=-1 full left, +1 full right

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 (divide 1) |
| `balance_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `balance` | Balance / float | 0.0 | range [-1.0, 1.0] | Smoothed update per implementation |
| `channels` | Channels / int | 2 | range [2, 32] | Takes effect after restart/re-prepare; changes port signature |
| `ramp_ms` | Ramp time / float | 50.0 | unit ms; range [0.0, 1000.0] | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

