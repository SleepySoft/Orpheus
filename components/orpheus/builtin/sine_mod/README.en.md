# Sine and periodic-table modulation

Component ID: `orpheus.builtin.sine_mod`.

## Overview

AM advances phase per interleaved sample; periodic-table mode advances a per-channel cursor by pure multiplication per audio frame. Each in arrival is computed then explicitly delivered on output #1. Table mode supports signed finite float32 and strictly validates the full CSV; exact in-place is valid, partial overlap is rejected.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 (divide 1) |
| `freq_hz_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `depth_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `freq_hz` | Modulation frequency / float | 1.0 | unit Hz; range [0.01, 20000.0] | Smoothed update per implementation |
| `depth` | Modulation depth / float | 1.0 | range [0.0, 1.0] | Smoothed update per implementation |
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `modulation_mode` | Modulation mode (0 AM, 1 periodic-table multiply) / int. Mode 1 multiplies all channels by the same signed table value per frame, without adding 1 and without freq_hz or depth | 0 | range [0, 1] | Takes effect after restart/re-prepare |
| `table_length` | Period table length (samples) / int | 1 | range [1, 1024] | Takes effect after restart/re-prepare |
| `carrier_table` | Periodic carrier table / string. Mode 1 must provide exactly table_length finite float32 CSV items; starts at index 0, continues across blocks, reset only resets index | 1 | per declaration and algorithm validation | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

