# SPORT/TDM input

Component ID: `orpheus.builtin.sport_tdm_in`.

## Overview

SPORT/TDM DMA slot to in-graph interleaved f32 input boundary; physical slot mapping and format are configured by top-level sport_bindings. The generated SPORT adapter decodes slots and submits a full block via out's samples binding and sets ready, then advances the owning Task. After one consume, clears ready and really delivers out; never repeats old blocks or zero-pads fake capture; missing blocks saturate-count underruns and report an error.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Logical channels / int. In-graph logical channel count; unrelated to total SPORT TDM slots, which are declared by top-level sport_bindings | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `sample_rate` | Sample rate / int. Graph port sample rate; must match its clock domain and Task | 48000 | unit Hz; range [1000, 384000] | Takes effect after restart/re-prepare; changes port signature |
| `clock_domain` | Clock domain / string. Clock domain identifier of the node; compiler uses it for clock-chain grouping; the component does not interpret its value | "" | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `ready` | Host has submitted a full new block / bool | false | per declaration and algorithm validation | Immediate update |
| `underruns` | Underrun count / int | 0 | per declaration and algorithm validation | Immediate update; read-only |
| `audio_storage` | SPORT input storage / string | "" | shape [config:frames, param:channels] | Block-boundary update; array resource |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

