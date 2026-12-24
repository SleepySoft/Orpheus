# 04D · 用同一时钟测量双通道传递函数

目标是回答“被测链路相对参考多晚、放大多少、哪些频率可信”。第 1 路为参考 X，第 2 路为被测 Y。图负责把两路**一同录进一个 WAV**，停止录制后在宿主计算 H1、相位、幅值平方相干度和脉冲响应。不是实时频谱观察器，也不要求在音频回调中运行 Python。

## 先做无硬件自检

从仓库根目录运行，使用项目已有的 NumPy。示例不会访问声卡，也不覆盖已有 WAV 或 JSON；重跑时请换新文件名。

```powershell
python examples/04_speaker_management/measurement/make_fixture.py capture.wav
python scripts/measure_transfer.py capture.wav --synchronous --expected-frames 48000 --output transfer.json
```

这里的 `--synchronous` 是采集者对**同一采样时钟、同期连续采集、无丢块**的确认。合成器本身保证了这些条件。普通 WAV 的交错排列并不能证明录制连续，软件无法从文件头发现所有等长替换、插零或两台设备之间的时钟漂移。若知道应录总帧数，请用独立来源的 `--expected-frames` 核验；有丢块或不同钟时不要确认，应重新采集。

合成录音为 48 kHz、1 秒、双声道 PCM16。Y[n] = 0.5 X[n−37]，前 37 帧补零。预期：

- `valid=true`，`delay_samples=37`，`delay_ms≈0.77083`。
- 默认 2048 点 FFT，1025 个频点的 `magnitude_db≈−6.0206`、`coherence≈1`。例如第 64 个下标为 1500 Hz，原相位约 −56.25°，去掉延迟后约 0°。
- `impulse_response[37]≈0.5`，其它位置近零。

## 改用实际录音

已有同步录音可以直接进入分析步骤。若使用 Windows 声卡，先把配方复制到一个新工程：

```powershell
python scripts/materialize_example_recipe.py 04_speaker_management/recipe_measurement.yaml workspace/measure04d
```

1. 在 Orpheus 中打开 `measure04d`。把同一台设备的物理输入 1 接参考，输入 2 接被测输出。选择实际双路且无下混、无自动增益或降噪的线路输入，确认设备和工程都是 48 kHz。只用一个 `device_in`，不要拼接两台声卡。图中没有信号发生器或播放回路，需另供适当电平的宽带、非重复激励。
2. 先确认输出文件名不会覆盖旧录音，再短时采集（例如 5 秒）。**正常停止并等宿主完成收尾**。`wav_out` 在内存中缓存，销毁时才写入相对宿主工作目录的 `outputs/measurement.wav`，会覆盖同名文件。建议指定新的绝对路径。此终点声明 `realtime_safe: false`，不适合持续录音；64 MiB 缓冲合计 16,777,216 个浮点样本，双路 48 kHz 理论上限约 174.76 秒。超限、强制终止、削波、设备错误、丢块或写盘失败均需重测。输出为钳位并量化后的 PCM16，不能用于推断高于该记录精度的噪声或失真。
3. 在仓库根目录分析实际保存的文件。以下示例假设宿主工作目录就是该工程，路径不同时请替换：

```powershell
python scripts/measure_transfer.py workspace/measure04d/outputs/measurement.wav --synchronous --output measured.json
```

CLI 从 WAV 文件头读取记录采样率，不推断硬件真实振荡器频率，也不执行重采样。支持单个交错 RIFF WAV（2–64 声道，PCM16/24/32 或 IEEE 浮点 32 位）。`--reference 1 --measured 2` 的声道编号从 1 开始，必须不同。没有 `--output` 时 JSON 直接写到标准输出；退出码 0 为有可用结果，1 为测量无效，2 为用法或文件访问错误。配方测试只编译两种图、生成代码，不启动硬件。

## 数值约定和拒绝条件

- 两遍分块读取，内存随窗长和文件声道数变化，不缓存整段音频。默认 `--fft-size 2048`，允许 128–65536 的 2 次幂。第一遍按窗去均值，补零后做线性互相关，以重叠段能量归一化；按绝对峰值估计整数延迟，正值表示 Y 晚于 X。仅接受 `|delay_samples| < --max-delay`，默认上界为半窗；边界不可信，可增大窗长再测。
- 绝对相关峰低于 0.2、距主峰超过 2 帧的次峰达到主峰的 99%、前半或后半录音的估计与整段相差超过 1 帧等情况均会拒绝。单音、重复短序列、强混响或深度滤波可能无法定时；这里估计的是相关主峰，不是首达声、分数延时或逐频群延时。
- 第二遍按整数延迟对齐后，至少需要 8 个完整、互不重叠的周期 Hann 窗。每窗累积互谱和两路自谱，**先平均再相除**。用 `H_aligned = Σconj(X)Y / Σ|X|²`，再乘 `exp(−j2π k delay_samples/N)` 恢复录音中的传播相位。`tail_frames` 是对齐后未满一窗、未参与平均的帧数。[互谱方向与定义](https://docs.scipy.org/doc/scipy/reference/generated/scipy.signal.csd.html)和[幅值平方相干度](https://docs.scipy.org/doc/scipy/reference/generated/scipy.signal.coherence.html)可对照 SciPy 文档，不依赖 SciPy 软件包。
- `frequency_hz` 包含直流和 Nyquist。`magnitude_db` 是 20 log10 |H|，单位为相对输入的 dB，不是 dBFS 或声压级。`phase_deg` 为保留时延的包裹相位，`aligned_phase_deg` 去掉整数延时。相干度 `coherence = |Σconj(X)Y|² / (Σ|X|² Σ|Y|²)` 无量纲；单窗不能作为可信度证明。
- `reference_power_fs2` 为单边每频点平均功率（FS²，不是每 Hz），按 N × Σ窗² 归一化，仅内部频点翻倍。两路均须超过 1e−10 FS²，且参考至少 4 窗超过该值。功率不足时对应相干度也为空；相干度低于 0.8 时保留相干度供诊断，但不显示该频点的增益和相位。门槛是本工具的保守策略，不是计量认证限值。
- `valid=true` 表示定时通过且至少一个频点可靠，不等于全频通过。查看 `valid_bins` 和逐点的 `bin_reason`。全频有效时才对 H 做实数逆变换，`impulse_response` 是 N 点**循环**脉冲响应，幅度为线性比；负延迟 −D 的峰会落在 N−D，不是晚到回声。缺频点则该数组为 `null` 且 `impulse_reason=incomplete_spectrum`，绝不把未激励频带补成零。
- 全局无效时读取 `reason`；例如 `synchronization_not_confirmed`（未确认同步）、`frame_count_mismatch`（总帧数不符）、`weak_reference`（参考不足）、`weak_correlation`（相关性不足）、`ambiguous_delay`（延迟多解）。无效的延迟、幅相和脉冲值为 JSON `null`，不是 0 或 NaN。只用于线性、近似时不变系统的相对测量，不替代校准仪器或 THD+N 测试。
