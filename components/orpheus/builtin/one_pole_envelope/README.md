# 逐样本增益包络

## 用途与典型接线

从显式起值递推逐样本包络，发布末样本增益供外部保存。可用scalar_memory保存前值，再用sample_product施加包络；本组件不跨调用持有该历史。

`in` 是唯一驱动入口；`start/target/alpha/freeze` 是当前可见数据，
不因它们更新而调用算法，也不等待它们同拍到达。
每次音频交付以 start 为起点，按原始 f32 次序执行
`(1-alpha)*target + alpha*gain`，无跨调用状态；
freeze 非零时直接保持 start，不钳制 alpha。

算法先完成三个结果，再依次显式交付：

1. `out`（1 号）：同速率逐样本包络。
2. `gains`（2 号）：每通道末样本增益，载荷长度为 1，
   不改变调用的时间量子。
3. `audio`（3 号）：原音频逐位透传。

顺序由算法调用点决定，不由编号推导；下游错误立即返回，不继续后续出口。
有效零帧事件不重算结果，只交付仍存在的出口缓冲。
非零调用要求音频实际帧长恰等于时间量子，其余输入恰为 1 帧；
所有输入及出口容量由生成壳校验。支持未连接出口，
但不支持输入输出重叠、出口互相重叠或覆盖 State。

独立 CLI 从配置生成类型化壳。定向测试
`orpheus_core/tests/test_one_pole_envelope_interfaces.py`
用独立逐步 f32 参考验证 128 通道、冻结、负 alpha、同 Task 两次到达、
三出口顺序及 dynamic/generated × global/Task 四入口。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：增益与动态；组件库层级：高级。

### 处理与边界

无跨调用状态；显式起始值按每样本(1-alpha)*target+alpha*gain递推，冻结时保持起始值。音频参考决定帧长和采样率；由起始值驱动时，音频输入只供数。发布原音频、同速率包络及末样本增益。

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `start` | input / bulk f32 | param:channels通道 × 1项 | 实际到达可触发处理 |
| `target` | input / bulk f32 | param:channels通道 × 1项 | 仅供数据，不驱动 |
| `alpha` | input / bulk f32 | 1通道 × 1项 | 仅供数据，不驱动 |
| `freeze` | input / bulk i32 | 1通道 × 1项 | 仅供数据，不驱动 |
| `in` | input / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 实际到达可触发处理 |
| `out` | output / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 交付编号1 |
| `gains` | output / bulk f32 | param:channels通道 × 1项 | 交付编号2 |
| `audio` | output / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 交付编号3 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `channels` | 包络通道数 / int | 20 | 范围 [1, 128] | 重新准备后生效；改变端口签名 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
