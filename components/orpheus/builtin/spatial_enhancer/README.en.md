# M/S stereo width adjustment

Component ID: `orpheus.builtin.spatial_enhancer`.

## Overview

Same-frame M/S spatial enhancement: side width, high-pass clarity and mono blend; three knobs smoothed per sample, preserving original high-pass recursion and float32 operation order. Each in arrival computes then explicitly delivers out #1 with no time-domain latency; no in-place or partial overlap; out-of-range parameters are explicitly rejected.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 (divide 1) |
| `width_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `air_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `mono_mix_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `width` | Width / float | 1.0 | range [0.0, 4.0] | Smoothed update per implementation |
| `air` | Clarity / float | 0.0 | range [0.0, 1.0] | Smoothed update per implementation |
| `mono_mix` | Mono compatible / float | 1.0 | range [0.0, 1.0] | Smoothed update per implementation |
| `air_fc` | Clarity cutoff frequency / float | 6000.0 | unit Hz; range [500.0, 15000.0] | Takes effect after restart/re-prepare |
| `channels` | Channels / int | 2 | range [2, 2] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

