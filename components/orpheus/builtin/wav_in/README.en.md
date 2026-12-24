# WAV file input

Component ID: `orpheus.builtin.wav_in`.

## Overview

Offline WAV file audio source; reads the file during prepare then outputs block by block; configure file path and channels. The component does not resample; file sample rate must match the graph's input timeline.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |
| `tick` | output / trigger | 1 ch × follows valid input/config | Delivered on outlet #2 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `file_path` | File path / string | "" | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `channels` | Channels / int | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

