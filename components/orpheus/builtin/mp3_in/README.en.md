# MP3 file input

Component ID: `orpheus.builtin.mp3_in`.

## Overview

Decoded during prepare and converted to graph sample rate/channels, then outputs by actual calls with tail zero padding; no file read or decode in process

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |
| `tick` | output / trigger | 1 ch × follows valid input/config | Delivered on outlet #2 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `file_path` | MP3 file / string | "" | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `total_frames` | Total frames / int | 0 | per declaration and algorithm validation | Block-boundary update; read-only |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

