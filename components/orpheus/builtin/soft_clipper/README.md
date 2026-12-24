# orpheus.builtin.soft_clipper — 软削波

## 功能

基于 `tanh` 的软削波效果器：先把输入按 `drive_db` 放大，再通过 `tanh` 饱和，最后做归一化。小信号近似线性，大信号被平滑压缩。常用于给数字音频添加模拟饱和色彩，或作为输出级最后的温和保护。

## 参数

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `drive_db` | float | 0.0 dB | 输入增益/驱动量。 |
| `channels` | int | 2 | 通道数，改变后需重新编译。 |

### `drive_db` 的真实含义

内部流程：

```
drive_linear = 10^(drive_db / 20)
x = input * drive_linear
norm = 1 / tanh(drive_linear)
output = tanh(x) * norm
```

- `drive_db = 0`：drive_linear = 1，norm = 1/tanh(1) ≈ 1.31，输出 ≈ tanh(input) × 1.31。小信号略有增益，大信号被压缩。
- `drive_db = +12`：输入先放大到约 4 倍，再 tanh，饱和更明显。
- `drive_db = -12`：输入衰减，接近线性区。

归一化保证当输入为满幅 1.0 时，输出也接近 1.0，不会出现整体音量骤降。

## 端口

- `in`: 输入音频，`channels` 通道。
- `out`: 输出音频，通道数与输入相同。

## 注意事项

- `drive_db` 是 smoothed，可以在运行时实时拖动；但 process 内部每次都会重新计算 `drive_linear` 和 `norm`，没有增益斜坡，快速拖动可能产生轻微噪声。
- 与 `saturation` 的区别：`soft_clipper` 通过 drive 控制“推入 tanh 的深度”并做归一化；`saturation` 直接限制在固定 `limit` 内，并混合硬/软两种模式。
- tanh 软削波会引入少量偶次/奇次谐波，适合作为音色工具而非精确保护。

## 典型用法

```
source ──► gain(gain_db=-3) ──► soft_clipper(drive_db=6) ──► wav_out
```

给音乐信号轻微过载，增加中频密度，同时保持输出峰值可控。

## 配置驱动接口（ABI v7）

`component.yaml` 的 `interfaces` 是唯一接口事实源；修改后运行
`python scripts\generate_component.py components\orpheus\builtin\soft_clipper\component.yaml`。
`generated/` 的元数据和 ABI 壳由脚本管理；`user/algorithm.c/.h` 保留手写 tanh
归一化算法与私有缓存，每次调用仍按当前 `drive_db` 重新计算，不自动添加斜坡。
`in` 为唯一驱动输入；整块输出就绪后在算法原位置显式 `emit_out`，
稳定出口编号 `1`，通过 delivery 交付，不会合、不去重。reset 恢复 `drive_db=0`。

参数按声明严格校验；越界、非有限值或错误类型返回 `ORPHEUS_ERR_INVALID_ARG`，
不再隐式 clamp/类型转换。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：增益与动态；组件库层级：常用。

### 处理与边界

tanh 软削波（drive 控制输入增益，小信号近似线性，大信号饱和）

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `in` | input / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 实际到达可触发处理 |
| `out` | output / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 交付编号1 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `drive_db` | 驱动 / float | 0.0 | 单位 dB；范围 [-12.0, 24.0] | 按实现平滑更新 |
| `channels` | 通道数 / int | 2 | 范围 [1, 32] | 重新准备后生效；改变端口签名 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
