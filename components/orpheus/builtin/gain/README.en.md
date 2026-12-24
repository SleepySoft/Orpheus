# Gain

Component ID: `orpheus.builtin.gain`.

## Overview

Audio gain processing: supports shared dB gain, shared linear target or per-channel linear coefficients, smoothed by selected mode; does not measure loudness or auto-compute compensation targets.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |
| `gain_db_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `gain_db` | Gain / float | 0.0 | unit dB; range [-96.0, 24.0] | Smoothed update per implementation; bindable control target |
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `smoothing_ms` | Smoothing time / float | 5.0 | unit ms; range [0.0, 1000.0] | Takes effect after restart/re-prepare |
| `gain_mode` | Gain mode (0=dB, 1=shared linear, 2=per-channel linear) / int | 0 | range [0, 2] | Takes effect after restart/re-prepare |
| `gain_linear` | Linear target gain / float. Only effective in linear mode; allows zero and negative values; computed once per frame and applied to all channels together | 1.0 | per declaration and algorithm validation | Smoothed update per implementation; bindable control target |
| `linear_b0` | Linear control smoothing numerator / float | 1.0 | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `linear_a1` | Linear control smoothing feedback coefficient / float. Linear mode recurses y=b0*target+z, z=-a1*y; requires -1<a1<1. When b0=1 and a1=0, multiplies directly without smoothing | 0.0 | range [-1.0, 1.0] | Takes effect after restart/re-prepare |
| `gains` | Per-channel linear gain / string. Used by mode 2; empty CSV means all 1, non-empty strictly requires channels finite values. Runtime writes the whole float BULK of the same name; no dB conversion or smoothing | "" | shape [param:channels] | Takes effect after restart/re-prepare; array resource |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

