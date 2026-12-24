# orpheus.builtin.linear_gain — 线性增益

## 用途与典型接线

对每个样本乘线性系数。例如gain=0.5幅值减半，gain=-1反相；需要dB控制、平滑或逐通道BULK时用gain。它不限制输出峰值。

首批配置驱动组件壳示例。`out = in × gain`，处理完成后由算法显式交付输出；
不包含 dB 转换、平滑或限幅。

| 接口 | 契约 |
|---|---|
| in | 交错 f32 音频，`process: true`，交付时触发算法 |
| out | 同规格音频；驱动出口编号 1，设计比例 1/1 仅供显示 |
| gain | float，默认 1，可运行期修改 |
| channels | int，1–32，默认 2；改变后重建签名 |

接口事实源是 [component.yaml](./component.yaml)，算法在
[user/algorithm.c](./user/algorithm.c)，不要手改生成区。
仓库根执行 `python scripts\generate_component.py components\orpheus\builtin\linear_gain\component.yaml`
重新生成组件壳。

无内存分配、阻塞或 IO；必需 Buffer 缺失、帧数不足或通道不匹配返回错误。
完整示例见 [recipe_linear_gain.yaml](../../../../examples/05_effects_workbench/recipe_linear_gain.yaml)。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：增益与动态；组件库层级：常用。

### 处理与边界

逐样本乘以线性增益，计算后在算法当前位置显式交付下游。

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `in` | input / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 实际到达可触发处理 |
| `out` | output / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 交付编号1 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `gain` | 线性增益 / float | 1.0 | 以声明与算法校验为准 | 块边界更新；可读回 |
| `channels` | 通道数 / int | 2 | 范围 [1, 32] | 重新准备后生效；改变端口签名 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
