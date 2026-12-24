# Real IFFT

Component ID: `orpheus.builtin.ifft`.

## Overview

Half-complex real IFFT with explicit fft_size and batches, including 1/N normalization. Exactly one of in audio view or spectrum half-complex BULK view must be connected; valid input drives once and explicitly delivers out #1.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × block_size param:fft_size*param:batches | Triggers processing when data arrives |
| `spectrum` | input / bulk / f32 | param:channels ch × block_size param:fft_size*param:batches | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × block_size param:fft_size*param:batches | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `fft_size` | FFT size per frame / int | 256 | range [4, 1024] | Takes effect after restart/re-prepare; changes port signature |
| `batches` | Sequential batch count / int | 1 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

