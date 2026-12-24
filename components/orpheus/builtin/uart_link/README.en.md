# Serial access bridge (legacy entry)

Component ID: `orpheus.builtin.uart_link`.

## Overview

Non-audio component: generates OLINK serial access bridge; half-duplex observed by host polling, full-duplex supports active reporting

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `link_name` | Symbol prefix / string | "" | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `baud` | Baud rate (comment only) / int | 921600 | unit bps; range [9600, 10000000] | Takes effect after restart/re-prepare |
| `duplex` | Duplex capability / string | half | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `probe_interval_ms` | Observation period / float | 200.0 | unit ms; range [0.0, 10000.0] | Takes effect after restart/re-prepare |
| `note` | Notes / string | "" | per declaration and algorithm validation | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

