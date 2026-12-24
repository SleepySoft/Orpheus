# Mid tone control

Component ID: `orpheus.builtin.midrange`.

## Overview

Second-order band-pass shelf tone control (Direct Form II Transposed + gain ramp), flat at gain_db=0

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 (divide 1) |
| `gain_db_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `gain_db` | Gain / float | 0.0 | unit dB; range [-12.0, 12.0] | Smoothed update per implementation |
| `fc` | Center frequency / float | 1000.0 | unit Hz; range [200.0, 8000.0] | Takes effect after restart/re-prepare |
| `q` | Q factor / float | 1.0 | range [0.1, 10.0] | Takes effect after restart/re-prepare |
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `ramp_ms` | Ramp time / float | 50.0 | unit ms; range [0.0, 1000.0] | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

