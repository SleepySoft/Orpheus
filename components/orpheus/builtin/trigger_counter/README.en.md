# Trigger counter

Component ID: `orpheus.builtin.trigger_counter`.

## Overview

Each tick increments count by one; when reaching target, fires one trigger on out. With wrap=true, clears and restarts (periodic every target ticks); otherwise stops at target without firing until reset. count outputs current count for UI/downstream observation. Pure trigger output with no payload and no timeline advance.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `reset` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives; Optional |
| `out` | output / trigger | 1 ch × follows valid input/config | Delivered on outlet #1 |
| `count` | output / bulk / i32 | 1 ch × block_size 1 | Delivered on outlet #2 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `target` | Count target / int | 4 | range [1, 2147483647] | Block-boundary update |
| `wrap` | Loop after reaching target / bool | true | per declaration and algorithm validation | Block-boundary update |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

