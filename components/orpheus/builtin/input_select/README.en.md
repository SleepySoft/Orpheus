# Fixed-index channel selection

Component ID: `orpheus.builtin.input_select`.

## Overview

1-based channel mapping; non-positive or out-of-range values are muted. Empty or short base mapping keeps the remaining sequential channels; a 0 override keeps the base value. Validated on each actual delivery; invalid CSV is rejected explicitly.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels_in ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels_out ch × follows valid input/config | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels_in` | Input channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `channels_out` | Output channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `select` | Selection map / string | "" | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `override_select` | Runtime override map (0=keep base map) / string | "" | per declaration and algorithm validation | Block-boundary update |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

