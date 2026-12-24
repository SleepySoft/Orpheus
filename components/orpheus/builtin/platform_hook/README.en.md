# Platform resource hook

Component ID: `orpheus.builtin.platform_hook`.

## Overview

Declarative platform integration node: does not participate in runtime execution; generates init/read/write hooks (filled in USER CODE) for user code references (e.g. amixer/communication/sensors)

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `hook_name` | Hook name / string | platform_hook | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `interface` | Interface / string | generic | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `note` | Notes / string | "" | per declaration and algorithm validation | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

