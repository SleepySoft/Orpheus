# Array channel merge

Component ID: `orpheus.builtin.bulk_interleave`.

## Overview

Interleaves multiple mono f32 arrays by element position into one interleaved multichannel array; each has elements items; no math or call-period change.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / bulk / f32 | 1 ch × block_size param:elements × count param:channels | Triggers processing when data arrives |
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / bulk / f32 | param:channels ch × block_size param:elements | Delivered on outlet #1 (divide 1) |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 128] | Takes effect after restart/re-prepare; changes port signature |
| `elements` | Elements per channel / int | 129 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

