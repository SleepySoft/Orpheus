# Sound-card audio output

Component ID: `orpheus.builtin.device_out`.

## Overview

in is the sole drive entry; validates actual delivery for this call; the PC host reads the input buffer after the chain returns and passes it to the playback device. No device IO, no extra copy or automatic resume. Supports short device-period tail blocks and returns errors explicitly.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `device` | Playback device / string | "" | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `sample_rate` | Sample rate / int. 0 inherits graph rate; non-zero must match the actual graph rate; device capability is checked by the host. | 0 | range [0, 192000] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

