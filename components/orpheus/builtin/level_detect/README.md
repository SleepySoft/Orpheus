# orpheus.builtin.level_detect — RMS与峰值检测

## 功能

峰值或 RMS 包络检测器：分析输入音频的电平，通过 `level` 探针实时上报，同时把音频原样直通给下游。常用于动态范围处理、自动增益控制（AGC）、VU/峰值表、或把电平反馈给其他控制组件。

## 参数

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `mode` | int | 0 | 检测模式：`0` = 峰值包络，`1` = 块 RMS。 |
| `attack_ms` | float | 10.0 ms | 包络上升时间。 |
| `release_ms` | float | 100.0 ms | 包络下降时间。 |
| `channels` | int | 2 | 通道数，改变后需重新编译。 |
| `level` | float | 0.0 | 当前检测到的最大电平（readback，只读）。 |

### `mode` 的真实含义

- **mode = 0（峰值）**：逐样本取绝对值，然后用 attack/release 系数跟踪包络。反应最快，适合限幅器侧链或峰值表。
- **mode = 1（RMS）**：每个块先算各通道 RMS（均方根），再对 RMS 序列做 attack 平滑。更接近人耳响度感知，适合 VU 表或 AGC。

### `level` 上报的是什么

在平滑模式（execution_mode=0），`level` 是本次处理期间所有通道包络值的最大值，
范围 0~∞（通常 0~1 为正常，>1 表示削波），不等于 dB。
统计模式（execution_mode=1）中，level 别名 rms_db。

### attack/release 的物理意义

内部是一阶指数平滑：

- 当瞬时电平高于当前包络时，用 `attack_ms` 向上跟踪。
- 当瞬时电平低于当前包络时，用 `release_ms` 向下跟踪。

`attack_ms` 越小，包络对突发的响应越快；`release_ms` 越大，包络保持时间越长。

## 端口

- `in`: 输入音频，`channels` 通道。
- `out`: 输出音频，与输入完全一致。
- 统计模式另有 `rms0/peak0`：1×1控制载荷，分别是最大通道均方dB、全块峰值dB。

## 接口化执行

接口配置经独立 CLI 生成类型化壳；每次 in 到达后直接处理，
算法依次显式交付 out（1号）、rms0（2号）、peak0（3号）。
统计出口仅在 execution_mode=1 存在，1帧载荷不改变调用时间量子；
同 Task 两次到达分别处理，不等待、不去重。任何下游失败立即返回，
不回滚已更新包络或统计值。

统计保持逐通道从首样本起累加、按通道声明顺序以小于比较归约，
保留 NaN 位置语义；采用正偏置 db_epsilon，不是噪声门。
三个值均明确只读，reset 在统计模式恢复静音dB，在平滑模式清历史。
保留原系数缓存语义：attack_ms/release_ms 写入只更新参数值，
有效系数在 prepare 计算，统计模式不接受这些运行期更新。

音频输出在统计模式可不接；已连接时逐位透传，精确原地合法。
短载荷、部分重叠、统计出口互相别名或覆盖 State 明确拒绝。
零帧不推进状态，也不交付旧统计缓存。
定向回归：`tests/block_stats_smoke.c`、
`orpheus_core/tests/test_level_detect_interfaces.py`、
`orpheus_core/tests/test_block_stats.py`。

## 注意事项

- `mode` 是 `restart_required`，运行时不能切换。需要两种模式同时存在时，请并排放两个 `level_detect`。
- `level` 在每次处理后发布；如果块长很大，电平更新频率会降低。
- 实时安全，process 内无三角函数、无内存分配。

## 典型用法

```
source ──► level_detect(mode=1, attack_ms=10, release_ms=100)
       ├──► out
       └──► (level 探针 → UI 电平表)
```

把 `level_detect` 放在主链路中，即可在 UI 实时观察信号电平，同时不影响音频本身。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：测量与观测；组件库层级：常用。

### 处理与边界

execution_mode=0保持原平滑峰值/RMS包络；execution_mode=1无平滑，按通道从首样本起顺序累加均方， 按通道声明顺序以小于比较归约，输出10log10(最大通道均方+db_epsilon)及20log10(全块峰值+db_epsilon)。 默认正偏置为2.22044605e-16（float32存储），不是噪声门；不做sqrt或全通道平均，保留NaN位置语义。 rms0/peak0为1×1控制数据端口，经普通同步连接可供同周期下游读取；参数控制连接仍有一块延迟。 level在统计模式别名rms_db；音频out可不接，已接时逐字节直通。零帧不推进，reset恢复静音dB值。

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `in` | input / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 实际到达可触发处理 |
| `out` | output / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 交付编号1 |
| `rms` | output / control f32 | 1通道 × 1项 | 交付编号2；引脚数 param:execution_mode；展开后加序号；可选接口 |
| `peak` | output / control f32 | 1通道 × 1项 | 交付编号3；引脚数 param:execution_mode；展开后加序号；可选接口 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `mode` | 模式 / int | 0 | 范围 [0, 1] | 重新准备后生效 |
| `attack_ms` | 启动时间 / float | 10.0 | 单位 ms；范围 [0.1, 1000.0] | 按实现平滑更新 |
| `release_ms` | 释放时间 / float | 100.0 | 单位 ms；范围 [1.0, 5000.0] | 按实现平滑更新 |
| `channels` | 通道数 / int | 2 | 范围 [1, 32] | 重新准备后生效；改变端口签名 |
| `level` | 电平 / float | 0.0 | 以声明与算法校验为准 | 立即更新；只读；可作控制源；可读回 |
| `execution_mode` | 执行模式（0平滑包络，1块级双dB统计） / int | 0 | 范围 [0, 1] | 重新准备后生效；改变端口签名 |
| `db_epsilon` | dB统计正偏置 / float | 2.22044605e-16 | 以声明与算法校验为准 | 重新准备后生效 |
| `rms_db` | 最大通道均方dB / float | 0.0 | 以声明与算法校验为准 | 立即更新；只读；可作控制源；可读回 |
| `peak_db` | 全块峰值dB / float | 0.0 | 以声明与算法校验为准 | 立即更新；只读；可作控制源；可读回 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
