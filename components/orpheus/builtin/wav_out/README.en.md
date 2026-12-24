# WAV file output

Component ID: `orpheus.builtin.wav_out`.

## Overview

Offline WAV endpoint; in arrivals only buffer audio without resuming; host writes to disk when finishing with destroy. Keeps 16M-sample session capacity, errors explicitly when exceeded without silent truncation; process does not allocate or write files. sample_rate=0 follows input; empty path only collects then releases without creating a file.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `file_path` | File path / string | "" | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `channels` | Channels / int | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `sample_rate` | Sample rate (0=follow input) / int | 0 | range [0, 2147483647] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

