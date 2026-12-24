# Audio data snapshot

Component ID: `orpheus.builtin.audio_bulk_snapshot`.

## Overview

Copies the audio block into a read-only compute data snapshot in the same call, then explicitly delivers out #1. Bit pattern and interleaved layout unchanged, no added block delay; not a clock source or control parameter link. elements is expected frames per channel, 0 follows actual audio; mismatch is explicitly rejected. Unconnected output only validates input without resuming; no in-place or partial overlap.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / bulk / f32 | param:channels ch × block_size in:block_size | Delivered on outlet #1 (divide 1) |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 22 | range [1, 128] | Takes effect after restart/re-prepare; changes port signature |
| `elements` | Expected frames (0 follows audio) / int | 0 | range [0, 65536] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

