# Direct-form arbitrary-order IIR

Component ID: `orpheus.builtin.iir`.

## Overview

Normalized direct-form II transposed IIR preserving polynomial order and state recursion, not converted to biquad cascade

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |
| `processing_enabled_slot` | input / bulk / i32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `order` | Polynomial order / int | 1 | range [1, 16] | Takes effect after restart/re-prepare |
| `coefs_mode` | Coefficient mode / string | shared | per declaration and algorithm validation | Takes effect after restart/re-prepare; changes port signature |
| `coefs` | Coefficients (b0..bN, then a1..aN, a0 fixed 1) / string | 1,0,0 | per declaration and algorithm validation | Takes effect after restart/re-prepare; array resource |
| `initial_coefs_per_channel` | Per-channel initial coefficients (empty uses coefs) / string. In per_channel mode, non-empty values override the coefs initial values; compact CSV expands to fixed 33 items per channel as 2*order+1 entries | "" | shape [param:channels, 33] | Takes effect after restart/re-prepare; array resource |
| `processing_enabled` | Process enable (0 outputs positive zero and freezes history) / int | 1 | range [0, 1] | Immediate update; bindable control target; control source |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

