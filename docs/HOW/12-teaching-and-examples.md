---
title: 教学与示例
type: HOW
order: 12
up: '[[00-index]]'
tags: [orpheus/how]
---

# 教学与示例

推荐入口包含 [01–12 场景教学系列和 13–15 音频调试示例](../../examples/README.md)，每个目录只有一个 `project.yaml`，教学变体作为系列内的配方。新建菜单按编号显示，测试夹具不列入菜单。

从播放器、系统 EQ、节目电平开始，再学习通道、效果与测量；频域和自适应实验解释算法；控制、节拍、宿主与部署解释工程边界。顶层模块可展开，常用旋钮公开到模块接口，原始声明和代码仍能浏览。

## 学习材料

- 每个系列的 README：开始方法、前三个操作、预期、更新边界与限制。
- `notes.md`：与工程一起复制的阅读笔记。
- `assets/`：固定种子生成的旋律、大小声段落、冲激标记、宽带素材及系数预设。
- `recipe_*.yaml`：同一场景的具体替换或数值实验，不是额外推荐入口；用配方复制工具生成完整目录工程后从界面打开。
- 07/09 的私有数值观察器：显示数组首尾、和与调用次数，不污染内置目录。
- 11 的 `host.c`：实际提交 PCM、独立推进双 Task、读取输出并检查桥统计。

目录工程必须自包含。`ProjectManager.create(from_example=...)` 复制整个系列后，离开原 examples 目录仍能加载组件和素材；不依赖 `../_assets` 等碰巧存在的共享路径。

## 控制时机

[节目电平的展开配方](../../examples/03_program_leveler/recipe_decomposed.yaml) 使用：

```text
音频：素材 → probe_rms → loudness_gain_control → gain → 文件
控制：rms ─────────────→ level
                         gain_db ───────────→ gain_db
```

新图使用 `task_sequence`：同 Task 内生产者先于消费者，控制链编译为 `before_call`。不要沿用旧 dataflow 的“每链必然延迟一块”的结论；一体化与展开实现的检测/增益平滑不同，也不应强称逐样本等价。

同拍 A/B 用 `same_tick_mux` 存候选、显式提交一次。普通 `mixer`、`interleave`、`n_way_mux` 每次到达都可能调用；系列中的顺序配方或反例明确检查输出长度和调用次数。

## 验证入口

在仓库根运行：

```powershell
python scripts/build_example_series.py
python scripts/validate_example_series.py --generate
python scripts/run_example.py 04_speaker_management --blocks 750
python scripts/run_example.py 07_spectral_processing/recipe_band_energy.yaml --blocks 1
python scripts/run_example_host.py
python scripts/run_example_host.py --buffer-source
python scripts/run_example_host.py --deployment
python scripts/materialize_example_recipe.py 02_system_equalizer/recipe_fir_banks.yaml workspace/learn_eq
python -m pytest orpheus_core/tests/test_example_series.py -q
```

构建脚本可再生正式图、模块、素材和说明，不修改 workspace。首次历史迁移另有 `--archive-legacy`，遇到同名归档会拒绝覆盖。验证脚本在临时工作区实际导入所有系列、检查参数/素材并编译两种后端；`--generate` 额外生成 C 工程。

软件运行工具只在 `build/example-runs/` 写输出，比较动态/生成音频与探针。独立预期检查通道冲激位置、增益、输出次数、频域群延迟、重分块样本顺序、包络公式、数组计算和学习趋势。

设备路由/实际试听属于人工验证；双 Task 软件宿主不等于自动多线程；DSP/SPORT 的生成与模拟不等于上板；访问桥需要真实 Endpoint。验证报告应区分这几种证据。

## 历史与覆盖

旧 29 个入口、私有 ANC 和耳机组件在 [recycled/legacy-2026-12](../../examples/recycled/legacy-2026-12/README.md) 原样保留。精确结构回归测试显式引用归档，避免把旧测试结构强加给新应用。已有 recycled 内容不移动。

[设计与迁移依据](reference/example-series-plan.md)、[逐组件矩阵](reference/example-series-coverage.md) 保留 117 个声明的去向；6 个兼容组件不为覆盖率另造重复应用。

工程顶层 `lesson` 仍可声明步骤和结构检查。后端在扁平图和 Plan 上执行规则，UI 只对含教学配置的工程显示该入口；README 与数值配方不假装是已声明的 lesson 检查。

最终检查范围与已存在的回归失败见 [实施验证记录](reference/example-series-validation.md)。
