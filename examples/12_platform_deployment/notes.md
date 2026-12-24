# 同图部署与设备调音

同一增益图通过 alters 选择 PC 声卡或 DSP embed 边界。
1. Win 目标选择采集/播放设备，先以 -6 dB 验证音频。
2. generate --target dsp 生成图静态库与平台适配骨架；提交采集块后推进 Task，读取有效输出。
3. python scripts/run_example_host.py --deployment 用模拟宿主验证参数写入、BULK 系数提交、输出与 RMS 读回。
对照 SPORT 扩展的 slot、时钟域和触发组，接入真实 DMA 前先检查生成代码。
平台骨架和访问桥需要实际宿主/设备适配，不代表已经上板。缺输入必须报错，不能填零冒充采集成功。
