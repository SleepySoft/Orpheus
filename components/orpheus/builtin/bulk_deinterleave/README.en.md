# Array channel split

Component ID: `orpheus.builtin.bulk_deinterleave`.

## Overview

Deinterleaves an interleaved f32 array by channel into multiple mono arrays; each keeps elements items in order; no audio resampling or call-period change.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / bulk / f32 | param:channels ch × block_size param:elements | Triggers processing when data arrives |
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / bulk / f32 | 1 ch × block_size param:elements × count param:channels | Delivered on outlet #1 (divide 1) |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 128] | Takes effect after restart/re-prepare; changes port signature |
| `elements` | Elements per channel / int | 129 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

