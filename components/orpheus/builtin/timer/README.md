# 定时器

组件 ID：`orpheus.builtin.timer`。

## 解决什么问题

可重触发的一次性倒计时器：start 装入时长，之后每个外部 tick 推进一步，归零发一次触发并停止。用于"某事件后 N 拍执行一次"的图级时序。

## 典型用法

edge_detect/changed 检测条件变化接 start；同一 Task 的拍源（如 task_source 或 trigger_divider 分频）接 tick；out 触发接要执行的动作。需要"更新才重置"时，把 changed 的输出接到 reset。

## 参数如何理解与常见错误

倒计时完全依赖外部 tick 推进，与墙钟无关：tick 停了计时就不走，tick 分频后计时单位就是分频后的拍。同一次调用多个入口同时交付时按 reset > start > tick 结算——reset 与 tick 同拍会先中止、本拍不推进。duration=1 且 start 与 tick 同拍交付时同拍即发。remaining=0 既表示"未在计时"也表示"刚归零"，区分要靠 out 触发。duration 是配置参数，运行期改值只影响下一次 start。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：控制；组件库层级：常用。

### 处理与边界

start 触发时装入 duration 并开始倒计时，tick 每收到一次触发推进一个时间步， 剩余步数归零时在 out 发一次触发并停止。reset 触发立即中止（剩余清零、不再发触发）。 同一次调用多个入口同时交付时按 reset > start > tick 结算。 remaining 输出当前剩余步数（0 表示未在计时），供 UI/下游观测运行状态； duration 是无状态配置参数，运行状态只经 remaining 观测，不回写参数。 纯触发输出，不带载荷、不推进时间线。

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `tick` | input / trigger  | 纯触发，不携带PCM | 实际到达可触发处理 |
| `start` | input / trigger  | 纯触发，不携带PCM | 实际到达可触发处理 |
| `reset` | input / trigger  | 纯触发，不携带PCM | 实际到达可触发处理；可选接口 |
| `out` | output / trigger  | 纯触发，不携带PCM | 交付编号1 |
| `remaining` | output / bulk i32 | 1通道 × 1项 | 交付编号2 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `duration` | 计时时长(步) / int | 1 | 范围 [1, 2147483647] | 块边界更新；可读回 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
