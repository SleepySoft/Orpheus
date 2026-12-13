---
title: Runtime 与调度
type: HOW
order: 5
up: '[[00-index]]'
tags: [orpheus/how]
---

# Runtime 与调度

## 执行模型

- 动态 Runtime 加载组件 DLL 并按 Plan 执行。
- 生成代码按相同 Plan 静态展开。
- 图按节点速率域和 Task 划分执行入口。
- Task 只启动直连入口，组件通过 ABI v6 续接接口或 v7 接口级 `emit` 同步调用其直接下游。
- 分频在调用连接上计数；不设置会合屏障、不按拍去重、不扫描节点周期表执行。
- 缓冲水位决定数据是否可用，不触发下游 Task；消费链由自己的关联 Task 驱动。

## 调试会话（Windows 动态 P0）

正常播放保留现有宿主入口。专用设备调试会话把外部时钟和图的调用栈分开，
只允许独占图的执行线程协作暂停；实时回调不等待用户。停止在调用或交付边界不改变续调关系。
继续旧调试段时，显式取缓存中的下一个连续完整块，保留图状态与逻辑时间。
接回新现场才切换轮次；缓存缺口不静默补块。详见 [详细设计](reference/audio-inspection-and-stepping.md)。

## 时钟与速率

- 每个节点属于一个速率域。
- 跨速率合流使用显式 rate bridge。
- 跨 Task 音频必须经过异步桥。

详细设计见[组件链式调用](reference/task-driven-execution-design.md)和
[[reference/timeline|时间线设计]]。
