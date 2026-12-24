# Complex gain and difference split

Component ID: `orpheus.builtin.complex_gain_split`.

## Overview

Each complex point first multiplies Re/Im separately by real gain to get reverb, then subtracts the rounded product from original Re/Im to get impulse. Preserves two float32 operations, not rewritten as (1-gain)*x or fused multiply-subtract; no gain clipping, smoothing or history. Complex layout index=(point*2+real/imag component)*channels+channel, gain index=point*channels+channel. elements covers all batches delivered this call, not time quantum; in drives, gain is latest side input. Delivers impulse #1 then reverb #2; failure stops later outputs immediately. IEEE special values propagate through native multiply/subtract. Both outputs may float independently; validate all outputs before writing; overlap with either input or the other output forbidden. No persistent algorithm state or runtime allocation.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / bulk / f32 | param:channels ch × block_size param:elements*2 | Triggers processing when data arrives |
| `gain` | input / bulk / f32 | param:channels ch × block_size param:elements | Latest-value input (does not drive processing) |
| `impulse` | output / bulk / f32 | param:channels ch × block_size param:elements*2 | Delivered on outlet #1 |
| `reverb` | output / bulk / f32 | param:channels ch × block_size param:elements*2 | Delivered on outlet #2 |
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 1 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `elements` | Complex points per channel / int | 129 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

