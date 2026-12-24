# Array direction-holding slew limit

Component ID: `orpheus.builtin.bulk_guarded_slew`.

## Overview

Each element advances once per delivery, independently storing previous output, previous delta and previous change; does not recurse along array rows. delta=in-previous; positive change=min(attack,delta), otherwise max(decay,delta). When previous delta * current delta > 0, keeps previous change as candidate slew, else zero; if bound non-zero and candidate slew is zero, uses signed slow slew limit. When abs(delta)<=threshold and abs(slew)<abs(change), uses slew, then previous+=change. bound is an optional f32 single item marking all elements; unconnected means zero; not a clock and does not implicitly convert integer markers. initial is lazily read on first valid call; reset clears three histories and restores uninitialized state; dynamic parameters do not clear history. NULL output still advances; zero processed does not advance; validate all buffers first, errors do not write or advance; input/output overlap forbidden.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / bulk / f32 | param:channels ch × block_size param:elements | Triggers processing when data arrives |
| `bound` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing) |
| `out` | output / bulk / f32 | param:channels ch × block_size param:elements | Delivered on outlet #1 (divide 1) |
| `attack_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `decay_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `threshold_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `slow_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `initial_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 1 | range [1, 128] | Takes effect after restart/re-prepare; changes port signature |
| `elements` | Elements per channel / int | 1 | range [1, 65536] | Takes effect after restart/re-prepare; changes port signature |
| `attack` | Max positive change per call / float | 1.0 | range [0, 3.4028234663852886e+38] | Block-boundary update |
| `decay` | Min negative change per call / float | -1.0 | range [-3.4028234663852886e+38, 0] | Block-boundary update |
| `threshold` | Direction hold threshold / float | 0.0 | range [0, 3.4028234663852886e+38] | Block-boundary update |
| `slow` | Boundary slow slew magnitude / float | 0.0 | range [0, 3.4028234663852886e+38] | Block-boundary update |
| `initial` | Initial output / float | 0.0 | per declaration and algorithm validation | Block-boundary update |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

