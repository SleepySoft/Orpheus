# One-shot delay

Component ID: `orpheus.builtin.one_shot`.

## Overview

After start triggers, waits delay ticks and sends one trigger on out; delay=0 fires on the same tick. Another start while timing does not retrigger (first request kept); reset cancels immediately. With repeat=true, auto-reloads by delay after firing for periodic one-shot. When multiple entries deliver in one call, settle in reset > start > tick order. Pure trigger output with no payload and no timeline advance.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `start` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `reset` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives; Optional |
| `out` | output / trigger | 1 ch × follows valid input/config | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `delay` | Delay (steps) / int | 1 | range [0, 2147483647] | Block-boundary update |
| `repeat` | Auto reload / bool | false | per declaration and algorithm validation | Block-boundary update |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

