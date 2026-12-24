# Sample-wise multiply

Component ID: `orpheus.builtin.sample_product`.

## Overview

Sample-wise product of two same-shape audio signals; no envelope or control history stored.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `gain` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 (divide 1) |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `channels` | Channels / int | 20 | range [1, 128] | Takes effect after restart/re-prepare; changes port signature |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

