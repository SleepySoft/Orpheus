# 触发计数器

组件 ID：`orpheus.builtin.trigger_counter`。

## 解决什么问题

对到达的 tick 计数，到目标发一次触发：wrap 时构成"每 N 拍一次"的周期拍源，不 wrap 时是"第 N 拍执行一次"的单次拍源。

## 典型用法

task_source 的 tick 接 in，target=8、wrap=true 即八分频拍源（与 trigger_divider 等价）；wrap=false、reset 由条件触发，即"每满足一次条件执行一次"。

## 参数如何理解与常见错误

计的是 tick 实际到达次数，不是帧数也不是墙钟。wrap=false 到达 target 后，后续 tick 被静默忽略且 count 停在 target，不会报错；需要重新计数必须给 reset。reset 与 tick 同拍交付时先清零再计 1。count 输出当前计数值，0 既表示未开始也表示回卷后的起点。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：控制；组件库层级：常用。

### 处理与边界

每个 tick 计数加一，达到 target 时在 out 发一次触发。 wrap=true 时清零重新计数（每 target 拍周期发一次），否则停在 target 不再发， 直到 reset 触发清零。count 输出当前计数值，供 UI/下游观测。 纯触发输出，不带载荷、不推进时间线。

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `tick` | input / trigger  | 纯触发，不携带PCM | 实际到达可触发处理 |
| `reset` | input / trigger  | 纯触发，不携带PCM | 实际到达可触发处理；可选接口 |
| `out` | output / trigger  | 纯触发，不携带PCM | 交付编号1 |
| `count` | output / bulk i32 | 1通道 × 1项 | 交付编号2 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `target` | 计数目标 / int | 4 | 范围 [1, 2147483647] | 块边界更新；可读回 |
| `wrap` | 到目标后循环 / bool | true | 以声明与算法校验为准 | 块边界更新；可读回 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
