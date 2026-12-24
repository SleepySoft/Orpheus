# 复数功率与dB能量

组件 ID：`orpheus.builtin.complex_power`。

## 解决什么问题

从Re/Im交织数组计算每点复数功率，并给每批每通道一份dB能量。适合为频带估计提供数值数据；不是给界面画曲线的1023点探针。

## 典型用法

复数3+4i的功率是25。先逐点算Re²+Im²，再按频点顺序求和，energy=10log10(sum+epsilon)。channels、bins和batches共同规定完整载荷；不同批次各自归约。

## 参数如何理解与常见错误

不除以FFT长度、不求均值、不自动加单边谱倍率，因此不能直接称作标准PSD。保留两次乘法及累加的f32顺序；NaN/Inf不截断。power与energy先写完，再依次交付。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：频域处理；组件库层级：高级。

### 处理与边界

对Re/Im交织BULK逐点计算re*re+im*im，保留两次乘法舍入；不融合乘加。 每批每通道从负零开始按频点顺序累加，energy=log10f(sum+epsilon)*10.0f。 不求均值、不除FFT长度、不加频谱倍率、不截断NaN/Inf；epsilon有限且非负。 索引=((批次*bins+点)*2+实虚分量)*channels+通道。 批次独立归约，不将batches份能量混成一个；数组尺寸不改变时间线。 in每次交付驱动一次，依次从1号power、2号energy出口交付；失败立即停止后续出口。 两输出可各自悬空；先验证全部输出再写，禁止输出与输入或另一输出重叠。 无持久算法状态、无运行期分配；零处理量不写输出。

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `in` | input / bulk f32 | param:channels通道 × param:bins*2*param:batches项 | 实际到达可触发处理 |
| `tick` | input / trigger  | 纯触发，不携带PCM | 实际到达可触发处理 |
| `power` | output / bulk f32 | param:channels通道 × param:bins*param:batches项 | 交付编号1 |
| `energy` | output / bulk f32 | param:channels通道 × param:batches项 | 交付编号2 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `channels` | 通道数 / int | 1 | 范围 [1, 64] | 重新准备后生效；改变端口签名 |
| `bins` | 每批复数点数 / int | 129 | 范围 [1, 65536] | 重新准备后生效；改变端口签名 |
| `batches` | 批次数 / int | 1 | 范围 [1, 64] | 重新准备后生效；改变端口签名 |
| `epsilon` | 对数偏置 / float | 2.22044605e-16 | 范围 [0.0, 3.4028234663852886e+38] | 重新准备后生效 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
