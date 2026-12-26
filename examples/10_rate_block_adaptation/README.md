# 块长与采样率适配

24→32 帧重分块，0111 选拍，每四次写入交付三块。
1. 检查输出仍是 48 kHz，采样值顺序与输入一致。
2. 展开 audio_reblock 查看选择器与 FIFO；读取必须排在本拍写入之后。
3. 比较 recipe_resample.yaml 的 48→16 kHz；它改变采样网格，选拍与重分块则不改变 PCM。
拍型、块长和容量需重新准备。不能通过改 Task 节拍冒充局部块长适配。

## 开始

从工程树打开模型或环境。双击环境里的模型盒子可查看内部处理链。工具栏「活动环境」决定运行与完整工程生成的目标，切换编辑页不会改变它。

推荐入口为 `project.yaml`。以下配方复用同目录模块和素材；不要单独上传依赖它们的裸 YAML。

要在界面中打开配方，在仓库根运行 `python scripts/materialize_example_recipe.py 10_rate_block_adaptation/recipe_resample.yaml workspace/learn_10`，随后刷新工程列表。脚本复制完整系列并切换推荐入口，不覆盖已有目录；其它配方替换 YAML 路径即可。

## 替换与对照

### [多相 FIR 的 48→16 kHz](recipe_resample.yaml)

输入 384 帧对应输出 128 帧，时长保持不变；用宽带素材比较高频折叠。多相 FIR 有启动延迟，不能逐样本直接与选点法相减。

### [整数平均与独立读取](recipe_integer.yaml)

每块先写 384 帧，再读 128 帧；mode=0 平均、1 选点。三点平均只提供有限抗混叠，不能替代多相 FIR。

### [旧调度路径的 LCM 合流](recipe_lcm.yaml)

明确使用 dataflow：两条同为 48 kHz 的支路按 24/32 帧交付，LCM=96，schedule.tick=8。
这是受控的全图静态调度对照，不当作 task_sequence 的通用等齐器，也不跨 Task 调用模拟异步桥。

## 执行与边界

文件输出写入 `outputs/`。离线运行按素材时长限制块数；纯信号源也需指定时长。不要把编译成功视为已经试听或上板。

文件实验默认可全速完成。想观察探针随时间变化或边运行边调参，在“构建与运行”菜单打开“按现实时间推进”；这是主动推进的 pacing 配置，不改变算法和执行实现。

软件配方可在仓库根运行 `python scripts/run_example.py 10_rate_block_adaptation --blocks 4000`；其它配方替换为对应 YAML 路径。该工具比较动态/生成输出，结果留在 `build/example-runs/`；设备入口请按上文专用步骤运行。

在仓库根运行 `python scripts/validate_example_series.py --generate` 可复查导入、引用、参数、双后端图编译及 C 工程生成。素材为脚本确定性合成的 48 kHz/16-bit/双声道信号；WAV 导出为 PCM16，数值对照需计入截断量化。它们不是语音录音或实测声学响应。
