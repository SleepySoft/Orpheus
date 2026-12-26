# 节目音量均衡

让大小声交替的旋律更均匀，不把静音无限放大。
1. 原素材六秒依次为小声、大声、静音、中声、更大声、很小声；先导出默认结果。
2. 目标从 -20 改为 -16 dB，比较输出 RMS；最大提升从 12 改为 3 dB，注意小声段。
3. 比较静音门 -55 与 -35 dB，观察安静段增益；展开检查电平器与峰值控制的职责。
目标、增益上下限、门限可实时修改。它是 RMS 电平控制，不是 LUFS。默认导出 WAV，不直接操作系统混音器。

## 开始

从工程树打开模型或环境。双击环境里的模型盒子可查看内部处理链。工具栏「活动环境」决定运行与完整工程生成的目标，切换编辑页不会改变它。

推荐入口为 `project.yaml`。以下配方复用同目录模块和素材；不要单独上传依赖它们的裸 YAML。

要在界面中打开配方，在仓库根运行 `python scripts/materialize_example_recipe.py 03_program_leveler/recipe_detector.yaml workspace/learn_03`，随后刷新工程列表。脚本复制完整系列并切换推荐入口，不覆盖已有目录；其它配方替换 YAML 路径即可。

## 替换与对照

### [峰值与平滑 RMS 对照](recipe_detector.yaml)

用同一阶跃电平素材观察 level_detect 的统计量。
改变 attack/release 比较响应速度；静音段与大声段的过渡最明显。

### [展开控制链与调用时机](recipe_decomposed.yaml)

RMS → loudness_gain_control → gain 的分解对照。
task_sequence 中生产者先于消费者，控制链为 before_call。比较检测平滑、目标平滑与应用增益的职责。
不要认为它与推荐的一体化处理逐样本等价；不复制旧 dataflow 的块末延迟结论。

### [参数表的目标映射](recipe_mapping.yaml)

参数型表对 x=-30 输出 y=6，越界钳位端点；音频保持透传。
这是目标映射的独立观察配方，y 未自动接到音量，避免错误单位或无意义反馈。

## 执行与边界

文件输出写入 `outputs/`。离线运行按素材时长限制块数；纯信号源也需指定时长。不要把编译成功视为已经试听或上板。

文件实验默认可全速完成。想观察探针随时间变化或边运行边调参，在“构建与运行”菜单打开“按现实时间推进”；这是主动推进的 pacing 配置，不改变算法和执行实现。

软件配方可在仓库根运行 `python scripts/run_example.py 03_program_leveler --blocks 2250`；其它配方替换为对应 YAML 路径。该工具比较动态/生成输出，结果留在 `build/example-runs/`；设备入口请按上文专用步骤运行。

在仓库根运行 `python scripts/validate_example_series.py --generate` 可复查导入、引用、参数、双后端图编译及 C 工程生成。素材为脚本确定性合成的 48 kHz/16-bit/双声道信号；WAV 导出为 PCM16，数值对照需计入截断量化。它们不是语音录音或实测声学响应。
