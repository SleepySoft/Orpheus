# Multi-channel FIR filter bank

Component ID: `orpheus.builtin.fir_bank`.

## Overview

Shared, per-channel, or index-selected coefficient set; preserves reverse accumulation and heterogeneous active taps; explicitly delivers downstream after completion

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
| `num_taps` | Per-channel coefficient span / int | 1 | range [1, 4096] | Takes effect after restart/re-prepare; changes port signature |
| `taps_per_channel` | Effective taps per channel (empty uses common span) / string | "" | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `coefs_mode` | Coefficient mode / string | shared | per declaration and algorithm validation | Takes effect after restart/re-prepare; changes port signature |
| `num_filters` | Number of coefficient sets (banked mode) / int | 1 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `filter_indices` | Initial coefficient set index (empty uses integer array) / string | "" | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `filter_indices_i32` | Active coefficient set index per channel / int | [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0] | range [0, 63]; shape [param:channels]; count 64 | Block-boundary update; bindable control target; control source; array resource |
| `coefs` | Initial coefficients (newest sample to oldest sample) / string. All three modes may provide initial values; empty values give a unit impulse per group | "" | shape [param:num_taps] | Takes effect after restart/re-prepare; array resource |
| `initial_coefs_per_channel` | Per-channel initial coefficients (empty uses coefs) / string | "" | shape [param:channels, param:num_taps] | Takes effect after restart/re-prepare; array resource |
| `initial_coefs_banked` | Initial coefficient set values (empty uses coefs) / string | "" | shape [param:num_filters, param:num_taps] | Takes effect after restart/re-prepare; array resource |
| `processing_enabled` | Process enable (0 outputs positive zero and freezes history) / int | 1 | range [0, 1] | Immediate update; bindable control target; control source |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

