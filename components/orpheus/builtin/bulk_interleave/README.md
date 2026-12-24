# 数组通道合并

## 用途与典型接线

合并单通道数组。例如[1,2]与[10,20]合成[(1,10),(2,20)]；未接输入保留通道位置并填正零，不压缩编号。

`in0..in(N-1)` 各含 `elements` 项，`out` 是 `channels × elements` 的交错
f32 数组。原始四字节位型逐项复制，未连接输入填正零，不压缩通道编号。

- `channels`：默认 2，范围 1..128；`elements`：默认 129，范围 1..65536。
  二者均为影响签名的重启参数。
- 每个输入均为处理入口；每次实际交付立即读取当前可见的所有输入、合并并交付出口 1。
  其他已连接输入可能仍是上一次内容，不等待会合、不按同拍去重。
- 数组尺寸独立于 Task 量子：例如 Task 每次推进 8 帧，可以搬运每通道 7 或 13 项；
  `ctx.frame_count/valid_frames` 仍描述处理量子，Buffer 描述载荷。
- 拒绝错误尺寸/格式、平面布局及输入输出重叠；缺失输入填零，缺失输出不交付，
  零处理量子不写载荷。
- 独立脚本从接口配置生成有界输入视图和真实 `input_index`；
  状态由宿主 Arena 提供，process 无分配、锁或 IO。

```powershell
python scripts\validate_component.py components\orpheus\builtin\bulk_interleave\component.yaml
python scripts\generate_component.py components\orpheus\builtin\bulk_interleave\component.yaml
```

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：数学与数组；组件库层级：高级。

### 处理与边界

将多路单通道f32数组按元素位置合为交错多通道数组；每路elements项，不做数学运算或改变调用周期。

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `in` | input / bulk f32 | 1通道 × param:elements项 | 实际到达可触发处理；引脚数 param:channels；展开后加序号 |
| `tick` | input / trigger  | 纯触发，不携带PCM | 实际到达可触发处理 |
| `out` | output / bulk f32 | param:channels通道 × param:elements项 | 交付编号1 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `channels` | 通道数 / int | 2 | 范围 [1, 128] | 重新准备后生效；改变端口签名；可读回 |
| `elements` | 每通道元素数 / int | 129 | 范围 [1, 65536] | 重新准备后生效；改变端口签名；可读回 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
