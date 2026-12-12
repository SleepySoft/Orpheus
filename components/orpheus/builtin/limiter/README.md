# orpheus.builtin.limiter — 峰值增益限幅

## 功能

峰值限幅器：当信号幅度超过设定阈值时，按包络动态降低增益。支持共享包络、逐通道包络和双参数组反馈三种模式；`in` 是驱动入口，每次真实到达后自主交付1号 `out`。

## 参数

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `mode` | string | shared | `shared` 共享包络；`per_channel` 逐通道包络；`feedback` 双参数组反馈增益。 |
| `threshold_db` | float | -6.0 dB | 限幅阈值。超过此电平开始压限。 |
| `attack_ms` | float | 5.0 ms | shared 模式下的启动时间。 |
| `release_ms` | float | 100.0 ms | shared 模式下的释放时间。 |
| `attack_coeffs` | string | "0.0237" | per_channel 模式下每通道的 attack 系数。 |
| `release_coeffs` | string | "1.00024" | per_channel 模式下每通道的 release 系数。 |
| `k1` | string | "0.01185" | per_channel 模式下的额外比例系数。 |
| `max_attack` | string | "0.31623" | per_channel 模式下的最小增益下限。 |
| `channels` | int | 2 | 通道数，改变后需重新编译。 |

### `mode = shared`

所有通道按交错样本顺序推进同一个包络，每个样本应用其当时的增益；不是先扫描整帧，再对所有通道施加同一帧增益。

### `mode = per_channel`

每个通道有独立的包络和增益。公式更复杂：

```
gain = k1[c] * threshold / env[c]
gain = max(gain, max_attack[c])
```

适合多通道独立保护，例如环绕声各声道单独压限。
系数列表支持逗号/空白分隔，缺项重复最后一个值；空字符串使用默认系数。
完整解析并拒绝垃圾、非有限值与超过32项的文本，不再将无效词重复解析为零。

### `mode = feedback`

`feedback_attack`、`feedback_release`、`feedback_k1`、`feedback_min_factor`
分别声明 `2×channels` 的f32双缓冲资源，物理容量64项。
初始化字符串为空时使用默认值，非空时必须提供完整两组CSV。
`parameter_set` 选择1/2组，`disabled` 逐位直通并冻结历史增益、清本块位图。
`active_mask` 是只读32位通道位图，`gain` 是只读的最后通道/样本增益。
零帧不推进历史、也不清原位图，但仍交付零帧事件；reset恢复单位反馈增益，
保留参数组与旁路配置。其它两种模式reset恢复零包络。

### 系数 vs 时间的换算

`attack_coeffs` / `release_coeffs` 不是毫秒，而是一阶平滑系数。系数越大响应越快。如果要从时间常数换算，可近似：

```
coeff ≈ 1 - exp(-1 / (tau * sample_rate))
tau = time_ms / 1000
```

### `k1` 和 `max_attack` 的作用

- `k1` 会把阈值再按比例缩放，相当于让限幅更“软”或更“狠”。
- `max_attack` 限制最大衰减量，避免增益降得过低导致声音突然“抽空”。

## 端口

- `in`: 输入音频，`channels` 通道。
- `out`: 输出音频，通道数与输入相同。

## 注意事项

- shared 模式下 `attack_ms` / `release_ms` 是 smoothed 的，可以实时调；per_channel 系数是字符串列表，改后需重新编译。
- 为兼容旧工程，`shared` 在 prepare 使用图采样率，而运行时经 `set_parameter` 改动 `attack_ms` / `release_ms` 时，**被改参数**按 48000 Hz 重新算系数。例：96 kHz 单声道 10 ms 启动在初始配置约为 10 ms；在线重新写入同值后约为 5 ms。希望保持图采样率计时，请先停止、修改工程配置、重新准备。
- 以上时间按恒定幅度阶跃达到目标变化的 63.2% 计算。共享包络每帧递推次数等于通道数：双声道等幅时实际时间再减半；左右电平不同时，增益还会依赖样本顺序。旧 `shared` 既非逐帧联动，也没有硬峰值保证。
- 需要同帧共用增益或明确的样本峰值上限，请另选 `linked_dynamics`（仅前视限幅设 `ratio=1`）。它增加固定 48 帧延迟，需排空并在并行干路补偿，**不是无声差替换**，也不提供真峰值或扬声器物理保护。
- 当前组件不是感知响度计。`level_detect` 的 RMS 包络也不是 LUFS；响度归一化请按任务选择经过相应验证的独立链路。
- 精确原地合法；部分重叠、与组件状态重叠及不足载荷拒绝。下游失败不回滚已处理历史。
- 接口声明是事实源；独立运行 `scripts/generate_component.py` 生成壳，算法只填音频并显式交付，不保留 `next` 入口。

## 典型用法

```
source ──► limiter(threshold_db=-1.0, mode=shared,
                   attack_ms=0.1, release_ms=50)
       ──► soft_clipper ──► wav_out
```

这是一条兼容的动态处理与软削波示例，不保证输出样本峰值一定低于阈值。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：增益与动态；组件库层级：常用。

### 处理与边界

共享/逐通道峰值包络，或双参数组的逐通道反馈增益限幅

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `in` | input / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 实际到达可触发处理 |
| `out` | output / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 交付编号1 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `mode` | 模式 / string | "shared" | 选项 shared, per_channel, feedback | 重新准备后生效 |
| `threshold_db` | 阈值 / float | -6.0 | 单位 dB；范围 [-96.0, 24.0] | 按实现平滑更新 |
| `attack_ms` | 启动时间 / float | 5.0 | 单位 ms；范围 [0.1, 1000.0] | 按实现平滑更新 |
| `release_ms` | 释放时间 / float | 100.0 | 单位 ms；范围 [1.0, 5000.0] | 按实现平滑更新 |
| `attack_coeffs` | 每通道启动系数 / string | "0.0237" | 以声明与算法校验为准 | 重新准备后生效 |
| `release_coeffs` | 每通道释放系数 / string | "1.00024" | 以声明与算法校验为准 | 重新准备后生效 |
| `k1` | 每通道 k1 / string | "0.01185" | 以声明与算法校验为准 | 重新准备后生效 |
| `max_attack` | 每通道最大衰减 / string | "0.31623" | 以声明与算法校验为准 | 重新准备后生效 |
| `channels` | 通道数 / int | 2 | 范围 [1, 32] | 重新准备后生效；改变端口签名 |
| `parameter_set` | 反馈参数组 / int | 1 | 范围 [1, 2] | 块边界更新；可读回 |
| `disabled` | 反馈限幅旁路 / bool | false | 以声明与算法校验为准 | 块边界更新；可读回 |
| `feedback_attack` | 反馈启动系数（两组） / string | "" | shape [2, 'param:channels'] | 重新准备后生效；数组资源 |
| `feedback_release` | 反馈释放乘数（两组） / string | "" | shape [2, 'param:channels'] | 重新准备后生效；数组资源 |
| `feedback_k1` | 反馈检测系数（两组） / string | "" | shape [2, 'param:channels'] | 重新准备后生效；数组资源 |
| `feedback_min_factor` | 反馈最小乘数（两组） / string | "" | shape [2, 'param:channels'] | 重新准备后生效；数组资源 |
| `active_mask` | 本块限幅通道位图 / int | 0 | 以声明与算法校验为准 | 立即更新；只读；可作控制源；可读回 |
| `gain` | 最后通道当前增益 / float | 1.0 | 以声明与算法校验为准 | 立即更新；只读；可作控制源；可读回 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
