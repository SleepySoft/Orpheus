# Embedded audio input

Component ID: `orpheus.builtin.embed_in`.

## Overview

Embedded platform full-block entry; host submits interleaved f32 via out's samples binding and sets ready, then advances the owning Task. After one consume clears ready and really delivers out; no repeated old blocks or zero padding fake capture. Missing blocks accumulate underruns and report error. Platform adapter serializes with Task; no hardware IO or internal timer.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `sample_rate` | Sample rate / int | 48000 | unit Hz; range [1000, 192000] | Takes effect after restart/re-prepare; changes port signature |
| `ready` | Host has submitted a full new block / bool | false | per declaration and algorithm validation | Immediate update |
| `underruns` | Underrun count / int | 0 | per declaration and algorithm validation | Immediate update; read-only |
| `audio_storage` | Platform input storage / string | "" | shape [config:frames, param:channels] | Block-boundary update; array resource |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

