# 端口声明：逻辑类型和物理布局

参考 [ADR-0029](../../ADR/0029-port-logical-types.md)。

组件作者首先保证实际输出和消费的物理 ABI，再声明需要在图上看到的数学类型。

| 实际数据 | 物理布局 | 逻辑声明 | 交付 |
| --- | --- | --- | --- |
| 普通立体声 | f32, 2ch×24 帧 | 不声明 | 采样流 |
| 单个复数参考振荡器 | f32, 2ch×24 帧 | logical_type: complex<f32>, semantic: scalar, shape: [] | 24 个复数采样 |
| 两个复数参考 | f32, 4ch×24 帧 | logical_type: complex<f32>, semantic: vector, shape: [2] | 每帧 2 个复数 |
| 单个复数基带 | BULK f32, 1×2 word | logical_type: complex<f32>, semantic: scalar, shape: [] | 整个包一个复数 |
| 复数矩阵 | BULK f32, 1×12 word | logical_type: complex<f32>, semantic: matrix, shape: [2,3] | 整包六个复数 |
| 当前转速 | BULK f32, 1 word | semantic: scalar, shape: [], unit: rpm, timing: latest | 最新一个数值 |

audio 的 shape 不含时间轴，帧数和采样率仍有实际意义。
BULK 的 shape 描述整个载荷，不能将 block_size 强行解释成音频帧数。
shape 支持现有正整数和参数乘积表达式。

complex<f32> 的实际数值为成对的 Re、Im，以逻辑元素顺序连续存储；
矩阵行优先。禁止依据 channels 或 word 数猜测复数。例如
两个普通实数通道与一个复数元素有相同的物理容量，但意义不同。
编译器验证逻辑声明容量，且连接两端声明时核对逻辑契约；旧未声明端口
仍遵守原有物理签名。若需要将复数变为实部、虚部、幅度或相位，
必须使用有对应数学行为的组件，不是改一下端口声明就完成转换。

首阶段不新增 ABI 或更改运行时算法。复数 BULK 在内部图照旧传输；
复数外部最新状态端口的初始化、独立模型 API 与热写另行扩展。

实时录波首阶段仍限普通实数采样流，显式复数端口不作为实时录波目标；可以在单步调试中查看 Re/Im，离线观测在同次请求记录中冻结逻辑声明，回看前核对原生头的计划身份、轨道和物理尺寸。旧录波原始 JSONL 未保存逻辑声明时继续按物理格式回看。
