# Audio blocker

Component ID: `orpheus.builtin.downrate`.

## Overview

Each in arrival receives one full small block and appends to private storage without calling downstream; tick (pure trigger entry) independently reads a full large block and delivers out #1. Full storage does not trigger a read; underrun and overwrite-before-read are explicit errors; no resampling, zero padding or automatic call-rate matching.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × block_size param:input_frames | Triggers processing when data arrives |
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × block_size param:input_frames*param:factor | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `factor` | Concatenated blocks / int | 4 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `input_frames` | Frames written per call / int | 32 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |
| `available_frames` | Written frames / int | 0 | per declaration and algorithm validation | Block-boundary update; read-only |
| `underflows` | Underrun count / int | 0 | per declaration and algorithm validation | Block-boundary update; read-only |
| `overflows` | Unread overwrite count / int | 0 | per declaration and algorithm validation | Block-boundary update; read-only |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

