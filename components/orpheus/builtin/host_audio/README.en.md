# Host audio buffer interface

Component ID: `orpheus.builtin.host_audio`.

## Overview

In mode=0, the in port is delivered a full block by the host with ready set when there is no upstream, or read from that input when upstream exists; host and upstream may not feed the same input simultaneously. Data is copied to out and resumed; delivering data does not automatically trigger. Missing new block is an explicit error; silence is not used to fake device data. mode=1 copies input to samples for host read. Not a clock source; calls are entirely decided by the owning Task; interleaved f32, no routing/resampling or device IO. The host must complete data submission between two calls of the same Task and may not concurrently write state being processed. NULL graph output still consumes input and delivers; zero processed frames do not deliver; reset clears ready/valid and buffers.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives; Optional |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `mode` | Direction / int | 0 | range [0, 1] | Takes effect after restart/re-prepare |
| `channels` | Channels / int | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `ready` | Host has submitted a full new block / bool | false | per declaration and algorithm validation | Immediate update |
| `valid` | Captured output blocks / bool | false | per declaration and algorithm validation | Immediate update; read-only |
| `missing_blocks` | Missing input block count / int | 0 | per declaration and algorithm validation | Immediate update; read-only |
| `audio_storage` | Audio port storage / string | "" | shape [config:frames, param:channels] | Block-boundary update; array resource |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

