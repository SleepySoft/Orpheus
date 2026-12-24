# Access bridge

Component ID: `orpheus.builtin.access_bridge`.

## Overview

External access-bridge configuration entry with no audio ports; saved as top-level bridges and not part of audio execution

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `transport` | Transport type / string | uart | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `codec` | Framing protocol / string | olink | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `duplex` | Duplex capability / string. Half-duplex uses single request and host polling; full-duplex allows active observation and request pipelining | half | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `enabled` | Enable / bool | true | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `resource` | Platform resource / string. Logical resource name, e.g. uart2; actual driver bound by target-platform Adapter | uart0 | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `baud` | Baud rate / int | 921600 | unit bps; range [9600, 10000000] | Takes effect after restart/re-prepare |
| `probe_interval_ms` | Observation period / float. Half-duplex is host polling period, full-duplex is device report period; 0 disables periodic observation | 200.0 | unit ms; range [0.0, 10000.0] | Takes effect after restart/re-prepare |
| `note` | Notes / string | "" | per declaration and algorithm validation | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

