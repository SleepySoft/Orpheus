# Array stepped slice

Component ID: `orpheus.builtin.bulk_slice`.

## Overview

Treats interleaved f32 input as a linear slot array: out[i]=in[offset+i*stride], then interprets layout by output channels. Copies original bit pattern; no computation, complex decode, zero padding or call-period change; last accessed slot must be within input range. Input required; NULL output allowed but input still validated; input/output overlap forbidden. Invalid configuration does not modify existing configuration.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / bulk / f32 | param:input_channels ch × block_size param:input_elements | Triggers processing when data arrives |
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / bulk / f32 | param:channels ch × block_size param:elements | Delivered on outlet #1 (divide 1) |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `input_channels` | Input channels / int | 1 | range [1, 128] | Takes effect after restart/re-prepare; changes port signature |
| `input_elements` | Input elements per channel / int | 129 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |
| `channels` | Output channels / int | 1 | range [1, 128] | Takes effect after restart/re-prepare; changes port signature |
| `elements` | Output elements per channel / int | 129 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |
| `offset` | First slot index / int | 0 | range [0, 2147483647] | Takes effect after restart/re-prepare |
| `stride` | Slot stride / int | 1 | range [1, 2147483647] | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

