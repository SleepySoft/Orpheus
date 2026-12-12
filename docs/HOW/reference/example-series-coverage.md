# 示例系列：逐组件覆盖与验证

> 配套[场景设计与迁移清单](example-series-plan.md)。实际配方列由 `python scripts/validate_example_series.py --generate --write-coverage` 依据导入/展开/编译结果生成；引用覆盖与数值行为验证分开计量。

- **M 主实验**：作为该系列的主实验重点或必要基础模块；不是把所有 M 组件一次塞进同一默认图。
- **V 扩展**：同系列的展开、替换或数值对照配方，必须有操作和预期，不另加顶层菜单入口。
- **S 宿主/平台**：附真实宿主、模拟程序或硬件适配；不宣称只有 YAML 就能一键运行。
- **K 兼容**：已有差异化历史语义/待合并组件，保留数值与迁移测试，不新建重复应用。隐藏的 uart_link 单列计数。

当前 118 个声明＝52 M＋51 V＋9 S＋6 K。新示例内容涉及 112/117 个可新建组件，其余 5 个可见候选合并组件保留兼容验证。教学目标和实际配方分别列出；软件执行与独立数值断言见 `orpheus_core/tests/test_example_series.py`。声卡试听、真实 Bridge 和 SPORT 上板不计入软件通过结果。

所有下列组件的完整 ID 均为 `orpheus.builtin.<目录名>`。归属指主要教学场景，同一组件可在别的场景正常复用。

| 系列 | 主实验重点 | 同系列扩展 | 宿主/平台 | 兼容 |
|---|---:|---:|---:|---:|
| 01 单文件可调播放器 | 12 | 1 | 0 | 0 |
| 02 系统音频调音台 | 2 | 5 | 0 | 0 |
| 03 节目音量均衡 | 1 | 3 | 0 | 0 |
| 04 多声道与音箱管理 | 5 | 5 | 0 | 2 |
| 05 效果试听台 | 4 | 6 | 0 | 0 |
| 06 信号与测量工作台 | 6 | 6 | 0 | 0 |
| 07 可展开频域处理 | 10 | 9 | 0 | 1 |
| 08 自适应滤波实验室 | 1 | 3 | 0 | 0 |
| 09 控制与包络工作台 | 7 | 9 | 0 | 0 |
| 10 块长与采样率适配 | 4 | 3 | 0 | 2 |
| 11 宿主与双任务管线 | 0 | 0 | 3 | 0 |
| 12 同图部署与设备调音 | 0 | 1 | 6 | 1 |

## 完整矩阵

| 组件 | 中文功能名 | 系列 | 层次 | 教学特点或保留理由 | 实际配方 |
|---|---|---|---|---|---|
| [access_bridge](../../../components/orpheus/builtin/access_bridge/README.md) | 访问桥 | 12 | 宿主/平台 | 无音频端口的部署访问桥；半双工调参与观测，不是串口音频链 | [配方](../../../examples/12_platform_deployment/recipe_access.yaml) |
| [adaptive_fir](../../../components/orpheus/builtin/adaptive_fir/README.md) | FxLMS自适应FIR核心 | 08 | 扩展 | x、deriv 与 err(实际为目标 d) 的不同职责；简化次路模型边界 | [配方](../../../examples/08_adaptive_filter_lab/recipe_adaptive.yaml) |
| [async_bridge](../../../components/orpheus/builtin/async_bridge/README.md) | 异步任务桥 | 11 | 宿主/平台 | 跨 Task 的 SPSC 数据面、独立消费触发及水位/欠载/溢出 | [配方](../../../examples/11_host_multitask/project.yaml) |
| [audio_bulk_snapshot](../../../components/orpheus/builtin/audio_bulk_snapshot/README.md) | 音频数据快照 | 09 | 扩展 | 将本次音频发布为同次调用可读的 BULK 快照，不冒充上一拍 | [配方](../../../examples/09_control_envelope/recipe_snapshot.yaml) |
| [audio_reblock](../../../components/orpheus/builtin/audio_reblock/README.md) | 选拍重分块 | 10 | 主实验 | 24→32 帧按 0111 交付，采样率不变；可展开选择器与 FIFO | [配方](../../../examples/10_rate_block_adaptation/project.yaml) |
| [audio_reblock_fifo](../../../components/orpheus/builtin/audio_reblock_fifo/README.md) | 音频重分块 FIFO | 10 | 扩展 | 独立写入与读取触发、容量及欠载；由 audio_reblock 展开观察 | [配方](../../../examples/10_rate_block_adaptation/project.yaml) |
| [audio_sample](../../../components/orpheus/builtin/audio_sample/README.md) | 音频帧取样 | 09 | 扩展 | 从块中取指定一帧，不是 RMS 或均值；显示索引与通道含义 | [配方](../../../examples/09_control_envelope/recipe_sample.yaml) |
| [balance](../../../components/orpheus/builtin/balance/README.md) | 左右声道平衡 | 01 | 主实验 | 偶/奇通道分组的左右平衡与平滑，不宣称恒功率声像 | [配方](../../../examples/01_music_player/project.yaml) |
| [bass](../../../components/orpheus/builtin/bass/README.md) | 低频音调控制 | 01 | 主实验 | 一阶低频音调；实时调 gain_db，fc 需重启 | [配方](../../../examples/01_music_player/project.yaml) |
| [biquad](../../../components/orpheus/builtin/biquad/README.md) | 二阶滤波器（Biquad） | 02 | 扩展 | 七种 RBJ 形状与 Q；频率/Q/增益需重新准备 | [配方](../../../examples/02_system_equalizer/recipe_biquad.yaml) |
| [biquad_bank](../../../components/orpheus/builtin/biquad_bank/README.md) | 双段二阶滤波器 | 02 | 扩展 | 固定双段 peaking 与 bq0.coefs/bq1.coefs 整组热写 | [配方](../../../examples/02_system_equalizer/recipe_biquad_bank.yaml) |
| [block_split](../../../components/orpheus/builtin/block_split/README.md) | 音频拆块器 | 10 | 兼容 | 完整大块的独立小块读取及未读覆盖约束，留给兼容数值测试 | 兼容回归，不增加推荐入口 |
| [buffer_source](../../../components/orpheus/builtin/buffer_source/README.md) | 音频缓冲驱动源 | 11 | 宿主/平台 | 宿主写 samples→ready→推进自身 Task；缺新块不能重放旧块 | [配方](../../../examples/11_host_multitask/recipe_buffer_source.yaml) |
| [bulk_constant](../../../components/orpheus/builtin/bulk_constant/README.md) | 浮点数组常量 | 09 | 主实验 | 显式触发发布数组、首项、末项，长度不代表音频时间 | [配方](../../../examples/09_control_envelope/project.yaml) |
| [bulk_db](../../../components/orpheus/builtin/bulk_db/README.md) | 线性与dB换算 | 07 | 扩展 | 功率 10log10 与幅值 20log10 的区别，不把线性量直接接 dB | [配方](../../../examples/07_spectral_processing/recipe_band_energy.yaml) |
| [bulk_deinterleave](../../../components/orpheus/builtin/bulk_deinterleave/README.md) | 数组通道拆分 | 07 | 扩展 | 交错 BULK 拆通道，保留元素与通道维度，不转换音频类型 | [配方](../../../examples/07_spectral_processing/recipe_array_layout.yaml) |
| [bulk_guarded_slew](../../../components/orpheus/builtin/bulk_guarded_slew/README.md) | 数组方向保持限速 | 09 | 扩展 | 每次调用的方向保持限速，与每秒逐样本限速对照 | [配方](../../../examples/09_control_envelope/recipe_slew.yaml) |
| [bulk_interleave](../../../components/orpheus/builtin/bulk_interleave/README.md) | 数组通道合并 | 07 | 扩展 | 数组合并每次到达即执行，未接通道置零，不隐式会合 | [配方](../../../examples/07_spectral_processing/recipe_array_layout.yaml) |
| [bulk_lookup](../../../components/orpheus/builtin/bulk_lookup/README.md) | 数据表线性插值 | 09 | 扩展 | 图数据端口提供表；越界输出零，与 interp_lut 端点钳位不同 | [配方](../../../examples/09_control_envelope/recipe_lookup.yaml) |
| [bulk_math](../../../components/orpheus/builtin/bulk_math/README.md) | 数组逐元素运算 | 07 | 主实验 | 同形数组逐项运算及默认侧输入，明确真实驱动次数 | [配方](../../../examples/07_spectral_processing/recipe_weights.yaml) |
| [bulk_one_pole](../../../components/orpheus/builtin/bulk_one_pole/README.md) | 数组指数平滑 | 07 | 扩展 | 各频点独立 EMA 与 update 保持，元素数不改变 Task 频率 | [配方](../../../examples/07_spectral_processing/recipe_history.yaml) |
| [bulk_relay](../../../components/orpheus/builtin/bulk_relay/README.md) | 数组控制中继 | 09 | 主实验 | 完整系数数组的控制入口、活动 shape 与双 Bank 提交 | [配方](../../../examples/09_control_envelope/recipe_relay.yaml) |
| [bulk_ring_delay](../../../components/orpheus/builtin/bulk_ring_delay/README.md) | 数组环形历史 | 07 | 扩展 | 整批先写后读的频谱历史，不冒充逐样本延迟线 | [配方](../../../examples/07_spectral_processing/recipe_history.yaml) |
| [bulk_scale](../../../components/orpheus/builtin/bulk_scale/README.md) | 数组标量缩放 | 07 | 主实验 | 数组乘显式 f32 或 i32 标量，二者互斥；latest 侧输入先就绪 | [配方](../../../examples/07_spectral_processing/recipe_weights.yaml) |
| [bulk_slice](../../../components/orpheus/builtin/bulk_slice/README.md) | 数组步进切片 | 07 | 扩展 | 按 offset/stride 提取频带/字段，不充当复数解包器 | [配方](../../../examples/07_spectral_processing/recipe_band_energy.yaml) |
| [bulk_subtract](../../../components/orpheus/builtin/bulk_subtract/README.md) | 数组逐元素相减 | 07 | 兼容 | 严格要求双输入的历史减法入口，不为覆盖另建演示 | 兼容回归，不增加推荐入口 |
| [bulk_sum](../../../components/orpheus/builtin/bulk_sum/README.md) | 数组有序求和 | 07 | 扩展 | 每通道按元素有序求和；总能量、均值和跨拍累计分开 | [配方](../../../examples/07_spectral_processing/recipe_band_energy.yaml) |
| [channel_router](../../../components/orpheus/builtin/channel_router/README.md) | 通道索引路由 | 04 | 主实验 | 0-based 索引交换、复制、置零，输出通道可增减 | [配方](../../../examples/04_speaker_management/recipe_crossover_lr4.yaml) |
| [channel_selector](../../../components/orpheus/builtin/channel_selector/README.md) | 双源通道选择 | 04 | 扩展 | 双源逻辑索引、i32 热切换与可选基底累加，不自动等齐 | [配方](../../../examples/04_speaker_management/recipe_selector.yaml) |
| [circular_buffer](../../../components/orpheus/builtin/circular_buffer/README.md) | 重叠音频分帧 | 07 | 主实验 | 帧长/帧移/批次和启动历史；展开槽数不等于时间推进 | [配方](../../../examples/07_spectral_processing/project.yaml) |
| [coherence_matrix](../../../components/orpheus/builtin/coherence_matrix/README.md) | 相干矩阵 | 06 | 扩展 | 相同/独立通道的相干矩阵，静音与预热不作恒 1 断言 | [配方](../../../examples/06_measurement_workbench/recipe_noise.yaml) |
| [complementary_coefficients](../../../components/orpheus/builtin/complementary_coefficients/README.md) | 互补系数展开 | 07 | 扩展 | x 与 total-x 的分组布局及互补频带权重，无自动夹界 | [配方](../../../examples/07_spectral_processing/recipe_weights.yaml) |
| [complex_gain_split](../../../components/orpheus/builtin/complex_gain_split/README.md) | 复数增益与差值分流 | 07 | 主实验 | 显式加权频谱与剩余频谱；先乘后减，不是噪声自动估计 | [配方](../../../examples/07_spectral_processing/project.yaml) |
| [complex_power](../../../components/orpheus/builtin/complex_power/README.md) | 复数功率与dB能量 | 07 | 扩展 | 复功率和窗口能量，无 FFT 归一化，不冒充标准 PSD | [配方](../../../examples/07_spectral_processing/recipe_band_energy.yaml) |
| [constant_source](../../../components/orpheus/builtin/constant_source/README.md) | 常量信号源 | 06 | 扩展 | 已知直流值验证增益与探针，只接离线/丢弃端 | [配方](../../../examples/06_measurement_workbench/recipe_energy.yaml) |
| [deinterleave](../../../components/orpheus/builtin/deinterleave/README.md) | 音频通道拆分 | 04 | 扩展 | 可变输出引脚、逐出口同步完成，不把拆分误当并行会合 | [配方](../../../examples/04_speaker_management/recipe_split_join.yaml) |
| [delay](../../../components/orpheus/builtin/delay/README.md) | 音频延迟与干湿混合 | 05 | 主实验 | 共享毫秒延迟与干湿混合，试听梳状效应 | [配方](../../../examples/05_effects_workbench/project.yaml) |
| [delay_line](../../../components/orpheus/builtin/delay_line/README.md) | 独立声道延迟 | 04 | 主实验 | 独立声道整数样本对齐与真实群延迟测量 | [配方](../../../examples/04_speaker_management/project.yaml) |
| [delta_hold](../../../components/orpheus/builtin/delta_hold/README.md) | 增量触发保持 | 09 | 扩展 | 正向增量触发与批次保持，下降/等号和冷启动对照 | [配方](../../../examples/09_control_envelope/recipe_delta.yaml) |
| [device_in](../../../components/orpheus/builtin/device_in/README.md) | 声卡音频输入 | 02 | 主实验 | Loopback 与麦克风区别、实际采集设备及宿主节拍 | [配方](../../../examples/02_system_equalizer/project.yaml) |
| [device_out](../../../components/orpheus/builtin/device_out/README.md) | 声卡音频输出 | 01 | 主实验 | 播放设备与图时钟分工，不自动充当图内时钟源 | [配方](../../../examples/01_music_player/project.yaml) |
| [downrate](../../../components/orpheus/builtin/downrate/README.md) | 音频组块器 | 10 | 兼容 | 完整批次拼接与独立读取；不是降采样，不强换成 FIFO | 兼容回归，不增加推荐入口 |
| [dual_trapezoid_smooth](../../../components/orpheus/builtin/dual_trapezoid_smooth/README.md) | 双系数梯形平滑 | 09 | 扩展 | 快/慢梯形状态与 EMA 的区别，首批初值影响 | [配方](../../../examples/09_control_envelope/recipe_trapezoid.yaml) |
| [embed_in](../../../components/orpheus/builtin/embed_in/README.md) | 嵌入式音频输入 | 12 | 宿主/平台 | 平台提交完整采集块再推进 Task，缺块明确报错 | [配方](../../../examples/12_platform_deployment/project.yaml) |
| [embed_out](../../../components/orpheus/builtin/embed_out/README.md) | 嵌入式音频输出 | 12 | 宿主/平台 | 平台在 Task 后读取有效输出，不伪造 DAC 工作 | [配方](../../../examples/12_platform_deployment/project.yaml) |
| [exponential_gain](../../../components/orpheus/builtin/exponential_gain/README.md) | 指数增益斜坡 | 09 | 扩展 | 显式目标、每样本乘数和剩余调用数；不假装自动毫秒请求 | [配方](../../../examples/09_control_envelope/recipe_exponential.yaml) |
| [fir](../../../components/orpheus/builtin/fir/README.md) | FIR 滤波器 | 02 | 扩展 | 共享冲激响应、抽头数与线性相位群延迟；修改系数需重启 | [配方](../../../examples/02_system_equalizer/recipe_fir.yaml) |
| [fir_bank](../../../components/orpheus/builtin/fir_bank/README.md) | 多通道FIR滤波器组 | 02 | 扩展 | 共享/逐通道/系数库，活动抽头与运行期系数集切换 | [配方](../../../examples/02_system_equalizer/recipe_fir_banks.yaml) |
| [frame_energy](../../../components/orpheus/builtin/frame_energy/README.md) | 音频窗口总能量 | 06 | 扩展 | 平方总和与 RMS 区别，改变窗口长度后显式归一化 | [配方](../../../examples/06_measurement_workbench/recipe_energy.yaml) |
| [gain](../../../components/orpheus/builtin/gain/README.md) | 增益 | 01 | 主实验 | 音量 dB 平滑；变体比较共享线性与逐通道 BULK 模式 | [配方](../../../examples/01_music_player/project.yaml) |
| [gain_ramper](../../../components/orpheus/builtin/gain_ramper/README.md) | 声道分组增益斜坡 | 01 | 主实验 | 独立播放淡变；变体显示声道分组及包络状态 | [配方](../../../examples/01_music_player/project.yaml) |
| [halfcomplex_decode](../../../components/orpheus/builtin/halfcomplex_decode/README.md) | 半复数频谱解包 | 07 | 主实验 | 解包 DC/Nyquist 与 Re/Im，明确 bins 与批次 | [配方](../../../examples/07_spectral_processing/project.yaml) |
| [halfcomplex_encode](../../../components/orpheus/builtin/halfcomplex_encode/README.md) | 半复数频谱打包 | 07 | 主实验 | 完整非负频点重新打包，不替代 IFFT 或归一化 | [配方](../../../examples/07_spectral_processing/project.yaml) |
| [host_audio](../../../components/orpheus/builtin/host_audio/README.md) | 宿主音频缓冲接口 | 11 | 宿主/平台 | 纯 Buffer 边界、提交/推进/读回；宿主与上游供数互斥 | [配方](../../../examples/11_host_multitask/project.yaml) |
| [ifft](../../../components/orpheus/builtin/ifft/README.md) | 实数IFFT | 07 | 主实验 | 互斥输入视图与 1/N 归一化，不隐含 overlap-add | [配方](../../../examples/07_spectral_processing/project.yaml) |
| [iir](../../../components/orpheus/builtin/iir/README.md) | 直接型任意阶IIR | 02 | 扩展 | 任意阶直接型多项式与 SOS 区别，不把高阶直接型作为首选 | [配方](../../../examples/02_system_equalizer/recipe_iir.yaml) |
| [iir_bank](../../../components/orpheus/builtin/iir_bank/README.md) | 级联二阶滤波器组 | 02 | 主实验 | 多级 SOS 调音、逐通道级数及系数 BULK 实际布局 | [配方](../../../examples/02_system_equalizer/recipe_iir_channels.yaml) |
| [input_select](../../../components/orpheus/builtin/input_select/README.md) | 固定索引通道选择 | 04 | 兼容 | 1-based 与短列表/覆盖语义不同，保留兼容检查不重复演示 | 兼容回归，不增加推荐入口 |
| [interleave](../../../components/orpheus/builtin/interleave/README.md) | 音频通道合并 | 04 | 扩展 | 可变输入与空引脚置零；先验证逐到达输出次数 | [配方](../../../examples/04_speaker_management/recipe_split_join.yaml) |
| [interp_lut](../../../components/orpheus/builtin/interp_lut/README.md) | 参数查表插值 | 03 | 扩展 | 将测量量映射为控制目标，参数表与端点钳位 | [配方](../../../examples/03_program_leveler/recipe_mapping.yaml) |
| [level_detect](../../../components/orpheus/builtin/level_detect/README.md) | RMS与峰值检测 | 03 | 扩展 | 峰值/RMS 平滑与统计 dB 模式；单位和测量范围明确 | [配方](../../../examples/03_program_leveler/recipe_detector.yaml) |
| [limiter](../../../components/orpheus/builtin/limiter/README.md) | 峰值增益限幅 | 01 | 主实验 | 增益压限及峰值读回；变体比较共享/逐通道/反馈模式 | [配方](../../../examples/01_music_player/project.yaml) |
| [linear_gain](../../../components/orpheus/builtin/linear_gain/README.md) | 线性增益 | 05 | 扩展 | 线性幅值、反相与无内置平滑，不与 dB 音量混用 | [配方](../../../examples/05_effects_workbench/recipe_arrival.yaml) |
| [linked_dynamics](../../../components/orpheus/builtin/linked_dynamics/README.md) | 联动压缩与前视峰值限幅 | 04 | 扩展 | 同组逐帧共用增益、可选同步侧链、48 帧前视与衰减读回 | [配方](../../../examples/04_speaker_management/recipe_linked_dynamics.yaml) |
| [loudness_gain_control](../../../components/orpheus/builtin/loudness_gain_control/README.md) | RMS自动增益控制 | 03 | 扩展 | 检测/决策/施加可展开，对照一体化控制及调用时机 | [配方](../../../examples/03_program_leveler/recipe_decomposed.yaml) |
| [loudness_normalizer](../../../components/orpheus/builtin/loudness_normalizer/README.md) | RMS音量均衡 | 03 | 主实验 | 有门限和增益上下限的节目 RMS 均衡，非 LUFS | [配方](../../../examples/03_program_leveler/project.yaml) |
| [matrix_mul](../../../components/orpheus/builtin/matrix_mul/README.md) | 系数矩阵混音 | 04 | 主实验 | 2→4/6 路矩阵上混与下混，行列、线性系数及热写 | [配方](../../../examples/04_speaker_management/project.yaml) |
| [midrange](../../../components/orpheus/builtin/midrange/README.md) | 中频音调控制 | 01 | 主实验 | 中心频段增益与 Q 的作用，实时增益和重启参数分开 | [配方](../../../examples/01_music_player/project.yaml) |
| [mixer](../../../components/orpheus/builtin/mixer/README.md) | 双路加权混音 | 05 | 扩展 | 干湿两路加权；每次到达立即运算，不当作单拍会合器 | [配方](../../../examples/05_effects_workbench/recipe_mix.yaml) |
| [mp3_in](../../../components/orpheus/builtin/mp3_in/README.md) | MP3 文件输入 | 01 | 扩展 | 准备期解码和重采样、中文路径及 EOF/内存边界 | [配方](../../../examples/01_music_player/recipe_decoder.yaml) |
| [mute](../../../components/orpheus/builtin/mute/README.md) | 静音渐变 | 01 | 主实验 | 阈值开关与平滑静音，不把中间值当音量 | [配方](../../../examples/01_music_player/project.yaml) |
| [n_way_mux](../../../components/orpheus/builtin/n_way_mux/README.md) | 多路音频选择 | 05 | 扩展 | 逐到达选路与跨相邻路淡化，对照 same_tick_mux 的提交语义 | [配方](../../../examples/05_effects_workbench/recipe_arrival.yaml) |
| [negate](../../../components/orpheus/builtin/negate/README.md) | 音频反相 | 08 | 扩展 | 相位反相与已对齐抵消；延迟失配不能相消 | [配方](../../../examples/08_adaptive_filter_lab/recipe_cancel.yaml) |
| [nlms](../../../components/orpheus/builtin/nlms/README.md) | 归一化最小均方 | 08 | 扩展 | 外部误差更新与冻结；不把期望信号直接当误差 | [配方](../../../examples/08_adaptive_filter_lab/recipe_nlms_frozen.yaml) |
| [noise_detector](../../../components/orpheus/builtin/noise_detector/README.md) | 单端噪声特征检测 | 06 | 扩展 | 平坦度/削波/突刺诊断，不宣称自动降噪 | [配方](../../../examples/06_measurement_workbench/recipe_noise.yaml) |
| [noise_detector_ab](../../../components/orpheus/builtin/noise_detector_ab/README.md) | 双端噪声与失真估计 | 06 | 扩展 | 参考先供数的双端残差估计，不把相干残差当标准 THD+N | [配方](../../../examples/06_measurement_workbench/recipe_residual.yaml) |
| [noise_detector_nlms](../../../components/orpheus/builtin/noise_detector_nlms/README.md) | NLMS残差分析 | 08 | 主实验 | 学习已知虚拟线性路径，观察残差、ERLE 与模型失配 | [配方](../../../examples/08_adaptive_filter_lab/project.yaml) |
| [noise_slew](../../../components/orpheus/builtin/noise_slew/README.md) | 逐样本变化率限制 | 05 | 扩展 | 限变化率造成的瞬态/高频损失，不作无损去噪器 | [配方](../../../examples/05_effects_workbench/recipe_noise_slew.yaml) |
| [null_sink](../../../components/orpheus/builtin/null_sink/README.md) | 音频丢弃端 | 06 | 主实验 | 无需监听的分析分支终止，直流和高幅测试不送声卡 | [配方](../../../examples/06_measurement_workbench/project.yaml) |
| [one_pole_envelope](../../../components/orpheus/builtin/one_pole_envelope/README.md) | 逐样本增益包络 | 09 | 主实验 | 显式起值/目标/冻结；末值交回外部状态保存 | [配方](../../../examples/09_control_envelope/project.yaml) |
| [output_router](../../../components/orpheus/builtin/output_router/README.md) | 静态矩阵路由 | 04 | 兼容 | 历史静态路由的短列表/零权重语义，不能直接等同 matrix_mul | 兼容回归，不增加推荐入口 |
| [overlap_add](../../../components/orpheus/builtin/overlap_add/README.md) | 重叠相加 | 07 | 主实验 | 合成窗、hop、缩放与尾部历史，群延迟和冲洗单测 | [配方](../../../examples/07_spectral_processing/project.yaml) |
| [placeholder](../../../components/orpheus/builtin/placeholder/README.md) | 音频占位桩 | 12 | 扩展 | 保留接口与 TODO 后逐块替换，占位可运行不代表算法等价 | [配方](../../../examples/12_platform_deployment/recipe_placeholder.yaml) |
| [platform_hook](../../../components/orpheus/builtin/platform_hook/README.md) | 平台资源钩子 | 12 | 宿主/平台 | 无音频端口的生成声明；平台钩子需真实适配 | [配方](../../../examples/12_platform_deployment/recipe_access.yaml) |
| [pool_delay](../../../components/orpheus/builtin/pool_delay/README.md) | 共享池声道延迟 | 04 | 扩展 | 共享池与独立声道延迟的存储/热改差异，只放高级对照 | [配方](../../../examples/04_speaker_management/recipe_pool.yaml) |
| [probe_peak](../../../components/orpheus/builtin/probe_peak/README.md) | 峰值电平表 | 01 | 主实验 | 当前块瞬时峰值而非长期响度，与 RMS 并排 | [配方](../../../examples/01_music_player/project.yaml) |
| [probe_rms](../../../components/orpheus/builtin/probe_rms/README.md) | RMS电平表 | 01 | 主实验 | 当前块联合 RMS 与峰值区别，原音逐位透传 | [配方](../../../examples/01_music_player/project.yaml) |
| [probe_spectrum](../../../components/orpheus/builtin/probe_spectrum/README.md) | FFT频谱观察 | 06 | 主实验 | 首声道显示谱及窗口长度，不替代计算用 FFT 数据 | [配方](../../../examples/06_measurement_workbench/project.yaml) |
| [probe_waveform](../../../components/orpheus/builtin/probe_waveform/README.md) | 波形观察 | 06 | 主实验 | 首声道波形与观测刷新率，不误作逐样本日志 | [配方](../../../examples/06_measurement_workbench/project.yaml) |
| [rate_sync](../../../components/orpheus/builtin/rate_sync/README.md) | 双路缓冲合流 | 10 | 扩展 | 同采样率不同批次的 LCM 合流；沿已验证 dataflow 路径复验，不当作新 Task 链通用等齐器 | [配方](../../../examples/10_rate_block_adaptation/recipe_lcm.yaml) |
| [rational_resample](../../../components/orpheus/builtin/rational_resample/README.md) | 有理倍采样率转换 | 10 | 主实验 | 有理倍多相 FIR、整块时长不变及抗混叠验证 | [配方](../../../examples/10_rate_block_adaptation/recipe_resample.yaml) |
| [resample](../../../components/orpheus/builtin/resample/README.md) | 整数倍降采样 | 10 | 扩展 | 整数平均/选点与独立读取触发，比较抗混叠差异 | [配方](../../../examples/10_rate_block_adaptation/recipe_integer.yaml) |
| [rfft](../../../components/orpheus/builtin/rfft/README.md) | 实数FFT | 07 | 主实验 | 音频显示视图与 halfcomplex 计算谱区别，不混接幅度谱 | [配方](../../../examples/07_spectral_processing/project.yaml) |
| [same_tick_mux](../../../components/orpheus/builtin/same_tick_mux/README.md) | 多路同拍音频切换器 | 05 | 主实验 | 候选存块后显式提交一次，保持同拍与预热切换 | [配方](../../../examples/05_effects_workbench/project.yaml) |
| [sample_product](../../../components/orpheus/builtin/sample_product/README.md) | 逐样本乘法 | 09 | 主实验 | 逐样本施加显式包络；两输入形状和就绪顺序 | [配方](../../../examples/09_control_envelope/project.yaml) |
| [saturation](../../../components/orpheus/builtin/saturation/README.md) | 饱和限幅 | 05 | 主实验 | 固定阈值的硬/软削波，与 soft_clipper 分开比较 | [配方](../../../examples/05_effects_workbench/recipe_saturation.yaml) |
| [scalar_math](../../../components/orpheus/builtin/scalar_math/README.md) | 标量基础运算 | 09 | 主实验 | 标量公式/选择与 f32 布尔结果，明确侧输入与驱动 | [配方](../../../examples/09_control_envelope/recipe_formula.yaml) |
| [scalar_memory](../../../components/orpheus/builtin/scalar_memory/README.md) | 标量采样保持 | 09 | 主实验 | 前值、更新使能与读后写时机，反馈状态可观察 | [配方](../../../examples/09_control_envelope/project.yaml) |
| [scalar_to_i32](../../../components/orpheus/builtin/scalar_to_i32/README.md) | 浮点转32位整数 | 09 | 扩展 | 比较结果到门控/索引的显式类型转换及非法值 | [配方](../../../examples/09_control_envelope/project.yaml) |
| [signal_gen](../../../components/orpheus/builtin/signal_gen/README.md) | 正弦信号源 | 06 | 主实验 | 确定幅度正弦及图时钟，不虚构噪声/方波内置模式 | [配方](../../../examples/06_measurement_workbench/recipe_sine.yaml) |
| [sine_mod](../../../components/orpheus/builtin/sine_mod/README.md) | 正弦与周期表调制 | 05 | 主实验 | 颤音速率、深度及周期表，连续相位与净空 | [配方](../../../examples/05_effects_workbench/project.yaml) |
| [soft_clipper](../../../components/orpheus/builtin/soft_clipper/README.md) | 软削波 | 05 | 扩展 | drive 推入归一化 tanh，区别于峰值增益控制 | [配方](../../../examples/05_effects_workbench/recipe_soft_clipper.yaml) |
| [spatial_enhancer](../../../components/orpheus/builtin/spatial_enhancer/README.md) | M/S立体声宽度调整 | 04 | 主实验 | M/S 宽度、单声道兼容，不冒充 HRTF 或多声道分离 | [配方](../../../examples/04_speaker_management/recipe_width.yaml) |
| [sport_tdm_in](../../../components/orpheus/builtin/sport_tdm_in/README.md) | SPORT/TDM 输入 | 12 | 宿主/平台 | TDM slot/格式和 DMA 交付，硬件绑定不是自动配置 | [配方](../../../examples/12_platform_deployment/recipe_sport.yaml) |
| [sport_tdm_out](../../../components/orpheus/builtin/sport_tdm_out/README.md) | SPORT/TDM 输出 | 12 | 宿主/平台 | f32→物理 slot 与外部 Task 入口，未上板不称已验证 | [配方](../../../examples/12_platform_deployment/recipe_sport.yaml) |
| [square](../../../components/orpheus/builtin/square/README.md) | 逐样本平方 | 06 | 扩展 | 瞬时平方→能量，不把平方后的音频直接称 RMS | [配方](../../../examples/06_measurement_workbench/recipe_energy.yaml) |
| [sweep_gen](../../../components/orpheus/builtin/sweep_gen/README.md) | 扫频信号源 | 06 | 主实验 | 对数/线性扫频、激励参数与结束行为 | [配方](../../../examples/06_measurement_workbench/project.yaml) |
| [sweep_record](../../../components/orpheus/builtin/sweep_record/README.md) | 扫频响应记录 | 06 | 主实验 | 与激励同步的首声道 RMS 曲线，不称严格传递函数 | [配方](../../../examples/06_measurement_workbench/project.yaml) |
| [switch](../../../components/orpheus/builtin/switch/README.md) | 通断渐变 | 05 | 扩展 | 功能使能/关闭渐变，与真正干湿旁路的区别 | [配方](../../../examples/05_effects_workbench/recipe_switch.yaml) |
| [task_source](../../../components/orpheus/builtin/task_source/README.md) | 纯任务驱动源 | 09 | 主实验 | 纯触发不携带 PCM，不承诺创建线程或硬件定时器 | [配方](../../../examples/09_control_envelope/recipe_delta.yaml) |
| [trapezoid_ratio](../../../components/orpheus/builtin/trapezoid_ratio/README.md) | 双路梯形平滑比值 | 09 | 扩展 | 先平滑分子分母再求比，低能量与 epsilon 对照 | [配方](../../../examples/09_control_envelope/recipe_ratio.yaml) |
| [treble](../../../components/orpheus/builtin/treble/README.md) | 高频音调控制 | 01 | 主实验 | 高频音调增益，区分与任意高阶 EQ 的能力 | [配方](../../../examples/01_music_player/project.yaml) |
| [trigger_divider](../../../components/orpheus/builtin/trigger_divider/README.md) | 触发分频器 | 10 | 主实验 | 固定整数选拍与相位，按真实触发次数计数 | [配方](../../../examples/09_control_envelope/recipe_relay.yaml) |
| [trigger_selector](../../../components/orpheus/builtin/trigger_selector/README.md) | 分频选拍器 | 10 | 主实验 | 可读 0/1 拍型，写入与读取顺序显式安排 | [配方](../../../examples/10_rate_block_adaptation/project.yaml) |
| [uart_link](../../../components/orpheus/builtin/uart_link/README.md) | 串口访问桥（旧入口） | 12 | 兼容 | 隐藏旧访问桥入口，只做迁移/兼容验证，新例用 access_bridge | 兼容回归，不增加推荐入口 |
| [wav_in](../../../components/orpheus/builtin/wav_in/README.md) | WAV 文件输入 | 01 | 主实验 | 文件采样率匹配、通道映射、EOF 和尾块；不暗中变速 | [配方](../../../examples/01_music_player/project.yaml) |
| [wav_out](../../../components/orpheus/builtin/wav_out/README.md) | WAV 文件输出 | 04 | 主实验 | 离线导出、正常结束落盘与容量边界，不默认接实时声卡链 | [配方](../../../examples/04_speaker_management/project.yaml) |
| [window](../../../components/orpheus/builtin/window/README.md) | 窗函数 | 07 | 主实验 | 显式分析/合成窗及 repeat 布局；不把任意窗配成固定 0.5 缩放 | [配方](../../../examples/07_spectral_processing/project.yaml) |

## 内置目录之外的历史实现

- 旧 `fade` 是四声道前后分组的分频渐变；如 04 的扩展需要复现它，应作为该例私有组件显式导入。双声道播放器淡变使用通用包络/增益组件，不回迁为内置组件。
- `sleeping_beauty` 不作为新通用播放器的音量控制。旧耳机图及其私有源码归档保留。
- 旧 `anc_fxlms` 教学私有包保留为数值参考；08 的主要学习路径显示已有公开原语与误差/状态边界，不把私有黑盒作为全系统 ANC 已实现的证据。

## 实际验证与边界

118 项已核对不重不漏；实际配方由完整导入、展开和双后端编译结果关联。原 59 个软件配方进行了真实准备/执行、双路径对照与必要的独立数值断言；另有双 Task 与部署模拟宿主。[04 扩展](speaker-workbench.md) 增加 2 个软件配方与 1 个设备配方，后者的离线测量使用合成录音。引用数不代表每个组件所有参数组合均已验证。

声卡试听、真实 Bridge 与 SPORT 上板仍需设备验证；旧回归的已存在失败单独记录。完整范围、结果与复查命令见 [实施验证记录](example-series-validation.md)。
