# 标量采样保持

组件 ID：`orpheus.builtin.scalar_memory`。

## 解决什么问题

存储一个f32标量，并由tick明确控制读取与更新时机。适合反馈状态、上一拍值或采样保持；侧输入in/update/initial只提供latest数据。

## 典型用法

默认先按update把in写入，再交付out。write_after_call=true时，先交付旧值（首次来自initial或initial_value），等整个下游调用返回成功后才提交最新in，适合表达同次调用内有顺序的反馈。

## 参数如何理解与常见错误

update未接或非零表示允许更新，0表示保持。enabled只透传本次i32门控；ready是out之后的纯触发。默认模式下游失败不回滚已写值，延后模式失败不提交。它不是跨Task锁或线程安全邮箱。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：控制与平滑；组件库层级：高级。

### 处理与边界

tick显式触发f32存储单元，in/update/initial均为latest侧输入。 默认在交付前按update更新in；write_after_call时先交付旧值（首次用initial端口或initial_value）， 下游成功返回后才验证并提交in，允许明确顺序的同次调用反馈，不做跨Task同步。 ready在out交付后发出纯触发，可驱动下一处历史读取而不携带标量。 延后模式下游失败不提交；默认模式交付前已提交。update未接或非零时更新，否则保持。 enabled仅透传本次i32门控，不驱动其它节点；NULL输出仍交付并更新，零量子不交付。

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `in` | input / bulk f32 | 1通道 × 1项 | 仅供数据，不驱动；读取最新值 |
| `update` | input / bulk i32 | 1通道 × 1项 | 仅供数据，不驱动；读取最新值 |
| `initial` | input / bulk f32 | 1通道 × 1项 | 仅供数据，不驱动；读取最新值 |
| `tick` | input / trigger  | 纯触发，不携带PCM | 实际到达可触发处理 |
| `out` | output / bulk f32 | 1通道 × 1项 | 交付编号1 |
| `enabled` | output / bulk i32 | 1通道 × 1项 | 由实际连接及算法决定 |
| `ready` | output / trigger  | 纯触发，不携带PCM | 交付编号2 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `initial_value` | 首次反馈读值 / float | 0.0 | 以声明与算法校验为准 | 块边界更新；可读回 |
| `write_after_call` | 交付返回后提交反馈 / bool | false | 以声明与算法校验为准 | 重新准备后生效 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
