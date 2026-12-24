# Two-way buffer merge

Component ID: `orpheus.builtin.rate_sync`.

## Overview

FIFO-buffers two audio signals already at the same sample rate, aligning and summing when available; buffer length derived from block-size LCM or set explicitly. Not sample-rate conversion or a cross-Task async bridge. Explicit buffer length must be >= merge block size, otherwise rejected at prepare.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in0` | input / audio / f32 | param:channels ch × follows valid input/config | input |
| `in1` | input / audio / f32 | param:channels ch × follows valid input/config | input |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 1 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `mode` | Buffer mode (0=auto, 1=fixed) / int. 0=auto (alignment window = merge block size), 1=fixed (use buffer_length, must be >= merge block size) | 0 | range [0, 1] | Takes effect after restart/re-prepare |
| `buffer_length` | Buffer length / int. In mode=1 manually specify the alignment window (frames); 0=auto; must be >= merge block size | 0 | range [0, 131072] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

