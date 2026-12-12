# orpheus.builtin.biquad_bank — 双段二阶滤波器

## 功能

两段 peaking（峰值 EQ）biquad 的串联滤波器组：`x → 第 1 段 → 第 2 段 → out`。两段参数独立（fc/q/gain_db），合成一个 4 阶 EQ。

ABI7 迁移后，`component.yaml.interfaces` 是端口、参数与资源槽的唯一事实源。
`generated/` 由 `scripts\generate_component.py components\orpheus\builtin\biquad_bank\component.yaml`
生成，算法与两段私有历史位于 `user/algorithm.c/h`。两段不再嵌入另一个组件的
ABI State，也不再依赖已删除的 `orpheus_biquad.h`；每段仍使用同样的 RBJ 系数与 DF-I/DF-II 转置公式。
私有 `algorithm.stage0.coefs[5]` / `algorithm.stage1.coefs[5]` 分别通过声明中的
`bulk.storage` 绑定真实算法存储，并用 `bulk.slot_key` 保留原外部 **BULK 槽**
`bq0.coefs` / `bq1.coefs`，不会改变部署控制键。
接口 `bq0_coefs` / `bq1_coefs` 为初始化字符串：缺省空字符串时根据各段 fc/q/gain
计算系数；非空时须为恰好五个有限浮点数的 CSV，作为该段初始系数。运行时仍走 BULK。
create 只初始化宿主提供的 State，宿主明确 prepare 一次；算法通过 `emit_out` 实际交付输出，
无旧 descriptor 或 next 包装。壳严格拒绝声明外类型、越界与非有限设置值；
未知 `form` 在 prepare 拒绝，不再隐式回退。reset 仅清历史，不改变已写入的 active 系数。

## 端口

| id | 方向 | 类型 | 说明 |
|---|---|---|---|
| in | input | audio | 输入音频，`channels` 通道 |
| out | output | audio | 两段串联滤波后的音频，通道数与输入相同 |

## 参数

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `fc0` | float | 1000.0 Hz | 第 1 段中心频率，20~20000 Hz |
| `q0` | float | 1.0 | 第 1 段 Q，0.1~10.0 |
| `gain_db0` | float | 0.0 dB | 第 1 段增益，-24~+24 dB |
| `fc1` | float | 3000.0 Hz | 第 2 段中心频率，20~20000 Hz |
| `q1` | float | 1.0 | 第 2 段 Q，0.1~10.0 |
| `gain_db1` | float | 0.0 dB | 第 2 段增益，-24~+24 dB |
| `channels` | int | 2 | 通道数，1~32；改变后需重新编译（affects_signature） |
| `form` | string | df2t | 滤波结构（两段共用）：`df2t`=DF-II 转置（滚动，推荐）；`df1`=传统直接 I 型。两者传递函数相同 |

所有普通参数均为 `restart_required`：它们在 `prepare` 时按 RBJ peaking 公式（与 `biquad` 组件同式）折算成系数。**运行中改 EQ 不走这些参数，而走下面的 BULK 系数槽。**

## 自动设计与迁移

每个未指定初始系数的段独立检查：`fc < Fs/2`（Fs 是本节点实际采样率）、系数有限，且 f32 分母满足 `|a2| < 1`、`|a1| < 1+a2`。不安全的非零增益段在 `prepare` 返回 `ORPHEUS_ERR_INVALID_ARG`，标准错误流报告 fc0 或 fc1 和 Fs。请调整对应中心频率或采样率，组件不会自动改频。
不安全的 0 dB 段初始化为单位节，之后仍能写入 BULK。例如 Fs=6 kHz 的默认第 2 段（fc1=3 kHz）可保持 0 dB，若需增益则须先降低 fc1，再重新准备。

显式 CSV 仍须是五个有限数，不因该段未使用的 fc 达到 Fs/2 而拒绝。CSV 和 BULK 不做极点重写或稳定性保证，写入方应自行校验。

## BULK 系数槽（运行时直写）

| 槽 | 类型 | 数量 | 说明 |
|---|---|---|---|
| `bq0.coefs` | float | 5 | 第 1 段系数 `[b0, b1, b2, a1, a2]`，double_bank |
| `bq1.coefs` | float | 5 | 第 2 段系数 `[b0, b1, b2, a1, a2]`，double_bank |

### BULK + 双 bank 的意义

这是本组件的核心机制，回答"如何在不重启的情况下换一整套滤波系数"：

1. **BULK 直写**：外部（UI / 上位机 / 自适应算法）自己算好 5 个系数，通过 `Runtime::write_bulk` 一次性写入，绕过"参数→prepare→重算"的链路。系数语义完全交给写入方（可以写入任何二阶节系数，不限于 peaking）。
2. **双 bank（影子 + 块边界提交）**：槽带 `ORPHEUS_SLOT_DOUBLE_BUFFERED` 标志。写入落在**影子区**，正在运行的音频块仍读旧的 active 系数；直到当前块处理完的块边界，Runtime 才一次性提交（影子→active）。这样 5 个系数是**原子生效**的——绝不会出现"b0 是新的、a1 还是旧的"这种中间态，但不能保证系数本身稳定或切换无瞬态。
3. **工程可关**：双 bank 行为受工程级开关（auto/on/off）控制。off 时 `write_bulk` 直写 active 即时生效、零额外内存，适合存储紧张的嵌入式部署。

## 注意事项

- 两段固定为 peaking 形态（prepare 内的默认系数计算），但 BULK 直写可以覆盖为任意二阶系数。
- 直写系数时注意：差分方程中的递推项是 `-a1·y₁ - a2·y₂`（v1.1.0 起与 biquad 组件同为标准 DF-I/DF-II 转置结构，可选 `form`），写入的 a1/a2 符号应与 RBJ 归一化约定一致（分母 `1 + a1·z⁻¹ + a2·z⁻²`）。
- 换系数不会清零滤波器历史（z1/z2），若新旧系数差异很大，提交瞬间可能有轻微过渡痕迹；通常块边界提交已足够平滑。
- 越界写入会被 Runtime 拒绝（槽声明了 `count: 5`）。
- 段数固定为 2，而非通用 N 段实现；更多段数请用多个 biquad/biquad_bank 串联。

## 典型用法

```yaml
- id: eq2
  component: orpheus.builtin.biquad_bank
  params:
    fc0: 200      # 低频隆隆声压一点
    q0: 1.0
    gain_db0: -3.0
    fc1: 4000     # 临场感抬一点
    q1: 1.2
    gain_db1: 2.5
    channels: 2
```

运行时调音：UI/宿主向 `eq2` 的 `bq0.coefs` 写入新系数数组 → 影子区 → 下一个块边界原子生效，无需重启。

## 实时安全

- `process` 无内存分配、无锁、无 IO；系数读取与影子提交由 Runtime 在块边界完成，实时线程内只做纯乘加。
- 双 bank 影子内存在 prepare 阶段统一分配，不在实时路径。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：滤波与均衡；组件库层级：高级。

### 处理与边界

两段级联二阶滤波，每段独立设置频率、Q和增益，也可提交五项原始系数；支持DF1或DF2T结构。与可配置级数的iir_bank不同，本组件固定两段。

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `in` | input / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 实际到达可触发处理 |
| `out` | output / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 交付编号1 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `fc0` | 第 1 段频率 / float | 1000.0 | 单位 Hz；范围 [20.0, 20000.0] | 重新准备后生效 |
| `q0` | 第 1 段 Q / float | 1.0 | 范围 [0.1, 10.0] | 重新准备后生效 |
| `gain_db0` | 第 1 段增益 / float | 0.0 | 单位 dB；范围 [-24.0, 24.0] | 重新准备后生效 |
| `fc1` | 第 2 段频率 / float | 3000.0 | 单位 Hz；范围 [20.0, 20000.0] | 重新准备后生效 |
| `q1` | 第 2 段 Q / float | 1.0 | 范围 [0.1, 10.0] | 重新准备后生效 |
| `gain_db1` | 第 2 段增益 / float | 0.0 | 单位 dB；范围 [-24.0, 24.0] | 重新准备后生效 |
| `channels` | 通道数 / int | 2 | 范围 [1, 32] | 重新准备后生效；改变端口签名 |
| `form` | 滤波结构 / string | "df2t" | 选项 df2t, df1 | 重新准备后生效 |
| `bq0_coefs` | 第 1 段系数 / string | "" | 以声明与算法校验为准 | 重新准备后生效；数组资源 |
| `bq1_coefs` | 第 2 段系数 / string | "" | 以声明与算法校验为准 | 重新准备后生效；数组资源 |

### 与相近组件的选择

固定两段参数化二阶滤波；任意级原始系数用iir_bank，单段用biquad。
