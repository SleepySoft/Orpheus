# ADR-0017：连续内存混合 Scalar / Bulk 调音事务

- 状态：已接受（在线可用性必须由真实注册、所有权、平台安全边界和容量验证）
- 决策日期：2026-12-23
- 关联：[ADR-0014 调音包](0014-versioned-tuning-package.md)、[ADR-0016 宿主外部热切换](0016-hot-tuning-switch-and-platform-mute.md)、[ADR-0004 参数生命周期](0004-parameter-lifecycle-and-visibility.md)

## WHY

标量热切验证了完整的宿主静音协调，但系数矩阵、FIR taps、逐通道增益等可在线修改的数值 Bulk 是专业调音的主要工作量。过去的初始化 CSV 参数标为重启，真正注册的数值数组却仍可经宿主 Bulk writer 更新。因此不能简单把 CSV 的生命周期继承为数值数组生命周期，也不能把冷加载的分次写入、pending shadow commit 或分片传输当作整组在线事务。运行中必须避免半组数据被模型观察，避免回调临时内存分配与不可控的任务同步。

## WHAT

1. **一个连续内存事务**：扩展原通用事务为 HotTuningTransaction（旧 HotScalarTransaction 为源兼容别名），共享同一个 Switch Controller/Mute；不修改图、不新建协议级逐项下发。控制端先解析兼容的单组，校验真实槽注册、类型、尺寸、生命周期、实际地址和不重叠；按 8 字节对齐的 offset 拼出连续 target arena，预分配连续 backup arena 和有界描述符表。标量仍按真实 setter/注册目标调用，Bulk 只使用验证过的连续数值区域与明确 active/shadow/pending 状态，不假定任意相邻 ID 连续或可直接 memcpy。
2. **一个安全边界**：真正的音频调度者在静音确认后、图处理前，先备份所有目标再写入；双 Bank 直接在同一安全边界维护 active、shadow 和 pending 的一致性，而非逐 slot 异步提交；单 Bank 覆盖经验证的活动目标。统一回读所有目标，不仅确认命令已发送。任何写入/验证失败，逆序恢复包含可能已经有副作用的失败项，验证全部 backup（含两 Bank/pending）；无法确认则故障保持静音，不继续播放未知配置。不能保证共同边界的独立多 Task/并发域不协商该能力。
3. **初始化与数值槽生命周期独立**：新的可选 `bulk.update_policy` 声明的是实际注册的 typed Bulk 数值槽，不是 CSV/字符串初始化器。旧的 `update_policy: restart_required` 对结构/初值仍有效。显式在线 Bulk 产生 READBACK 与 HOT_BULK 注册标记；不改变原有持久性/类别、Data ID、组件状态布局或 DSP 算法。数值槽须实际允许在线写入且可完整读回；nonpersistent 可明确声明的系数数组依据同样的内存事务，不能把 host PCM/buffer、图控制连接或隐含状态伪装成可独占调音目标。现有兼容性指纹投影保持稳定。
4. **多维视图与连续存储分离**：矩阵和多通道 FIR 等在已声明且证明单个连续槽、维度乘积等于真实 count 时，用 V1 包中一维 `shape:[count]` 存 row-major 连续数值；保留 `catalog_shape`（例如 [6,192]）与顺序 metadata，不改已有 V1 rank-0/1 wire format。该在线能力与 flat 投影从历史兼容指纹计算后派生，真实注册的 id/count/type/byte extent 是最终依据；旧包不因新增能力而失效。未证明连续、形状不一致、不确定的布局拒绝。
5. **有界实时成本**：PC 版具名预算：1 MiB 选中 ORPHTUNE 文件、最多 1024 slot（其中 128 scalar setter）、64 KiB 含对齐的 target 数值 arena、target+backup 共 256 KiB；备份双 Bank 与 pending 消耗计入。控制线程可计算并预分配，回调不分配、不做 I/O 或等待锁；这些是可测预算，不是所有 DSP 平台的 WCET 保证。大于预算或未明确在线的槽在当前平台需冷加载或明确配置/演进新的预算，不能隐式拆包成多次独立提交。
6. **协议升级兼容**：保持上一版 scalar 热切 capability 与 route/返回字段；增加独立 mixed/Bulk capability，旧宿主不支持时明确拒绝数组组，不能退化成逐 item 发送。单次请求、生命周期、会话 ID、generation 与最终完成/拒绝/回滚/未知反馈仍遵循 ADR-0016。计数仍为真实 slot 数而不是数值元素数。

## HOW / 验证原则

- 原 Native 与 generated Qt 两端接入同一公共事务，并分别绑定真实注册内存。控制端全组预检完整，actual registration/slot range/ownership/array flat byte length 二次核对。
- 已存在 Bulk 分片读/写或 pending 更新冲突拒绝，不吞掉正常写入；任何热事务内部 rollback 不得引入新的 deferred bank commit。验证 2+ Bulk+scalar 的同一事务、单/双 bank、真实混合数据变化、跨 slot alias、失败前零写、写失败及恢复失败、budget 限制、旧 package/host、实时输出静音、无实际声卡集成。
- 这保证事务可见性与数据恢复，不自动证明任意算法系数稳定或听感正确；DSP 算法中的历史状态、递归稳定性、安全声压/物理设备仍由组件校验/实测承担。不能把精确目标读回等同于所有运行时隐藏状态已恢复。
- 同一稳定图和端点时 Qt 复用热切；不同端点、直通变更、模型默认重新应用等保持既有冷加载语义。

## 取舍

- 只支持标量：拒绝作为目标架构；无法满足常见专业调音数据。
- 对所有初始化参数热写：拒绝；结构内存/采样率变更必须重建。
- 动态 callback 内解码包或创建回滚 vector：拒绝；所有控制侧准备提前完成。
- 多数组通过多次 Bridge Bulk write/commit：拒绝；逐次可观察、事务不能成立。
- 直接 memcpy 整个 opaque component state：拒绝；其中有指针、历史与资源。
- 对超过预算大包隐式分段：拒绝；保留按平台资源预算明确配置和已验证的 safe-boundary commit 方式。

## 实测记录

两种 Native 回调和单双 Bank 的真实 双耳处理验证模型 混合五槽数据事务、实际 generated Qt 多维及 i32/Bulk/Scalar 事务、回滚与对齐预算均通过，详见 [HOW 及实测记录](../HOW/reference/hot-tuning-switch.md)。完整组件、后端与前端回归已记录。无物理设备测试；DSP 部署及硬实时 WCET 仍需单独验证。

> 后续 [ADR-0019](0019-portable-tuning-compatibility.md) 调整普通 JSON / ORPHTUNE 文件的兼容入场判定：源模型指纹仅参考，按当前实例路径和槽名匹配并报告交集，原始 Dump 与 Bridge 真实会话保持严格绑定。本文涉及普通包整体指纹拒绝的内容以 ADR-0019 为准。
