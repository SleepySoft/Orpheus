# 按块时钟控制的反馈记忆（audio_block_latch）

**不是输入立即输出的普通 Delay，也不是异步 FIFO。** 这是同一 Task 内将闭环按一块因果延迟断开的通用部件。

- `in`：f32 bulk，channels × frames；通常来自 `audio_bulk_snapshot`。它只提供最新数值块，不驱动执行。
- `read`：独立触发入口，将上一次 commit 所拥有的 PCM 副本输出到 `out`。刚初始化或复位后为全零。
- `commit`：独立触发入口，在同一 Task 拍的当前值产生后复制到自己的状态；不驱动下游。`read` 和 `commit` 必须同拍、顺序执行一次。重复 read、commit 或跨拍未提交均报处理错误。
- 配置 `channels`、`frames` 决定大小；存储仅在 prepare 分配，处理路径只有确定长度的复制。无 I/O、无动态分配、没有音质或稳态假设。reset 清零；read 收到时间线断点也清零。

连接顺序：一个时钟先驱动 read → 下游计算 → 当前块 snapshot，最后再驱动 commit。latest 数据边从 snapshot 返回 in，不构成同步调用环。调用者必须保证当前值在 commit 前确实已生成；latest 输入本身没有新鲜度承诺，不用于多 Task/异步跨线程。延迟量是 frames/sample_rate 秒，输出归属当前拍。适合确定性闭环仿真和块级反馈。

当前原生/生成均实测；组件未单独列入调试宿主白名单，不意味着支持图级隔离单步。
