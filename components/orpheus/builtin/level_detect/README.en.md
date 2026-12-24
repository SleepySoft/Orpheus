# RMS and peak detection

Component ID: `orpheus.builtin.level_detect`.

## Overview

execution_mode=0 keeps the original smoothed peak/RMS envelope; execution_mode=1 is unsmoothed: accumulate mean square per channel from the first sample, reduce in declared channel order with a less-than comparison, output 10log10(max channel mean square + db_epsilon) and 20log10(full-block peak + db_epsilon). Default positive epsilon is 2.22044605e-16 (stored as float32), not a noise gate; no sqrt or all-channel average, preserving NaN-position semantics. rms0/peak0 are 1×1 control data ports readable by same-period downstream via ordinary sync links; parameter control links still have one-block delay. level aliases rms_db in statistics mode; statistics-mode audio out may be left unconnected, and when connected passes through byte-for-byte. Zero frames do not advance; reset restores silence dB values. timing_mode=0 keeps historical envelope and parameter cache; 1 applies only in smoothed mode, computing millisecond envelope from actual sample rate and frame count; hot changes take effect on next delivery.

## Ports

| Port | Direction | Channels / per-call size | Trigger & conditions |
|---|---|---|---|
| `in` | input / audio / f32 | param:channels ch × follows valid input/config | Triggers processing when data arrives |
| `out` | output / audio / f32 | param:channels ch × follows valid input/config | Delivered on outlet #1 |
| `rms` | output / control / f32 | 1 ch × block_size 1 × count param:execution_mode | Delivered on outlet #2; Optional |
| `peak` | output / control / f32 | 1 ch × block_size 1 × count param:execution_mode | Delivered on outlet #3; Optional |
| `attack_ms_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |
| `release_ms_slot` | input / bulk / f32 | 1 ch × block_size 1 | Latest-value input (does not drive processing); Optional |

## Parameters

| Parameter | Meaning & type | Default | Range or shape | Update & access |
|---|---|---|---|---|
| `mode` | Mode / int | 0 | range [0, 1] | Takes effect after restart/re-prepare |
| `attack_ms` | Attack time / float | 10.0 | unit ms; range [0.1, 1000.0] | Smoothed update per implementation |
| `release_ms` | Release time / float | 100.0 | unit ms; range [1.0, 5000.0] | Smoothed update per implementation |
| `channels` | Channels / int | 2 | range [1, 32] | Takes effect after restart/re-prepare; changes port signature |
| `level` | Level / float | 0.0 | per declaration and algorithm validation | Immediate update; control source; read-only |
| `execution_mode` | Execution mode (0 smoothed envelope, 1 block-level dual-dB statistics) / int | 0 | range [0, 1] | Takes effect after restart/re-prepare; changes port signature |
| `db_epsilon` | dB statistics positive epsilon / float | 2.22044605e-16 | per declaration and algorithm validation | Takes effect after restart/re-prepare |
| `rms_db` | Max channel mean-square dB / float | 0.0 | per declaration and algorithm validation | Immediate update; control source; read-only |
| `peak_db` | Full-block peak dB / float | 0.0 | per declaration and algorithm validation | Immediate update; control source; read-only |
| `timing_mode` | Envelope timing (0 compatible, 1 real milliseconds) / int. Only selectable as 1 when execution_mode=0; peak per sample, RMS per block duration, attack and release for rise and fall respectively. Statistics mode must be 0. | 0 | range [0, 1] | Takes effect after restart/re-prepare |

## Source and declaration

The canonical declaration is `component.yaml`; this document is generated from the declaration and `component.en.yaml`.

