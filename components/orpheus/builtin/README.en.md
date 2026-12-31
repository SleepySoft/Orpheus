# Orpheus Built-in Components

English | [简体中文](README.md)

Each entry links to the component README in this language (`README.en.md`).

## Input & Output

| Component | Short ID | Purpose |
|---|---|---|
| [Audio buffer drive source](buffer_source/README.en.md) | `buffer_source` | Buffer + trigger entry: the host writes full interleaved f32 samples and sets ready, then advances this source entry |
| [Audio discard sink](null_sink/README.en.md) | `null_sink` | Receives and discards audio input; terminates unneeded branches (e |
| [Constant signal source](constant_source/README.en.md) | `constant_source` | Delivers a tunable float constant on the Task tempo, explicitly driving downstream connected to this outlet |
| [Embedded audio input](embed_in/README.en.md) | `embed_in` | Embedded platform full-block entry; host submits interleaved f32 via out's samples binding and sets ready, then advances the owning Task |
| [Embedded audio output](embed_out/README.en.md) | `embed_out` | Embedded platform full-block exit; in is the sole drive entry; each real arrival copies to samples and sets valid |
| [Host audio buffer interface](host_audio/README.en.md) | `host_audio` | In mode=0, the in port is delivered a full block by the host with ready set when there is no upstream, or read from that input when upstream exists; host and upstream may not feed the same input simultaneously |
| [Host audio sine source](host_tone/README.en.md) | `host_tone` | Offline substitute source for host_audio: delivers multichannel sine under the same Task tick using frequency/amplitude/offset, with the exact port signature of host_audio, replacing host input via an alter group |
| [MP3 file input](mp3_in/README.en.md) | `mp3_in` | Decoded during prepare and converted to graph sample rate/channels, then outputs by actual calls with tail zero padding; no file read or decode in process |
| [Sine signal source](signal_gen/README.en.md) | `signal_gen` | Generates multichannel sine audio from frequency, amplitude, sample rate and duration; not an arbitrary waveform generator; use sweep_gen for sweeps |
| [Sound-card audio input](device_in/README.en.md) | `device_in` | The PC host fills the out buffer with a real capture block before advancing; the component performs no device IO and, after validation, really delivers out(1) |
| [Sound-card audio output](device_out/README.en.md) | `device_out` | in is the sole drive entry; validates actual delivery for this call; the PC host reads the input buffer after the chain returns and passes it to the playback device |
| [Sweep signal source](sweep_gen/README.en.md) | `sweep_gen` | Generates linear or logarithmic swept sine audio, reporting progress and current frequency; start/end frequency, duration, amplitude and sample rate are configurable |
| [WAV file input](wav_in/README.en.md) | `wav_in` | Offline WAV file audio source; reads the file during prepare then outputs block by block; configure file path and channels |
| [WAV file output](wav_out/README.en.md) | `wav_out` | Offline WAV endpoint; in arrivals only buffer audio without resuming; host writes to disk when finishing with destroy |

## Routing & Mixing

| Component | Short ID | Purpose |
|---|---|---|
| [Audio channel merge](interleave/README.en.md) | `interleave` | Merges N mono inputs (in0 |
| [Audio channel split](deinterleave/README.en.md) | `deinterleave` | Splits one N-channel interleaved signal into N mono outputs (out0 |
| [Channel index routing](channel_router/README.en.md) | `channel_router` | Maps input channels by 0-based index; negative or out-of-range outputs positive zero; empty CSV is sequential mapping, non-empty must have exactly output_channels int32 items |
| [Coefficient matrix mixer](matrix_mul/README.en.md) | `matrix_mul` | Row-major BULK coefficient matrix multiplies each frame's audio vector to mix cols channels into rows; no built-in coefficient ramping or extra output gain, and not arbitrary multiplication of two data matrices |
| [Dual-source channel selector](channel_selector/README.en.md) | `channel_selector` | Selects by runtime integer index from A followed by B logical channel space, with optional per-channel linear gain |
| [Fixed-index channel selection](input_select/README.en.md) | `input_select` | 1-based channel mapping; non-positive or out-of-range values are muted |
| [M/S stereo width adjustment](spatial_enhancer/README.en.md) | `spatial_enhancer` | Same-frame M/S spatial enhancement: side width, high-pass clarity and mono blend; three knobs smoothed per sample, preserving original high-pass recursion and float32 operation order |
| [Multi-channel audio selection](n_way_mux/README.en.md) | `n_way_mux` | Each input arrival selects the current visible candidate at current position and delivers immediately downstream without waiting or merging entries; zero-ramp copies bit-for-bit, selection request clamps to actual input count |
| [Multi-channel same-tick audio switcher](same_tick_mux/README.en.md) | `same_tick_mux` | Candidate audio is stored per block; commit trigger selects a channel by same epoch and frame position and delivers once |
| [Static matrix routing](output_router/README.en.md) | `output_router` | Matrix mixer routing, mixes inputs to outputs by gain matrix (matrix is row-major comma-separated gains, identity=diagonal pass-through) |
| [Two-way weighted mix](mixer/README.en.md) | `mixer` | Two same-channel audio signals multiplied by gain0/gain1 then summed; computes and explicitly delivers out #1 on either input arrival, no rendezvous or dedup |

## Gain & Dynamics

| Component | Short ID | Purpose |
|---|---|---|
| [Channel group gain ramp](gain_ramper/README.en.md) | `gain_ramper` | Block-level dB request, explicit per-sample recursion or intra-frame power envelope, channel mapping and bypass/mute |
| [Exponential gain ramp](exponential_gain/README.en.md) | `exponential_gain` | Exponential gain core with explicit target, per-sample multiplier and remaining call blocks; does not auto-convert milliseconds to request |
| [Gain](gain/README.en.md) | `gain` | Audio gain processing: supports shared dB gain, shared linear target or per-channel linear coefficients, smoothed by selected mode; does not measure loudness or auto-compute compensation targets |
| [Left/right balance](balance/README.en.md) | `balance` | Left/right balance gain ramp (even channels=left, odd=right); balance=-1 full left, +1 full right |
| [Linear gain](linear_gain/README.en.md) | `linear_gain` | Sample-wise multiply by linear gain, delivering downstream explicitly at the algorithm's current position after computing |
| [Linked compression and look-ahead peak limiting](linked_dynamics/README.en.md) | `linked_dynamics` | Driven only by in |
| [Mute fade](mute/README.en.md) | `mute` | Gain ramp mute (0=normal 1=mute) with smooth transition to remove clicks |
| [On/off fade](switch/README.en.md) | `switch` | Audio switch: enable>=0 |
| [Peak gain limiter](limiter/README.en.md) | `limiter` | Shared/per-channel peak envelope, or per-channel feedback-gain limiting for two-parameter groups |
| [Per-sample gain envelope](one_pole_envelope/README.en.md) | `one_pole_envelope` | No cross-call state; explicit start value recurses per sample as (1-alpha)*target+alpha*gain, holding start value when frozen |
| [RMS automatic gain control](loudness_gain_control/README.en.md) | `loudness_gain_control` | Generates target dB gain from linear RMS level, including detector smoothing, silence gate, limits and fast-down/slow-up; audio is pass-through only and gain must be applied downstream |
| [RMS loudness leveling](loudness_normalizer/README.en.md) | `loudness_normalizer` | RMS program-level auto leveling (not standard LUFS): slowly raises quiet material, quickly lowers loud material, with silence gate and gain limits |
| [Sample-wise slew rate limit](noise_slew/README.en.md) | `noise_slew` | Sample-wise slew limiter; stores last output per channel and limits increment by rise/fall rate |
| [Saturation limiter](saturation/README.en.md) | `saturation` | Saturation limiter (limit ceiling, soft=0 hard clip / 1 soft saturation curve) |
| [Sine and periodic-table modulation](sine_mod/README.en.md) | `sine_mod` | AM advances phase per interleaved sample; periodic-table mode advances a per-channel cursor by pure multiplication per audio frame |
| [Soft clipping](soft_clipper/README.en.md) | `soft_clipper` | tanh soft clipping (drive controls input gain; small signals near-linear, large signals saturate) |

## Filter & EQ

| Component | Short ID | Purpose |
|---|---|---|
| [Cascaded biquad filter bank](iir_bank/README.en.md) | `iir_bank` | Configurable-stage DF2T cascade; five coefficients in order [b0,b1,b2,a1,a2]; differs from direct-form polynomial iir |
| [Direct-form arbitrary-order IIR](iir/README.en.md) | `iir` | Normalized direct-form II transposed IIR preserving polynomial order and state recursion, not converted to biquad cascade |
| [Dual-stage biquad filter](biquad_bank/README.en.md) | `biquad_bank` | Two cascaded second-order filter stages, each with independent frequency, Q and gain, or five raw coefficients; supports DF1 or DF2T |
| [FIR filter](fir/README.en.md) | `fir` | FIR convolution with one coefficient set shared by all channels, keeping per-channel history; coefficient count determines taps, taps is read-only |
| [High tone control](treble/README.en.md) | `treble` | First-order high-shelf tone control (pass-through + gain*high-pass), gain ramped smoothly, flat at gain_db=0 |
| [Low tone control](bass/README.en.md) | `bass` | First-order low-shelf tone control (pass-through + gain*low-pass), gain ramped smoothly, flat at gain_db=0 |
| [Mid tone control](midrange/README.en.md) | `midrange` | Second-order band-pass shelf tone control (Direct Form II Transposed + gain ramp), flat at gain_db=0 |
| [Multi-channel FIR filter bank](fir_bank/README.en.md) | `fir_bank` | Shared, per-channel, or index-selected coefficient set; preserves reverse accumulation and heterogeneous active taps; explicitly delivers downstream after completion |
| [Second-order filter (Biquad)](biquad/README.en.md) | `biquad` | Single-stage second-order IIR filter with low-pass, high-pass, band-pass, notch, peaking and shelf responses; frequency, Q and gain determine coefficients; optional DF1 or DF2T structure |

## Delay & Resampling

| Component | Short ID | Purpose |
|---|---|---|
| [Audio delay and dry/wet mix](delay/README.en.md) | `delay` | Sets audio delay in milliseconds with the same delay for all channels; mix controls dry/wet blend |
| [Independent channel delay](delay_line/README.en.md) | `delay_line` | Independent per-channel delay, supporting BULK vector or runtime common integer sample delay; switching preserves history |
| [Integer-ratio downsampling](resample/README.en.md) | `resample` | in groups by factor, averages or picks points and writes to private storage without calling downstream; tick independently reads output_frames frames and delivers out #1 |
| [Rational sample-rate conversion](rational_resample/README.en.md) | `rational_resample` | L/M polyphase FIR conversion; each in arrival receives a full input_frames payload then explicitly delivers out #1 |
| [Shared-pool channel delay](pool_delay/README.en.md) | `pool_delay` | Channels locate a shared circular pool by current delay prefix sum; variable length reinterprets the old pool, unlike independent channel history |

## Frequency Domain

| Component | Short ID | Purpose |
|---|---|---|
| [Complex gain and difference split](complex_gain_split/README.en.md) | `complex_gain_split` | Each complex point first multiplies Re/Im separately by real gain to get reverb, then subtracts the rounded product from original Re/Im to get impulse |
| [Complex power and dB energy](complex_power/README.en.md) | `complex_power` | Point-wise re*re+im*im over Re/Im interleaved BULK, preserving two multiply roundings; no fused multiply-add |
| [Half-complex spectrum packing](halfcomplex_encode/README.en.md) | `halfcomplex_encode` | Explicit real-spectrum layout bridge; performs no IFFT, windowing, scaling or resampling |
| [Half-complex spectrum unpacking](halfcomplex_decode/README.en.md) | `halfcomplex_decode` | Explicit layout bridge, no repeated FFT, windowing, scaling or resampling |
| [Overlap audio framing](circular_buffer/README.en.md) | `circular_buffer` | Each in arrival receives hop_size*num_frames new samples, expands num_frames windows of frame_size frames with history, saves trailing history, then explicitly delivers out #1 |
| [Overlap-add](overlap_add/README.en.md) | `overlap_add` | in drives num_frames full time-domain frames, overlaps and accumulates by hop_size and saves the cross-call tail, then explicitly delivers out #1 of hop_size*num_frames frames |
| [Real FFT](rfft/README.en.md) | `rfft` | Real FFT with explicit fft_size and batches; full in payload drives once; after all results are written delivers out(1) then spectrum(2) |
| [Real IFFT](ifft/README.en.md) | `ifft` | Half-complex real IFFT with explicit fft_size and batches, including 1/N normalization |
| [Window function](window/README.en.md) | `window` | Each delivery weights samples sequentially from the start of the coefficient array; single mode multiplies the part beyond window length by 1, repeat mode repeats with period window_size |

## Measurement & Observation

| Component | Short ID | Purpose |
|---|---|---|
| [Audio window total energy](frame_energy/README.en.md) | `frame_energy` | Per-frame, per-channel in declared order accumulates squares within a fixed window, then accumulates in frame order to one f32 BULK scalar |
| [Coherence matrix](coherence_matrix/README.en.md) | `coherence_matrix` | Per-channel FFT and cross-power spectrum EMA for explicit fft_size payload; audio is pass-through with delivery; coherence matrix and history read in non-realtime getter |
| [Dual-end noise and distortion estimation](noise_detector_ab/README.en.md) | `noise_detector_ab` | ref is data-only, in drives explicit FFT batches of cross-power spectrum and coherence estimation; per-window noise ratio, pass-through with delivery, JSON generated only in non-realtime getter |
| [FFT spectrum observation](probe_spectrum/README.en.md) | `probe_spectrum` | Accumulates Hann window of channel 0 and reads back 1023-point magnitude spectrum, explicitly delivers pass-through audio after observation; UI observation only, no frequency-domain algorithm data port |
| [NLMS residual analysis](noise_detector_nlms/README.en.md) | `noise_detector_nlms` | ref is data-only / in drives NLMS to learn the linear path, passes the measured signal through and reports residual/ERLE; residual includes model mismatch and non-convergence error and is not standard THD+N |
| [Peak level meter](probe_peak/README.en.md) | `probe_peak` | Takes one absolute peak across all channels/samples of the audio block, read back via peak; not a per-channel meter |
| [RMS and peak detection](level_detect/README.en.md) | `level_detect` | execution_mode=0 keeps the original smoothed peak/RMS envelope; execution_mode=1 is unsmoothed: accumulate mean square per channel from the first sample, reduce in declared channel order with a less-than comparison, output 10log10(max channel mean square + db_epsilon) and 20log10(full-block peak + db_epsilon) |
| [RMS level meter](probe_rms/README.en.md) | `probe_rms` | Computes one linear RMS across all channels/samples of the audio block, read back via rms; not a per-channel meter |
| [Single-ended noise feature detection](noise_detector/README.en.md) | `noise_detector` | Spectral flatness, noise floor, same-channel spikes and cumulative clipping ratio of explicit FFT windows and batches; pass-through with delivery; JSON generated only in non-realtime getter |
| [Sweep response recorder](sweep_record/README.en.md) | `sweep_record` | Bins the RMS of the first channel of each real delivery on the configured timeline; audio is pass-through; generates no excitation and is not standard transfer function or WAV recording |
| [Waveform observation](probe_waveform/README.en.md) | `probe_waveform` | Stores the latest 1023 channel-0 samples in chronological order per delivery, explicitly delivering pass-through audio after observation; not file recording, delay line or algorithm feedback storage |
| [Bulk value probe](probe_bulk/README.en.md) | `probe_bulk` | Copies f32 bulk into read-only probe, up to 1024 numbers; no audio conversion |

## Math & Arrays

| Component | Short ID | Purpose |
|---|---|---|
| [Array channel merge](bulk_interleave/README.en.md) | `bulk_interleave` | Interleaves multiple mono f32 arrays by element position into one interleaved multichannel array; each has elements items; no math or call-period change |
| [Array channel split](bulk_deinterleave/README.en.md) | `bulk_deinterleave` | Deinterleaves an interleaved f32 array by channel into multiple mono arrays; each keeps elements items in order; no audio resampling or call-period change |
| [Array element-wise operation](bulk_math/README.en.md) | `bulk_math` | Element-wise operation on same-shape arrays, no history or broadcast |
| [Array element-wise subtract](bulk_subtract/README.en.md) | `bulk_subtract` | Point-wise a-b on two same-shape f32 BULK inputs, rounded to f32, no clipping or fusion into downstream arithmetic |
| [Array ordered sum](bulk_sum/README.en.md) | `bulk_sum` | Each channel sums independently in element order, initialized from the first item, rounding each addition to f32 without reordering or adding initial zero |
| [Array scalar scaling](bulk_scale/README.en.md) | `bulk_scale` | Same-shape real vector times one explicit scalar |
| [Array stepped slice](bulk_slice/README.en.md) | `bulk_slice` | Treats interleaved f32 input as a linear slot array: out[i]=in[offset+i*stride], then interprets layout by output channels |
| [Audio frame sampling](audio_sample/README.en.md) | `audio_sample` | Takes each channel of a given frame from interleaved audio as independent f32 scalars; no averaging, no history, no tempo change |
| [Audio invert](negate/README.en.md) | `negate` | Invert: out = -in |
| [Complement coefficient expand](complementary_coefficients/README.en.md) | `complementary_coefficients` | For each row of N channel coefficients x, outputs [x, total-x]; first N channels copy the original bit pattern, last N do one float32 subtraction |
| [Float array constant](bulk_constant/README.en.md) | `bulk_constant` | After explicit trigger, sequentially delivers full f32 array, first item and last item; three outputs numbered independently, floating outputs do not block others |
| [Float to 32-bit integer](scalar_to_i32/README.en.md) | `scalar_to_i32` | Finite f32 within int32 range truncated to i32 per C; stateless, no implicit truth test, errors on invalid values |
| [Linear and dB conversion](bulk_db/README.en.md) | `bulk_db` | Power/amplitude dB conversion for same-shape real data |
| [Per-sample square](square/README.en.md) | `square` | Per-sample square y=x² (for power / PSD / coherence calculations) |
| [Sample-wise multiply](sample_product/README.en.md) | `sample_product` | Sample-wise product of two same-shape audio signals; no envelope or control history stored |
| [Scalar base operation](scalar_math/README.en.md) | `scalar_math` | Single f32 BULK base operation: 0 min, 1 max, 2 greater, 3 not-equal, 4 select (a non-zero takes b else c), 5 pass a, 6 add, 7 subtract, 8 multiply, 9 divide, 10 abs, 11 log10 |

## Control & Smoothing

| Component | Short ID | Purpose |
|---|---|---|
| [Array control relay](bulk_relay/README.en.md) | `bulk_relay` | Fixed-capacity float array control source/target with atomic block-boundary commit |
| [Array direction-holding slew limit](bulk_guarded_slew/README.en.md) | `bulk_guarded_slew` | Each element advances once per delivery, independently storing previous output, previous delta and previous change; does not recurse along array rows |
| [Array exponential smoothing](bulk_one_pole/README.en.md) | `bulk_one_pole` | Each element independently recurses y=(1-alpha)*x+alpha*y_prev; each of two multiplies rounds separately, no fused multiply-add |
| [Data table linear interpolation](bulk_lookup/README.en.md) | `bulk_lookup` | On each f32 scalar x delivery reads current axis/values table; the axis and value tables themselves do not trigger computation |
| [Dual-coefficient trapezoid smoothing](dual_trapezoid_smooth/README.en.md) | `dual_trapezoid_smooth` | Two independent trapezoid recursions on the same real vector: y=(x+x_prev)*((1-alpha)*0 |
| [Increment trigger hold](delta_hold/README.en.md) | `delta_hold` | Compares current and previous value per channel; strictly greater than threshold outputs i32 1 and clears count |
| [Parameter table interpolation](interp_lut/README.en.md) | `interp_lut` | Parameter x is linearly interpolated in the component's x_axis/y_axis table; result y is readable and shows history; audio is pass-through only |
| [Scalar sample and hold](scalar_memory/README.en.md) | `scalar_memory` | tick explicitly triggers an f32 storage cell; in/update/initial are all latest side inputs |
| [Two-way trapezoid smoothing ratio](trapezoid_ratio/README.en.md) | `trapezoid_ratio` | Trapezoid-smooths numerator and denominator arrays separately, then computes smoothed numerator/(smoothed denominator+epsilon); optional direct division or reciprocal-then-multiply |

## Drive & Buffering

| Component | Short ID | Purpose |
|---|---|---|
| [Array ring history](bulk_ring_delay/README.en.md) | `bulk_ring_delay` | Each batch first writes bins full rows into each channel's independent ring pool, then reads bins rows from batch start-delay_elements |
| [Async task bridge](async_bridge/README.en.md) | `async_bridge` | Fixed-capacity SPSC buffer boundary across Tasks; producer Task writes, consumer Task reads at its own block size |
| [Audio blocker](downrate/README.en.md) | `downrate` | Each in arrival receives one full small block and appends to private storage without calling downstream; tick (pure trigger entry) independently reads a full large block and delivers out #1 |
| [Audio data snapshot](audio_bulk_snapshot/README.en.md) | `audio_bulk_snapshot` | Copies the audio block into a read-only compute data snapshot in the same call, then explicitly delivers out #1 |
| [Audio deblocker](block_split/README.en.md) | `block_split` | Large block to small block at same sample rate |
| [Audio reblock FIFO](audio_reblock_fifo/README.en.md) | `audio_reblock_fifo` | Synchronous buffer within the same Task |
| [Clocked audio block memory](audio_block_latch/README.en.md) | `audio_block_latch` | Explicit read then commit, previous owned PCM block, initially zero, one Task, latest bulk feedback |
| [Divider tick picker](trigger_selector/README.en.md) | `trigger_selector` | Cycles the tick pattern on each received trigger, left to right: 1 passes, 0 skips |
| [Pure task-driven source](task_source/README.en.md) | `task_source` | Each host advance really delivers out(1) once; trigger only, no PCM buffer |
| [Tick-pick reblocking](audio_reblock/README.en.md) | `audio_reblock` | Same-sample-rate reblocking; in writes full small blocks each time, tick reads full output blocks after tick selection and delivers |
| [Trigger divider](trigger_divider/README.en.md) | `trigger_divider` | Counts each actually received trigger, delivering out synchronously only when the count phase matches |
| [Two-way buffer merge](rate_sync/README.en.md) | `rate_sync` | FIFO-buffers two audio signals already at the same sample rate, aligning and summing when available; buffer length derived from block-size LCM or set explicitly |

## Adaptive & Noise Reduction

| Component | Short ID | Purpose |
|---|---|---|
| [FxLMS adaptive FIR core](adaptive_fir/README.en.md) | `adaptive_fir` | On each x arrival computes output using the raw reference and updates weights with deriv; err is the target mic d, internal error d-secondary_gain*y |
| [Normalized least mean squares](nlms/README.en.md) | `nlms` | Per-channel external-error NLMS; each ref arrival computes old-weight output then updates with external error err; unconnected err neither updates nor leaks |

## Project & Platform

| Component | Short ID | Purpose |
|---|---|---|
| [Access bridge](access_bridge/README.en.md) | `access_bridge` | External access-bridge configuration entry with no audio ports; saved as top-level bridges and not part of audio execution |
| [Audio placeholder stub](placeholder/README.en.md) | `placeholder` | Runnable audio skeleton stub with no model algorithm |
| [Platform resource hook](platform_hook/README.en.md) | `platform_hook` | Declarative platform integration node: does not participate in runtime execution; generates init/read/write hooks (filled in USER CODE) for user code references (e |
| [SPORT/TDM input](sport_tdm_in/README.en.md) | `sport_tdm_in` | SPORT/TDM DMA slot to in-graph interleaved f32 input boundary; physical slot mapping and format are configured by top-level sport_bindings |
| [SPORT/TDM output](sport_tdm_out/README.en.md) | `sport_tdm_out` | In-graph interleaved f32 to SPORT/TDM DMA slot output boundary; slot mapping and format are configured by top-level sport_bindings |

## Platform & Communication

| Component | Short ID | Purpose |
|---|---|---|
| [Serial access bridge (legacy entry)](uart_link/README.en.md) | `uart_link` | Non-audio component: generates OLINK serial access bridge; half-duplex observed by host polling, full-duplex supports active reporting |

## Basic/Gain

| Component | Short ID | Purpose |
|---|---|---|
| [Waveform gain (graph parameter)](slot_gain/README.en.md) | `slot_gain` | Driven by audio, reads single-element gain and invert at call entry |

## Control

| Component | Short ID | Purpose |
|---|---|---|
| [Change detection](changed/README.en.md) | `changed` | Each tick samples in (f32) and bit-compares with previous tick; any bit change (including NaN payload change) fires one trigger on out |
| [Edge detection](edge_detect/README.en.md) | `edge_detect` | Each tick samples in gate (i32, non-zero is active level) and compares with previous tick: mode=0 any change triggers, 1 rising edge only (0→non-zero), 2 falling edge only (non-zero→0) |
| [Logic gate](logic_gate/README.en.md) | `logic_gate` | i32 gated logic: 0 AND, 1 OR, 2 XOR, 3 NAND, 4 NOR, 5 NOT (uses a only) |
| [One-shot delay](one_shot/README.en.md) | `one_shot` | After start triggers, waits delay ticks and sends one trigger on out; delay=0 fires on the same tick |
| [Parameter source](parameter_source/README.en.md) | `parameter_source` | Called by explicit drive, provides stored float, int and bool parameters through control links |
| [Threshold exceeded](threshold_cross/README.en.md) | `threshold_cross` | Schmitt comparator: samples in (f32) each tick |
| [Timer](timer/README.en.md) | `timer` | On start, loads duration and begins countdown; each tick trigger advances one time step; when remaining reaches zero, sends one trigger on out and stops |
| [Trigger counter](trigger_counter/README.en.md) | `trigger_counter` | Each tick increments count by one; when reaching target, fires one trigger on out |
