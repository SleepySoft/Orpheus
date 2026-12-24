# Threshold exceeded

Component ID: `orpheus.builtin.threshold_cross`.

## Overview

Schmitt comparator: samples in (f32) each tick. Below threshold-hysteresis is low, above threshold is high, in between holds previous level. mode=0 rising edge triggers, 1 falling edge, 2 both. First tick only initializes level from in without reporting. level outputs a persistent i32 gate (1 high, 0 low). Pure trigger output with no payload and no timeline advance.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `in` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing) |
| `out` | output / trigger | 1 ch × follows valid input/config | Delivered on outlet #1 |
| `level` | output / bulk / i32 | 1 ch × block_size 1 | Delivered on outlet #2 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `threshold` | Threshold / float | 0.5 | per declaration and algorithm validation | Block-boundary update |
| `hysteresis` | Hysteresis / float | 0.0 | per declaration and algorithm validation | Block-boundary update |
| `mode` | Edge mode / int | 2 | range [0, 2] | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

