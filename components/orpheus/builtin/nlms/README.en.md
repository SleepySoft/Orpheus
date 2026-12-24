# Normalized least mean squares

Component ID: `orpheus.builtin.nlms`.

## Overview

Per-channel external-error NLMS; each ref arrival computes old-weight output then updates with external error err; unconnected err neither updates nor leaks

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `ref` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `err` | input / audio / f32 | param:channels ch × follows valid input/config | input |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `filter_length` | Filter length / int | 32 | range [1, 4096] | Takes effect after restart/re-prepare; changes port signature |
| `step_size` | Step size / float | 0.01 | range [0.0, 2.0] | Takes effect after restart/re-prepare |
| `leakage` | Leak factor / float | 1.0 | range [0.0, 1.0] | Takes effect after restart/re-prepare |
| `eps` | Regularization / float | 1e-06 | range [1e-12, 1.0] | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

