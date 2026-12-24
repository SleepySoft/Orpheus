# Single-ended noise feature detection

Component ID: `orpheus.builtin.noise_detector`.

## Overview

Spectral flatness, noise floor, same-channel spikes and cumulative clipping ratio of explicit FFT windows and batches; pass-through with delivery; JSON generated only in non-realtime getter

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × block_size param:fft_size*param:batches | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × block_size param:fft_size*param:batches | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `fft_size` | FFT window size / int | 128 | range [4, 4096] | Takes effect after restart/re-prepare; changes port signature |
| `batches` | Sequential window count / int | 1 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `clip_level` | Clipping threshold / float | 0.999 | range [0.0, 1.0] | Takes effect after restart/re-prepare |
| `click_thres` | Spike threshold / float | 0.3 | range [0.0, 1.0] | Takes effect after restart/re-prepare |
| `flatness` | Spectral flatness / float | 0.0 | per declaration and algorithm validation | Block-boundary update; read-only |
| `noise_floor_db` | Noise floor / float | 0.0 | per declaration and algorithm validation | Block-boundary update; read-only |
| `clicks` | Spike count / int | 0 | per declaration and algorithm validation | Block-boundary update; read-only |
| `clip_pct` | Clipping ratio / float | 0.0 | per declaration and algorithm validation | Block-boundary update; read-only |
| `detail` | Details / string | {} | per declaration and algorithm validation | Block-boundary update; read-only |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

