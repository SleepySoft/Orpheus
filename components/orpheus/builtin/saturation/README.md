# orpheus.builtin.saturation — 饱和限幅

## 功能

逐样本饱和限幅：把信号限制在 `[-limit, +limit]` 范围内，并可通过 `soft` 参数在“硬削波”和“tanh 软饱和”之间连续过渡。常用于给数字信号添加模拟感的饱和色彩，或作为简易限幅器使用。

## 参数

| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `limit` | float | 0.5 | 限幅上限。信号会被限制在 `[-limit, +limit]`。 |
| `soft` | float | 0.0 | 软饱和比例。`0` = 硬削波，`1` = 纯 tanh 软饱和。 |
| `channels` | int | 2 | 通道数，改变后需重新编译。 |

### `soft` 的真实含义

内部把“硬限幅结果”和“tanh 饱和结果”按 `soft` 混合：

```
hard = clamp(x, -limit, +limit)
soft_y = limit * tanh(x / limit)
output = (1 - soft) * hard + soft * soft_y
```

- `soft = 0`：硬削波，超过 limit 的部分直接切掉，会产生丰富的高次谐波。
- `soft = 1`：tanh 软饱和，信号越接近 limit 越被压缩，音色更圆润。
- `0 < soft < 1`：混合两种效果。

### `limit` 不是阈值而是上限

无论输入多大，输出绝对值都不会超过 `limit`。如果把它接在 `gain` 后面作为效果器，可以先把信号放大再轻微饱和，得到更明显的染色。

## 端口

- `in`: 输入音频，`channels` 通道。
- `out`: 输出音频，通道数与输入相同。

## 注意事项

- `limit` 和 `soft` 都是 smoothed 参数，可以实时拖动。
- 硬削波会引入高频谐波，若后续有低采样率路径，请注意混叠。
- 与 `soft_clipper` 不同：`saturation` 直接把信号限制在固定阈值内；`soft_clipper` 通过 `drive` 先放大再 tanh，并做归一化，更像“失真效果器”。

## 典型用法

```
source ──► gain(gain_db=+6) ──► saturation(limit=0.5, soft=0.3) ──► out
```

先把信号提升获得 headroom，再用轻度软饱和增加厚度，最后输出。

## 配置驱动接口（ABI v7）

`component.yaml` 的 `interfaces` 是唯一接口事实源；修改后运行
`python scripts\generate_component.py components\orpheus\builtin\saturation\component.yaml`。
`generated/` 的元数据和 ABI 壳由脚本管理；`user/algorithm.c/.h` 保留原硬限幅、
tanh 和混合公式。`smoothed` 策略保留原声明，但算法不额外增加斜坡。
`in` 为唯一驱动输入；整块输出就绪后在算法原位置显式 `emit_out`，
稳定出口编号 `1`，通过 delivery 交付，不会合、不去重。reset 恢复 `limit=0.5, soft=0`。

参数按声明严格校验；越界、非有限值或错误类型返回 `ORPHEUS_ERR_INVALID_ARG`，
不再隐式 clamp/类型转换，不能以非法参数触发原核的兜底限幅。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：增益与动态；组件库层级：常用。

### 处理与边界

饱和限幅（limit 上限，soft=0 硬削波 / 1 软饱和曲线）

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `in` | input / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 实际到达可触发处理 |
| `out` | output / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 交付编号1 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `limit` | 上限 / float | 0.5 | 范围 [0.01, 1.0] | 按实现平滑更新 |
| `soft` | 软饱和 / float | 0.0 | 范围 [0.0, 1.0] | 按实现平滑更新 |
| `channels` | 通道数 / int | 2 | 范围 [1, 32] | 重新准备后生效；改变端口签名 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
