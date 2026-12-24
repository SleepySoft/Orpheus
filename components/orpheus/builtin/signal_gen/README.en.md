# Sine signal source

Component ID: `orpheus.builtin.signal_gen`.

## Overview

Generates multichannel sine audio from frequency, amplitude, sample rate and duration; not an arbitrary waveform generator; use sweep_gen for sweeps.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |
| `amplitude_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `sample_rate` | Sample rate / int | 48000 | unit Hz; range [8000, 192000] | Takes effect after restart/re-prepare; changes port signature |
| `frequency` | Frequency / float | 440.0 | unit Hz; range [1.0, 20000.0] | Takes effect after restart/re-prepare |
| `amplitude` | Magnitude / float | 0.5 | range [0.0, 1.0] | Smoothed update per implementation |
| `duration_s` | Run duration / float | 10.0 | unit s; range [0.0, 3600.0] | Takes effect after restart/re-prepare |
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

