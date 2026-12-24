# Real FFT

Component ID: `orpheus.builtin.rfft`.

## Overview

Real FFT with explicit fft_size and batches; full in payload drives once; after all results are written delivers out(1) then spectrum(2). spectrum is always unnormalized half-complex data; out selects half-complex / symmetric magnitude / symmetric power by output_mode.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × block_size param:fft_size*param:batches | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × block_size param:fft_size*param:batches | Delivered on outlet #1 |
| `spectrum` | output / bulk / f32 | param:channels ch × block_size param:fft_size*param:batches | Delivered on outlet #2 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `fft_size` | FFT size per frame / int | 256 | range [4, 1024] | Takes effect after restart/re-prepare; changes port signature |
| `batches` | Sequential batch count / int | 1 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `output_mode` | Output mode / string | halfcomplex | per declaration and algorithm validation | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

