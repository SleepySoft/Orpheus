# orpheus.builtin.host_tone — 宿主音频正弦源

## 用途与典型接线

`host_audio` 的离线替代源：同一 Task tick 驱动下，按 `frequency` / `amplitude` 交付多通道正弦。
端口签名与 `host_audio` 完全一致（`in` 可选输入 / `out` 输出 / `tick` 触发），作为 alter 组成员
顶替宿主输入，用于无宿主喂数的场景（如离线批量运行、PC 侧无串会话调试验证）。

- 有上游连线 `in` 时直通上游，相位仍按正弦累加，切回正弦时相位连续；
- 无上游时发正弦；`out` 为交错 f32；
- 不做设备 IO，不冒充宿主数据；缺采样率或非法参数时报错。

## 参数

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `channels` | 通道数 / int | 2 | 范围 [1, 64] | 重新准备后生效；改变端口签名 |
| `frequency` | 正弦频率 / float | 440.0 | 范围 [0.1, 20000.0]，单位 Hz | 重新准备后生效 |
| `amplitude` | 正弦幅度 / float | 0.5 | 范围 [0.0, 1.0] | 块边界更新；可读回 |

## 与相近组件的选择

- `host_audio`：真机/实时会话，由宿主（声卡、Bridge 或 rt_host）喂数；
- `host_tone`：本组件，仅 PC 平台（`platforms: [win]`），离线验证用正弦顶替宿主输入；
- `signal_gen`：独立时钟源（synthetic 时钟域），不适合接入已有 Task 节拍。

经 alter 组与 `host_audio` 互替时，下游连线与参数（`channels`）保持一致。
