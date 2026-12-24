# RMS level meter

Component ID: `orpheus.builtin.probe_rms`.

## Overview

Computes one linear RMS across all channels/samples of the audio block, read back via rms; not a per-channel meter. Audio is pass-through; no dB conversion, LUFS measurement or automatic leveling.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 (divide 1) |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `rms` | RMS / float | 0.0 | per declaration and algorithm validation | Immediate update; control source; read-only |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

