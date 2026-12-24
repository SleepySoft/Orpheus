# Logic gate

Component ID: `orpheus.builtin.logic_gate`.

## Overview

i32 gated logic: 0 AND, 1 OR, 2 XOR, 3 NAND, 4 NOR, 5 NOT (uses a only). Non-zero is true; output normalizes to i32 0 or 1. Recomputes and emits out whenever any input is delivered; undelivered inputs use a_default/b_default. NULL outputs are still delivered.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `a` | input / bulk / i32 | 1 ch × block_size 1 | Triggers processing when data arrives |
| `b` | input / bulk / i32 | 1 ch × block_size 1 | Triggers processing when data arrives |
| `out` | output / bulk / i32 | 1 ch × block_size 1 | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `operation` | Operation (0 AND / 1 OR / 2 XOR / 3 NAND / 4 NOR / 5 NOT) / int | 0 | range [0, 5] | Block-boundary update |
| `a_default` | Value when a not delivered / int | 0 | per declaration and algorithm validation | Block-boundary update |
| `b_default` | Value when b not delivered / int | 0 | per declaration and algorithm validation | Block-boundary update |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

