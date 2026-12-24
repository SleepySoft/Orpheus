# Timer

Component ID: `orpheus.builtin.timer`.

## Overview

On start, loads duration and begins countdown; each tick trigger advances one time step; when remaining reaches zero, sends one trigger on out and stops. reset aborts immediately (remaining cleared, no trigger). Multiple entries in one call settle in reset > start > tick order. remaining outputs current remaining steps (0 means not timing) for UI/downstream observation; duration is stateless configuration, runtime state is observed only via remaining and never written back. Pure trigger output with no payload and no timeline advance.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `start` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `reset` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives; Optional |
| `out` | output / trigger | 1 ch × follows valid input/config | Delivered on outlet #1 |
| `remaining` | output / bulk / i32 | 1 ch × block_size 1 | Delivered on outlet #2 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `duration` | Timing duration (steps) / int | 1 | range [1, 2147483647] | Block-boundary update |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

