# Coherence matrix

Component ID: `orpheus.builtin.coherence_matrix`.

## Overview

Per-channel FFT and cross-power spectrum EMA for explicit fft_size payload; audio is pass-through with delivery; coherence matrix and history read in non-realtime getter

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × block_size param:fft_size | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × block_size param:fft_size | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [2, 10] | Takes effect after restart/re-prepare; changes port signature |
| `fft_size` | FFT size / int | 128 | range [4, 4096] | Takes effect after restart/re-prepare; changes port signature |
| `smoothing` | Smoothing blocks / int | 8 | range [1, 128] | Takes effect after restart/re-prepare |
| `coherence` | Coherence matrix / string | {} | per declaration and algorithm validation | Block-boundary update; read-only |
| `history` | Coherence history / string | [] | per declaration and algorithm validation | Block-boundary update; read-only |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

