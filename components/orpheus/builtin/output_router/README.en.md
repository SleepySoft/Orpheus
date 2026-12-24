# Static matrix routing

Component ID: `orpheus.builtin.output_router`.

## Overview

Matrix mixer routing, mixes inputs to outputs by gain matrix (matrix is row-major comma-separated gains, identity=diagonal pass-through)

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
| `matrix` | Mixer matrix / string | identity | per declaration and algorithm validation | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

