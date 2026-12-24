# Sound-card audio input

Component ID: `orpheus.builtin.device_in`.

## Overview

The PC host fills the out buffer with a real capture block before advancing; the component performs no device IO and, after validation, really delivers out(1). Uses the host's current frame count and allows short blocks at device-period tails; delivery time accumulates by actual captured frames. Device selection/loopback and hardware clock are the host's responsibility; it does not fake capture, auto-fill or wait.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `device` | Capture device / string | "" | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `source` | Capture source / string | microphone | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `sample_rate` | Sample rate / int. 0 inherits graph sample rate; non-zero drives the graph rate; device capability is checked by the host. | 0 | range [0, 192000] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

