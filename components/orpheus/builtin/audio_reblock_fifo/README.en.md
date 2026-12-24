# Audio reblock FIFO

Component ID: `orpheus.builtin.audio_reblock_fifo`.

## Overview

Synchronous buffer within the same Task. in writes a full block; tick reads the requested length and calls downstream. Errors on underrun or overflow; no frame loss or zero filling.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × block_size param:input_frames | Triggers processing when data arrives |
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × block_size param:output_frames | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `input_frames` | Frames written per call / int | 24 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |
| `output_frames` | Frames delivered per call / int | 32 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |
| `capacity_frames` | Buffer capacity (frames) / int | 64 | range [1, 1048576] | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

