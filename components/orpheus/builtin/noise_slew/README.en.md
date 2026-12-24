# Sample-wise slew rate limit

Component ID: `orpheus.builtin.noise_slew`.

## Overview

Sample-wise slew limiter; stores last output per channel and limits increment by rise/fall rate. Rate divided by prepare sample rate gives per-sample limit; runtime rate changes update limit without clearing history. Preserves per-step float32 arithmetic and NaN propagation; not noise detection. Supports exact in-place, rejects partial overlap.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 (divide 1) |
| `rise_rate_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `fall_rate_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `rise_rate` | Rise rate / float | 1.0 | unit /s; range [0.0001, 100.0] | Smoothed update per implementation |
| `fall_rate` | Fall rate / float | 1.0 | unit /s; range [0.0001, 100.0] | Smoothed update per implementation |
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

