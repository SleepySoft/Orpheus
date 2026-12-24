# Scalar sample and hold

Component ID: `orpheus.builtin.scalar_memory`.

## Overview

tick explicitly triggers an f32 storage cell; in/update/initial are all latest side inputs. By default updates in from update before delivery; with write_after_call, delivers the old value first (initial port or initial_value on first call) and commits in only after downstream returns successfully, allowing explicitly ordered same-call feedback without cross-Task sync. ready emits a pure trigger after out delivery, able to drive the next history read without carrying a scalar. In delayed mode downstream failure does not commit; default mode committed before delivery. Updates when update is unconnected or non-zero, otherwise holds. enabled only passes through this call's i32 gate and drives no other node; NULL outputs still deliver and update; zero quantum does not deliver.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing) |
| `update` | input / bulk / i32 | 1 ch × block_size 1 | Latest-value input (does not drive processing) |
| `initial` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing) |
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / bulk / f32 | 1 ch × block_size 1 | Delivered on outlet #1 |
| `enabled` | output / bulk / i32 | 1 ch × block_size 1 | output |
| `ready` | output / trigger | 1 ch × follows valid input/config | Delivered on outlet #2 |
| `initial_value_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `initial_value` | First feedback read value / float | 0.0 | per declaration and algorithm validation | Block-boundary update |
| `write_after_call` | Commit feedback after delivery returns / bool | false | per declaration and algorithm validation | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

