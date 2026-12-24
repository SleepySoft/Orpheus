# Cascaded biquad filter bank

Component ID: `orpheus.builtin.iir_bank`.

## Overview

Configurable-stage DF2T cascade; five coefficients in order [b0,b1,b2,a1,a2]; differs from direct-form polynomial iir

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |
| `ready` | output / trigger | 1 ch × follows valid input/config | Delivered on outlet #2 |
| `processing_enabled_slot` | input / bulk / i32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `num_stages` | Stages / int | 4 | range [1, 16] | Takes effect after restart/re-prepare |
| `coefs_mode` | Coefficient mode / string | shared | per declaration and algorithm validation | Takes effect after restart/re-prepare; changes port signature |
| `coefs` | Initial coefficients (unspecified part keeps unit sections) / string | 1,0,0,0,0 | per declaration and algorithm validation | Takes effect after restart/re-prepare; array resource |
| `initial_coefs_per_channel` | Per-channel initial coefficients (empty uses coefs) / string. per_channel mode uses compact CSV expanded by num_stages to a fixed 80-item span per channel; only the current mode's BULK slots are registered | "" | shape [param:channels, 16, 5] | Takes effect after restart/re-prepare; array resource |
| `processing_enabled` | Process enable (0 outputs positive zero and freezes history) / int | 1 | range [0, 1] | Immediate update; bindable control target; control source |
| `stages_per_channel` | Actual stages per channel (empty uses common stages) / string. When non-empty, strictly provide channels integers from 0 to num_stages; stage 0 copies bit-for-bit, unused stages neither read coefficients nor update history | "" | per declaration and algorithm validation | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.
