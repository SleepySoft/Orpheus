# Second-order filter (Biquad)

Component ID: `orpheus.builtin.biquad`.

## Overview

Single-stage second-order IIR filter with low-pass, high-pass, band-pass, notch, peaking and shelf responses; frequency, Q and gain determine coefficients; optional DF1 or DF2T structure. Biquad means both numerator and denominator are quadratic, not two second-order stages.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 (divide 1) |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `type` | Filter type / string | lowpass | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `fc` | Cutoff frequency / float | 1000.0 | unit Hz; range [20.0, 20000.0] | Takes effect after restart/re-prepare |
| `q` | Q / float | 0.707 | range [0.1, 10.0] | Takes effect after restart/re-prepare |
| `gain_db` | Gain / float | 0.0 | unit dB; range [-24.0, 24.0] | Takes effect after restart/re-prepare |
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `form` | Filter structure / string | df2t | per declaration and algorithm validation | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

