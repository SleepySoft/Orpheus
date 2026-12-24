# 双系数梯形平滑

组件 ID：`orpheus.builtin.dual_trapezoid_smooth`。

## 解决什么问题

对同一数组并行计算快、慢两组梯形递推，用当前值和前值的平均参与更新。适合对比短期和长期趋势。

## 典型用法

每组按y=(x+x_prev)*(1-alpha)/2+alpha*y_prev推进。fast_alpha与slow_alpha分别控制两条结果；接近1时更慢。首批输入也与initial历史共同参与，不把首批强制直通。

## 参数如何理解与常见错误

每个频点和通道独立持有历史，batches按时间顺序连续推进。不是普通EMA，不可直接换成bulk_one_pole。initial只在首次有效调用使用；reset恢复该初始化过程。NULL某个输出不停止对应历史更新。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：控制与平滑；组件库层级：高级。

### 处理与边界

同一实向量的两组独立梯形递推：y=(x+x_prev)*((1-alpha)*0.5)+y_prev*alpha。 保留加法和两次乘法的float32舍入，不融合乘加，不改写为普通指数平均。 输入布局为(批次*bins+点)*channels+通道；各点各通道独立保存历史。 batches按时间顺序连续推进同一组历史，不是独立滤波器；状态跨process保留。 冷启动/reset后的首个有效调用以initial填充输入及两份输出历史，默认正零保持旧行为。 initial须有限，可在首个有效调用前更新；初始化后修改initial/alpha均不清历史或跳变。 reset清除已初始化标志，保留配置；NULL输出仍完成初始化及递推，错误/零处理量不初始化。 fast/slow各自允许悬空但仍推进状态；零处理量不推进；先校验全部再更新。 输入/输出及输出间禁止重叠；仅prepare分配历史，process不分配。

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `in` | input / bulk f32 | param:channels通道 × param:bins*param:batches项 | 实际到达可触发处理 |
| `tick` | input / trigger  | 纯触发，不携带PCM | 实际到达可触发处理 |
| `fast` | output / bulk f32 | param:channels通道 × param:bins*param:batches项 | 交付编号1 |
| `slow` | output / bulk f32 | param:channels通道 × param:bins*param:batches项 | 交付编号2 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `channels` | 通道数 / int | 1 | 范围 [1, 64] | 重新准备后生效；改变端口签名 |
| `bins` | 每批向量点数 / int | 129 | 范围 [1, 65536] | 重新准备后生效；改变端口签名 |
| `batches` | 顺序批次数 / int | 1 | 范围 [1, 64] | 重新准备后生效；改变端口签名 |
| `fast_alpha` | 第一递推历史系数 / float | 0.5 | 范围 [0.0, 1.0] | 块边界更新 |
| `slow_alpha` | 第二递推历史系数 / float | 0.95 | 范围 [0.0, 1.0] | 块边界更新 |
| `initial` | 初始输入与输出历史 / float | 0.0 | 以声明与算法校验为准 | 块边界更新 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
