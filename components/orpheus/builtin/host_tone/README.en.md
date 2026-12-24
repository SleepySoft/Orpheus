# Host audio sine source

Component ID: `orpheus.builtin.host_tone`.

## Overview

Offline substitute source for host_audio: delivers multichannel sine under the same Task tick using frequency/amplitude/offset, with the exact port signature of host_audio, replacing host input via an alter group. The host interface matches host_audio (host submits a full block via Bridge and sets ready); host-fed data takes priority; when no host data, falls back to sine and counts, without error. With upstream connected, passes upstream through and keeps sine phase in sync. Supports debug replay and live-session feeding.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives; Optional |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `frequency` | Frequency / float | 440.0 | unit Hz; range [0.1, 20000.0] | Takes effect after restart/re-prepare |
| `amplitude` | Magnitude / float | 0.5 | range [0.0, 1.0] | Block-boundary update |
| `offset` | DC offset / float | 0.0 | per declaration and algorithm validation | Block-boundary update |
| `ready` | Host has submitted a full new block / bool | false | per declaration and algorithm validation | Immediate update |
| `missing_blocks` | Sine-fallback missing host block count / int | 0 | per declaration and algorithm validation | Immediate update; read-only |
| `audio_storage` | Audio port storage / string | "" | shape [config:frames, param:channels] | Block-boundary update; array resource |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

