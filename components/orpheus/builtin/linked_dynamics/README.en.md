# Linked compression and look-ahead peak limiting

Component ID: `orpheus.builtin.linked_dynamics`.

## Overview

Driven only by in. By default detects the main signal; with external_key=true, a same-time key must be delivered before in. key stores only peak values, max 2048 frames; out-of-time, missing, overwritten or non-finite audio is rejected, never reusing the previous block. Computes one all-channel gain per frame from max absolute value; after compression applies a fixed 48-frame look-ahead sample-peak limiter on the main signal. Outputs 48 zero frames at start and explicitly appends 48 zero frames to drain at end; no zero-latency bypass. Not true-peak and not physical speaker protection.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `key` | input / audio / f32 | param:key_channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |
| `threshold_db_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `ratio_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `attack_ms_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `release_ms_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `peak_release_ms_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Main channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `external_key` | Enable external sync sidechain / bool | false | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `key_channels` | External sidechain channels / int | 1 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `threshold_db` | Compression threshold / float | -18.0 | unit dBFS; range [-96.0, 0.0] | Block-boundary update |
| `ratio` | Compression ratio (1 = limiter only) / float | 4.0 | range [1.0, 100.0] | Block-boundary update |
| `attack_ms` | Compressor attack time / float | 5.0 | unit ms; range [0.0, 2000.0] | Block-boundary update |
| `release_ms` | Compressor release time / float | 100.0 | unit ms; range [0.0, 10000.0] | Block-boundary update |
| `ceiling_db` | Sample peak ceiling / float | -1.0 | unit dBFS; range [-48.0, 0.0] | Takes effect after restart/re-prepare |
| `peak_release_ms` | Limiter release time / float | 50.0 | unit ms; range [0.0, 5000.0] | Block-boundary update |
| `gain_reduction_db` | Max total attenuation this block / float | 0.0 | unit dB; per declaration and algorithm validation | Immediate update; read-only |
| `peak_reduction_db` | Max limiter attenuation this block / float | 0.0 | unit dB; per declaration and algorithm validation | Immediate update; read-only |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

