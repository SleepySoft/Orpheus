# 半复数频谱打包

组件 ID：`orpheus.builtin.halfcomplex_encode`。

## 解决什么问题

把明确的Re/Im数组打包回实数IFFT需要的半复数布局。与halfcomplex_decode组成显式格式桥，不产生时域音频。

## 典型用法

输入包含每个非负频点的实部和虚部，bins必须等于fft_size/2+1。将非端点实部写hc[k]、虚部写hc[N-k]；DC和Nyquist应满足实信号频谱约束。

## 参数如何理解与常见错误

不隐式补齐缺少的频点，也不完成IFFT归一化。上游布局必须是((批次*bins+频点)*2+实虚分量)*channels+通道；批次数和FFT点数要与后续IFFT一致。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：频域处理；组件库层级：高级。

### 处理与边界

显式实频谱布局桥，不执行IFFT、窗函数、缩放或重采样。输入为无标签BULK， 索引=((批次*bins+频点)*2+实虚分量)*channels+通道。 bins必须严格等于fft_size/2+1，单独声明用于静态端口尺寸校验，不允许缺频点或隐式补齐。 输出hc[k]=Re(k)、hc[N-k]=Im(k)；DC/Nyquist只存实部，其输入虚部不参与实频谱打包。 不验证输入是否具有共轭对称含义，不适用于需要保留端点虚部的一般复数FFT。 out采用audio类型HC载荷，spectrum带halfcomplex/frame_size标签，两输出可同时连接。 in每次交付驱动一次，依次从1号out、2号spectrum出口交付；失败立即停止后续出口。 实际保存的float32槽位逐字节复制，无持久状态；偶数fft_size为2..65536。 不改变上游交付周期，零处理量不写输出，未接输出允许NULL； 输入/输出以及两输出之间禁止内存重叠，所有输出先校验再写入。

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `in` | input / bulk f32 | param:channels通道 × param:bins*2*param:batches项 | 实际到达可触发处理 |
| `tick` | input / trigger  | 纯触发，不携带PCM | 实际到达可触发处理 |
| `out` | output / audio f32 | param:channels通道 × param:fft_size*param:batches项 | 交付编号1 |
| `spectrum` | output / bulk f32 | param:channels通道 × param:fft_size*param:batches项 | 交付编号2 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `channels` | 通道数 / int | 2 | 范围 [1, 64] | 重新准备后生效；改变端口签名 |
| `fft_size` | 每帧半复数槽数 / int | 256 | 范围 [2, 65536] | 重新准备后生效；改变端口签名 |
| `batches` | 批次数 / int | 1 | 范围 [1, 64] | 重新准备后生效；改变端口签名 |
| `bins` | 输入频点数 / int | 129 | 范围 [2, 32769] | 重新准备后生效；改变端口签名 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
