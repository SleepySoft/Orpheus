# slc_matrix_mul - 插值与平滑矩阵混音

> 通用矩阵混音核；历史实现来自Part3 MixingControl与RampProcessing，矩阵尺寸和目标生产方式可配置。

## 功能

将 **N 表插值**、**一阶 IIR 斜坡渐变**、**矩阵乘法**三个紧密耦合的操作封装在单个组件内，逐样本执行。

目标系数可以由内部多表插值产生，也可由外部图提交。本组件在每个样本先更新平滑系数，再混音，避免将逐样本渐变误写为每块更新一次。

## 设计背景

### 与基础构件的关系

外部模型的 Part3 混音使用三组斜坡渐变混音矩阵（Cs 13x2、Left 7x10、Right 7x10），每组有 Min/Detent/Max 三张预调表。完整处理链路：

```
surround_index(0-255, 用户控制)
    -> N表插值(Min/Detent/Max, 线性/对数线性)  -> target[166]
    -> 一阶IIR渐变(active = c*active + (1-c)*target, FastSequence冻结/释放)
    -> 矩阵乘(out = active * in)
```

框架已有逐样本包络和乘法构件，不能以“组件按块通信”推论算法一律不可拆。
不过，现有`matrix_mul`每块使用同一份系数矩阵；简单把插值、平滑和该组件串接，不能保持此处逐样本更新矩阵的行为。
若展开为图，需要明确表达逐样本系数及原有锁存、冻结、反馈次序，不能用带一块延迟的参数控制链替代。
本组件保留可配置的完整矩阵核，不绑定上述三个矩阵的尺寸或系数表。

### 目标生产方式

- `execution_mode=0`：由`tables/interp_x/interp_index`生成目标，`freeze`控制平滑。
- `execution_mode=1`：从`requested_gains`接收外部目标；奇数`sequence`冻结，变化的偶数序列锁存目标。
- `execution_mode=2`：每次音频触发读取 `targets` 上最新的完整行主序矩阵；该数据口不驱动。首次直接采用目标，之后逐样本渐变，`freeze` 控制平滑。不使用外部写入序列。
- `requested_gains`、`accepted_targets`、`active_gains`分别表示待接收、已接收和实际当前矩阵，可通过BULK接口访问。
- `sequence`为块边界更新；`last_sequence/initialized`为状态探针。

## 端口

| 端口 | 方向 | 类型 | 通道 |
|------|------|------|------|
| `in` | 输入 | audio f32 | param:cols |
| `targets` | 数据输入（仅模式 2 使用） | bulk f32 | 1，块长 `rows × cols` |
| `out` | 输出 | audio f32 | param:rows |

输入输出通道数可独立配置（rows != cols 时实现上混/下混）。

## 接口交付

落盘接口配置由独立 `scripts/generate_component.py` 校验并生成类型化壳，算法在 `user/algorithm.c`。
`in` 是唯一驱动入口，每次真实到达逐样本更新矩阵并混音，保存状态后显式交付 `out(1)`。
同拍重复调用分别处理，不等待会合、不去重；下游失败不回滚已完成的矩阵和序列状态。
零帧不初始化、不推进、不交付；正帧必须有完整输入与输出，禁止输入/输出及私有状态别名。
插值位置在每次调用中与上次实际位置比较，按名称、ID、控制链写入均能在该次计算前生效；
不依赖只有参数setter才会更新的dirty标志。

## 参数

| 参数 | 类型 | 默认 | 范围 | 更新策略 | 说明 |
|------|------|------|------|----------|------|
| `rows` | int | 2 | [1, 32] | restart | 输出通道数（影响签名） |
| `cols` | int | 2 | [1, 32] | restart | 输入通道数（影响签名） |
| `num_tables` | int | 1 | [1, 8] | restart | 插值表数量 N |
| `tables` | string | "1,0,0,1" | - | restart | N x rows x cols 个浮点，表优先行优先 |
| `interp_x` | string | "0" | - | restart | N 个插值断点 x 轴值 |
| `interp_index` | float | 0.0 | - | **immediate** | 插值位置（运行时 SET 可改） |
| `interp_method` | int | 0 | [0, 1] | restart | 0=线性, 1=对数线性 |
| `ramp_coeff` | float | 0.0 | [0, 1] | restart | IIR 系数 c（0=瞬切, ~1=慢渐变） |
| `freeze` | int | 0 | [0, 1] | **immediate** | 0=渐变, 1=冻结（运行时 SET 可改） |

### 运行时可调参数

`interp_index` 和 `freeze` 为 `immediate` 更新策略，可通过实时协议在运行时修改：

```
SET <node_id> interp_index 128.0
SET <node_id> freeze 1
```

表格中的其余参数为`restart_required`。序列模式另外使用块边界`sequence`和BULK目标提交，不能与插值模式的`freeze`混为一谈。

## 算法

### 1. N 表插值（compute_target）

当 `interp_index` 与上次实际位置不同时，在 `process` 开头重算目标矩阵：

```
若 N=1: target = tables[0]    // 无插值

若 N>=2:
  查找 interp_index 所在分段 [i, i+1)
  t = (interp_index - interp_x[i]) / (interp_x[i+1] - interp_x[i])  // 分数位置

  线性:      target[k] = (1-t) * table_i[k] + t * table_{i+1}[k]
  对数线性:  target[k] = exp((1-t)*ln(table_i[k]) + t*ln(table_{i+1}[k]))
```

边界处理：
- `interp_index <= interp_x[0]`: target = tables[0]
- `interp_index >= interp_x[N-1]`: target = tables[N-1]
- 对数线性模式下，增益值钳位到 `5.01e-7`（-126dB）防止 `log(0)`

### 2. 一阶 IIR 斜坡渐变（逐样本）

每个音频样本先更新 active 矩阵，再用更新后的 active 做矩阵乘：

```
若 freeze=1:  active 不变（冻结）
若 freeze=0:
  若 ramp_coeff <= 1e-6:  active = target（瞬切）
  否则:  active[k] = ramp_coeff * active[k] + (1-ramp_coeff) * target[k]
```

- `ramp_coeff = 0`: 瞬切，无渐变（适合静态配置）
- `ramp_coeff = 0.995842`: 参考模型默认，tau ~= 238 样本 ~= 5ms @ 48kHz
- `ramp_coeff = 1`: 永不收敛（实际不会使用）

### 3. 矩阵乘

```
out[frame, r] = sum(active[r*cols + c] * in[frame, c])  for c in 0..cols-1
```

标准矩阵-向量乘，每帧每输出通道一次。

### 完整 process 伪代码

```
process(frames, in, out):
    if interp_index != last_index:
        compute_target()       // N表插值
        last_index = interp_index

    for f in 0..frames-1:
        if not freeze:
            if ramp_coeff <= epsilon:
                active = target            // memcpy
            else:
                for k in 0..elem-1:
                    active[k] = c*active[k] + (1-c)*target[k]

        for r in 0..rows-1:               // 矩阵乘
            acc = 0
            for c in 0..cols-1:
                acc += active[r*cols+c] * in[f*cols+c]
            out[f*rows+r] = acc
```

## 使用方式

### 基本示例（3 表插值，2x2 矩阵）

```yaml
- id: mixer
  component: orpheus.builtin.slc_matrix_mul
  task: default
  params:
    rows: 2
    cols: 2
    num_tables: 3
    # 3张表，每张 2x2=4 个值，表优先：
    # Table 0 (Min,    interp_x=0):   [1, 0, 0, 1]   单位矩阵
    # Table 1 (Detent, interp_x=128): [0.7, 0.3, 0.3, 0.7]  半混
    # Table 2 (Max,    interp_x=255): [0.5, 0.5, 0.5, 0.5]  全混
    tables: "1, 0, 0, 1, 0.7, 0.3, 0.3, 0.7, 0.5, 0.5, 0.5, 0.5"
    interp_x: "0, 128, 255"
    interp_index: 0.0       # 初始用 Table 0
    interp_method: 0         # 线性插值
    ramp_coeff: 0.995842     # ~5ms 渐变
    freeze: 0
```

### 外部模型 Part3 Cs 混音（13x2，3 表）

```yaml
- id: cs_mixer
  component: orpheus.builtin.slc_matrix_mul
  task: default
  params:
    rows: 2
    cols: 13
    num_tables: 3
    # 3 x 26 = 78 个增益值（调音师在实车调定的 Min/Detent/Max）
    tables: "<78个浮点值，逗号分隔>"
    interp_x: "0, 128, 255"
    interp_index: 128.0      # 出厂默认 Detent
    interp_method: 1         # 对数线性（听感均匀）
    ramp_coeff: 0.995842     # 参考模型默认 IIR 系数
    freeze: 0
```

### 运行时控制（rt_host 协议）

```
SET cs_mixer interp_index 200    # 用户调高环绕等级
SET cs_mixer freeze 1            # 模式切换中途冻结
SET cs_mixer freeze 0            # 解冻，开始渐变到新 target
```

### 单表模式（N=1，退化为静态 matrix_mul）

```yaml
- id: static_mixer
  component: orpheus.builtin.slc_matrix_mul
  params:
    rows: 2
    cols: 2
    num_tables: 1
    tables: "0.5, 0.5, 0.5, 0.5"
    ramp_coeff: 0.0              # 无渐变
```

N=1 时无插值，target 始终等于 tables[0]，行为等价于 `matrix_mul`（但多了 active/target 冗余）。

## tables 参数格式

`tables` 是逗号分隔的浮点字符串，布局为**表优先、行优先**：

```
[table0_row0_col0, table0_row0_col1, ..., table0_rowR-1_colC-1,
 table1_row0_col0, ...,
 tableN-1_row0_col0, ..., tableN-1_rowR-1_colC-1]
```

总长度 = `num_tables * rows * cols`。
保留前缀初始化：第一张表不足时设置其对角线为1，其余未提供项为0；
超出当前形状的尾项校验但不写入。CSV必须合法且元素有限。
`tables` 是重启时解析的配置文本，不冒充未注册的运行期BULK槽。

`interp_x` 是逗号分隔的 N 个断点值，需单调递增。若提供的值不足 N 个，自动均分 [0, 1]。
已提供完整断点时拒绝倒序、重复或溢出的区间。序列模式只解析其实际使用的目标初值，
非空 `requested_gains` 必须恰有 `rows*cols` 个有限元素，空值为零矩阵。

## 限制

1. **最大矩阵尺寸**：32x32 = 1024 元素。越界明确拒绝，不再静默裁剪。
2. **最大表数量**：8。
3. **内存占用**：固定8192项插值表、三组1024项矩阵及有界CSV配置文本；实际大小以生成descriptor的state_size为准，无process动态分配。
4. **tables 不可运行时更新**：`restart_required` 策略。调音表内容在 `prepare` 时解析，运行时只能改 `interp_index`（在表间插值）和 `freeze`。若需运行时换表，需重新编译工程。
5. **无 downmix 混合**：参考模型的 `targetGain = (1-downmix)*slcGain + downmix*fadeDownmixGain` 未实现。当前 target 直接来自插值，不与 fade downmix 混合。如需此功能，可在上游用 `mixer` 组件预混合，或将 downmix 逻辑加入此组件。
6. **两种控制语义不可混用**：插值模式用`freeze`；序列模式用奇偶`sequence`、变化的偶序列接收目标及抬高当前值下界，不使用插值模式的近零系数瞬切分支。
7. **对数线性模式**：增益值为负或零时钳位到 `5.01e-7`（-126dB），不会产生 NaN，但负增益的物理含义（反相）在此模式下丢失。
8. **不支持 inplace**：输入输出缓冲区不能重叠（矩阵维度变化时数据布局不同）。

## 与外部模型的对应关系

| 外部模型 (Model_1_1.c / Model_1_2.c) | slc_matrix_mul |
|--------------------------------------|----------------|
| `Part3MixingControl_*TargetGains[26/70/70]` | `tables` 参数（3 张表） |
| `surround_index` (0-255, RTC SET) | `interp_index`（immediate, SET 注入） |
| `InterpolationMethod` (线性/对数线性) | `interp_method` (0/1) |
| `activeCoeffs = 0.995842` (RampCoeff) | `ramp_coeff` |
| `FastSequence` (奇=冻结, 偶=渐变) | 序列模式的`sequence`；插值模式仅使用`freeze` |
| `RampProcessing` 一阶 IIR (`:12681`) | process 内逐样本 IIR |
| `AudioOut = AudioIn * activeGains'` (`:12689`) | process 内矩阵乘 |
| PingPong 跨核共享内存 (N00S1_2_D1_1_F3) | `SET` 命令注入（图外控制） |

### 未覆盖的外部模型特性

- **SLC 三表分别为 Cs/Left/Right 独立调音**：参考模型三组矩阵各有独立的三表。本组件每次实例只处理一组矩阵，需实例化 3 个 `slc_matrix_mul` 分别对应 Cs/Left/Right。
- **DeciRate 计算 + FullRate 执行的多速率分离**：参考模型在 Model_1_2（1500Hz）算 target，经 PingPong 传到 Model_1_1（48kHz）执行 IIR+乘法。本组件将插值和执行合并在同一速率，无需 PingPong。若需多速率分离，可用 `downrate` + `embed_in/out` 拆分控制路径。
- **CAE（Cabin Acoustic Enhancement）**：参考模型的 CAE 可替换 tail 权重，本组件未实现。