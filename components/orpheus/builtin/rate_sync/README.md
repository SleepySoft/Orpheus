# orpheus.builtin.rate_sync — 双路缓冲合流

同采样率音频的双路 FIFO 缓冲合流，对齐读取后逐样本相加；不执行采样率转换。
本组件不提供跨线程 SPSC 同步，不能与 `async_bridge` 的异步任务边界混为一谈。

## 用途

当两条音频路径处于**同一绝对采样率**、但交付块长不同，不能直接进普通
mixer（编译器会因 "rate mismatch" 或 "block size mismatch" 拒绝）。

`rate_sync` 通过 manifest 的 `scheduling.merge: true` 声明允许多速率块长合流，
编译器据此放行跨除数合流，把本节点的输出块长设为各输入块长的 **LCM（最小公倍数）**，
并把两条输入边标记为 rate-bridge：生产者写各自 staging，运行时按写游标滚入
深度为 LCM 的桥接 buffer，本组件在同步点以整块读取。

## 端口与驱动

- `in0` / `in1`：两组输入（audio, f32, 通道 = `channels`），均不驱动；
  由静态调度表在同步点整点调用本节点，每次两路各交付 `ctx.frame_count`（= LCM）帧。
- `out`：两路对齐后相加的音频（audio, f32），`drive_port_no: 1`；
  每次调用显式交付一次，未攒够对齐窗口时交付 0 帧。

组件内部每路一个 FIFO（容量 = 对齐窗口 + 一个合流块，容纳跨调用余量）：
每次调用先把两路整块追加进各自 FIFO，两路都达到对齐窗口后按窗口整块读出相加。
不是选择一路，也不是通道拼接。

## 参数

| 参数 | 类型 | 说明 |
|---|---|---|
| `channels` | int | 通道数（各输入/输出一致），默认 1 |
| `mode` | int | `0`=自动（默认，对齐窗口 = 合流块长），`1`=固定（用 `buffer_length`） |
| `buffer_length` | int | `mode=1` 时手动指定对齐窗口（帧），`0`=自动；**必须不小于合流块长**，否则准备期拒绝 |

三项均为 `restart_required` 参数，不能运行期修改（宿主重启实例生效）。

## 不变量与错误

- 任一 FIFO 装不下本次整块（显式窗口小于合流块长）在**准备期**拒绝，不留到运行期丢数据。
- 单块帧数超过 FIFO 容量、输入/输出与 State 或 FIFO 别名在拷贝前拒绝，不部分写入。
- 溢出前置拒绝、状态不变；下游交付失败不回滚已消费数据；零帧调用不推进、不交付。
- `reset` 清空两路 FIFO 与游标，配置保留。

## 示例

```yaml
nodes:
  - id: sync
    component: orpheus.builtin.rate_sync
    params: { channels: 2, mode: 0, buffer_length: 0 }
connections:
  - from: ee_slow:out
    to: sync:in0
  - from: rnc_slow:out
    to: sync:in1
  - from: sync:out
    to: analysis:in
```

## Realtime 红线

`process` 内不 malloc/free、无阻塞锁、无 IO，仅按 FIFO 对齐，实时安全；
FIFO 内存在 prepare 分配、destroy 释放。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：驱动与缓冲；组件库层级：高级。

### 处理与边界

对两路已处于同一采样率的音频作FIFO缓冲，在可用时对齐读取并相加；缓冲长度按块长公倍数推导或显式设置。 不是采样率转换，也不是跨Task异步桥。显式缓冲长度必须不小于合流块长，否则准备期拒绝。

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `in0` | input / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 仅供数据，不驱动 |
| `in1` | input / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 仅供数据，不驱动 |
| `out` | output / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 交付编号1 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `channels` | 通道数 / int | 1 | 范围 [1, 32] | 重新准备后生效；改变端口签名 |
| `mode` | 缓冲模式（0=自动，1=固定） / int。0=自动（对齐窗口=合流块长），1=固定（用buffer_length，必须不小于合流块长） | 0 | 范围 [0, 1] | 重新准备后生效 |
| `buffer_length` | 缓冲长度 / int。mode=1时手动指定对齐窗口（帧），0=自动；必须不小于合流块长 | 0 | 范围 [0, 131072] | 重新准备后生效；改变端口签名 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
