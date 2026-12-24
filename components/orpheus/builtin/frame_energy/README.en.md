# Audio window total energy

Component ID: `orpheus.builtin.frame_energy`.

## Overview

Per-frame, per-channel in declared order accumulates squares within a fixed window, then accumulates in frame order to one f32 BULK scalar. Square, channel add and frame add each round; total starts at negative zero; no average, dB conversion, broadcast or cross-call accumulation. Input is interleaved f32 audio; window size is independent of call tempo. NULL output still validates input; zero processed does not write output.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × block_size param:frames | Triggers processing when data arrives |
| `out` | output / bulk / f32 | 1 ch × block_size 1 | Delivered on outlet #1 (divide 1) |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 128] | Takes effect after restart/re-prepare; changes port signature |
| `frames` | Window frames / int | 128 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

