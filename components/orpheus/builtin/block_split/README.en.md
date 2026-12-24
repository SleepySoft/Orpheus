# Audio deblocker

Component ID: `orpheus.builtin.block_split`.

## Overview

Large block to small block at same sample rate. in arrival only stores the full large block without calling downstream; tick (pure trigger entry) consumes one small block each time and delivers out #1. Water level does not change call timing; underrun and overwrite of unread large block are explicit errors; no pre-filled silence or auto adjustment.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × block_size param:output_frames*param:factor | Triggers processing when data arrives |
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × block_size param:output_frames | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `factor` | Split count / int | 4 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `output_frames` | Frames read per call / int | 32 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |
| `available_frames` | Frames to read / int | 0 | per declaration and algorithm validation | Block-boundary update; read-only |
| `underflows` | Underrun count / int | 0 | per declaration and algorithm validation | Block-boundary update; read-only |
| `overflows` | Unread overwrite count / int | 0 | per declaration and algorithm validation | Block-boundary update; read-only |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

