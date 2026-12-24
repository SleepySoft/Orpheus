# Embedded audio output

Component ID: `orpheus.builtin.embed_out`.

## Overview

Embedded platform full-block exit; in is the sole drive entry; each real arrival copies to samples and sets valid. Host reads latest full block via in's read binding; multiple arrivals keep last block; no waiting for consumption or auto queuing. No longer depends on host-private State layout and never silently drops invalid input; no hardware IO.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `sample_rate` | Sample rate / int | 48000 | unit Hz; range [1000, 192000] | Takes effect after restart/re-prepare; changes port signature |
| `valid` | Captured output blocks / bool | false | per declaration and algorithm validation | Immediate update; read-only |
| `audio_storage` | Platform output storage / string | "" | shape [config:frames, param:channels] | Block-boundary update; array resource |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

