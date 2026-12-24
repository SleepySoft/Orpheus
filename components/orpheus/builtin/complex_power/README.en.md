# Complex power and dB energy

Component ID: `orpheus.builtin.complex_power`.

## Overview

Point-wise re*re+im*im over Re/Im interleaved BULK, preserving two multiply roundings; no fused multiply-add. Each batch/channel starts at negative zero and accumulates in bin order; energy=log10f(sum+epsilon)*10.0f. No mean, FFT-length division, spectrum scaling or NaN/Inf truncation; epsilon finite and non-negative. Index=((batch*bins+point)*2+real/imag component)*channels+channel. Batches reduce independently, not pooling batches into one energy; array size does not change timeline. Each in delivery drives once, delivering from power out #1 then energy out #2; failure stops later outputs immediately. Both outputs may float; validate all outputs before writing; overlap with input or the other output forbidden. No persistent algorithm state or runtime allocation; zero processed does not write output.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / bulk / f32 | param:channels ch × block_size param:bins*2*param:batches | Triggers processing when data arrives |
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `power` | output / bulk / f32 | param:channels ch × block_size param:bins*param:batches | Delivered on outlet #1 |
| `energy` | output / bulk / f32 | param:channels ch × block_size param:batches | Delivered on outlet #2 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 1 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `bins` | Complex points per batch / int | 129 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |
| `batches` | Batch count / int | 1 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `epsilon` | Log offset / float | 2.22044605e-16 | range [0.0, 3.4028234663852886e+38] | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

