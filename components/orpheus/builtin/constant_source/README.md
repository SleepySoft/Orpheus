# orpheus.builtin.constant_source — 常量音频源

## 用途与典型接线

产生每个样本都相同的音频块，适合测试直流增益。例如value=0.25接linear_gain(gain=2)后应得到0.5；它按Task推进，不自行计时。

首批配置驱动组件壳示例。每次 Task 入口调用，输出 `value` 常量填充的完整音频块，
随后在算法中显式交付 `out`；不会由框架补调下游。

| 接口 | 契约 |
|---|---|
| out | 交错 f32 音频，`channels` 通道；驱动出口编号 1 |
| value | float，默认 1，可运行期修改 |
| channels | int，1–32，默认 2；改变后重建签名 |

接口事实源是 [component.yaml](./component.yaml)，算法在
[user/algorithm.c](./user/algorithm.c)，不要手改生成区。
仓库根执行 `python scripts\generate_component.py components\orpheus\builtin\constant_source\component.yaml`
重新生成组件壳。默认属于文件时钟域，采样率与块长来自工程。

无内存分配、阻塞或 IO；缺失输出 Buffer 会返回错误。
完整示例见 [recipe_energy.yaml](../../../../examples/06_measurement_workbench/recipe_energy.yaml)。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：输入与输出；组件库层级：常用。

### 处理与边界

按 Task 节拍交付可调的浮点常量，显式驱动本出口连接的下游。

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `out` | output / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 交付编号1 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `value` | 常量值 / float | 1.0 | 以声明与算法校验为准 | 块边界更新；可读回 |
| `channels` | 通道数 / int | 2 | 范围 [1, 32] | 重新准备后生效；改变端口签名 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
