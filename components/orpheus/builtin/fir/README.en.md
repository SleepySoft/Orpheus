# FIR filter

Component ID: `orpheus.builtin.fir`.

## Overview

FIR convolution with one coefficient set shared by all channels, keeping per-channel history; coefficient count determines taps, taps is read-only. Use fir_bank for per-channel coefficients or heterogeneous tap counts.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `coefficients` | Coefficient / string | 1.0 | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `taps` | Taps / int | 0 | range [0, 1024] | Immediate update; read-only |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

