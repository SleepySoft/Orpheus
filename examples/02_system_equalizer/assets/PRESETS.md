# EQ 预设与更新

系数由构建脚本的 RBJ peaking 公式生成，采样率 48 kHz，a0 归一化。

低频收敛：120 Hz/Q=.707/-3 dB，1200 Hz/Q=1/-1 dB，5000 Hz/Q=.8/+1 dB。均衡模块另有 -12 dB 输入净空，下表不包含净空。

| Hz | EQ 响应 / dB |
|---:|---:|
| 60 | -1.415 |
| 120 | -3.009 |
| 500 | -0.536 |
| 1200 | -0.975 |
| 5000 | 0.940 |
| 10000 | 0.310 |

- presets.json 是三段紧凑 CSV 的来源；更换普通初值后重新准备。
- iir_bank 活动 shared/coefs 为固定 80 个 f32（16×5），未使用节补单位节；per_channel 为通道×80。
- biquad_bank 的 bq0.coefs / bq1.coefs 各 5 项；先读回，再整组写入并在块边界提交。
- fir_bank 的 shared、per_channel、banked 槽互斥，数量分别为 taps、channels×taps、filters×taps。filter_indices_i32 为 channels 项。
- GUI 中使用数组参数编辑器的活动资源；改变级数、抽头、模式、尺寸需重新准备。只试用这里提供的稳定预设，并保留净空。
