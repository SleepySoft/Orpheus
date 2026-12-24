# Coefficient matrix mixer

Component ID: `orpheus.builtin.matrix_mul`.

## Overview

Row-major BULK coefficient matrix multiplies each frame's audio vector to mix cols channels into rows; no built-in coefficient ramping or extra output gain, and not arbitrary multiplication of two data matrices.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:cols ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:rows ch × follows valid input/config | Delivered on outlet #1 |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `rows` | Output rows / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `cols` | Input columns / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `matrix` | Matrix coefficients / string | 1, 0, 0, 1 | shape [param:rows, param:cols] | Takes effect after restart/re-prepare; array resource |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

