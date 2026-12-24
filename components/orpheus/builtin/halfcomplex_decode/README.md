# 半复数频谱解包

组件 ID：`orpheus.builtin.halfcomplex_decode`。

## 解决什么问题

把实数FFT的半复数压缩布局转换成明确的Re/Im数据数组，供复数功率、增益等算法使用。它本身不做FFT。

## 典型用法

长度N的压缩数组中，hc[k]保存实部，hc[N-k]保存相应虚部；DC及Nyquist的虚部补正零。first_bin指定起始非负频点，bins指定取多少点；batches分别展开。

## 参数如何理解与常见错误

输出索引为((批次*bins+频点)*2+实虚分量)*channels+通道。除端点虚部外保留原位型，不缩放、不加窗。必须确认上游确为该halfcomplex格式，不能把幅度谱当作压缩复数谱解码。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：频域处理；组件库层级：高级。

### 处理与边界

显式布局桥接，不重复FFT、窗口、缩放或重采样。每批N槽半复数hc[k]=Re(k)、hc[N-k]=Im(k)， 选择first_bin开始的bins个非负频点，输出通道交织的Re/Im数组； 索引=((批次*bins+频点)*2+实虚分量)*channels+通道。DC/Nyquist虚部为正零，其余位型逐字节保留。 in接受audio类型半复数载荷，spectrum接受带halfcomplex标签的计算数据，必须且只能接一个； out是无layout标签的复数bulk，不是PCM，不改变上游交付周期。 FFT长度必须为2..65536的偶数，频点区间须在0..N/2之内；批次共享一次交付，无持久算法状态。 零处理量不写输出，未连输出允许NULL；禁止输入输出内存重叠，错误输入不修改输出。 可选tick为i32单项成功处理标记，每次非零量有效调用写1；仅建立同Task调用依赖， 不计数、不充当时钟或跨Task同步。全部输出先校验再写入，tick与其它缓冲区也禁止重叠。 实际数据交付驱动一次，依次从1号out、2号tick出口交付；失败立即停止后续出口。

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `in` | input / audio f32 | param:channels通道 × param:fft_size*param:batches项 | 实际到达可触发处理 |
| `spectrum` | input / bulk f32 | param:channels通道 × param:fft_size*param:batches项 | 实际到达可触发处理 |
| `run` | input / trigger  | 纯触发，不携带PCM | 实际到达可触发处理 |
| `out` | output / bulk f32 | param:channels通道 × param:bins*2*param:batches项 | 交付编号1 |
| `tick` | output / bulk i32 | 1通道 × 1项 | 交付编号2 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `channels` | 通道数 / int | 2 | 范围 [1, 64] | 重新准备后生效；改变端口签名 |
| `fft_size` | 每帧半复数槽数 / int | 256 | 范围 [2, 65536] | 重新准备后生效；改变端口签名 |
| `batches` | 批次数 / int | 1 | 范围 [1, 64] | 重新准备后生效；改变端口签名 |
| `first_bin` | 首频点（从0起） / int | 0 | 范围 [0, 32768] | 重新准备后生效；改变端口签名 |
| `bins` | 输出频点数 / int | 129 | 范围 [1, 32769] | 重新准备后生效；改变端口签名 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
