# Edge detection

Component ID: `orpheus.builtin.edge_detect`.

## Overview

Each tick samples in gate (i32, non-zero is active level) and compares with previous tick: mode=0 any change triggers, 1 rising edge only (0→non-zero), 2 falling edge only (non-zero→0). First tick only registers without reporting to avoid false triggers after prepare/reset. Pure trigger output with no payload and no timeline advance.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `in` | input / bulk / i32 | 1 ch × block_size 1 | Latest-value input (does not drive processing) |
| `out` | output / trigger | 1 ch × follows valid input/config | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `mode` | Edge mode / int | 0 | range [0, 2] | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

