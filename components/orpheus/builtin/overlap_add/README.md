# 重叠相加

## 用途与典型接线

将重叠时域窗口按hop_size叠加并保存尾部，通常接在IFFT和合成窗后。它不自行加窗或归一化；窗、hop和缩放必须配套。

`in` 是驱动入口，每次接收 `frame_size * num_frames` 帧交错f32载荷；
按 `hop_size` 逐帧重叠相加，保存尾部后显式交付1号 `out`，
每次输出 `hop_size * num_frames` 帧。
无水位等待、独立tick、静态分频或会合补调，采样率不变。

| 参数 | 默认值 | 范围 |
|---|---|---|
| channels | 2 | 1～64 |
| frame_size | 128 | 2～4096 |
| hop_size | 64 | 1～frame_size |
| num_frames | 12 | 1～256 |

参数均为restart_required且影响接口规格。
显式载荷独立于ctx处理量子，输入长度必须精确匹配；不截断、不隐式补齐。
逐帧按原float32顺序加到历史，再复制前hop_size帧、左移尾部并清零末尾。
不附加分析/合成窗、不归一化，也不执行FFT/IFFT。

输出继承实际输入批次的Delivery时间锚点及标志；
帧展开槽位不是连续时间采样数，不能从中反推Task周期。
DISCONTINUITY不自动清空算法历史；reset清空历史并保留配置。
零处理量子不推进、不交付；出口可悬空但历史仍推进。
下游失败不回滚历史，不在重试时重放同一尾部。

历史只在prepare分配，process无资源分配；
非法候选保留现有配置，分配失败清理后可重试。
输入/输出及与State/历史存储重叠明确拒绝。

[频域往返示例](../../../../examples/07_spectral_processing/recipe_roundtrip.yaml) 使用
256帧长、128帧移、每次1帧及显式0.5归一化；
矩形窗口往返产生128帧算法延迟，不靠修改Delivery时间戳掩盖。
本系列真实WAV回归验证动态/生成代码逐字节一致；组件另有global/Task四入口回归。
相对独立延迟预期误差不超过2个PCM16量化单位。

[component.yaml](component.yaml) 为事实源，算法在 [user/algorithm.c](user/algorithm.c)：

```powershell
python scripts\generate_component.py components\orpheus\builtin\overlap_add\component.yaml
```

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：频域处理；组件库层级：高级。

### 处理与边界

in驱动num_frames个完整时域帧，按hop_size重叠累加并保存跨调用尾部， 显式交付1号out的hop_size*num_frames帧。只相加，窗口和归一化须显式外置。

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `in` | input / audio f32 | param:channels通道 × param:frame_size*param:num_frames项 | 实际到达可触发处理 |
| `out` | output / audio f32 | param:channels通道 × param:hop_size*param:num_frames项 | 交付编号1 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `channels` | 通道数 / int | 2 | 范围 [1, 64] | 重新准备后生效；改变端口签名 |
| `frame_size` | 帧长 / int | 128 | 范围 [2, 4096] | 重新准备后生效；改变端口签名 |
| `hop_size` | 帧移 / int | 64 | 范围 [1, 4096] | 重新准备后生效；改变端口签名 |
| `num_frames` | 每次输入帧数 / int | 12 | 范围 [1, 256] | 重新准备后生效；改变端口签名 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
