# SPORT/TDM output

Component ID: `orpheus.builtin.sport_tdm_out`.

## Overview

In-graph interleaved f32 to SPORT/TDM DMA slot output boundary; slot mapping and format are configured by top-level sport_bindings. in is the sole drive entry; each real arrival copies to samples and sets valid. The generated SPORT adapter reads the latest full block through in's read binding after advancing and encodes slots. Multiple arrivals keep the last block; no waiting for consumption or auto queuing; no hardware IO.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Logical channels / int. In-graph logical channel count; unrelated to total SPORT TDM slots, which are declared by top-level sport_bindings | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `sample_rate` | Sample rate / int. Graph port sample rate; must match its clock domain and Task | 48000 | unit Hz; range [1000, 384000] | Takes effect after restart/re-prepare; changes port signature |
| `clock_domain` | Clock domain / string. Clock domain identifier of the node; compiler uses it for clock-chain grouping; the component does not interpret its value | "" | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `valid` | Captured output blocks / bool | false | per declaration and algorithm validation | Immediate update; read-only |
| `audio_storage` | SPORT output storage / string | "" | shape [config:frames, param:channels] | Block-boundary update; array resource |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

