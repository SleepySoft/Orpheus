# Per-sample gain envelope

Component ID: `orpheus.builtin.one_pole_envelope`.

## Overview

No cross-call state; explicit start value recurses per sample as (1-alpha)*target+alpha*gain, holding start value when frozen. Audio reference determines frame length and sample rate; when driven by a start value, audio input is data-only. Publishes original audio, same-rate envelope and last-sample gain.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `start` | input / bulk / f32 | param:channels ch × block_size 1 | Triggers processing when data arrives |
| `target` | input / bulk / f32 | param:channels ch × block_size 1 | input |
| `alpha` | input / bulk / f32 | 1 ch × block_size 1 | input |
| `freeze` | input / bulk / i32 | 1 ch × block_size 1 | input |
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |
| `gains` | output / bulk / f32 | param:channels ch × block_size 1 | Delivered on outlet #2 |
| `audio` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #3 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Envelope channels / int | 20 | range [1, 128] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

