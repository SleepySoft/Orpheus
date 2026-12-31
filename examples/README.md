# 场景化示例


[English](README.en.md) | 简体中文
编号 01–18 的推荐入口均采用模型与环境分图。从工程树打开模型或环境。双击环境里的模型盒子可查看内部处理链。工具栏「活动环境」决定运行与完整工程生成的目标，切换编辑页不会改变它。

01、02、16、17 可切换 Windows 和文件回归环境。11 可切换双任务宿主与 Buffer 驱动。12 可切换 Windows 声卡和 DSP 嵌入式。18 演示同一分频链在直接调用与外部调度环境间切换。独立对照配方保留各自的实验图。另见[模型端口入门](model_ports/project.yaml)和[时钟树入口接线练习](clock_tree_task_release/README.md)。后者专门演示子图 Task 入口，保留原有接线方式。

01. [单文件可调播放器](01_music_player/README.md)
02. [系统音频调音台](02_system_equalizer/README.md)
03. [节目音量均衡](03_program_leveler/README.md)
04. [多声道与音箱管理](04_speaker_management/README.md)
05. [效果试听台](05_effects_workbench/README.md)
06. [信号与测量工作台](06_measurement_workbench/README.md)
07. [可展开频域处理](07_spectral_processing/README.md)
08. [自适应滤波实验室](08_adaptive_filter_lab/README.md)
09. [控制与包络工作台](09_control_envelope/README.md)
10. [块长与采样率适配](10_rate_block_adaptation/README.md)
11. [宿主与双任务管线](11_host_multitask/README.md)
12. [双平台部署与设备调音](12_platform_deployment/README.md)

01–03 从播放、EQ、节目电平入门；04–08 学习通道、效果、测量、频域和自适应；09–12 学习控制、节拍、宿主和部署。

16. [系统立体声清晰度与空间](16_stereo_clarity/README.md)（同一核心支持 Windows 系统环回与离线验证）

## 音频调试示例

13. [双路宿主单步调试](13_host_replay_debug/README.md)
14. [同拍 FIFO 跟块调试](14_fifo_step_debug/README.md)
15. [基础组件参数调试](15_parameter_slots_debug/README.md)

这三个入口都通过音频调试工作台操作，不打开声卡，也不需要配套宿主程序；不计入教学配方目录。

每个系列的 README 给出操作、预期与限制。recipe_*.yaml 是有独立目标的替换实验，不增加新建菜单项目。用 [配方复制工具](../scripts/materialize_example_recipe.py) 创建完整 workspace 工程后可在界面打开；不要单独上传依赖素材/本地组件的裸 YAML。设备采集/播放需配置路由；宿主例必须使用配套程序，硬件边界不承诺自动接通。

素材和预设由 [构建脚本](../scripts/build_example_series.py) 生成；[验证脚本](../scripts/validate_example_series.py) 检查迁入独立工程后的完整性。

旧 29 个入口在 recycled/legacy-2026-12（历史资料另存） 原样保留；已有 recycled 内容保持原位。根目录 test_input.* 是兼容回归资产。

17. [StereoClarity Pro](17_stereo_clarity_pro/README.md)

18. [分频与任务释放](18_task_release/README.md) (Dry / Original / Pro)

19. [EHC 单阶闭环教学](19_ehc_learning/README.md)：参考生成、IQ 解调、复数权值学习、合成；可编辑环境与真实因果闭环。

20. [RNC 双通道闭环教学](20_rnc_learning/README.md)：ACC 历史、次级路径伴随误差投影、归一化权值学习和真实多通道声学闭环。
