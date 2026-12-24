# Half-complex spectrum packing

Component ID: `orpheus.builtin.halfcomplex_encode`.

## Overview

Explicit real-spectrum layout bridge; performs no IFFT, windowing, scaling or resampling. Input is unlabeled BULK, index=((batch*bins+bin)*2+real/imag component)*channels+channel. bins must strictly equal fft_size/2+1, declared separately for static port-size validation; missing bins or implicit padding not allowed. Output hc[k]=Re(k), hc[N-k]=Im(k); DC/Nyquist store only real part, their input imaginary parts do not participate in real-spectrum packing. Does not verify conjugate-symmetry semantics and is not suitable for general complex FFT preserving endpoint imaginary parts. out uses audio-type HC payload, spectrum has halfcomplex/frame_size tags; both outputs may connect. Each in delivery drives once, delivering out #1 then spectrum #2; failure stops later outputs immediately. Actual saved float32 slots are copied byte-for-byte, no persistent state; even fft_size from 2..65536. Does not change upstream delivery period; zero processed does not write output; unconnected output may be NULL; input/output and output-output memory overlap forbidden; validate all outputs before writing.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / bulk / f32 | param:channels ch × block_size param:bins*2*param:batches | Triggers processing when data arrives |
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × block_size param:fft_size*param:batches | Delivered on outlet #1 |
| `spectrum` | output / bulk / f32 | param:channels ch × block_size param:fft_size*param:batches | Delivered on outlet #2 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `fft_size` | Half-complex slots per frame / int | 256 | range [2, 65536] | Takes effect after restart/re-prepare; changes port signature |
| `batches` | Batch count / int | 1 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `bins` | Input bins / int | 129 | range [2, 32769] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

