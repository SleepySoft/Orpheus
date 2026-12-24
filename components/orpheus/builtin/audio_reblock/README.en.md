# Tick-pick reblocking

Component ID: `orpheus.builtin.audio_reblock`.

## Overview

Same-sample-rate reblocking; in writes full small blocks each time, tick reads full output blocks after tick selection and delivers.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio | 1 ch × follows valid input/config | output |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `input_frames` | Frames written per call / int | 24 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |
| `output_frames` | Frames delivered per call / int | 32 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |
| `capacity_frames` | Buffer capacity (frames) / int | 64 | range [1, 1048576] | Takes effect after restart/re-prepare |
| `pattern` | Tick pattern (0 skip, 1 execute) / string | 0111 | per declaration and algorithm validation | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

