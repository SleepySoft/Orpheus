# 复数增益与差值分流

组件 ID：`orpheus.builtin.complex_gain_split`。

## 解决什么问题

将复数频谱按实数系数分成已加权部分与差值部分。适合把“保留的频谱”和“剩余频谱”明确画成两个输出；不会估计系数。

## 典型用法

每个点分别计算reverb.Re=gain*Re、reverb.Im=gain*Im，再用原Re/Im减去已经舍入的乘积得到impulse。输入索引为(点*2+实虚分量)*channels+通道，gain每个复数点一项。

## 参数如何理解与常见错误

不能改写成(1-gain)*x，否则浮点结果可能不同。gain不夹在0到1，无平滑或跨调用历史。全部输出先准备好，再按impulse、reverb交付；侧输入gain使用latest，不单独触发。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：频域处理；组件库层级：高级。

### 处理与边界

每个复数点先以实数gain分别乘Re/Im得到reverb，再以原Re/Im减去已舍入乘积得到impulse。 保留两步float32运算，不改写为(1-gain)*x、不融合乘减；不裁剪gain、不附加平滑/历史。 复数布局索引=(点*2+实虚分量)*channels+通道，gain索引=点*channels+通道。 elements包含本次交付的所有批次，不是时间量子；in驱动，gain为latest侧输入。 依次从1号impulse、2号reverb出口交付，失败立即停止后续出口。 IEEE特殊值按原生乘法/减法传播。两输出可分别悬空；先验证全部输出再写， 禁止输出与任一输入或另一输出重叠。无持久算法状态、无运行期分配。

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `in` | input / bulk f32 | param:channels通道 × param:elements*2项 | 实际到达可触发处理 |
| `gain` | input / bulk f32 | param:channels通道 × param:elements项 | 仅供数据，不驱动；读取最新值 |
| `impulse` | output / bulk f32 | param:channels通道 × param:elements*2项 | 交付编号1 |
| `reverb` | output / bulk f32 | param:channels通道 × param:elements*2项 | 交付编号2 |
| `tick` | input / trigger  | 纯触发，不携带PCM | 实际到达可触发处理 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `channels` | 通道数 / int | 1 | 范围 [1, 64] | 重新准备后生效；改变端口签名 |
| `elements` | 每通道复数点数 / int | 129 | 范围 [1, 65536] | 重新准备后生效；改变端口签名 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
