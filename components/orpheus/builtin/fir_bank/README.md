# fir_bank — 多通道FIR滤波器组

## 用途与典型接线

管理多个FIR声道或系数集，适合逐通道校正。先选共享、逐通道或按索引选表的模式，再设置有效抽头；简单共享滤波先用fir。

接口声明是唯一事实源；独立CLI生成类型化壳，算法每次接收真实 `in`
交付时执行，完成所有通道并提交历史后显式 `emit out(1)`。
同拍重复到达分别处理，不补调、不去重；下游失败不回滚已处理历史。
输出保留实际输入交付的时间锚点、epoch和质量标志。

```powershell
python scripts\generate_component.py components\orpheus\builtin\fir_bank\component.yaml
```

## 配置与资源

音频为交错f32，`channels`为1～64，`num_taps`为1～4096。
三种系数模式只导出当前模式的双缓冲槽：

| coefs_mode | 槽键 | 实际数量与布局 |
|---|---|---|
| shared | coefs | num_taps，所有通道共享 |
| per_channel | coefs_per_channel | channels×num_taps，通道→抽头 |
| banked | coefs_banked | num_filters×num_taps，系数集→抽头 |

逐通道/系数集模式最多32768个系数，shared最多4096个。
未启用模式不做容量运算、不注册槽、不生成数据点ID；
因此shared的64通道×4096抽头合法，不被未启用的逐通道资源误拒绝。
算法用互斥union复用系数存储，不为三种模式各分配一份系数数组。

`coefs`是所有模式通用的初始CSV，系数从最新样本到最旧样本排列。
per_channel/banked也可分别通过 `initial_coefs_per_channel` /
`initial_coefs_banked` 提供初值；非空时覆盖coefs。
空CSV为每组单位脉冲，非空时严格提供完整的有限f32系数。
每个初值字符串最多65535字节；完整大数组可通过运行期BULK写入。

`taps_per_channel`空值表示所有通道使用num_taps；
非空则严格提供channels个0～num_taps整数。
0抽头通道输出正零且不读输入、不更新自身历史。
有效历史环长是实际抽头数，但物理系数/历史跨度仍为num_taps；
未使用的系数即使在BULK更新后含NaN也不读取。

banked另导出 `filter_indices_i32`：
channels项int32，双缓冲、块边界更新、可绑定/读取，
每项必须为0～num_filters-1；切换系数集不清历史。
初始CSV `filter_indices` 非空时设置该数组，否则使用整数数组初值。
CSV索引与异构抽头数可以同时配置；运行期使能切换不会重新应用初始CSV。

## 运算与生命周期

每个通道每个样本保留原反向累加：

```text
sum = 0
for k = 实际抽头数-1 ... 0:
    sum += coefs[k] * history[当前样本之前k个样本]
```

不改为正向点积或其它加法分组，保留f32舍入行为。
`processing_enabled=0`输出正零且冻结所有历史/游标，不读取输入；
重新启用从旧历史继续。reset只清历史和游标，保留系数、索引和使能。
允许完整原地处理，拒绝部分重叠和私有系数/历史别名。
零量子不改变历史也不emit。

历史只在prepare分配、destroy释放；实时处理不分配内存。
非法配置在接触旧资源前拒绝；分配失败清理后可以重新prepare。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：滤波与均衡；组件库层级：高级。

### 处理与边界

共享、逐通道或按索引选择系数集；保留反向累加与异构有效抽头，完成后显式交付下游

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `in` | input / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 实际到达可触发处理 |
| `out` | output / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 交付编号1 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `channels` | 通道数 / int | 2 | 范围 [1, 64] | 重新准备后生效；改变端口签名 |
| `num_taps` | 每通道系数跨度 / int | 1 | 范围 [1, 4096] | 重新准备后生效；改变端口签名 |
| `taps_per_channel` | 每通道有效抽头数（空为统一跨度） / string | "" | 以声明与算法校验为准 | 重新准备后生效 |
| `coefs_mode` | 系数模式 / string | "shared" | 选项 shared, per_channel, banked | 重新准备后生效；改变端口签名 |
| `num_filters` | 系数集数量（banked模式） / int | 1 | 范围 [1, 64] | 重新准备后生效；改变端口签名 |
| `filter_indices` | 初始系数集索引（空则使用整数数组） / string | "" | 以声明与算法校验为准 | 重新准备后生效 |
| `filter_indices_i32` | 每通道活动系数集索引 / int | 数组，共64项；完整值见component.yaml | 范围 [0, 63]；shape ['param:channels'] | 块边界更新；允许控制输入；可作控制源；可读回；数组资源 |
| `coefs` | 初始系数（最新样本至最旧样本） / string。三种模式均可提供初值；空值为每组单位脉冲 | "" | shape ['param:num_taps'] | 重新准备后生效；数组资源 |
| `initial_coefs_per_channel` | 逐通道系数初值（空值使用coefs） / string | "" | shape ['param:channels', 'param:num_taps'] | 重新准备后生效；数组资源 |
| `initial_coefs_banked` | 系数集初值（空值使用coefs） / string | "" | shape ['param:num_filters', 'param:num_taps'] | 重新准备后生效；数组资源 |
| `processing_enabled` | 处理使能（0输出正零并冻结历史） / int | 1 | 范围 [0, 1] | 立即更新；允许控制输入；可作控制源；可读回 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
