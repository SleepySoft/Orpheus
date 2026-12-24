# 实数 IFFT

## 用途与典型接线

将实信号halfcomplex谱变回时域，包含1/N归一化。rfft的压缩谱可在点数/批次匹配时接入；显式Re/Im先经halfcomplex_encode，两个输入视图只能接一个。

`in` 音频视图与 `spectrum` 半复数BULK视图必须且只能连接一个；
两者均为驱动入口。连接的全零谱仍是有效输入，不能被当成未连接。
每次接收 `fft_size * batches` 帧，按每帧N槽半复数布局还原实数音频，
由算法显式交付1号 `out`，含 `1/N` 归一化。

`fft_size` 默认256，必须为4～1024之间的2次幂；
`batches` 默认1，范围1～64；通道数1～32，默认2。
均须重启后生效。点数/批次显式声明，不再使用旧 `fft_size=0` 自动推断。
输入BULK的halfcomplex/frame_size标签必须匹配，不做隐式布局转换。

保留原Hermitian展开、共轭FFT及缩放顺序；每批各自转换，无跨批滤波历史。
显式载荷独立于ctx处理量子，继承实际Delivery时间和质量标志，
不以Task调用次数推断输入时间，不加等待或同拍去重。
零处理量子不计算、不交付；悬空输出仍可完成调用。
输入/输出及与State的存储重叠拒绝，process不分配资源。
下游错误直接返回，不回滚已计算结果。

事实源为 [component.yaml](component.yaml)，手写算法位于
[user/algorithm.c](user/algorithm.c)，独立生成命令：

```powershell
python scripts\generate_component.py components\orpheus\builtin\ifft\component.yaml
```

原生测试验证两种输入视图、互斥/缺失/容量保护、独立DFT往返误差及错误传播；
图级测试通过带标签BULK路径验证动态/生成代码的global/Task四个入口。

## 外部模型映射

对应FDP的实数逆变换原语，采用 `conj(FFT(conj(X)))/N`。
本组件只做逆变换，不包含overlap-add；重建可连接独立overlap_add组件。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：频域处理；组件库层级：常用。

### 处理与边界

显式fft_size和batches的半复数实数IFFT，含1/N归一化。 in音频视图与spectrum半复数BULK视图必须且只能连接一个；有效输入驱动一次并显式交付1号out。

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `in` | input / audio f32 | param:channels通道 × param:fft_size*param:batches项 | 实际到达可触发处理 |
| `spectrum` | input / bulk f32 | param:channels通道 × param:fft_size*param:batches项 | 实际到达可触发处理 |
| `out` | output / audio f32 | param:channels通道 × param:fft_size*param:batches项 | 交付编号1 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `channels` | 通道数 / int | 2 | 范围 [1, 32] | 重新准备后生效；改变端口签名 |
| `fft_size` | 每帧FFT点数 / int | 256 | 范围 [4, 1024] | 重新准备后生效；改变端口签名 |
| `batches` | 顺序批次数 / int | 1 | 范围 [1, 64] | 重新准备后生效；改变端口签名 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
