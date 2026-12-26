# 多声道与音箱管理

以冲激标记验证 2→4 上混及后声组对齐，默认导出四声道文件。
1. 输入左冲激在 128 帧、右冲激在 256 帧，检查输出前两路对应位置。
2. 后两路应分别在 176、304 帧，幅值为前两路一半。
3. 展开矩阵改变后组系数，再改变 delays_samples；通道、矩阵尺寸和延迟配置需重新准备。
四声道文件不能直接假定可用普通立体声卡播放。这是前后声组，不是低/高频音箱分频。

## 开始

从工程树打开模型或环境。双击环境里的模型盒子可查看内部处理链。工具栏「活动环境」决定运行与完整工程生成的目标，切换编辑页不会改变它。

推荐入口为 `project.yaml`。以下配方复用同目录模块和素材；不要单独上传依赖它们的裸 YAML。

要在界面中打开配方，在仓库根运行 `python scripts/materialize_example_recipe.py 04_speaker_management/recipe_routing.yaml workspace/learn_04`，随后刷新工程列表。脚本复制完整系列并切换推荐入口，不覆盖已有目录；其它配方替换 YAML 路径即可。

原 `project.yaml` 是 04A 声道对齐基线。04B 分频、04C 联动动态处理、04D 同钟测量是三个独立实验，未串接到默认图。

## 替换与对照

### [索引复制与矩阵混音的区别](recipe_routing.yaml)

索引路由只选择/复制，不相加；和主图的矩阵增益比较冲激位置与幅值。

### [双声道 M/S 宽度](recipe_width.yaml)

width 从 1 改为 0 与 1.5 比较声像；合成素材的左右差异来自打击声。不要把宽度扩展当多声道解码。

### [共享延迟池的存储约束](recipe_pool.yaml)

共享池版本延迟右通道 48 帧；与主图独立 delay_line 对照实际冲激位置和池容量，不是普通回声效果。

### [拆合声道的显式顺序](recipe_split_join.yaml)

左出口先缓存、右出口驱动合并，每源块应只输出一次。
移除左边的 propagate_drive:false 会多一次合并，输出长度随之变化。

### [双源逻辑通道选择](recipe_selector.yaml)

逻辑索引按 A 后 B 编号；0 与 3 对应 A 左与 B 右。
先备好 A 再由 B 到达触发，两个输出应均来自原左声道标记。

### [04B · 参数均衡与 LR4 两分频](recipe_crossover_lr4.yaml)

48000 Hz，PEQ：1000 Hz Q=1 -3 dB。LR4 分频点 2000 Hz，两路相对 PEQ 输出各约 −6.02 dB，同相，复数和幅度约 0 dB。四声道依次为低左、低右、高左、高右。变更采样率或设计参数时须整组重新生成、准备。

运行 `python scripts/run_example.py 04_speaker_management/recipe_crossover_lr4.yaml --blocks 32`，检查 `crossover_lr4.wav`。用复数相加验证同相重构，不要把两个 dB 读数相加。

### [04C 联动压缩与前视峰值限幅](recipe_linked_dynamics.yaml)

双声道共用增益，观察总衰减与样本峰值限幅衰减。主路固定延迟 48 帧，完整导出需另送 48 帧零排空；不是真峰值或扬声器物理保护。

运行 `python scripts/run_example.py 04_speaker_management/recipe_linked_dynamics.yaml --blocks 750`，检查 `linked_dynamics.wav` 和增益衰减读回。前 48 帧为静音，结束仍需送入至少 48 帧零以排空；这是样本峰值限幅，不是真峰值或硬件保护。

### [04D · 同钟双通道测量采集](recipe_measurement.yaml)

同一采集设备的第 1 路接参考、第 2 路接被测；正常停止后写 outputs/measurement.wav，再用宿主 CLI 分析。

此图只采集，不播放。先用 [合成测量与分析步骤](measurement/README.md) 验证脚本；没有同一设备的两路同步输入时不要使用采集图。

## 执行与边界

文件输出写入 `outputs/`。离线运行按素材时长限制块数；纯信号源也需指定时长。不要把编译成功视为已经试听或上板。

文件实验默认可全速完成。想观察探针随时间变化或边运行边调参，在“构建与运行”菜单打开“按现实时间推进”；这是主动推进的 pacing 配置，不改变算法和执行实现。

软件配方可在仓库根运行 `python scripts/run_example.py 04_speaker_management --blocks 750`；其它配方替换为对应 YAML 路径。该工具比较动态/生成输出，结果留在 `build/example-runs/`；设备入口请按上文专用步骤运行。

在仓库根运行 `python scripts/validate_example_series.py --generate` 可复查导入、引用、参数、双后端图编译及 C 工程生成。素材为脚本确定性合成的 48 kHz/16-bit/双声道信号；WAV 导出为 PCM16，数值对照需计入截断量化。它们不是语音录音或实测声学响应。
