# orpheus.builtin.delay_line — 多通道延迟线

## 功能
每通道独立延迟样本数的延迟线。支持最大 192000 样本（约 4s @48kHz），
适用于 SpeakerDelay、TrebleDelay、TrebleSurroundDelay 等大延迟场景。

## 端口
| id | 方向 | 类型 | 说明 |
|---|---|---|---|
| in | input | audio | 输入音频 |
| out | output | audio | 延迟后音频 |

## 参数
| id | 类型 | 说明 |
|---|---|---|
| channels | int | 通道数（1~32） |
| max_delay_samples | int | 最大延迟样本数（1~192000） |
| delays_samples | string | 每通道延迟样本数，逗号分隔，长度 ≥ channels |

## 示例
```yaml
component: orpheus.builtin.delay_line
params:
  channels: 22
  max_delay_samples: 32384
  delays_samples: 1280,1280,...,1280
```

## 实时安全
- 内部使用环形缓冲，process 中无堆分配。
- 无阻塞、无文件/网络 IO。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：延迟与重采样；组件库层级：常用。

### 处理与边界

每通道独立延迟，支持BULK向量或运行期公共整数样本延迟；切换保留历史

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `in` | input / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 实际到达可触发处理 |
| `out` | output / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 交付编号1 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `channels` | 通道数 / int | 2 | 范围 [1, 64] | 重新准备后生效；改变端口签名 |
| `max_delay_samples` | 最大延迟样本数 / int | 4800 | 范围 [1, 192000] | 重新准备后生效 |
| `delays_samples` | 每通道延迟样本数 / string | "" | shape ['param:channels'] | 重新准备后生效；数组资源 |
| `delay_samples` | 公共延迟样本数（-1使用逐通道配置） / int。非负整数统一控制所有通道，不能超过本实例max_delay_samples；-1恢复逐通道BULK配置，不清空历史 | -1 | 范围 [-1, 192000] | 立即更新；允许控制输入 |
| `delay_vector_mode` | 逐通道配置类型（0浮点样本，1整数样本） / int | 0 | 范围 [0, 1] | 重新准备后生效 |
| `initial_delays_i32` | 初始整数延迟数组 / string。空字符串保留delays_i32配置数组（默认全零）；否则必须按通道数提供完整整数CSV，仅用于初始化 | "" | 以声明与算法校验为准 | 重新准备后生效 |
| `delays_i32` | 每通道整数延迟样本数 / int。int32数组，逐元素范围0到本实例max_delay_samples；整组校验后在块边界提交，不清空历史 | 数组，共64项；完整值见component.yaml | 范围 [0, 192000]；shape ['param:channels'] | 块边界更新；允许控制输入；可作控制源；可读回；数组资源 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
