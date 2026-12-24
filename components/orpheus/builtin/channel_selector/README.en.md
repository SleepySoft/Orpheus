# Dual-source channel selector

Component ID: `orpheus.builtin.channel_selector`.

## Overview

Selects by runtime integer index from A followed by B logical channel space, with optional per-channel linear gain. Each entry processes its current visible input without waiting; invalid or unconnected input outputs positive zero with no multiply. Output/input overlap forbidden.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `a` | input / audio / f32 | param:channels_a ch × follows valid input/config | Triggers processing when data arrives |
| `b` | input / audio / f32 | param:channels_b ch × follows valid input/config | Triggers processing when data arrives |
| `base` | input / audio / f32 | param:channels_out ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels_out ch × follows valid input/config | Delivered on outlet #1 (divide 1) |
| `enabled_slot` | input / bulk / i32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels_a` | A input channels / int | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `channels_b` | B input channels / int | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `channels_out` | Output channels / int | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `index_base` | Index base / int | 0 | range [0, 1] | Takes effect after restart/re-prepare |
| `high_index_policy` | Positive out-of-range policy / int | 0 | range [0, 1] | Takes effect after restart/re-prepare |
| `apply_gain` | Apply per-channel gain / bool | false | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `indices` | Initial channel index / string. Empty CSV maps sequentially from index_base; non-empty strictly requires channels_out items, preserving negative values and int32 extremes without float conversion | "" | shape [param:channels_out] | Takes effect after restart/re-prepare; array resource |
| `gains` | Initial per-channel linear gain / string. Empty CSV means all 1; non-empty strictly requires channels_out finite values. Without gain, copies selected input byte-for-byte | "" | shape [param:channels_out] | Takes effect after restart/re-prepare; array resource |
| `accumulate` | Superimpose onto base input / bool | false | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `enabled` | Select branch enable / bool | true | per declaration and algorithm validation | Block-boundary update; bindable control target |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

