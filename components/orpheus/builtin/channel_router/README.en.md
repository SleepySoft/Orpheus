# Channel index routing

Component ID: `orpheus.builtin.channel_router`.

## Overview

Maps input channels by 0-based index; negative or out-of-range outputs positive zero; empty CSV is sequential mapping, non-empty must have exactly output_channels int32 items. Each input delivery processes immediately; input/output overlap not supported.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels_in ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels_out ch × follows valid input/config | Delivered on outlet #1 (divide 1) |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels_in` | Input channels / int | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `channels_out` | Output channels / int | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `indices` | Index mapping / string | "" | per declaration and algorithm validation | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

