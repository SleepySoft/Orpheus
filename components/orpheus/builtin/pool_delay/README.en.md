# Shared-pool channel delay

Component ID: `orpheus.builtin.pool_delay`.

## Overview

Channels locate a shared circular pool by current delay prefix sum; variable length reinterprets the old pool, unlike independent channel history. enabled defaults true keeping old behavior; false outputs dry signal byte-for-byte and freezes the whole pool/cursor, re-enabling continues from old history. reset clears pool and cursor while keeping delay and enabled config; not always-on delay then selecting dry.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |
| `enabled_slot` | input / bulk / i32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 2 | range [1, 64] | Takes effect after restart/re-prepare; changes port signature |
| `pool_size_samples` | Shared-pool sample capacity / int | 600 | range [1, 192000] | Takes effect after restart/re-prepare |
| `delays_i32` | Per-channel integer delay / int. Initially all zero; int32 array, each item 0..pool capacity. Pool addresses may overlap; old history is not auto-compacted | [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0] | range [0, 192000]; shape [param:channels]; count 64 | Block-boundary update; bindable control target; control source; array resource |
| `enabled` | Enable delay (disabling freezes history and uses dry signal) / bool | true | per declaration and algorithm validation | Block-boundary update; bindable control target |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

