# StereoClarity Pro：自然清晰度与空间

从工程树打开模型或环境。双击环境里的模型盒子可查看内部处理链。工具栏「活动环境」决定运行与完整工程生成的目标，切换编辑页不会改变它。

## WHY

原版已具有一定空间感，但提升清晰度不等于提升所有高频。Pro 的目标是减少低中频掩蔽、让中央人声比较清晰、避免低频声像飘散、只增强有助于空间感的侧声道细节，并尽量保护原动态。

## WHAT

48 kHz，双声道，每拍 128 帧。仅使用 Orpheus 既有通用组件，不新增 DSP 代码。

三个同拍候选通路，共用输入余量（默认 -4 dB）和最后的双声道联动峰值保护。compare=1 为原始声（仍共享余量及保护），2 为原 16 号模型增强，3 为 Pro（默认）；20 ms 淡变，默认从原 16 号增强起步以保持基准一致。

Pro 路径：

| 调音参数 | 默认 | 用途 |
|---|---:|---|
| mud_db | -2.2 dB | 280 Hz、Q=0.8，减少混浊与掩蔽 |
| air_db | +1.2 dB | 7.5 kHz 一阶高频调节，增加空气感 |
| presence_db | +1.6 dB | 仅中声道，2.3 kHz、Q=0.85，提高存在感 |
| bass_width_db | -5 dB | 仅侧声道，160 Hz，稳定低频声像 |
| side_body_db | -0.8 dB | 仅侧声道，450 Hz、Q=0.9 |
| detail_width_db | +1.8 dB | 仅侧声道，2.2 kHz 高频空间细节 |
| pro_trim_db | 0 dB | Pro 音量微调，用于同响度试听 |

M=(L+R)/2，S=(L-R)/2；L=M+S，R=M-S。共同 EQ 后将中、侧分开处理再同拍合并，中央和侧声道不会互相串入。保护器 ratio=1，48 样本前瞻，-1.5 dBFS 样本峰值上限；它并非过采样真峰值限幅器。听感提升不以响度增大为目标。

## HOW

编辑器打开 workspace/StereoClarityPro。device_in 选择独立系统回采播放端点，device_out 选择另一个耳机播放端点；不能将湿声输出回采为输入。先以舒适的小音量播放。展开 core 或参数总览，选择 compare；Pro 调音参数可尝试在线调整，以真实运行时回执为准。设备在运行前配置。

recipe_offline.yaml 使用 48 kHz 双通道 PCM WAV；示例资产为脉冲测试文件，不代表音乐试听。16_stereo_clarity 不改动。Pro 并非 HRTF 空间渲染。

## 已验证（2026-12-23）

- 实时图、离线图、工作区图均通过六阶段 validate，无警告/错误。
- 本机 native 动态宿主输入同一 6 秒合成音乐 (288000 帧)，三路输出帧数一致，无 PCM16 饱和。模式 2 与独立 16 号实际输出逐样本完全一致（最大差 0 LSB）。Pro 峰值 -16.653 dBFS，RMS -29.012 dBFS；原增强 RMS -28.885 dBFS。试听补偿约 +0.126 dB（这一段素材的 RMS 匹配，不是通用 LUFS）。
- Pro 2 秒近满幅多音压力测试，输入余量设置 0 dB：峰值 -1.501 dBFS，零饱和。
- 结果目录 build/stereo-clarity-pro-final-20261223，metrics.json、original/outputs/render.wav、pro_level_matched.wav。
- 证据只说明数字图编译/执行、旧版回归及采样峰值保护。未使用真实设备、耳机频响/声学测量或主观双盲试听；没有将该候选称为听感最优。

## 生成独立 Windows Qt 应用

应用模板选择 win.qt.audio_processor，调音文件选择同目录 application_profiles.json。该文件的 Natural/Presence 两组仅修改同一真实 Data ID（core/pro_presence.gain_db：1.6 dB / 5.0 dB），用于展示同一模型切换多组调音。不另生成算法、图或不同 EXE；默认 Direct 直通与 Model defaults 两项由程序提供。5 dB 方案是验收/试听参考，并非经过听感验证的最终调音。

编辑器入口：构建与运行 → 应用模板 → Windows Audio Processor (Qt)。或使用项目根目录下的 app-export 和 app-build 命令（见 docs/HOW/reference/application-templates.md）。用户可自行提供多个兼容调音包。输出的发布目录可以独立运行；实际声卡选择在 Apply 时生效，loopback 不能选择同一个输入和输出播放端点。
