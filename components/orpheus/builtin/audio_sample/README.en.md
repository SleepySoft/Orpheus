# Audio frame sampling

Component ID: `orpheus.builtin.audio_sample`.

## Overview

Takes each channel of a given frame from interleaved audio as independent f32 scalars; no averaging, no history, no tempo change.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × block_size param:frames | Triggers processing when data arrives |
| `out` | output / bulk / f32 | 1 ch × block_size 1 × count param:channels | Delivered on outlet #1 (divide 1) |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `frames` | Frames / int | 32 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |
| `frame` | Frame index / int | 0 | range [0, 65535] | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

