# FxLMS adaptive FIR core

Component ID: `orpheus.builtin.adaptive_fir`.

## Overview

On each x arrival computes output using the raw reference and updates weights with deriv; err is the target mic d, internal error d-secondary_gain*y

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `x` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `deriv` | input / audio / f32 | param:channels ch × follows valid input/config | input |
| `err` | input / audio / f32 | param:channels ch × follows valid input/config | input |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 1 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `filter_length` | Order / int | 128 | range [1, 1024] | Takes effect after restart/re-prepare |
| `step_size` | Step size / float | 0.05 | range [0.0, 2.0] | Takes effect after restart/re-prepare |
| `leakage` | Leak factor / float | 1.0 | range [0.0, 1.0] | Takes effect after restart/re-prepare |
| `eps` | Regularization / float | 1e-06 | range [1e-12, 1.0] | Takes effect after restart/re-prepare |
| `secondary_gain` | Secondary path gain / float | 1.0 | range [0.0, 10.0] | Takes effect after restart/re-prepare |
| `conv_metric` | Convergence metric / float | 0.0 | per declaration and algorithm validation | Immediate update; read-only |
| `detail` | Details / string | {} | per declaration and algorithm validation | Immediate update; read-only |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

