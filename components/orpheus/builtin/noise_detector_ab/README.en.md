# Dual-end noise and distortion estimation

Component ID: `orpheus.builtin.noise_detector_ab`.

## Overview

ref is data-only, in drives explicit FFT batches of cross-power spectrum and coherence estimation; per-window noise ratio, pass-through with delivery, JSON generated only in non-realtime getter

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `ref` | input / audio / f32 | param:channels ch × block_size param:fft_size*param:batches | input |
| `in` | input / audio / f32 | param:channels ch × block_size param:fft_size*param:batches | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × block_size param:fft_size*param:batches | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `fft_size` | FFT window size / int | 128 | range [4, 4096] | Takes effect after restart/re-prepare; changes port signature |
| `batches` | Sequential window count / int | 1 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `smoothing` | Smoothing windows / int | 16 | range [1, 128] | Takes effect after restart/re-prepare |
| `threshold_db` | Distortion/noise threshold / float | -40.0 | unit dB; range [-120.0, 0.0] | Takes effect after restart/re-prepare |
| `time_thres` | Time-domain residual threshold / float | 0.02 | range [0.0, 1.0] | Takes effect after restart/re-prepare |
| `thd_n_db` | Distortion + noise / float | 0.0 | per declaration and algorithm validation | Block-boundary update; read-only |
| `noise_frames` | Noise windows / int | 0 | per declaration and algorithm validation | Block-boundary update; read-only |
| `noise_ratio` | Noise ratio / float | 0.0 | per declaration and algorithm validation | Block-boundary update; read-only |
| `clicks` | Spike count / int | 0 | per declaration and algorithm validation | Block-boundary update; read-only |
| `residue_pk` | Residual peak / float | 0.0 | per declaration and algorithm validation | Block-boundary update; read-only |
| `detail` | Band details / string | {} | per declaration and algorithm validation | Block-boundary update; read-only |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

