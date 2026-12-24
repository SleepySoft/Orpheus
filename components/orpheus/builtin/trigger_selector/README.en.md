# Divider tick picker

Component ID: `orpheus.builtin.trigger_selector`.

## Overview

Cycles the tick pattern on each received trigger, left to right: 1 passes, 0 skips. 01 passes every second tick; 0111 skips the first of every four. Pure trigger only, no data carried; reset restarts at first pattern bit.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / trigger | 1 ch × follows valid input/config | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `pattern` | Tick pattern (0 skip, 1 execute) / string | 01 | per declaration and algorithm validation | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

