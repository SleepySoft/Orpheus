# orpheus.builtin.loudness_normalizer - RMS音量均衡

## 用途与典型接线

把RMS测量、目标控制和增益合在一起，方便试听不同节目的音量均衡。先调目标和增益上下限，再用limiter保护峰值；不是标准LUFS扫描或认证工具。

面向视频、播客和普通节目播放的 RMS 自动电平控制：小声内容缓慢抬升，大声内容快速压低，使不同节目听起来更接近同一水平。

它不是 ITU-R BS.1770/EBU R128 LUFS 计量器：没有 K-weighting、门限积分或节目级扫描。它是低延迟、固定内存的实时节目电平器，适合电脑播放和嵌入式监听链路。

接口声明是事实源，独立生成入口：

```powershell
python scripts\generate_component.py components\orpheus\builtin\loudness_normalizer\component.yaml
```

每次音频`in`真实到达独立处理，再由算法自主交付1号`out`；
不按Task去重。检测按交错样本声明顺序逐项累加联合均方，
保留原f32能量/增益递推及块内线性增益步进：每帧先加一步，再处理所有通道。
冷启动能量直接建立包络，静音门下只保持增益、检测器仍按释放时间推进。
精确原地合法；部分重叠、与实例状态重叠和不足载荷拒绝。
零帧不推进历史，但仍交付零帧事件；reset清历史，保留所有配置。
下游失败不回滚已处理历史；保留原NaN/Inf信号传播，不添加成功形状的静默修复。

## 算法

1. 所有通道联合计算块 RMS，保持左右声像不变；
2. attack/release 平滑能量，得到 `input_db`；
3. 计算 `target_db - input_db`，限制在 `min_gain_db..max_gain_db`；
4. 大声时按 `gain_attack_ms` 快速压低，小声时按 `gain_release_ms` 缓慢抬升；
5. 输入低于 `gate_db` 时保持当前增益，不继续放大底噪；
6. 块内线性插值增益，避免块边界咔哒声。

该组件不做峰值前瞻，后面应连接 `limiter`。

## 推荐起点

| 参数 | 推荐值 | 说明 |
|---|---:|---|
| `target_db` | -20 dBFS | 普通视频/播客的保守 RMS 目标 |
| `min_gain_db` | -12 dB | 最多压低 12 dB |
| `max_gain_db` | +12 dB | 最多抬升 12 dB，避免底噪过度放大 |
| `gate_db` | -55 dBFS | 静音和极低底噪不参与追踪 |
| `detector_attack_ms` | 80 ms | 感知突然变大的内容 |
| `detector_release_ms` | 600 ms | 避免短暂停顿造成电平跳动 |
| `gain_attack_ms` | 80 ms | 快速降低大声内容 |
| `gain_release_ms` | 1200 ms | 缓慢提高小声内容，减少抽吸感 |

## 探针

- `input_db`：平滑后的输入 RMS；
- `gain_db`：当前自动增益；
- `output_db`：`input_db + gain_db` 的估算输出 RMS。

三个探针均只读。`input_db/output_db`声明初值与真实冷启动/reset的
`-120dB`统一，不再声明为`-96dB`却在prepare中另写一份。

## 实时约束

`process` 内无动态分配、锁、日志或 IO；状态固定，最多 32 通道。所有通道共享一个增益，避免立体声像随内容漂移。

## 拆解学习

保留本组件用于紧凑生产链，同时提供 `examples/03_program_leveler/recipe_decomposed.yaml`：

```text
probe_rms -> loudness_gain_control -> gain
```

对应关系：

- `probe_rms`：块 RMS 测量；
- `loudness_gain_control`：能量平滑、线性转 dB、静音门、目标误差、增益限幅、快压慢抬；
- `gain`（平滑按配方配置）：把控制器输出的 dB 增益施加到样本。

新分解版使用 task_sequence 的 before_call 控制交付，不能沿用旧 dataflow 的固定两块延迟结论；检测与应用平滑仍需分别比较。操作见 `examples/03_program_leveler/README.md`。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：增益与动态；组件库层级：常用。

### 处理与边界

RMS 节目电平自动均衡（非标准 LUFS）：小声缓慢抬升、大声快速压低，带静音门与增益上下限

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `in` | input / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 实际到达可触发处理 |
| `out` | output / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 交付编号1 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `target_db` | 目标 RMS 电平 / float | -20.0 | 单位 dBFS；范围 [-36.0, -6.0] | 按实现平滑更新 |
| `min_gain_db` | 最大衰减 / float。可施加的最小增益，负值表示衰减 | -12.0 | 单位 dB；范围 [-36.0, 0.0] | 按实现平滑更新 |
| `max_gain_db` | 最大提升 / float | 12.0 | 单位 dB；范围 [0.0, 24.0] | 按实现平滑更新 |
| `gate_db` | 静音门 / float。低于此输入电平时保持当前增益，避免放大底噪 | -55.0 | 单位 dBFS；范围 [-96.0, -24.0] | 按实现平滑更新 |
| `detector_attack_ms` | 检测启动时间 / float | 80.0 | 单位 ms；范围 [5.0, 1000.0] | 按实现平滑更新 |
| `detector_release_ms` | 检测释放时间 / float | 600.0 | 单位 ms；范围 [20.0, 5000.0] | 按实现平滑更新 |
| `gain_attack_ms` | 压低响应时间 / float。遇到大声内容时降低增益的速度 | 80.0 | 单位 ms；范围 [5.0, 1000.0] | 按实现平滑更新 |
| `gain_release_ms` | 抬升响应时间 / float。遇到小声内容时提高增益的速度，宜慢以减少抽吸感 | 1200.0 | 单位 ms；范围 [50.0, 10000.0] | 按实现平滑更新 |
| `channels` | 通道数 / int | 2 | 范围 [1, 32] | 重新准备后生效；改变端口签名 |
| `input_db` | 当前输入 RMS / float | -120.0 | 单位 dBFS | 立即更新；只读；可读回 |
| `gain_db` | 当前自动增益 / float | 0.0 | 单位 dB | 立即更新；只读；可读回 |
| `output_db` | 估算输出 RMS / float | -120.0 | 单位 dBFS | 立即更新；只读；可读回 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
