# Integer-ratio downsampling

Component ID: `orpheus.builtin.resample`.

## Overview

in groups by factor, averages or picks points and writes to private storage without calling downstream; tick independently reads output_frames frames and delivers out #1. Aliasing protection for point picking is the upstream's responsibility.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × block_size param:input_frames | Triggers processing when data arrives |
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × block_size param:output_frames | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `mode` | Decimation mode (0=average, 1=pick point) / int | 0 | range [0, 1] | Takes effect after restart/re-prepare |
| `phase` | Pick phase / int | 0 | range [0, 63] | Takes effect after restart/re-prepare |
| `factor` | Decimation ratio / int | 2 | range [2, 64] | Takes effect after restart/re-prepare; changes port signature |
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `input_frames` | Frames written per call / int | 32 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |
| `output_frames` | Frames read per call / int | 32 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |
| `available_frames` | Readable frames / int | 0 | per declaration and algorithm validation | Block-boundary update; read-only |
| `underflows` | Underrun count / int | 0 | per declaration and algorithm validation | Block-boundary update; read-only |
| `overflows` | Unread overwrite count / int | 0 | per declaration and algorithm validation | Block-boundary update; read-only |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

