# 双源通道选择

组件 ID：`orpheus.builtin.channel_selector`。

## 解决什么问题

从A通道后接B通道的逻辑空间中选出输出通道，可选逐通道增益及向base累加。适合多源通道编排；不是等齐两个音频块的同步合流点。

## 典型用法

A有2路、B有1路且index_base=0时，索引0/1/2依次表示A0/A1/B0。indices给出每个输出的选择；apply_gain启用gains。accumulate=true时把贡献加到已准备的base，否则直接输出选中结果。

## 参数如何理解与常见错误

越界默认静音，high_index_policy可将过高索引夹到末通道；负索引仍无效。enabled=false时不读取候选音频；累加模式保留base，非累加输出正零。每个入口到达都计算，不等待或合并；indices/gains文本需完整有效，输出与输入不重叠。

## 有效载荷

`valid_frames` 为正且小于本次 `frame_count` 时，只处理并交付该前缀；未填时仍以本次 `frame_count` 为准。
仅对实际读取的候选输入和启用累加时的基底检查有效载荷；短载荷返回 `ORPHEUS_ERR_INVALID_ARG`，不部分交付。空指针仍表示未接。仅在旧式裸 ABI 调用没有 Delivery、`valid_frames` 及相应输入的 `frame_count` 时，沿用按容量读取。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：路由与混音；组件库层级：高级。

### 处理与边界

按运行期整数索引从A后接B的逻辑通道空间选路，可选逐通道线性增益。每个入口逐次处理当前可见输入，不等待；无效或未接输入输出正零，不执行乘法。禁止输出与输入重叠。

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `a` | input / audio f32 | param:channels_a通道 × 跟随有效输入/配置项 | 实际到达可触发处理 |
| `b` | input / audio f32 | param:channels_b通道 × 跟随有效输入/配置项 | 实际到达可触发处理 |
| `base` | input / audio f32 | param:channels_out通道 × 跟随有效输入/配置项 | 实际到达可触发处理 |
| `out` | output / audio f32 | param:channels_out通道 × 跟随有效输入/配置项 | 交付编号1 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `channels_a` | A输入通道数 / int | 2 | 范围 [1, 64] | 重新准备后生效；改变端口签名 |
| `channels_b` | B输入通道数 / int | 2 | 范围 [1, 64] | 重新准备后生效；改变端口签名 |
| `channels_out` | 输出通道数 / int | 2 | 范围 [1, 64] | 重新准备后生效；改变端口签名 |
| `index_base` | 索引起点（0或1） / int | 0 | 范围 [0, 1] | 重新准备后生效 |
| `high_index_policy` | 正越界策略（0置零，1夹到末路） / int | 0 | 范围 [0, 1] | 重新准备后生效 |
| `apply_gain` | 应用逐通道增益 / bool | false | 以声明与算法校验为准 | 重新准备后生效 |
| `indices` | 初始通道索引 / string。空CSV为从index_base起的顺序映射；非空严格要求channels_out项，保留负值及int32极值，不经float转换 | "" | shape ['param:channels_out'] | 重新准备后生效；数组资源 |
| `gains` | 初始逐通道线性增益 / string。空CSV全1；非空严格要求channels_out个有限值。不应用增益时逐字节拷贝选中输入 | "" | shape ['param:channels_out'] | 重新准备后生效；数组资源 |
| `accumulate` | 叠加到基底输入 / bool | false | 以声明与算法校验为准 | 重新准备后生效 |
| `enabled` | 选择分支使能 / bool | true | 以声明与算法校验为准 | 块边界更新；允许控制输入；可读回 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
