# Audio buffer drive source

Component ID: `orpheus.builtin.buffer_source`.

## Overview

Buffer + trigger entry: the host writes full interleaved f32 samples and sets ready, then advances this source entry. Consumes one block per tick and drives downstream directly; returns an error when no new data (no zero padding, no waiting, no automatic throughput matching). As a Task source, consumes the full block and explicitly delivers audio out #1. Does not create threads or timers.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `ready` | New input block submitted / bool | false | per declaration and algorithm validation | Immediate update |
| `missing_blocks` | Missing input block count / int | 0 | per declaration and algorithm validation | Immediate update; read-only |
| `audio_storage` | Audio port storage / string | "" | shape [config:frames, param:channels] | Block-boundary update; array resource |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

