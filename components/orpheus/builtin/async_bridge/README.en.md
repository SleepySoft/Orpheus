# Async task bridge

Component ID: `orpheus.builtin.async_bridge`.

## Overview

Fixed-capacity SPSC buffer boundary across Tasks; producer Task writes, consumer Task reads at its own block size

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | input |
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × block_size task:block_size | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 1 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `capacity_frames` | Buffer capacity (frames) / int | 0 | range [0, 1048576] | Takes effect after restart/re-prepare |
| `level_frames` | Current level (frames) / int | 0 | per declaration and algorithm validation | Immediate update |
| `underruns` | Underrun count / int | 0 | per declaration and algorithm validation | Immediate update |
| `overruns` | Overflow count / int | 0 | per declaration and algorithm validation | Immediate update |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

