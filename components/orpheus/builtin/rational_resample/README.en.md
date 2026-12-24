# Rational sample-rate conversion

Component ID: `orpheus.builtin.rational_resample`.

## Overview

L/M polyphase FIR conversion; each in arrival receives a full input_frames payload then explicitly delivers out #1. Output length is input_frames×up/down; up/down must be positive integers, no truncation or waiting for rendezvous.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × block_size param:input_frames | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × block_size param:input_frames*param:up/param:down | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `up` | Interpolation factor / int | 3 | range [1, 512] | Takes effect after restart/re-prepare; changes port signature |
| `down` | Decimation factor / int | 13 | range [1, 512] | Takes effect after restart/re-prepare; changes port signature |
| `taps` | Filter taps per phase / int | 128 | range [16, 1024] | Takes effect after restart/re-prepare |
| `input_frames` | Input frames per call / int | 416 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

