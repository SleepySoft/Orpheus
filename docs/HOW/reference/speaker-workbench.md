# 04 扬声器工作台：从通道校验到传递函数

先检查左右和延时，再按频段检查分频，最后看限幅是否真的动作。测量用另一个线性、近似时不变的被测链路，不能把压缩器的动态增益解释成固定频响。

[04 示例目录](../../../examples/04_speaker_management/README.md) 仍只有一个默认入口。A、B、C、D 是四个独立实验，不是已串接的扬声器产品。工程版本仍为 0.1.0；不改 ABI v7、工程格式和已有图。B 生成普通 `iir_bank`、`channel_router` 等节点；C 需要包含 `orpheus.builtin.linked_dynamics` 的组件库，升级后重新构建组件及目标工程。D 的分析在宿主离线运行，使用现有 NumPy。

## 打开或复现

在仓库根激活项目开发环境，使用未占用的目标目录。第一组命令把配方连同本地资源放进工作区；刷新编辑器工程列表即可查看。D 仅在满足同步输入条件时才启动采集。

```powershell
python scripts/materialize_example_recipe.py 04_speaker_management/recipe_crossover_lr4.yaml workspace/learn_04b
python scripts/materialize_example_recipe.py 04_speaker_management/recipe_linked_dynamics.yaml workspace/learn_04c
python scripts/materialize_example_recipe.py 04_speaker_management/recipe_measurement.yaml workspace/learn_04d
```

不接声卡也能对照动态库和独立生成的图。下列命令检查两条路径的 WAV 字节和探针记录，输出保存在 `build/example-runs/04_speaker_management-<配方名>/`（配方名不含扩展名），不要把它当成编辑器的 `outputs/` 目录。

```powershell
python scripts/run_example.py 04_speaker_management --blocks 750
python scripts/run_example.py 04_speaker_management/recipe_crossover_lr4.yaml --blocks 32
python scripts/run_example.py 04_speaker_management/recipe_linked_dynamics.yaml --blocks 750
```

### 04A　先排除接线问题

默认 `project.yaml` 仍是 2→4 前后声组矩阵。48 kHz，128 帧一块；从 0 开始数，`result.wav` 里的前组冲激在 128、256 帧，后组在 176、304 帧，幅度约为对应前组的一半。这里的 48 帧用于对齐，不是分频，也不是 C 的前视延迟。

### 04B　PEQ 与 LR4 两分频

[配方](../../../examples/04_speaker_management/recipe_crossover_lr4.yaml) 从半幅双声道冲激开始，共用 1 kHz、Q=1、−3 dB 的峰谷均衡。路由复制为 0、1、0、1；四阶 Linkwitz–Riley 的每支由两节二阶滤波串联。`crossover_lr4.wav` 按低左、低右、高左、高右排列。把同侧两支的**复数频响**相加，再取幅度；不能加 dB 或忽略相位。

- 在 2 kHz，低、高相位应一致，各自相对均衡后信号约 −6.02 dB。相对原始输入则各约 −6.94 dB，复数和约 −0.92 dB，差异来自前级均衡。
- 在 1 kHz，复数和相对原输入约 −3 dB。用实测 PCM16 冲激时，先对齐左右起点，再除以输入幅度 0.5；验收允许 0.1 dB 量化偏差。幅度平坦不代表相位为零，也不代表实际扬声器声学相加平坦。

从参数设计一个新工程：

```powershell
python -m orpheus_core.speaker_design --sample-rate 48000 --crossover 2000 --peak 1000,1,-3 --output workspace/my_lr4/project.yaml
```

默认信号是 5 秒对数扫频。`--markers` 仅用于已有 04 标记素材的 48 kHz 目录。可重复指定 `--peak 频率,Q,dB`，以及 `--low-shelf 300,2`、`--high-shelf 8000,-1`。采样率为 8–192 kHz 的整数 Hz，频率须低于 Nyquist，峰谷 Q 为 0.1–20，每节 ±24 dB，均衡合计不超过 16 节。设计器还校验单精度系数的稳定性。修改采样率或频点时，重新生成整组参数并重新准备；不要只改 YAML 采样率或在线逐节切换。多级提升可能让 PCM16 导出削波，须预留余量。

### 04C　联动压缩、侧链与前视样本峰值

[配方](../../../examples/04_speaker_management/recipe_linked_dynamics.yaml) 截取音乐前两秒。用双路逐帧较大的绝对值控制同一个增益。压缩阈值 −18 dBFS、4:1、启动 5 ms、释放 100 ms；演示把限幅上限另设为 −18 dBFS（组件默认 −1），确保能观察到限幅，峰值释放 50 ms。检查 `linked_dynamics.wav` 与 `result.json`：

1. 启动 48 帧静音，随后时间对齐的左右比例应保持。输出峰值应达到但不超过设定值（计入 PCM16 量化）。看 `peak_reduction_db` 确认限幅实际参与；`gain_reduction_db` 已含限幅。两个值是各自的块内最大衰减，不可相加或相减来还原压缩曲线。
2. 单测压缩时可把上限恢复到 −1 dBFS 并重新准备。恒定 −6 dBFS 输入的稳态目标为 −18 + (−6 + 18)/4 = −15 dBFS。仅限幅从启动设置 `ratio=1`。
3. 需要话筒压低音乐时，启用 `external_key`，先交付 `key` 再交付 `in`，保持 epoch、frame_index、frame_count、valid_frames 一致。侧链每块最多 2048 帧。限幅始终看压缩后的主路；一个实例只管一组，更多组用多个实例。详见[组件约定](../../../components/orpheus/builtin/linked_dynamics/README.md)。

固定前视 48 帧（48 kHz 为 1 ms）。上述 750 块只验证片段，不自动补尾。完整导出需在真实输入后再送至少 48 帧零，外部侧链也须同步；本配方 1,152,000 帧，完整运行改用 `--blocks 9001`，`wav_in` 在末尾补零。若按 128 帧补一整块，保留其中前 48 帧、裁掉其余 80 帧。并行路径合流前要补齐延迟。此处限制的是数字采样点，不是重建真峰值、功放电压或扬声器温度、位移保护。

### 04D　同钟采集与离线 H1 分析

先跑不接声卡的合成自检。下列命令要求新文件名：

```powershell
python examples/04_speaker_management/measurement/make_fixture.py capture.wav
python scripts/measure_transfer.py capture.wav --synchronous --expected-frames 48000 --output transfer.json
```

合成关系 Y[n] = 0.5 X[n−37]。延迟应为 +37 帧（约 0.771 ms），幅度 −6.0206 dB、相干度约 1，脉冲响应主峰在 37 帧、幅值 0.5。先看 `valid`、`reason`、`valid_bins` 与逐点 `bin_reason`；无效不是零增益。只有全频有效才提供循环脉冲响应。

[采集图](../../../examples/04_speaker_management/recipe_measurement.yaml) 仅在 Windows 用同一输入设备的两路分别接参考和被测，不含激励或播放。`wav_out` 在内存缓存，正常停止后才写 PCM16，可能覆盖同名文件；只用于短录。`--synchronous` 由采集者确认同钟且连续无丢块，不是自动校时或自动验证。硬件接法、有效性门槛与相位约定见[操作手册](../../../examples/04_speaker_management/measurement/README.md)。

## 回归范围

在已按仓库说明完成构建的环境中运行。Windows 接口测试会链接主构建目录中的运行库和桥接库；两者须与测试工程同为 Release，避免 MSVC 的 Debug / Release 运行库混链。示例运行器只在首、中、末块读取标量探针，检查整段峰值请读取 WAV。

```powershell
python -m pytest -q orpheus_core/tests/test_speaker_design.py orpheus_core/tests/test_linked_dynamics_interfaces.py orpheus_core/tests/test_measure_transfer.py
python -m pytest -q orpheus_core/tests/test_example_series.py -k "self_contained or (04_speaker_management and (project or crossover_lr4 or linked_dynamics))"
```

第一组检查参数设计、动态处理接口、异常输入和合成测量；第二组重验完整目录导入/图编译/生成，实际运行 04A/B/C 并做独立数值断言。D 的设备图只做软件构建检查。离线通过不代表声卡连续性、嵌入式时限、硬件保护或实际声学性能已达标。
