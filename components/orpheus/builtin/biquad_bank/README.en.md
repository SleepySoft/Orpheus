# Dual-stage biquad filter

Component ID: `orpheus.builtin.biquad_bank`.

## Overview

Two cascaded second-order filter stages, each with independent frequency, Q and gain, or five raw coefficients; supports DF1 or DF2T. Unlike configurable-stage iir_bank, this component is fixed at two stages.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 (divide 1) |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `fc0` | Stage 1 frequency / float | 1000.0 | unit Hz; range [20.0, 20000.0] | Takes effect after restart/re-prepare |
| `q0` | Stage 1 Q / float | 1.0 | range [0.1, 10.0] | Takes effect after restart/re-prepare |
| `gain_db0` | Stage 1 gain / float | 0.0 | unit dB; range [-24.0, 24.0] | Takes effect after restart/re-prepare |
| `fc1` | Stage 2 frequency / float | 3000.0 | unit Hz; range [20.0, 20000.0] | Takes effect after restart/re-prepare |
| `q1` | Stage 2 Q / float | 1.0 | range [0.1, 10.0] | Takes effect after restart/re-prepare |
| `gain_db1` | Stage 2 gain / float | 0.0 | unit dB; range [-24.0, 24.0] | Takes effect after restart/re-prepare |
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `form` | Filter structure / string | df2t | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `bq0_coefs` | Stage 1 coefficients / string | "" | per declaration and algorithm validation | Takes effect after restart/re-prepare; array resource |
| `bq1_coefs` | Stage 2 coefficients / string | "" | per declaration and algorithm validation | Takes effect after restart/re-prepare; array resource |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

