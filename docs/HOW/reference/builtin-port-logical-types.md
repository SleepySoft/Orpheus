# 内置组件端口逻辑类型总览

此清单列出组件定义中明确声明的数学类型、形状和单位，接口声明规范见 [端口逻辑类型](port-logical-types.md)。
物理传输、采样格式、驱动关系和 ABI 不因本清单变化。

## 覆盖范围

- 142 个内置组件定义、462 个接口模板（不含参数、资源，也不重复计算动态展开的端口）。
- 167 个显式 `logical_type`，涉及 74 个含逻辑形状的组件；另有 4 个仅通过原有 `semantic/shape` 表达的实数状态端口（表中标记 `f32*`）。
- 显式类型：f32 113 个，i32 34 个，complex<f32> 20 个。物理音频、BULK 和触发类型仍保持原有定义。
- 当前迁移覆盖 70 个组件定义；所有接口形状以已实现算法的索引和容量为依据，未改变算法或端口编号。

## 阅读规则

- 实时采样端口默认按物理 PCM 显示；明确声明的数值/复数流按每个采样的逻辑形状显示，时间轴由实际采样率与帧数确定。
- BULK 形状覆盖整个载荷，而不是将其容量误当音频帧。RNC 历史矩阵按实际 tap-major 排列；权值矩阵按实际 `W[coefficient * speakers + speaker]` 排列（数学公式常写转置，不能倒置内存形状）。
- 半复 FFT 块：`[batch, bin, channel]`，`halfcomplex` 表示压缩频谱实际布局；展开 RI 在每一频点先存全体实部通道再存全体虚部通道，即 `ri_split_channels`。展开的频点轴存为 `[batches*bins, channels]`，可直接用于逐元素增益。时间窗口 `row_major_block` 表示整个批次/窗口/采样/通道载荷。
- 普通 PCM、纯 Trigger 不需要强行声明数字矩阵；可接不同数学形状的通用路由、快照、拷贝、通用数组组件原则上保留未声明。例：单通道增益 envelope 的 start/target/gains 可接受标量，也可在多通道时处理向量，不强制一个固定语义。
- `rfft.out` 可随 output_mode 改变含义（压缩频谱、幅度、功率），因此保持未声明；固定 `rfft.spectrum` 明确声明频谱。频谱功率和能量不等于归一化声压或 dBFS；未证明的单位不猜测。
- 整数门控常接受非零整数，不仅是 0/1，因此保留 `i32`，不误标 bool。没有声明的端口仍可正常编译与使用。

## 已声明端口（按组件）

矩阵和向量的轴顺序及特殊布局以 manifest 为准；参数名表示编译时解析的尺寸。

| 组件 | 已声明端口、类型与形状 |
|---|---|
| [audio_sample](../../../components/orpheus/builtin/audio_sample/README.md) | `out`: `f32` scalar |
| [balance](../../../components/orpheus/builtin/balance/README.md) | `balance_slot`: `f32` scalar |
| [bass](../../../components/orpheus/builtin/bass/README.md) | `gain_db_slot`: `f32` scalar [dB] |
| [bulk_constant](../../../components/orpheus/builtin/bulk_constant/README.md) | `first`: `f32` scalar; `last`: `f32` scalar |
| [bulk_db](../../../components/orpheus/builtin/bulk_db/README.md) | `mode_slot`: `i32` scalar; `quantity_slot`: `i32` scalar; `epsilon_slot`: `f32` scalar |
| [bulk_guarded_slew](../../../components/orpheus/builtin/bulk_guarded_slew/README.md) | `bound`: `f32` scalar; `attack_slot`: `f32` scalar; `decay_slot`: `f32` scalar; `threshold_slot`: `f32` scalar; `slow_slot`: `f32` scalar; `initial_slot`: `f32` scalar |
| [bulk_lookup](../../../components/orpheus/builtin/bulk_lookup/README.md) | `x`: `f32` scalar; `axis`: `f32` points; `values`: `f32` points; `out`: `f32` scalar |
| [bulk_one_pole](../../../components/orpheus/builtin/bulk_one_pole/README.md) | `update`: `i32` scalar; `alpha_slot`: `f32` scalar; `absolute_input_slot`: `i32` scalar |
| [bulk_ring_delay](../../../components/orpheus/builtin/bulk_ring_delay/README.md) | `delay_elements_slot`: `i32` scalar |
| [bulk_scale](../../../components/orpheus/builtin/bulk_scale/README.md) | `gain`: `f32` scalar; `integer_gain`: `i32` scalar |
| [changed](../../../components/orpheus/builtin/changed/README.md) | `in`: `f32` scalar |
| [channel_selector](../../../components/orpheus/builtin/channel_selector/README.md) | `enabled_slot`: `i32` scalar |
| [circular_buffer](../../../components/orpheus/builtin/circular_buffer/README.md) | `out`: `f32` num_frames × frame_size × channels (`row_major_block`) |
| [complex_gain_split](../../../components/orpheus/builtin/complex_gain_split/README.md) | `in`: `complex<f32>` elements × channels (`ri_split_channels`); `gain`: `f32` elements × channels; `impulse`: `complex<f32>` elements × channels (`ri_split_channels`); `reverb`: `complex<f32>` elements × channels (`ri_split_channels`) |
| [complex_power](../../../components/orpheus/builtin/complex_power/README.md) | `in`: `complex<f32>` batches*bins × channels (`ri_split_channels`); `power`: `f32` batches*bins × channels; `energy`: `f32` batches × channels [dB] |
| [constant_source](../../../components/orpheus/builtin/constant_source/README.md) | `value_slot`: `f32` scalar |
| [delay](../../../components/orpheus/builtin/delay/README.md) | `mix_slot`: `f32` scalar |
| [delay_line](../../../components/orpheus/builtin/delay_line/README.md) | `delay_samples_slot`: `i32` scalar |
| [delta_hold](../../../components/orpheus/builtin/delta_hold/README.md) | `threshold_slot`: `f32` scalar; `hold_ticks_slot`: `i32` scalar |
| [dual_trapezoid_smooth](../../../components/orpheus/builtin/dual_trapezoid_smooth/README.md) | `fast_alpha_slot`: `f32` scalar; `slow_alpha_slot`: `f32` scalar; `initial_slot`: `f32` scalar |
| [edge_detect](../../../components/orpheus/builtin/edge_detect/README.md) | `in`: `i32` scalar |
| [exponential_gain](../../../components/orpheus/builtin/exponential_gain/README.md) | `target_gain_slot`: `f32` scalar; `ramp_coefficient_slot`: `f32` scalar; `remaining_blocks_slot`: `f32` scalar |
| [fir_bank](../../../components/orpheus/builtin/fir_bank/README.md) | `processing_enabled_slot`: `i32` scalar |
| [frame_energy](../../../components/orpheus/builtin/frame_energy/README.md) | `out`: `f32` scalar |
| [gain](../../../components/orpheus/builtin/gain/README.md) | `gain_db_slot`: `f32` scalar [dB] |
| [gain_ramper](../../../components/orpheus/builtin/gain_ramper/README.md) | `gain_db_slot`: `f32` scalar [dB]; `freeze_slot`: `i32` scalar |
| [halfcomplex_decode](../../../components/orpheus/builtin/halfcomplex_decode/README.md) | `in`: `complex<f32>` batches × RFFT bins:fft_size × channels (`halfcomplex`); `spectrum`: `complex<f32>` batches × RFFT bins:fft_size × channels (`halfcomplex`); `out`: `complex<f32>` batches*bins × channels (`ri_split_channels`) |
| [halfcomplex_encode](../../../components/orpheus/builtin/halfcomplex_encode/README.md) | `in`: `complex<f32>` batches*bins × channels (`ri_split_channels`); `out`: `complex<f32>` batches × RFFT bins:fft_size × channels (`halfcomplex`); `spectrum`: `complex<f32>` batches × RFFT bins:fft_size × channels (`halfcomplex`) |
| [harmonic_weight_lms](../../../components/orpheus/builtin/harmonic_weight_lms/README.md) | `baseband`: `complex<f32>` scalar; `frequency`: `f32*` scalar [Hz]; `out`: `complex<f32>` scalar |
| [history_matrix_dot](../../../components/orpheus/builtin/history_matrix_dot/README.md) | `history`: `f32` length × references; `weights`: `f32` weight_columns × speakers; `out`: `f32` speakers |
| [ifft](../../../components/orpheus/builtin/ifft/README.md) | `in`: `complex<f32>` batches × RFFT bins:fft_size × channels (`halfcomplex`); `spectrum`: `complex<f32>` batches × RFFT bins:fft_size × channels (`halfcomplex`); `out`: `f32` batches × fft_size × channels (`row_major_block`) |
| [iir](../../../components/orpheus/builtin/iir/README.md) | `processing_enabled_slot`: `i32` scalar |
| [iir_bank](../../../components/orpheus/builtin/iir_bank/README.md) | `processing_enabled_slot`: `i32` scalar |
| [interp_lut](../../../components/orpheus/builtin/interp_lut/README.md) | `x_slot`: `f32` scalar |
| [iq_demodulator](../../../components/orpheus/builtin/iq_demodulator/README.md) | `reference`: `complex<f32>` scalar; `out`: `complex<f32>` scalar |
| [iq_synthesizer](../../../components/orpheus/builtin/iq_synthesizer/README.md) | `weight`: `complex<f32>` scalar; `reference`: `complex<f32>` scalar |
| [level_detect](../../../components/orpheus/builtin/level_detect/README.md) | `attack_ms_slot`: `f32` scalar [ms]; `release_ms_slot`: `f32` scalar [ms] |
| [limiter](../../../components/orpheus/builtin/limiter/README.md) | `threshold_db_slot`: `f32` scalar [dB]; `attack_ms_slot`: `f32` scalar [ms]; `release_ms_slot`: `f32` scalar [ms]; `parameter_set_slot`: `i32` scalar; `disabled_slot`: `i32` scalar |
| [linear_gain](../../../components/orpheus/builtin/linear_gain/README.md) | `gain_slot`: `f32` scalar |
| [linked_dynamics](../../../components/orpheus/builtin/linked_dynamics/README.md) | `threshold_db_slot`: `f32` scalar [dBFS]; `ratio_slot`: `f32` scalar; `attack_ms_slot`: `f32` scalar [ms]; `release_ms_slot`: `f32` scalar [ms]; `peak_release_ms_slot`: `f32` scalar [ms] |
| [logic_gate](../../../components/orpheus/builtin/logic_gate/README.md) | `a`: `i32` scalar; `b`: `i32` scalar; `out`: `i32` scalar |
| [loudness_gain_control](../../../components/orpheus/builtin/loudness_gain_control/README.md) | `level_slot`: `f32` scalar; `target_db_slot`: `f32` scalar [dBFS]; `min_gain_db_slot`: `f32` scalar [dB]; `max_gain_db_slot`: `f32` scalar [dB]; `gate_db_slot`: `f32` scalar [dBFS]; `detector_attack_ms_slot`: `f32` scalar [ms]; `detector_release_ms_slot`: `f32` scalar [ms]; `gain_attack_ms_slot`: `f32` scalar [ms]; `gain_release_ms_slot`: `f32` scalar [ms] |
| [loudness_normalizer](../../../components/orpheus/builtin/loudness_normalizer/README.md) | `target_db_slot`: `f32` scalar [dBFS]; `min_gain_db_slot`: `f32` scalar [dB]; `max_gain_db_slot`: `f32` scalar [dB]; `gate_db_slot`: `f32` scalar [dBFS]; `detector_attack_ms_slot`: `f32` scalar [ms]; `detector_release_ms_slot`: `f32` scalar [ms]; `gain_attack_ms_slot`: `f32` scalar [ms]; `gain_release_ms_slot`: `f32` scalar [ms] |
| [midrange](../../../components/orpheus/builtin/midrange/README.md) | `gain_db_slot`: `f32` scalar [dB] |
| [mixer](../../../components/orpheus/builtin/mixer/README.md) | `gain0_slot`: `f32` scalar [dB]; `gain1_slot`: `f32` scalar [dB] |
| [mute](../../../components/orpheus/builtin/mute/README.md) | `mute_slot`: `i32` scalar |
| [n_way_mux](../../../components/orpheus/builtin/n_way_mux/README.md) | `select_slot`: `i32` scalar; `select_index_slot`: `i32` scalar |
| [noise_slew](../../../components/orpheus/builtin/noise_slew/README.md) | `rise_rate_slot`: `f32` scalar [/s]; `fall_rate_slot`: `f32` scalar [/s] |
| [one_pole_envelope](../../../components/orpheus/builtin/one_pole_envelope/README.md) | `alpha`: `f32` scalar; `freeze`: `i32` scalar; `out`: `f32` channels |
| [overlap_add](../../../components/orpheus/builtin/overlap_add/README.md) | `in`: `f32` num_frames × frame_size × channels (`row_major_block`) |
| [pool_delay](../../../components/orpheus/builtin/pool_delay/README.md) | `enabled_slot`: `i32` scalar |
| [projected_nlms_weights](../../../components/orpheus/builtin/projected_nlms_weights/README.md) | `history`: `f32` length × references; `error`: `f32` speakers; `out`: `f32` weight_columns × speakers |
| [quadrature_oscillator](../../../components/orpheus/builtin/quadrature_oscillator/README.md) | `in`: `f32` scalar; `rpm`: `f32*` scalar [rpm]; `frequency`: `f32*` scalar [Hz]; `out`: `complex<f32>` scalar |
| [rfft](../../../components/orpheus/builtin/rfft/README.md) | `in`: `f32` batches × fft_size × channels (`row_major_block`); `spectrum`: `complex<f32>` batches × RFFT bins:fft_size × channels (`halfcomplex`) |
| [same_tick_mux](../../../components/orpheus/builtin/same_tick_mux/README.md) | `select_slot`: `i32` scalar |
| [sample_history](../../../components/orpheus/builtin/sample_history/README.md) | `in`: `f32` channels; `current`: `f32` length × channels; `delayed`: `f32` length × channels |
| [saturation](../../../components/orpheus/builtin/saturation/README.md) | `limit_slot`: `f32` scalar; `soft_slot`: `f32` scalar |
| [scalar_math](../../../components/orpheus/builtin/scalar_math/README.md) | `a`: `f32` scalar; `b`: `f32` scalar; `c`: `f32` scalar; `out`: `f32` scalar; `operation_slot`: `i32` scalar; `a_default_slot`: `f32` scalar; `b_default_slot`: `f32` scalar; `c_default_slot`: `f32` scalar |
| [scalar_memory](../../../components/orpheus/builtin/scalar_memory/README.md) | `in`: `f32` scalar; `update`: `i32` scalar; `initial`: `f32` scalar; `out`: `f32` scalar; `enabled`: `i32` scalar; `initial_value_slot`: `f32` scalar |
| [scalar_source](../../../components/orpheus/builtin/scalar_source/README.md) | `out`: `f32*` scalar |
| [scalar_to_i32](../../../components/orpheus/builtin/scalar_to_i32/README.md) | `in`: `f32` scalar; `out`: `i32` scalar |
| [signal_gen](../../../components/orpheus/builtin/signal_gen/README.md) | `amplitude_slot`: `f32` scalar |
| [sine_mod](../../../components/orpheus/builtin/sine_mod/README.md) | `freq_hz_slot`: `f32` scalar [Hz]; `depth_slot`: `f32` scalar |
| [slot_gain](../../../components/orpheus/builtin/slot_gain/README.md) | `gain`: `f32` scalar; `invert`: `i32` scalar |
| [soft_clipper](../../../components/orpheus/builtin/soft_clipper/README.md) | `drive_db_slot`: `f32` scalar [dB] |
| [spatial_enhancer](../../../components/orpheus/builtin/spatial_enhancer/README.md) | `width_slot`: `f32` scalar; `air_slot`: `f32` scalar; `mono_mix_slot`: `f32` scalar |
| [square](../../../components/orpheus/builtin/square/README.md) | `out`: `f32` channels |
| [sweep_gen](../../../components/orpheus/builtin/sweep_gen/README.md) | `amplitude_slot`: `f32` scalar |
| [switch](../../../components/orpheus/builtin/switch/README.md) | `enable_slot`: `f32` scalar |
| [threshold_cross](../../../components/orpheus/builtin/threshold_cross/README.md) | `in`: `f32` scalar; `level`: `i32` scalar |
| [timer](../../../components/orpheus/builtin/timer/README.md) | `remaining`: `i32` scalar |
| [trapezoid_ratio](../../../components/orpheus/builtin/trapezoid_ratio/README.md) | `alpha_slot`: `f32` scalar; `epsilon_slot`: `f32` scalar; `division_mode_slot`: `i32` scalar |
| [treble](../../../components/orpheus/builtin/treble/README.md) | `gain_db_slot`: `f32` scalar [dB] |
| [trigger_counter](../../../components/orpheus/builtin/trigger_counter/README.md) | `count`: `i32` scalar |
