# Pure task-driven source

Component ID: `orpheus.builtin.task_source`.

## Overview

Each host advance really delivers out(1) once; trigger only, no PCM buffer. Positive period_frames declares whole-frame tempo, otherwise uses frequency_hz; the component does not time, create threads or wait downstream. Connect consumers' drive entries with explicit trigger interfaces; division must use trigger_divider.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `out` | output / trigger | 1 ch × follows valid input/config | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `frequency_hz` | Drive frequency / int | 100 | unit Hz; range [1, 192000] | Takes effect after restart/re-prepare |
| `period_frames` | Whole-frame period (0=by frequency) / int | 0 | unit frames; range [0, 192000] | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

