# 自适应滤波实验室

固定种子宽带激励通过已知 FIR，学习器内部计算误差。
1. 运行六秒，观察 erle_db 上升、residue_db 下降；out 是音频透传，不能把导出文件误认为残差信号。
2. 把 filter_length 从 32 改为 2，再运行，路径超出长度应形成残差平台。
3. 改变 FIR 第四项，重新观察收敛；ref 先到、被测 in 后到才触发。
这是软件系统辨识，不是可直接使用的声学 ANC。端口名 err 在 nlms 与 adaptive_fir 中含义不同。

## 开始

从工程树打开模型或环境。双击环境里的模型盒子可查看内部处理链。工具栏「活动环境」决定运行与完整工程生成的目标，切换编辑页不会改变它。

推荐入口为 `project.yaml`。以下配方复用同目录模块和素材；不要单独上传依赖它们的裸 YAML。

要在界面中打开配方，在仓库根运行 `python scripts/materialize_example_recipe.py 08_adaptive_filter_lab/recipe_cancel.yaml workspace/learn_08`，随后刷新工程列表。脚本复制完整系列并切换推荐入口，不覆盖已有目录；其它配方替换 YAML 路径即可。

## 替换与对照

### [已知路径的符号对照](recipe_cancel.yaml)

导出路径的负值，与同一延迟路径逐样本相加应为零。真实抵消还必须对齐路径和时序，不能把反号本身称作 ANC。

### [目标 d 与滤波参考的区别](recipe_adaptive.yaml)

err 端口实际接目标 d，deriv 接单位次路模型的参考。
缓存三路后由源 tick 调用 x；观察 conv_metric，与主实验的内部残差观测器比较。

### [外部误差 NLMS 的冻结边界](recipe_nlms_frozen.yaml)

未接 err 时权重冻结，冷启动输出应为零；外部 err 必须是真实误差而不是期望 d。
与 adaptive_fir 的 err 命名区别对照，避免把两种更新公式混用。

## 执行与边界

文件输出写入 `outputs/`。离线运行按素材时长限制块数；纯信号源也需指定时长。不要把编译成功视为已经试听或上板。

文件实验默认可全速完成。想观察探针随时间变化或边运行边调参，在“构建与运行”菜单打开“按现实时间推进”；这是主动推进的 pacing 配置，不改变算法和执行实现。

软件配方可在仓库根运行 `python scripts/run_example.py 08_adaptive_filter_lab --blocks 750`；其它配方替换为对应 YAML 路径。该工具比较动态/生成输出，结果留在 `build/example-runs/`；设备入口请按上文专用步骤运行。

在仓库根运行 `python scripts/validate_example_series.py --generate` 可复查导入、引用、参数、双后端图编译及 C 工程生成。素材为脚本确定性合成的 48 kHz/16-bit/双声道信号；WAV 导出为 PCM16，数值对照需计入截断量化。它们不是语音录音或实测声学响应。
