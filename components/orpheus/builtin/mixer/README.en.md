# Two-way weighted mix

Component ID: `orpheus.builtin.mixer`.

## Overview

Two same-channel audio signals multiplied by gain0/gain1 then summed; computes and explicitly delivers out #1 on either input arrival, no rendezvous or dedup. Preserves original per-sample gain approach and float32 mul-then-add order; no in-place or partial overlap; both inputs required, not arbitrary channel matrix routing.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in0` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `in1` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 (divide 1) |
| `gain0_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `gain1_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `gain0` | Gain 0 / float | 0.0 | unit dB; range [-96.0, 24.0] | Smoothed update per implementation |
| `gain1` | Gain 1 / float | 0.0 | unit dB; range [-96.0, 24.0] | Smoothed update per implementation |
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

