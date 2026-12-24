# Audio Debug Workbench User Guide

English | [简体中文](audio-debugging-user-guide.md)

## Starting a debug session

Save the project, then open "Build & Run → Audio Debug Workbench → Debug original input". If a button is disabled, check the reason shown beside it; the workbench never replaces the project's sources. For a sound-card-free experiment, create a project from example [15 · Basic component parameter debugging](../../examples/15_parameter_slots_debug/README.md). You can also select a node in the saved main graph and use "Single-component debug" to build a temporary fixture; exiting restores the original graph.

Preparing a session neither captures nor plays audio. The default device is only opened when you confirm starting device debug, and may produce sound. Synthetic examples and sine-source debugging do not touch the sound card. Without breakpoints, controlled in-graph sine sources and the two-channel demo stop first at tick start; single-component fixtures preset a publish breakpoint on the node under test.

Single-component debug runs only the temporary test graph visible on the canvas: a sine test input connects to the node's audio input and an observation endpoint connects to its output; nothing is inserted into the original graph. Whole-graph "Debug with synthetic host input" does not change wiring: the debug host submits data to the existing host audio interface in the original graph.

## Where to stop

Open "Stop point settings" on the right. **Both step stop points and node breakpoints default to "Output publish"**; multiple phases may be selected, but each group keeps at least one:

| Phase | What happens | Good for |
|---|---|---|
| Before bind | Entry audio and time context are ready; parameters are not bound and the component has not run | Submitting a value to an unconnected writable slot so **this call** reads it. |
| After bind / before process | `ENTER`: parameter snapshot is bound; component has not run | Checking values received by this call. Editing a slot here is seen by the **next call**. |
| Output publish | Output is published; downstream has not processed this delivery | Comparing input and actual output. Stepping skips payload-free triggers and empty blocks; node breakpoints can stop on a chosen trigger or data outlet. |
| Call complete | `RETURN`: this component call has returned | Checking whether the endpoint finished. Downstream of a synchronous call may already have run. |

- **Step stop point**: click "Next stop point" on the floating toolbar to stop at the next matching event in real execution order. Selecting both Before bind and After bind can stop twice in one call, without binding or executing twice. If nothing matches, it crosses at most one full contiguous block; faults, breakpoints or cache gaps still stop first. When only Publish is selected, endpoints that do not publish are not step stop points; add "Call complete" to stop there.
- **Node breakpoint**: choose phases first, then click the hollow circle above a node to set it; click the same circle again to clear. Only one node breakpoint is kept at a time; clicking another node replaces it. To update an existing breakpoint, click "Apply to breakpoint". When multiple phases are selected, "Published port" only restricts the publish phase, not entry or return.
- **Advanced debug**: still supports enter, over, out, tick stepping, or stopping at the next publish of any kind (including pure triggers). These operations have their own rules and do not use the multi-select settings of "Next stop point".

## Viewing waveforms and trying parameter edits

Amber markers and the right-side title show the real stop point and block number. Waveforms follow the stop point automatically; clicking another node only inspects it. Linear waveforms keep sign by default; `dBFS level` shows magnitude only. Expand to see extra channels; missing records are never zero-filled.

To verify "edits affect the current call", use the graph parameter slot example:

1. Under "Node breakpoint" check "Before bind"; you can also keep "After bind / before process". Set a breakpoint on a Gain node.
2. Stop at "Before bind", switch the right side of the workbench to the "Parameters" tab, edit `gain_db_slot` under "Debug graph parameter slots" and apply. Use "Parameter nodes" to pin the node to tune without waiting for it to become the current stop point. Submitting a value neither advances execution nor writes back to the project.
3. Continue to "After bind / before process" and check the bound version for this call. Editing again now does not change the bound version; "Output publish" still shows output for that bound value.
4. Connected slots show upstream and version and cannot be edited from the target side. Group commits, cross-Task and live edits are outside this first version. See the [graph parameter slots implementation guide](reference/graph-parameter-slots-implementation.md) for full boundaries.

Unconnected slots of Gain (dB mode), Linear gain, Mute fade and Waveform gain can be edited while paused in the "Parameters" tab even if the project has no initial values. Until first applied they follow the original component parameter or default behavior; "reference initial value" is not a runtime readback. "Project configuration" is read-only and separate from debug overrides. Single-component debug copies saved local slot initial values; when a slot has upstream, use whole-graph debug to preserve the real data source.

To save project initial values, select the node on the main graph and add or edit local values under "Graph parameter slot initial values" in the inspector; no exported endpoint is needed. The normal Gain component's `gain_db_slot` is only used in dB mode and still uses its original smoothing time; Linear gain's `gain_slot` sets the multiplier directly; Mute fade's `mute_slot` switches normal/mute and keeps the original ramp. With a slot value the slot is read; without it the original parameter is used. Old projects need no rewiring.

Saved inputs during debug have boundaries: a missing next block waits, a gap or exhausted recording stops, and it does not automatically reconnect to live input. To resume device playback, use "Return to live" and confirm; the workbench rebuilds execution history and does not replay old cache.

## Comparing multiple recorded waveforms at the bottom

1. Click "Waveform recording" in the workbench. Before starting or while validly paused, choose an audio output port and click "Add recording track"; repeat for outputs of different nodes. Each track draws channel 1 by default; check more channels to add them. Local waveforms at the current stop point remain on the right.
2. Recording starts from the next actual publish; stepping or continuing both collect; blocks before adding are not backfilled and wiring is unchanged. Bottom plots share a millisecond timeline and zoom; vertical lines mark block starts, yellow areas are gaps and red areas overlap. Different time ranges are shown separately, not joined into one line.
3. "Collapse recording" only hides plots. "Stop recording" stops collecting and keeps results; only "Close and clear recording" discards them. To see complete results, stop recording first and wait for blocks to be read—do not close the host with "Stop debug" first.

Currently supported: explicitly published interleaved f32 outputs. One debug segment supports up to 32 tracks, 2,097,152 samples or 32,768 blocks (shared by all tracks, whichever comes first); when full, recording stops and keeps what was captured. Reopening a session or returning live starts a new recording segment.