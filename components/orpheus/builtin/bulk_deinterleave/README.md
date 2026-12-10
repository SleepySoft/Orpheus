# 数组通道拆分

## 用途与典型接线

拆分交错数组通道。例如[(1,10),(2,20)]拆成out0=[1,2]和out1=[10,20]，保持位型。它处理BULK数据，不把elements解释成音频时间。

`in` 是 `channels × elements` 的交错 f32 数组，`out0..out(N-1)` 各含
`elements` 项。这里只搬运原始四字节位型，保留 NaN 载荷、无穷、负零和非规格数，
不做采样率转换，不把数组长度当作 Task 处理量子。

- `channels`：默认 2，范围 1..128；`elements`：默认 129，范围 1..65536。
  二者均为影响签名的重启参数。
- 配置是唯一事实源，独立脚本生成有界出口数组、实际 `out_count` 及局部编号
  `1 + 通道索引`。每路填好后立即显式交付，完整下游子树返回后再处理下一路。
- 在写入或交付前检查全部缓冲；拒绝错误尺寸/格式、平面布局、输入输出重叠、
  不同输出重叠。缺失输出跳过，零处理量子不写载荷。
- `in` 是处理入口；未连接的出口不调用任何下游，不增加会合等待或同拍去重。
- 这些是数据端口，不是参数 BULK 槽。状态内存由宿主 Arena 提供；
  process 中不分配、不阻塞、不做 IO。

```powershell
python scripts\validate_component.py components\orpheus\builtin\bulk_deinterleave\component.yaml
python scripts\generate_component.py components\orpheus\builtin\bulk_deinterleave\component.yaml
```

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：数学与数组；组件库层级：高级。

### 处理与边界

将交错f32数组按通道拆为多路单通道数组；每路保留elements项及其顺序，不做音频重采样或改变调用周期。

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `in` | input / bulk f32 | param:channels通道 × param:elements项 | 实际到达可触发处理 |
| `tick` | input / trigger  | 纯触发，不携带PCM | 实际到达可触发处理 |
| `out` | output / bulk f32 | 1通道 × param:elements项 | 交付编号1；引脚数 param:channels；展开后加序号 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `channels` | 通道数 / int | 2 | 范围 [1, 128] | 重新准备后生效；改变端口签名；可读回 |
| `elements` | 每通道元素数 / int | 129 | 范围 [1, 65536] | 重新准备后生效；改变端口签名；可读回 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
