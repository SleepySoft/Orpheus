# ADR-0029：数值端口逻辑类型与物理传输分离

- 状态：已接受，首阶段实现
- 决策日期：2026-12-31
- 记录日期：2026-12-31
- 延续：[ADR-0005 递归端口签名](0005-recursive-port-signature-source.md)、[ADR-0022 模型端口与环境绑定](0022-model-ports-and-environment-binding.md)

## 背景与问题

采样率、帧数、通道数、存储格式决定数据怎样进入缓冲区和执行图，
不必等于算法中数据的数学含义。例如一组 RPM 阶次参考振荡器的输出
是复指数 R[n] = cos(θ[n]) + j sin(θ[n])，并非立体声。
每个采样时刻有两个 float，但只有一个复数。同样，复数权值包含两个
float 并不意味着它是一个二维实数向量。RPM 本身则是最新状态而非采样流。

## 决策

在既有端口声明上增量添加可选 logical_type，不引入新端口传输协议。

- 物理层：原有 type、sample_format、channels、block_size、sample_rate 继续决定 ABI、容量、Buffer 和时钟。既有 timing 决定交付语义。
- 逻辑层：沿用 semantic（scalar/vector/matrix）、shape（[]/[N]/[R,C]）和可选 unit。logical_type 明确单个元素类型：f32 或 complex<f32>。旧已声明形状的实数 BULK 继续从 sample_format 得到元素类型。没有任何逻辑声明时，维持历史物理签名的解释，绝不能因为 2 通道或 2 个 word 推定复数。
- audio 端口明确声明逻辑类型时，shape 描述单一采样时刻的元素形状，时间轴由原有采样率和帧数描述。BULK 的 shape 描述整个交付包而非时间轴；latest 是被动读取最近一次交付，不是按 sample_rate 演进的音频。
- 首阶段 complex<f32> 物理编码固定为每个复元素相邻的 Re、Im f32。矩阵逻辑元素行优先，采样流逐帧排列。禁止无显式支持的 split RI、halfcomplex FFT 或其他存储编码被冒称为本类型。声明仅描述已有数据，不执行任何转换。
- 编译期先验证物理签名，再校验逻辑类型和形状的容量；复数每逻辑元素占两个 f32，实数占一个。双方声明时验证逻辑契约相容；没有声明的通用旧组件依原物理规则兼容。未声明的一侧不能提供逻辑类型已验证的保证。
- 界面优先用声明的数学类型和逻辑形状展示，必要时同时显示物理布局。调试读取仍是实际 word，不应无声明地拼接、计算幅度或伪造相位。

## 示例

```yaml
out:
  direction: output
  type: audio
  sample_format: f32
  channels: 2
  sample_rate: 48000
  block_size: 24
  logical_type: complex<f32>
  semantic: scalar
  shape: []
```

单块 24 个复数采样 = 48 个 f32 word，实际顺序
[Re(R[0]), Im(R[0]), Re(R[1]), Im(R[1]), ...]。
如果改成一个基带权值的 BULK 包，则 channels: 1、block_size: 2、
相同的逻辑类型及 shape: []；包内不存在 48 kHz 时间轴。
普通双声道 audio 没有逻辑声明，仍按 2ch×24 帧显示。
普通最新转速使用既有 semantic: scalar、shape: []、unit: rpm、
timing: latest。

## 影响和约束

无原生 ABI 新版本，无隐式格式转换，无调度或 DSP 数值算法改变。
本次先迁移公共 EHC 的真实 I/Q 端口，不把普通声道路由器、音频装置或
任意双数值数据错误标成复数。

复数 BULK 内部连接可使用原有物理载荷。复杂最新状态的模型外部
初始化、模型导出 API 及其编辑器控件不是首阶段复数模型状态接口
的承诺，不能静默套用单个实数的初始化路径。数据资源 ID、参数数组、
录波原始存储格式不因此改成复数协议；首阶段实时录波不接受显式复数采样流，离线观测把编译时逻辑声明冻结在对应请求记录中；回看时校验原生头的计划身份和物理尺寸，旧原始 JSONL 不凭当前工程反推数据类型。

## 证据与相关文档

- [端口逻辑类型](../HOW/reference/port-logical-types.md)
- [EHC 学习示例](../../examples/19_ehc_learning/README.md)

## 已验证范围

- 公开示例系列 76/76 编译及代码生成，EHC 12000 块动态和生成路径 3 个 WAV 逐字节一致、75 个观测值一致；四组物理闭环实验和运行时 RPM/参数注入回归通过。
- 后端 74 项定向测试含形状、类型、旧端口、接口映射、观察原始数据；实际旧版本原生 JSONL 录波 60 行、1920 帧，验证源计划身份并恢复逐轨逻辑声明，未改原生格式。
- 公共 EHC 浏览器真实检查图、重新加载并确认 R/B/W 与 MIC 显示差异，另有调试数值及回放单位测试。未进行真实声卡和硬件部署验证。


## Extension: integer state and fixed spectral / whole-block layouts

This extension preserves all transport fields, native buffers, scheduling and Data IDs. Logical metadata does participate in plan/graph identity, preventing stale observation or parameter interpretations, but never adds a runtime slot.

- Explicit logical types: f32, complex<f32>, i32, bool. i32 and bool require BULK physical sample_format i32; a bool declaration is a promise that the algorithm produces/accepts 0 or 1, not a coercion.
- Semantic scalar/vector/matrix/tensor means exactly rank 0/1/2/3 respectively. Optional axes are unique lowercase identifiers, one per dimension, descriptive labels only (not a connection equality rule).
- Absent logical_layout retains the original ABI-7 metadata rule: audio shape is per-sample, BULK shape is whole payload. Complex elements have adjacent Re/Im words.
- Explicit row_major_block describes the entire payload even on legacy audio transport; shape product (times two for complex) equals channels * frames. Time/window axes belong to the array rather than a continuous PCM timeline.
- Explicit halfcomplex describes the positive real-FFT spectrum with axes [batch, bin, channel], shape [B, N/2+1, C]. rfft_bins:param:fft_size is a restricted dimension helper, not general arithmetic. DC and Nyquist are real; for 0 < k < N/2, Re is at (b*N+k)*C+c and Im at (b*N+N-k)*C+c. The physical allocation is B*N*C, not 2*B*(N/2+1)*C. Existing BULK layout/frame_size stay intact.
- Explicit ri_split_channels describes a matrix/tensor with final channel axis C and each preceding element's components stored as [C Re][C Im]. For element e, part p (0/1), channel c, storage index = (e*2+p)*C+c. This is not adjacent Re/Im when C > 1.
- Fixed declarations require matching semantic/shape/logical_type/logical_layout when both sides are known. Unknown legacy inputs remain compatible, with no claim of a known logical layout. Generic buffer operations and parameter-dependent output modes remain untyped unless their actual behavior establishes a truthfully parameterized contract.
- Whole-block and complex packets are not presented as PCM or permitted in live audio recording. Offline inspection preserves actual raw words and records the capture-time logical metadata. Model/environment PCM and state APIs do not gain new cross-model storage encodings; unsupported layouts and non-f32 model state are explicitly rejected.

Private or arbitrary split-plane-column-major layouts are not covered by the three fixed logical_layout encodings. Keep them untyped unless a separately tested contract exists.
