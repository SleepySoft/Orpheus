# iir_bank — 级联二阶滤波器组

## 用途与典型接线

逐级级联二阶节，适合多级均衡。每节系数顺序为[b0,b1,b2,a1,a2]，不含重复a0；想按频率/Q设计单节时用biquad。

接口声明是唯一事实源；独立CLI生成类型化壳，算法只在每次真实 `in`
交付时执行，完成所有通道并提交历史后先发出纯触发 `ready(2)`，再交付音频 `out(1)`。
同一Task拍内多次到达分别处理，不按Task计数去重；下游失败不回滚已处理历史。
`out` 保留实际输入交付的时间锚点、epoch和质量标志。

```powershell
python scripts\generate_component.py components\orpheus\builtin\iir_bank\component.yaml
```

## 接口

| 接口 | 内容 |
|---|---|
| `in` | audio f32，`channels`通道，`process: true` |
| `out` | 同规格音频，`drive_port_no: 1` |
| `ready` | 滤波完成的纯触发，不携带 PCM；在 `out` 之前执行，`drive_port_no: 2` |
| `channels` | 1～64，默认2，重启更新 |
| `num_stages` | 1～16，默认4，重启更新 |
| `stages_per_channel` | 空值沿用统一级数；否则严格提供每通道0～num_stages项数 |
| `coefs_mode` | shared或per_channel，默认shared，重启更新 |
| `coefs` | 初始紧凑CSV，默认`1,0,0,0,0`，每节按`b0,b1,b2,a1,a2` |
| `initial_coefs_per_channel` | per_channel可选初值，非空时覆盖coefs |
| `processing_enabled` | 0/1，默认1；立即更新、可读、可绑定 |

初始CSV按“通道→有效配置级数→五项”紧凑排列；只提供前缀时，
未提供位置保持单位节。空CSV全部为单位节。CSV格式错误、越界或数值溢出明确拒绝，
不再跳过任意垃圾字符；字符串容量为65536字节，包含NUL。
系数支持IEEE f32非有限值与非零次正规数；不执行的节即使含NaN也不读取。

**原始系数不是自动设计。** 启用的节若含非有限值或不稳定极点，输出和历史可能发散；双缓冲只保证整批切换，不保证稳定。生产工程建议在导入或写 BULK 之前，按实际通道、使用级数和正确跨度，将每个要执行的节量化到 f32 后检查五项均有限，且 `|a2| < 1`、`|a1| < 1+a2`。任一失败就不要提交该批。这是调用方可选的预检，不改变本组件对原始系数和未用节的处理。

0级通道逐位复制输入，不执行任何节、不更新其历史。
停用时输出正零且不读取输入、不更新任何历史；重新启用从旧历史继续。
reset只清历史，不改变使能、系数和每通道级数。
零量子不改变历史也不emit。组件不支持原地或部分重叠输入/输出。

## BULK系数

只注册当前模式对应的槽，两种模式分别拥有私有存储：

| 模式/槽键 | 数量 | 布局 |
|---|---|---|
| shared / `coefs` | 80 f32 | 16节×5项 |
| per_channel / `coefs_per_channel` | channels×80 f32 | 每通道固定80项跨度 |

每通道只执行 `stages_per_channel` 指定的前若干节；
紧凑CSV与BULK的固定80项跨度不同，不能混用。
完整BULK写入双缓冲区，下一次处理入口切换；系数更新不清历史。

## 数学

每节为Direct Form II Transposed，保留原f32运算顺序：

```text
y  = b0*x + z1
z1 = b1*x + z2 - a1*y
z2 = b2*x - a2*y
x  = y
```

每通道有独立的z1/z2历史。它是可配置级数的二阶节级联，
不是直接型多项式 `iir`，也不是固定两节的 `biquad_bank`。

## 外部模型映射

| 外部模型源码 | 本组件 |
|---|---|
| pooliir GLXP IIR加速器的首级gain,a2,a1,b2,b1和后续a2,a1,b2,b1 | 转为每节`[b0,b1,b2,a1,a2]` |
| `pooliirAccelerator.h` / `pooliirAccel` CRL | 软件级联循环，无GLXP硬件加速 |
| SAS_PeripheralEq / PostEQ / HoligramIir | 按各自级数与通道系数配置 |
| MixEqpooliirCoeffs / OutputEQpooliirCoeffs | 对应模式的BULK槽 |

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：滤波与均衡；组件库层级：高级。

### 处理与边界

可配置级数的DF2T级联，五项系数顺序为[b0,b1,b2,a1,a2]；与直接型多项式iir不同

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `in` | input / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 实际到达可触发处理 |
| `out` | output / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 交付编号1 |
| `ready` | output / trigger  | 纯触发，不携带PCM | 交付编号2 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `channels` | 通道数 / int | 2 | 范围 [1, 64] | 重新准备后生效；改变端口签名 |
| `num_stages` | 级数 / int | 4 | 范围 [1, 16] | 重新准备后生效 |
| `coefs_mode` | 系数模式 / string | "shared" | 选项 shared, per_channel | 重新准备后生效；改变端口签名 |
| `coefs` | 初始系数（未提供部分保持单位节） / string | "1,0,0,0,0" | 以声明与算法校验为准 | 重新准备后生效；数组资源 |
| `initial_coefs_per_channel` | 逐通道系数初值（空值使用coefs） / string。per_channel模式使用紧凑CSV，按num_stages展开到每通道80项固定跨度；只注册当前模式的BULK槽 | "" | shape ['param:channels', 16, 5] | 重新准备后生效；数组资源 |
| `processing_enabled` | 处理使能（0输出正零并冻结历史） / int | 1 | 范围 [0, 1] | 立即更新；允许控制输入；可作控制源；可读回 |
| `stages_per_channel` | 每通道实际级数（空值沿用统一级数） / string。非空时严格提供channels项0到num_stages的整数；0级逐位复制，未用级不读取系数或更新历史 | "" | 以声明与算法校验为准 | 重新准备后生效 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
