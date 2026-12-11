# 公共组件使用目录

按用途组织的116个可新建组件。默认显示56项常用，60项高级可展开；搜索同时覆盖全部。ID稳定，显示层级不改变算法或工程。

每份README先说明用途与接线，再列完整接口、默认值、更新边界和相近组件差异。`audio`是音频块，`bulk`是计算数组，`trigger`只有驱动；尺寸相同不代表可以混接。

## 输入与输出

- [WAV 文件输入](wav_in/README.md)：`wav_in` · 常用
- [WAV 文件输出](wav_out/README.md)：`wav_out` · 常用
- [声卡音频输入](device_in/README.md)：`device_in` · 常用
- [声卡音频输出](device_out/README.md)：`device_out` · 常用
- [正弦信号源](signal_gen/README.md)：`signal_gen` · 常用
- [扫频信号源](sweep_gen/README.md)：`sweep_gen` · 常用
- [常量信号源](constant_source/README.md)：`constant_source` · 常用
- [音频丢弃端](null_sink/README.md)：`null_sink` · 常用
- [MP3 文件输入](mp3_in/README.md)：`mp3_in` · 高级
- [宿主音频缓冲接口](host_audio/README.md)：`host_audio` · 高级
- [音频缓冲驱动源](buffer_source/README.md)：`buffer_source` · 高级
- [嵌入式音频输入](embed_in/README.md)：`embed_in` · 高级
- [嵌入式音频输出](embed_out/README.md)：`embed_out` · 高级

## 路由与混音

- [通道索引路由](channel_router/README.md)：`channel_router` · 常用
- [音频通道拆分](deinterleave/README.md)：`deinterleave` · 常用
- [音频通道合并](interleave/README.md)：`interleave` · 常用
- [双路加权混音](mixer/README.md)：`mixer` · 常用
- [系数矩阵混音](matrix_mul/README.md)：`matrix_mul` · 常用
- [多路音频选择](n_way_mux/README.md)：`n_way_mux` · 常用
- [多路同拍音频切换器](same_tick_mux/README.md)：`same_tick_mux` · 高级
- [双源通道选择](channel_selector/README.md)：`channel_selector` · 高级
- [M/S立体声宽度调整](spatial_enhancer/README.md)：`spatial_enhancer` · 高级
- [固定索引通道选择](input_select/README.md)：`input_select` · 高级，待合并验证
- [静态矩阵路由](output_router/README.md)：`output_router` · 高级，待合并验证

## 增益与动态

- [增益](gain/README.md)：`gain` · 常用
- [线性增益](linear_gain/README.md)：`linear_gain` · 常用
- [左右声道平衡](balance/README.md)：`balance` · 常用
- [静音渐变](mute/README.md)：`mute` · 常用
- [通断渐变](switch/README.md)：`switch` · 常用
- [峰值增益限幅](limiter/README.md)：`limiter` · 常用
- [饱和限幅](saturation/README.md)：`saturation` · 常用
- [软削波](soft_clipper/README.md)：`soft_clipper` · 常用
- [RMS音量均衡](loudness_normalizer/README.md)：`loudness_normalizer` · 常用
- [RMS自动增益控制](loudness_gain_control/README.md)：`loudness_gain_control` · 常用
- [正弦与周期表调制](sine_mod/README.md)：`sine_mod` · 常用
- [声道分组增益斜坡](gain_ramper/README.md)：`gain_ramper` · 高级
- [指数增益斜坡](exponential_gain/README.md)：`exponential_gain` · 高级
- [逐样本增益包络](one_pole_envelope/README.md)：`one_pole_envelope` · 高级
- [逐样本变化率限制](noise_slew/README.md)：`noise_slew` · 高级

## 滤波与均衡

- [二阶滤波器（Biquad）](biquad/README.md)：`biquad` · 常用
- [低频音调控制](bass/README.md)：`bass` · 常用
- [中频音调控制](midrange/README.md)：`midrange` · 常用
- [高频音调控制](treble/README.md)：`treble` · 常用
- [FIR 滤波器](fir/README.md)：`fir` · 常用
- [双段二阶滤波器](biquad_bank/README.md)：`biquad_bank` · 高级
- [级联二阶滤波器组](iir_bank/README.md)：`iir_bank` · 高级
- [多通道FIR滤波器组](fir_bank/README.md)：`fir_bank` · 高级
- [直接型任意阶IIR](iir/README.md)：`iir` · 高级

## 延迟与重采样

- [音频延迟与干湿混合](delay/README.md)：`delay` · 常用
- [独立声道延迟](delay_line/README.md)：`delay_line` · 常用
- [有理倍采样率转换](rational_resample/README.md)：`rational_resample` · 常用
- [整数倍降采样](resample/README.md)：`resample` · 常用
- [共享池声道延迟](pool_delay/README.md)：`pool_delay` · 高级

## 频域处理

- [窗函数](window/README.md)：`window` · 常用
- [实数FFT](rfft/README.md)：`rfft` · 常用
- [实数IFFT](ifft/README.md)：`ifft` · 常用
- [重叠音频分帧](circular_buffer/README.md)：`circular_buffer` · 高级
- [重叠相加](overlap_add/README.md)：`overlap_add` · 高级
- [半复数频谱解包](halfcomplex_decode/README.md)：`halfcomplex_decode` · 高级
- [半复数频谱打包](halfcomplex_encode/README.md)：`halfcomplex_encode` · 高级
- [复数功率与dB能量](complex_power/README.md)：`complex_power` · 高级
- [复数增益与差值分流](complex_gain_split/README.md)：`complex_gain_split` · 高级

## 测量与观测

- [波形观察](probe_waveform/README.md)：`probe_waveform` · 常用
- [RMS电平表](probe_rms/README.md)：`probe_rms` · 常用
- [峰值电平表](probe_peak/README.md)：`probe_peak` · 常用
- [FFT频谱观察](probe_spectrum/README.md)：`probe_spectrum` · 常用
- [RMS与峰值检测](level_detect/README.md)：`level_detect` · 常用
- [扫频响应记录](sweep_record/README.md)：`sweep_record` · 常用
- [音频窗口总能量](frame_energy/README.md)：`frame_energy` · 高级
- [相干矩阵](coherence_matrix/README.md)：`coherence_matrix` · 高级
- [单端噪声特征检测](noise_detector/README.md)：`noise_detector` · 高级
- [双端噪声与失真估计](noise_detector_ab/README.md)：`noise_detector_ab` · 高级
- [NLMS残差分析](noise_detector_nlms/README.md)：`noise_detector_nlms` · 高级

## 数学与数组

- [音频反相](negate/README.md)：`negate` · 常用
- [逐样本平方](square/README.md)：`square` · 常用
- [逐样本乘法](sample_product/README.md)：`sample_product` · 常用
- [浮点数组常量](bulk_constant/README.md)：`bulk_constant` · 常用
- [数组逐元素运算](bulk_math/README.md)：`bulk_math` · 常用
- [标量基础运算](scalar_math/README.md)：`scalar_math` · 高级
- [浮点转32位整数](scalar_to_i32/README.md)：`scalar_to_i32` · 高级
- [数组标量缩放](bulk_scale/README.md)：`bulk_scale` · 高级
- [数组有序求和](bulk_sum/README.md)：`bulk_sum` · 高级
- [线性与dB换算](bulk_db/README.md)：`bulk_db` · 高级
- [数组步进切片](bulk_slice/README.md)：`bulk_slice` · 高级
- [数组通道拆分](bulk_deinterleave/README.md)：`bulk_deinterleave` · 高级
- [数组通道合并](bulk_interleave/README.md)：`bulk_interleave` · 高级
- [互补系数展开](complementary_coefficients/README.md)：`complementary_coefficients` · 高级
- [音频帧取样](audio_sample/README.md)：`audio_sample` · 高级
- [数组逐元素相减](bulk_subtract/README.md)：`bulk_subtract` · 高级，待合并验证

## 控制与平滑

- [参数查表插值](interp_lut/README.md)：`interp_lut` · 常用
- [数据表线性插值](bulk_lookup/README.md)：`bulk_lookup` · 高级
- [标量采样保持](scalar_memory/README.md)：`scalar_memory` · 高级
- [增量触发保持](delta_hold/README.md)：`delta_hold` · 高级
- [数组指数平滑](bulk_one_pole/README.md)：`bulk_one_pole` · 高级
- [双系数梯形平滑](dual_trapezoid_smooth/README.md)：`dual_trapezoid_smooth` · 高级
- [双路梯形平滑比值](trapezoid_ratio/README.md)：`trapezoid_ratio` · 高级
- [数组方向保持限速](bulk_guarded_slew/README.md)：`bulk_guarded_slew` · 高级
- [数组控制中继](bulk_relay/README.md)：`bulk_relay` · 高级

## 驱动与缓冲

- [纯任务驱动源](task_source/README.md)：`task_source` · 常用
- [分频选拍器](trigger_selector/README.md)：`trigger_selector` · 常用
- [触发分频器](trigger_divider/README.md)：`trigger_divider` · 常用
- [选拍重分块](audio_reblock/README.md)：`audio_reblock` · 常用
- [音频重分块 FIFO](audio_reblock_fifo/README.md)：`audio_reblock_fifo` · 高级
- [异步任务桥](async_bridge/README.md)：`async_bridge` · 高级
- [双路缓冲合流](rate_sync/README.md)：`rate_sync` · 高级
- [音频数据快照](audio_bulk_snapshot/README.md)：`audio_bulk_snapshot` · 高级
- [数组环形历史](bulk_ring_delay/README.md)：`bulk_ring_delay` · 高级
- [音频组块器](downrate/README.md)：`downrate` · 高级，待合并验证
- [音频拆块器](block_split/README.md)：`block_split` · 高级，待合并验证

## 自适应与降噪

- [归一化最小均方](nlms/README.md)：`nlms` · 常用
- [FxLMS自适应FIR核心](adaptive_fir/README.md)：`adaptive_fir` · 高级

## 工程与平台

- [音频占位桩](placeholder/README.md)：`placeholder` · 常用
- [访问桥](access_bridge/README.md)：`access_bridge` · 常用
- [平台资源钩子](platform_hook/README.md)：`platform_hook` · 高级
- [SPORT/TDM 输入](sport_tdm_in/README.md)：`sport_tdm_in` · 高级
- [SPORT/TDM 输出](sport_tdm_out/README.md)：`sport_tdm_out` · 高级

## 兼容与迁出

[uart_link](uart_link/README.md)仅支持旧工程兼容；新工程使用access_bridge。五个迁出实现完整保存在[recycled](../../../recycled/component-library-2026-12/README.md)，被引用的版本归所属工程私有依赖。

在仓库根运行 `python scripts/check_component_library.py` 检查README与正式工程组件引用。

## 阅读组件实现

在组件库条目或画布实例点击 `‹/›`，可在同一[组件资源浏览器](../../../docs/HOW/reference/component-resources.md)中查看手写源码、原始 YAML、README、生成代码和构建文件。实例入口还提供当前参数快照。

资源浏览器顶部现可校验、生成和构建现有组件，并按内容哈希显示是否最新；工程工具栏提供“构建所用组件”。见[组件生命周期说明](../../../docs/HOW/reference/component-lifecycle.md)。
