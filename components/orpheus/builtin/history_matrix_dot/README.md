# 历史向量矩阵点积（history_matrix_dot）

单样本节拍（Task block_size=1）下计算 y=W X，包括自适应 FIR 实际生成反噪声的阶段，但不负责权值更新。参考通道数 R、窗口长度 L、输出通道数 S。X 是 L 帧 × R 通道历史窗口（最近一拍在前）；W 是 S 行 × (R×L) 列矩阵。

BULK history 按 tap-major 排列，列号 col=tap×R+ref。BULK weights 的每一帧是矩阵的一列（帧内 S 路权值），即 W[col×S+speaker]。每拍对每一路输出累加 y[s]=Σ_col W[col,s]×X[col]。例如 X=[2,3]，W 的两列分别为 [1,4]、[2,5]，输出 = [2×1+3×2, 2×4+3×5] = [8,23]。

应先发布该拍的旧权值到被动 weights 端口，随后由 history 触发；输出是一帧 S 通道音频。weight_columns 必须等于 references×length；参数维度修改需要重启。内部双精度累加，检查输入/输出有限性，不使用逐拍动态内存；output_energy 为本拍输出平方和（float 上限饱和）。该组件不负责同步或保护，必须由上游保证同一拍的权值/参考已正确交付。
