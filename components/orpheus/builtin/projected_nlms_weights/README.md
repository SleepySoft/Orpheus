# 误差投影 NLMS 权值学习（projected_nlms_weights）

通用的实数多输入、多输出权值积分器。它不含传递函数标定，也不生成反噪声。外部图先算出已对齐的误差投影 `q`，例如以已知次路径估计的伴随 FIR 将 MIC 残差映射到控制空间；本组件采用标准归一化外积梯度。

## 接口与同拍次序

- `read`：触发命令。发布 `out` 中的旧权值 W_old，供本拍合成使用。
- `history`：BULK，通道数 R=references，帧数 L=length，按 tap 优先、参考通道次之排列 Xg。其延迟由外部图负责。
- `error`：BULK q，通道数 J=speakers，单帧，已投影到控制输出空间。相对于 read 使用 latest 模式，允许先读权值、后发布同拍误差；若上游 q 为音频，可用 audio_bulk_snapshot 显式转换。
- `learn`：同拍完成 q 和 Xg 后触发一次更新，可以分频跳过；禁止先学习后发布、同拍重复读或重复学习。history/error 必须由图保证在 learn 之前发布正确的同拍学习数据，本组件的调用顺序保护不检测上游数据的新鲜度。
- `out`：权值矩阵 J×(L·R)，BULK 通道数 J，帧数 weight_columns=L·R；内存索引 `(tap*R+reference)*J+speaker`。此输出始终是刚读出的旧 W；下一次 read 发布新值。

## 算式

残差符号 `e=d+S*y`，学习梯度指向增大残差的方向，所以使用负号：

`E=Σ Xg[k]^2; G[s,k]=q[s]*Xg[k]/(E+epsilon)`

`W_new[s,k]=retention*W_old[s,k]-step_size*G[s,k]`

最后将每个输出（speaker）整行权值向量的欧氏范数投影到 weight_limit 之内。此上限只是数值保护，不承诺闭环稳定。W 初始化为零；关闭学习、step_size=0 或参考能量为零时，权值完全冻结（也不做泄漏或限幅）。实际用于运算的倍率为 `effective_mu=step_size/(E+epsilon)`，其余探针含参考能量、归一化梯度范数、当前权值范数及次数统计。探针数值过大时饱和为有限 float 上限。

限制：references/speakers 各最多 8，length 最多 128，weight_columns 必须等于 references×length；只支持每个调用单帧（一采样节拍）。各通道实际上各自具有自己的权值列。组件不判断 q 是否物理正确，也不自动对齐历史，不等同于实现完整 FxNLMS；完整滤波及路径由图声明。学习参数可按块边界修改，形状变更必须重启。运行期固定内存，不动态分配。

可在组件独立 CMake 构建中构建并运行 `projected_nlms_weights_test`，验证手算 2×2、旧权值发布、同拍顺序、防止重复更新、精确冻结、范数限幅和非有限值保护。
