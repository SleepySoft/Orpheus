---
title: HOW 索引
type: HOW
tags: [orpheus/how, moc]
---

# HOW 索引

HOW 记录“怎么做”：架构、实现、验证和历史。

## 主章节

1. [[01-architecture|架构与技术栈]]
2. [[02-repository|仓库结构与工作流]]
3. [[03-component-model|组件模型与 ABI]]
4. [[04-compilation|工程编译与执行计划]]
5. [[05-runtime|Runtime 与调度]]
6. [[06-control-and-protocol|控制与协议]]
7. [[07-code-generation|代码生成与平台适配]]
8. [[08-editor|编辑器与交互]]
9. [[09-observation|观测与绘图]]
10. [[10-testing|测试与验证]]
11. [[11-operations|运行与部署]]
12. [[12-teaching-and-examples|教学与示例]]
14. [[reference/component-packages|统一组件包与目录工程]]

## 详细参考

- [内置组件总览与索引：源、时钟角色、调试候选与 README](../../components/orpheus/builtin/README.md)

- [架构决策记录（ADR）：背景、选择、影响与演进](../ADR/README.md)
- [模型端口、组件与环境绑定](reference/model-ports.md) · [独立模型 C 接口、具名回调与任务交付](reference/model-ports.md#从模型头文件对接任务)
- [[reference/what-legacy|原始 WHAT 全文]]
- [[reference/how-legacy|原始 HOW 全文]]
- [[reference/registry|组件注册与 ABI 细节]]
- [[reference/timeline|时间线设计]]
- [[reference/clock-scheduling|时钟调度]]
- [[reference/distillation-semantics-discussion|算法蒸馏执行语义讨论（全局数据读写与更新顺序）]]
- [[reference/drive-entry-buffer-design|驱动入口与 Buffer 分离（入口箭头、声明式传播与执行域圆点）]]
- [[reference/task-driven-execution-design|组件链式调用（当前 ABI v6 实现与此前设计）]]
- [时钟树分支、实例 Task 入口与可替换派发适配器（首版与后续设计）](reference/task-trigger-routing.md)
- [[reference/process-wrapper-design|处理调用 Wrapper 与有界调用统计树（设计记录，未实现）]]
- [图参数 slot 实施指南：新增路径，旧组件不迁移](reference/graph-parameter-slots-implementation.md)
- [动态录波、断点、单步与回放（P0 与后续契约）](reference/audio-inspection-and-stepping.md)
- [跨层端口溯源与影子预览](reference/cross-hierarchy-port-trace.md)
- [模型资源接口 v2（组件声明、分组、监测、生成 C 和 Bridge）](reference/model-resources.md)
- [模型资源设计与场景推演](reference/model-resource-design.md)
- [调音数据包 v1（实验）](reference/tuning-package.md)
- [连续观测：类型化端口、Data ID 离线记录与事件时序](reference/offline-observation.md)
- [实时连续观测：同一发布流的示波与录波](reference/live-observation.md)
- [运行时调音热切换与平台静音](reference/hot-tuning-switch.md)
- [[reference/sport-boundary|SPORT Boundary、Clock Domain 与 Trigger Group]]
- [[reference/pc-generated-app|PC 配置好即完整程序]]
- [应用模板：Windows Audio Processor 及跨平台部署](reference/application-templates.md)
- [[reference/pc-generated-app-audit|PC 生成程序 Bridge 交接审计]]
- 实现历史由原开发资料独立保存。

- [[reference/builtin-component-ownership|内置组件归属审计与模型专用实现归档]]
- [[reference/builtin-component-compatibility-2026-12-12|内置组件修复与旧工程兼容性]]
- [[reference/component-library-plan|公共组件分类与迁出清单]]
- [[reference/component-library-implementation|组件整理实施与验证记录]]
- [[reference/component-resources|组件源码与声明资源浏览器]]
- [[reference/component-lifecycle|组件生成、构建与内容哈希]]
- [[reference/property-inspector|侧栏组件与模块属性范围]]
- [[reference/editor-header|顶部菜单、快捷操作与稳定状态栏]]
- [[reference/node-identity|工程用途、组件名称与实例标识]]
- [[reference/canvas-styles|可切换画布风格与紧凑显示]]
- [[reference/example-series-plan|场景化示例系列设计与旧例迁移清单]]
- [[reference/example-series-coverage|示例系列逐组件覆盖规划]]

- [图的编译宏：全量图、编译配置与有效图](reference/compile-macros.md)

- [数值端口逻辑类型](reference/port-logical-types.md)
