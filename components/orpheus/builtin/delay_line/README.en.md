# Independent channel delay

Component ID: `orpheus.builtin.delay_line`.

## Overview

Independent per-channel delay, supporting BULK vector or runtime common integer sample delay; switching preserves history

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |
| `delay_samples_slot` | input / bulk / i32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `max_delay_samples` | Max delay samples / int | 4800 | range [1, 192000] | Takes effect after restart/re-prepare |
| `delays_samples` | Delay samples per channel / string | "" | shape [param:channels] | Takes effect after restart/re-prepare; array resource |
| `delay_samples` | Common delay samples (-1 uses per-channel configuration) / int. Non-negative integer uniformly controls all channels and may not exceed this instance's max_delay_samples; -1 restores per-channel BULK config without clearing history | -1 | range [-1, 192000] | Immediate update; bindable control target |
| `delay_vector_mode` | Per-channel configuration type (0 float sample, 1 integer sample) / int | 0 | range [0, 1] | Takes effect after restart/re-prepare |
| `initial_delays_i32` | Initial integer delay array / string. Empty string keeps delays_i32 config array (default all zero); otherwise must provide a full integer CSV per channel count, only used for initialization | "" | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `delays_i32` | Integer delay samples per channel / int. int32 array, each element in 0..this instance's max_delay_samples; whole set validated and committed at block boundary without clearing history | [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0] | range [0, 192000]; shape [param:channels]; count 64 | Block-boundary update; bindable control target; control source; array resource |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

