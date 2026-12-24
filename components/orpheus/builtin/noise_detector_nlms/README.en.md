# NLMS residual analysis

Component ID: `orpheus.builtin.noise_detector_nlms`.

## Overview

ref is data-only / in drives NLMS to learn the linear path, passes the measured signal through and reports residual/ERLE; residual includes model mismatch and non-convergence error and is not standard THD+N

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `ref` | input / audio / f32 | param:channels ch × follows valid input/config | input |
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `filter_length` | Filter length / int | 64 | range [1, 4096] | Takes effect after restart/re-prepare |
| `step_size` | Step size / float | 0.1 | range [0.0, 1.0] | Takes effect after restart/re-prepare |
| `leakage` | Leak factor / float | 1.0 | range [0.0, 1.0] | Takes effect after restart/re-prepare |
| `eps` | Regularization / float | 1e-06 | range [1e-12, 1.0] | Takes effect after restart/re-prepare |
| `time_thres` | Time-domain residual threshold / float | 0.02 | range [0.0, 1.0] | Takes effect after restart/re-prepare |
| `frame_thres_db` | Call residual budget (dB) / float | -25.0 | unit dB; range [-120.0, 0.0] | Takes effect after restart/re-prepare |
| `residue_db` | Residual energy (dB) / float | 0.0 | per declaration and algorithm validation | Block-boundary update; read-only |
| `erle_db` | ERLE(dB) / float | 0.0 | per declaration and algorithm validation | Block-boundary update; read-only |
| `noise_frames` | Noise calls / int | 0 | per declaration and algorithm validation | Block-boundary update; read-only |
| `noise_ratio` | Noise ratio / float | 0.0 | per declaration and algorithm validation | Block-boundary update; read-only |
| `clicks` | Spike count / int | 0 | per declaration and algorithm validation | Block-boundary update; read-only |
| `residue_pk` | Residual peak / float | 0.0 | per declaration and algorithm validation | Block-boundary update; read-only |
| `detail` | Details / string | {} | per declaration and algorithm validation | Block-boundary update; read-only |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

