# Change detection

Component ID: `orpheus.builtin.changed`.

## Overview

Each tick samples in (f32) and bit-compares with previous tick; any bit change (including NaN payload change) fires one trigger on out. First tick only registers without reporting to avoid false triggers after prepare/reset. Pure trigger output with no payload and no timeline advance.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `in` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing) |
| `out` | output / trigger | 1 ch × follows valid input/config | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

