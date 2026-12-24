# 同图的两种 Task 发布适配器

从 Orpheus 根目录运行：

```powershell
python scripts/run_example_task_release.py
```

需要已配置 MSVC/Ninja（与示例 11 宿主共用本机工具链）。默认在 `build/example-host/task-release/run-*` 的新目录生成/构建；手动指定 `--output` 必须是新目录或空目录，且不允许指向 `workspace` 或 `examples`。本验证不打开声卡，不改工作区工程，也不启动服务。

- `clock` 是唯一外部拍点：48 kHz / 24 帧，每 0.5 ms 由本合成宿主推进。路由挂到 `analysis` 实例公开的 `block` 入口，÷8 相位 7（第 8、16、24 拍），并不另外调一个硬件时钟。
- 一次生成产生同一个 `orpheus_graph`。`orpheus_task_release.h` 只导出路由身份、节奏、块尺寸和现有稳定 Task 入口；平台选配 `release_direct.c` 或 `release_queued.c`，不改工程图。默认生成应用/验证 CLI 不自动调度这类图。
- 测试宿主读取真实源 Task 的每块输出，显式保留 8×24 个样本；完整才允许发布。派发后消费 Task 读快照并验证每个样本经过实际生成增益后的值。结果标志等完成后才更新，不是通知成功的同义词。
- 排队适配器只发布到固定容量 2 的事件槽；满时拒绝最新，计算一次丢失。Windows 验证在另一个实际 OS 线程消费，测试宿主等线程返回才再次进入同一图。它只证明可替换上下文及有界语义，**不声明并发访问同一图安全、软中断实测或具备实时保证**。
- 两模式正常三块结果摘要相同；另验证延迟读取不被源缓存覆盖、队列满、缺块不发布、间断标志、拒绝重复/旧代/重入。固定窗口与快照所有权由示例宿主实现，不是工程声明数据桥。本验证不运行 空间处理研究模型。

[Task 发布设计](../../../docs/HOW/reference/task-trigger-routing.md)
