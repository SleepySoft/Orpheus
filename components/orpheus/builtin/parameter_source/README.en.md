# Parameter source

Component ID: `orpheus.builtin.parameter_source`.

## Overview

Called by explicit drive, provides stored float, int and bool parameters through control links.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives; Optional |
| `audio_tick` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives; Optional |
| `next` | output / trigger | 1 ch × follows valid input/config | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Audio-driven channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `float_value` | Float value / float | 0.0 | per declaration and algorithm validation | Immediate update; control source |
| `int_value` | Integer value / int | 0 | per declaration and algorithm validation | Immediate update; control source |
| `bool_value` | Switch value / bool | false | per declaration and algorithm validation | Immediate update; control source |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

