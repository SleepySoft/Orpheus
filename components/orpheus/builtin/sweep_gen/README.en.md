# Sweep signal source

Component ID: `orpheus.builtin.sweep_gen`.

## Overview

Generates linear or logarithmic swept sine audio, reporting progress and current frequency; start/end frequency, duration, amplitude and sample rate are configurable.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |
| `amplitude_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `progress` | Sweep progress / float | 0.0 | per declaration and algorithm validation | Immediate update; read-only |
| `current_freq` | Current frequency / float | 0.0 | per declaration and algorithm validation | Immediate update; read-only |
| `sample_rate` | Sample rate / int | 48000 | unit Hz; range [8000, 192000] | Takes effect after restart/re-prepare; changes port signature |
| `start_freq` | Start frequency / float | 20.0 | unit Hz; range [1.0, 20000.0] | Takes effect after restart/re-prepare |
| `end_freq` | End frequency / float | 20000.0 | unit Hz; range [1.0, 20000.0] | Takes effect after restart/re-prepare |
| `duration_s` | Sweep duration / float | 5.0 | unit s; range [0.1, 300.0] | Takes effect after restart/re-prepare |
| `amplitude` | Magnitude / float | 0.7 | range [0.0, 1.0] | Smoothed update per implementation |
| `log_scale` | Log sweep / bool | true | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

