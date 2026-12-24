# Audio placeholder stub

Component ID: `orpheus.builtin.placeholder`.

## Overview

Runnable audio skeleton stub with no model algorithm. Port signature is declared per instance by the interface JSON parameter (variable signature) and expanded into real ports by the compiler; record source index, next step and acceptance criteria via node TODO.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `interface` | Placeholder interface / string | [{"id":"in","direction":"input","channels":2},{"id":"out","direction":"output","channels":2}] | per declaration and algorithm validation | Takes effect after restart/re-prepare; changes port signature |
| `mode` | Stub behavior / string | passthrough | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `routes` | Output routing (input index per output order, comma separated; -1 zeros) / string | 0 | per declaration and algorithm validation | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

