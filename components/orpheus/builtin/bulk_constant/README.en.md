# Float array constant

Component ID: `orpheus.builtin.bulk_constant`.

## Overview

After explicit trigger, sequentially delivers full f32 array, first item and last item; three outputs numbered independently, floating outputs do not block others. CSV strictly requires elements finite values, no padding or truncation. Zero quantum does not deliver; output overlap with State or other outputs forbidden.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `tick` | input / trigger | 1 ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / bulk / f32 | 1 ch × block_size param:elements | Delivered on outlet #1 |
| `first` | output / bulk / f32 | 1 ch × block_size 1 | Delivered on outlet #2 |
| `last` | output / bulk / f32 | 1 ch × block_size 1 | Delivered on outlet #3 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `elements` | Element count / int | 2 | range [1, 2048] | Takes effect after restart/re-prepare; changes port signature |
| `values` | Constant value list / string | 0,1 | per declaration and algorithm validation | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

