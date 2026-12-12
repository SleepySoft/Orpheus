# Orpheus examples

顶层只保留具有独立用户价值、教学价值或架构参考意义的工程。纯 smoke、测试 fixture、重复链路放入 [`recycled/`](recycled/README.md)，不会出现在 UI 示例列表中。

下一版的[场景化系列设计](../docs/HOW/reference/example-series-plan.md)和[逐组件覆盖规划](../docs/HOW/reference/example-series-coverage.md)已完成：拟将现有 29 个入口整理为 12 个系列。该方案尚未替换本页列出的实际示例；包含现状问题、完整旧例去向和分批验收条件。

## 产品工作流

- `headphone_music_player/`：系统音频到耳机的完整调音链。
- `video_loudness_voice.yaml`：视频响度均衡与人声增强。
- `wav_gain_biquad.yaml`：最小文件效果链。
- `device_gain_biquad.yaml`：最小设备实时效果链。

## 教学与功能

- [`anc_fxlms_teaching/`](anc_fxlms_teaching/README.md)：自带私有组件的简化 FxLMS 数值教学，明确次路模型边界。
- `anc_fxlms_decomposed.yaml`：可展开的 FxLMS 教学图。
- `video_loudness_voice_decomposed.yaml`：响度控制链分解。
- `control_link_demo.yaml`：非音频控制连接。
- `mux_ab_compare.yaml`：平滑 A/B 对比。
- `probe_waveform_scope.yaml`、`signal_probe_wav.yaml`：观测组件。
- `sweep_record_plot.yaml`、`sweep_spectrum.yaml`：扫频测量。
- `wav_channel_map.yaml`：通道拆分、映射与合并。
- `wav_resample.yaml`：多速率与分频调度。
- [`wav_reblock_24_to_32.yaml`](wav_reblock_24_to_32.yaml)：展开「选拍重分块」查看选拍器与 FIFO；每拍写入 24 帧，按 `0111` 交付 32 帧，输出 WAV 仍为 48 kHz。

## 平台与架构

- `pc_dsp_dual_target.yaml`：Win/DSP alter 双目标。
- `adsp21593_sport_gain.yaml`：SPORT/TDM 外部触发。
- `embed_chain.yaml`：嵌入式平台 IO 骨架。
- `dsp_model_reference.yaml`：复杂递归复合与参数布局参考。

## 外部模型

- `external_model_asm.yaml`：ASM/EHC/RNC 多 Task 参考。
- `external_model_heq/`：仅覆盖 Headrest/Overhead 默认 FIR 支路的研究切片，不代表双 Runtime、2→22、Big6 或完整空间算法；全量结构以 `../recycled/baf/examples/external_model_structural_reference/algorithm-index.yaml` 为准。
- `external_model_full/`：由全量 Algorithm IR 生成的双 Runtime 递归研究图；完整展示 66 个算法定义，跨 Runtime bus 保存在工程关系区，待蒸馏叶节点不可执行。

外部模型全局结构调查底稿已归档到 `recycled/external_model_structural_reference.*`，后续由可执行目录切片逐步替代。

## 收录准则

新增顶层示例至少满足一项：完整用户工作流、唯一平台能力、可执行教学内容、复杂模型事实来源。只验证单一组件或编译器行为的工程应进入自动测试；仍有历史参考价值时放入 `recycled/`。
