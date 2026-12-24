# Array element-wise subtract

Component ID: `orpheus.builtin.bulk_subtract`.

## Overview

Point-wise a-b on two same-shape f32 BULK inputs, rounded to f32, no clipping or fusion into downstream arithmetic. elements is data rows per channel, not host time quantum; no persistent history or process allocation. Both inputs required; they may share storage; output may be floating, but overlap with either input is forbidden.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `a` | input / bulk / f32 | param:channels ch × block_size param:elements | Triggers processing when data arrives |
| `b` | input / bulk / f32 | param:channels ch × block_size param:elements | Triggers processing when data arrives |
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / bulk / f32 | param:channels ch × block_size param:elements | Delivered on outlet #1 (divide 1) |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 1 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `elements` | Elements per channel / int | 129 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

