# Trigger divider

Component ID: `orpheus.builtin.trigger_divider`.

## Overview

Counts each actually received trigger, delivering out synchronously only when the count phase matches. No PCM payload, timeline advance or rendezvous wait; downstream errors do not roll back consumed triggers. factor/phase are reconstruction parameters; reset restarts counting from phase 0.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / trigger | 1 ch × follows valid input/config | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `factor` | Divide ratio / int | 2 | range [1, 192000] | Takes effect after restart/re-prepare |
| `phase` | Delivery phase / int | 1 | range [0, 191999] | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

