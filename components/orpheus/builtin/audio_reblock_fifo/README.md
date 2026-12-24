# 音频重分块 FIFO

组件 ID：`orpheus.builtin.audio_reblock_fifo`。

## 解决什么问题

同Task的同步音频FIFO：in每次写入一个完整输入块，tick每次读取一个完整输出块。它是audio_reblock的基础构件，适合需要自己安排触发顺序和水位的高级图。

## 典型用法

例如连续三次写32帧，再触发一次读96帧，设input_frames=32、output_frames=96，并为最大暂存量设置容量。一般固定选拍重分块先使用audio_reblock；需要独立的写入和读取节拍时才直接使用FIFO。

## 参数如何理解与常见错误

写入不会自动触发读取。读取不足一个完整输出块、写入超过容量都会失败；不靠等待、覆盖、补零维持运行。仅同Task同步使用，跨Task应使用async_bridge。改变块长或容量需要重新准备，reset清空历史；它不是采样率转换。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：驱动与缓冲；组件库层级：高级。

### 处理与边界

同 Task 内同步缓冲。in 写入完整块；tick 读取指定长度并调用下游。欠载或溢出报错，不丢帧、不补零。

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `in` | input / audio f32 | param:channels通道 × param:input_frames项 | 实际到达可触发处理 |
| `tick` | input / trigger  | 纯触发，不携带PCM | 实际到达可触发处理 |
| `out` | output / audio f32 | param:channels通道 × param:output_frames项 | 交付编号1 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `channels` | 通道数 / int | 2 | 范围 [1, 32] | 重新准备后生效；改变端口签名 |
| `input_frames` | 每次写入帧数 / int | 24 | 范围 [1, 65536] | 重新准备后生效；改变端口签名 |
| `output_frames` | 每次交付帧数 / int | 32 | 范围 [1, 65536] | 重新准备后生效；改变端口签名 |
| `capacity_frames` | 缓冲容量（帧） / int | 64 | 范围 [1, 1048576] | 重新准备后生效 |

### 与相近组件的选择

它是audio_reblock的基础依赖。downrate/block_split仍保留各自完整批次与覆盖校验，未证明等价前不能直接替换。
