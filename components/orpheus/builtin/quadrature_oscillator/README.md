# 正交参考振荡器（quadrature_oscillator）

input `in` 数据由 `run` 触发后处理。单路 f32 数值流经 `frequency_scale × harmonic_order` 转为逐样本 Hz；输出交错两路 `[cosθ, sinθ]`。每个样本先输出当前相位，再积分 `θ += 2π f/fs` 并回绕，因此转速变化不会重置相位。不从 MIC 锁相，也不假定真实曲轴角。

`frequency` 是本块末样本频率（1×1 bulk），先发布；`out` 为两路音频参考，后发布；`tick` 在两者完成之后交付纯触发。`phase_rad` 探针是下一样本的相位。闭环学习可分别使用参考、末频率及完成后的分频触发。支持正负频率，但绝对值达到 Nyquist 时拒绝，非有限输入拒绝。参数需重新准备，输入流可实时改变。Reset 按 `initial_phase_deg` 重置。输入为 RPM 时配置 `frequency_scale=1/60`、`harmonic_order=阶次`。
