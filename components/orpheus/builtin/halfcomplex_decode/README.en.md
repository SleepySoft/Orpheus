# Half-complex spectrum unpacking

Component ID: `orpheus.builtin.halfcomplex_decode`.

## Overview

Explicit layout bridge, no repeated FFT, windowing, scaling or resampling. Each batch has N slots half-complex hc[k]=Re(k), hc[N-k]=Im(k); selects bins non-negative bins starting at first_bin, outputs channel-interleaved Re/Im arrays; index=((batch*bins+bin)*2+real/imag component)*channels+channel. DC/Nyquist imaginary parts are positive zero; all other bit patterns preserved byte-for-byte. in accepts audio-type half-complex payload, spectrum accepts compute data with halfcomplex tag; exactly one must connect. out is complex bulk without layout tag, not PCM, and does not change upstream delivery period. FFT length must be even 2..65536 and bin range within 0..N/2; batches share one delivery, no persistent algorithm state. Zero processed does not write output, unconnected output may be NULL; input/output memory overlap forbidden; bad input does not modify output. Optional tick is an i32 single-item successful-processing flag, written 1 on each non-zero valid call; only establishes same-Task call dependency, does not count, act as clock or cross-Task sync. Validate all outputs first, tick and other buffers may not overlap. Actual data delivery drives once, delivering out #1 then tick #2; failure stops later outputs immediately.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × block_size param:fft_size*param:batches | Triggers processing when data arrives |
| `spectrum` | input / bulk / f32 | param:channels ch × block_size param:fft_size*param:batches | Triggers processing when data arrives |
| `run` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / bulk / f32 | param:channels ch × block_size param:bins*2*param:batches | Delivered on outlet #1 |
| `tick` | output / bulk / i32 | 1 ch × block_size 1 | Delivered on outlet #2 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `fft_size` | Half-complex slots per frame / int | 256 | range [2, 65536] | Takes effect after restart/re-prepare; changes port signature |
| `batches` | Batch count / int | 1 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `first_bin` | First bin (0-based) / int | 0 | range [0, 32768] | Takes effect after restart/re-prepare; changes port signature |
| `bins` | Output bins / int | 129 | range [1, 32769] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

