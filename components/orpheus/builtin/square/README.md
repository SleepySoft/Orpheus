# orpheus.builtin.square — 逐样本平方

## 功能

最简单的逐样本数学运算组件：把每个样本平方，`output = input * input`。常用于把信号转成“瞬时功率”，再接入 `psd`、`coherence_matrix` 或 `interp_lut` 做进一步分析。

## 参数

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `channels` | int | 2 | 通道数，改变后需重新编译。 |

## 端口

- `in`: 输入音频，`channels` 通道。
- `out`: 输出音频，通道数与输入相同。

## 注意事项

- 平方会把负样本变成正数，输出始终非负。
- 输入幅度接近 1.0 时，输出接近 1.0；输入为 0.5 时输出为 0.25，动态范围被压缩。
- 实时安全，无状态，每个样本独立计算。

## 典型用法

```
fdp_signal ──► square ──► saturation(limit=0.5) ──► sink
```

在 Audiopilot 相干求和链路中，先对信号平方得到功率，再限幅，最后汇总。

## 配置驱动接口（ABI v7）

`component.yaml` 的 `interfaces` 是唯一接口事实源；修改后运行
`python scripts\generate_component.py components\orpheus\builtin\square\component.yaml`。
脚本管理 `generated/` 的元数据与 ABI 壳；`user/algorithm.c/.h` 保留手写逐样本平方。
`in` 是唯一驱动输入；全部输出样本计算完成后，在算法内显式 `emit_out`，
稳定出口编号为 `1`，通过 delivery 交付，不等待会合、不去重。支持原地计算。

参数按声明严格校验；越界或错误类型返回 `ORPHEUS_ERR_INVALID_ARG`，
不再隐式 clamp/类型转换。`channels` 是重启参数，不可运行期更新。`reset` 没有历史要清理，保留原通道数；旧版在复位后强制改回 2 的行为已修正。

## 有效载荷

`valid_frames` 为正且小于本次 `frame_count` 时，只处理并交付该前缀；未填时仍以本次 `frame_count` 为准。
输入 `frame_count` 必须覆盖本次所需帧数，不能只看缓冲区容量。载荷不足返回 `ORPHEUS_ERR_INVALID_ARG`，不推进历史、不交付。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：数学与数组；组件库层级：常用。

### 处理与边界

逐样本平方 y=x²（功率 / PSD / 相干计算用）

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `in` | input / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 实际到达可触发处理 |
| `out` | output / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 交付编号1 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `channels` | 通道数 / int | 2 | 范围 [1, 32] | 重新准备后生效；改变端口签名 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
