# orpheus.builtin.window — 窗函数

## 功能

按系数数组对输入逐样本加权：`out[f] = in[f] × w[f]`。两种模式：

- **single**：每块从头应用一次窗；块内超出 `window_size` 的部分直通（系数视为 1.0）。
- **repeat**：以 `window_size` 为周期循环应用窗——块内第 f 个样本用 `w[f % window_size]`。

### 为什么需要窗函数

对一段有限长信号直接做 FFT，相当于默认乘了矩形窗：帧边界的硬截断会在频域产生**频谱泄漏**（能量从真实频点扩散到邻近 bin，表现为 skirts / 旁瓣），严重时淹没弱信号。加窗（Hann、Hamming、Blackman…）让帧两端平滑归零，用主瓣变宽换旁瓣大幅压低，频谱分析才"看得准"。

本组件是 RNC TID5/TID6 STFT 分析链的一环：典型接法是 `circular_buffer`（分帧）→ **window**（repeat 模式，窗长=帧长）→ `rfft`（功率谱）→ `spectral_reduce`（聚合）。

## 端口

| id | 方向 | 类型 | 说明 |
|---|---|---|---|
| in | input | audio | 输入音频，`channels` 通道 |
| out | output | audio | 加权后的音频，通道数与输入相同 |

## 参数

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `window_size` | int | 256 | 窗长，2~4096；restart_required |
| `coefficients` | string | "1.0" | 窗系数串（BULK 文本），逗号/空格分隔的浮点数；restart_required |
| `channels` | int | 2 | 通道数，1~32；改变后需重新编译（affects_signature） |
| `mode` | string | "single" | `single` 或 `repeat`；restart_required |

## 关键参数详解

### `coefficients`：自带系数，而非内置窗型

组件**不内置** Hann/Hamming 等窗型，系数完全由 `coefficients` 字符串给出（逗号/空格/制表符/换行分隔，最多解析 `window_size` 个）。这带来两点：

- 任意窗都能用：Hann、Blackman、Kaiser、平顶窗，甚至非标准 taper——由 Python/MATLAB 生成后粘贴即可。
- 空串和默认 `"1.0"` 都得到 `[1,0,…,0]`，**不是全 1 矩形窗**。不足 `window_size` 的尾部补零，超过窗长则拒绝；要让窗内直通，需提供 `window_size` 个 1。

128 点 Hann 窗的例子（对称，`w[n] = 0.5·(1 − cos(2πn/(N−1)))`）见 `examples/external_model_asm.yaml` 中 `win` 节点。

### `mode`：single vs repeat

- **repeat** 是 STFT 场景的正确选择：`circular_buffer` 输出的块是 `num_frames` 个帧首尾相接（块长 = num_frames × frame_size），把 `window_size` 设为帧长，窗就会逐帧循环套用。
- **single** 适合"每块开头做一次加权、其余不动"的场景；注意它是**每块都从头**应用（不是只应用一次后就永久直通）。

## 注意事项

- 文本参数和模式的修改需重新准备；运行时可用 `coefficients` BULK 槽整组更新当前窗长的系数。
- 窗系数缓存在组件状态内的定长数组（`float coeffs[4096]`），`window_size` 上限 4096。
- 保留旧版 `reset` 行为：切回 `single`，系数变成 `[1,0,…,0]`，不重新解析文本。例如窗长 2 时，输入 `[1,1,1,1]` 得 `[1,0,1,1]`。要恢复自定义窗和模式，请用原配置重新准备。
- 同一组窗系数对所有通道生效（标量窗，无每通道窗）。

## 典型用法

```yaml
# STFT 链：分帧 → 加窗 → FFT → 聚合
- id: cb
  component: orpheus.builtin.circular_buffer
  params: { channels: 12, frame_size: 128, hop_size: 64, num_frames: 24 }
- id: win
  component: orpheus.builtin.window
  params:
    channels: 12
    window_size: 128
    mode: repeat
    coefficients: "0.000000, 0.000612, 0.002446, ..."   # 128 点 Hann
- id: fft
  component: orpheus.builtin.rfft
  params: { channels: 12, fft_size: 128, output_mode: power }
```

（完整链路见 `examples/external_model_asm.yaml` 的 tid5/tid6 任务。）

## 实时安全

- `process` 无内存分配、无锁、无 IO，纯查表乘法，支持就地处理（supports_inplace）。
- 系数解析（strtod）只在 prepare 进行。

## 有效载荷

`valid_frames` 为正且小于本次 `frame_count` 时，只处理并交付该前缀；未填时仍以本次 `frame_count` 为准。
输入 `frame_count` 必须覆盖本次所需帧数，不能只看缓冲区容量。载荷不足返回 `ORPHEUS_ERR_INVALID_ARG`，不推进历史、不交付。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：频域处理；组件库层级：常用。

### 处理与边界

每次交付从系数数组开头逐样本加权；single模式超窗长部分乘1， repeat模式按window_size周期重复。初始系数允许不足窗长，余项补零； 空列表取首项1、余项0。支持原地，拒绝部分重叠；系数可通过BULK整组更新。

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `in` | input / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 实际到达可触发处理 |
| `out` | output / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 交付编号1 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `window_size` | 窗长 / int | 256 | 范围 [2, 4096] | 重新准备后生效；改变端口签名 |
| `coefficients` | 系数 / string | "1.0" | shape ['param:window_size'] | 重新准备后生效；数组资源 |
| `channels` | 通道数 / int | 2 | 范围 [1, 32] | 重新准备后生效；改变端口签名 |
| `mode` | 模式 / string | "single" | 选项 single, repeat | 重新准备后生效 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
