# Overlap audio framing

Component ID: `orpheus.builtin.circular_buffer`.

## Overview

Each in arrival receives hop_size*num_frames new samples, expands num_frames windows of frame_size frames with history, saves trailing history, then explicitly delivers out #1. Zero initial history; not triggered by water level or static schedule.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × block_size param:hop_size*param:num_frames | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × block_size param:frame_size*param:num_frames | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `frame_size` | Frame size / int | 128 | range [2, 4096] | Takes effect after restart/re-prepare; changes port signature |
| `hop_size` | Hop size / int | 64 | range [1, 4096] | Takes effect after restart/re-prepare; changes port signature |
| `num_frames` | Output frames per call / int | 12 | range [1, 256] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

