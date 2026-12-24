# FxLMS自适应FIR核心

组件 ID：`orpheus.builtin.adaptive_fir`。

## 解决什么问题

把自适应FIR计算作为一个可观察的小核放入图中。x是原始参考，deriv是用于更新权重的参考，err虽然沿用这个名称，实际接目标麦信号d；内部误差为d-secondary_gain*y。

## 典型用法

先准备deriv和目标麦d，再从x驱动一次处理。输出y由原始参考卷积得到；打开examples/anc_fxlms_decomposed.yaml可以观察参考变换、本核和反相/观测如何组合。卷积输出、扬声器反相信号与内部误差不是同一个端口。

## 参数如何理解与常见错误

与nlms不同，本核内部还计算误差，不应把已经相减后的残差再接err导致重复相减。secondary_gain只是简化模型，deriv可由独立参考变换产生，不能据此宣称包含真实声学次路。步长、泄漏、阶数改变需重新准备，reset清权重与历史。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：自适应与降噪；组件库层级：高级。

### 处理与边界

x每次到达以原始参考计算输出、以deriv更新权重；err为目标麦d，内部计算误差d-secondary_gain*y

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `x` | input / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 实际到达可触发处理 |
| `deriv` | input / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 仅供数据，不驱动 |
| `err` | input / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 仅供数据，不驱动 |
| `out` | output / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 交付编号1 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `channels` | 通道数 / int | 1 | 范围 [1, 32] | 重新准备后生效；改变端口签名 |
| `filter_length` | 阶数 / int | 128 | 范围 [1, 1024] | 重新准备后生效 |
| `step_size` | 步长 / float | 0.05 | 范围 [0.0, 2.0] | 重新准备后生效 |
| `leakage` | 泄漏因子 / float | 1.0 | 范围 [0.0, 1.0] | 重新准备后生效 |
| `eps` | 正则化 / float | 1e-06 | 范围 [1e-12, 1.0] | 重新准备后生效 |
| `secondary_gain` | 次级路径增益 / float | 1.0 | 范围 [0.0, 10.0] | 重新准备后生效 |
| `conv_metric` | 收敛指标 / float | 0.0 | 以声明与算法校验为准 | 立即更新；只读；可读回 |
| `detail` | 明细 / string | "{}" | 以声明与算法校验为准 | 立即更新；只读；可读回 |

### 与相近组件的选择

它是自适应核，不是完整物理次路模型。简化整体ANC在anc_fxlms_teaching示例私有组件中保留。
