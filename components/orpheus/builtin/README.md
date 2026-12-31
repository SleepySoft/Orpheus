# Orpheus 内置组件总览与索引

第一次看图，先找**谁供拍、谁供数、谁处理**。组件库的分类说明用途；时钟树说明当前实例的职责；调试工作台说明当前工程能从哪个输入开始调试。这三件事不能从组件名字互相推断。

[怎么选源](#怎么选源) · [怎么判断能不能调试](#怎么判断能不能调试) · [完整组件索引](#完整组件索引)

## 怎么选源

| 组件库分组 | 组件与区别 | 调试方式 |
| --- | --- | --- |
| 节拍与触发 | [纯任务驱动源](task_source/README.md)只发触发，不供 PCM；可作驱动根，也可在子图里公开为 Task 入口。[固定分频](trigger_divider/README.md)按输入次数和相位放行，[分频选拍](trigger_selector/README.md)按 0/1 拍型放行。后两者和计数、单发、定时等组件在 Task 内工作，不会创建新 Task。 | 纯任务源可由原图单步；合成宿主回放还可向符合契约的图输入供数。Task 内的触发组件看实际调用和放行记录。 |
| 测试信号 | [正弦](signal_gen/README.md)适合定频基准，[扫频](sweep_gen/README.md)用于响应测量，[常量](constant_source/README.md)用于固定电平甚至真正的零值。[宿主正弦](host_tone/README.md)可用外部块，无外部块时用内部正弦；它不自己当时钟根。 | 确定性软件源可原图单步；宿主正弦的可用方式取决于实际接线和供数。 |
| 文件回放 | [WAV](wav_in/README.md)读 PCM 文件；[MP3](mp3_in/README.md)先解码，按图采样率的 PCM 帧计拍，不按压缩帧计拍。 | 用工程目录内的真实素材、看下一块起始帧。WAV 原图调试保留末块补零，MP3 跳过不满整块的尾部。**生成宿主释放子 Task 时，两者均不靠补零尾块放行。** |
| 宿主数据入口 | [缓冲驱动源](buffer_source/README.md)接受宿主的一整块，自己可作为根；[宿主音频接口](host_audio/README.md)按读写模式交接已有端口，不是独立时钟。 | 缓冲源的原图调试明确使用合成注入；宿主音频接口可在符合条件的图上做合成宿主回放；原图模式仅允许隔离的只读末端，不直接采集外部宿主数据。没有外部数据时不声称复现真实采集。 |
| 硬件音频入口 | [Windows 声卡](device_in/README.md)由设备回调交付；[嵌入式输入](embed_in/README.md)由平台提交整块 PCM；[SPORT/TDM](sport_tdm_in/README.md)还绑定 DMA 资源、触发组和帧号。 | Windows 设备调试适用于默认声卡，不暂停设备回调。[嵌入式与 SPORT 生成宿主](../../../docs/HOW/09-observation.md#怎样选择和调试源)支持适配器录制和离线逐块回放，不是网页板端单步，也不代表物理硬件已验收。 |

- **根和公开入口不是一回事。** 源标记 `clock_source` 表示组件有作根的能力，实际根由当前图的时序结果确定。直接释放子 Task 还要满足固定整块、时基、帧长、数据就绪和宿主适配约束；见[时钟树和释放](../../../docs/HOW/reference/task-trigger-routing.md)。当前只有子图中显式公开的 `task_source` 能成为这种子 Task 入口。
- **源、数据和控制不混接。** `audio` 是音频块，`bulk` 是成块计算数据，`trigger` 仅传触发。数组与音频维度相同不代表能直接连；控制值更新、本拍提交和下一步执行分别看各组件说明。
- **同一 Task 内的选拍 ≠ 跨 Task 释放。** 例如 [选拍重分块](audio_reblock/README.md)需要先存下音频，再挑合适的拍读出；不能只用时钟树分频替代它。文件输出、声卡输出、探针和声明项也不是根。

## 怎么判断能不能调试

索引的“调试候选”指**当前实现中的逐节点准入**，不是一个组件必然能单独打开、也不是该工程一定能启动。

| 表中标记 | 实际含义 |
| --- | --- |
| 原图 | 可参与受支持的原图软件调试；源还要满足实际输入和配置。文件不得越过工程目录，写文件等副作用可能在调试中被屏蔽。 |
| 宿主 | 可参与受支持的合成宿主回放路径；不等于已有外部录波。 |
| 设备/合成 | 可参与带设备输入形状的 Windows 调试路径（真实默认设备或受控合成回调），不意味着该组件能直接采集。 |
| 生成回放 | 由生成工程的平台适配器录制、再离线逐块回放；不是浏览器调试宿主。 |
| 展开后检查 / 声明项 / 未列入 | 复合组件要检查实际展开节点；声明项无算法单步；未列入不等于不能正常运行或观测。 |

普通编辑器单步需通过整图检查：已保存、固定整块、单入口、单 Task（8–192 kHz、块长 1–4096 帧），且设备、端口和宿主适配都匹配。空间处理研究模型 的串行兼容调试不代表支持跨 Task 排队单步。**单组件调试**还要求可隔离的本机内置节点、有合适的单进单出 f32 接口等；例如 `channel_selector`、`iir_bank`、`null_sink` 的默认接口不满足单组件夹具形状。详见[调试工作台用户指南](../../../docs/HOW/audio-debugging-user-guide.md)与[观测和回放边界](../../../docs/HOW/09-observation.md)。

## 完整组件索引

短 ID 要加 `orpheus.builtin.` 前缀才是稳定组件 ID。点第一列打开各组件的 README，查看端口、参数、接线和边界。“根/释放根”只表示相应能力和适配路径存在，不表示当前实例已成为根；“—”表示不声明时钟源，不代表没有驱动输出。需要新增或重分组时，运行：

```text
python scripts/update_builtin_component_index.py --write
python scripts/update_builtin_component_index.py
```

<!-- BEGIN GENERATED BUILTIN CATALOG -->

当前 **142 个内置组件**：69 个常用、72 个高级、1 个隐藏兼容项。
可见与可新建还取决于目标平台；此页不包含项目定制组件与归档实现。

### 节拍与触发（6）

| 组件 README | 短 ID | 用途 | 时钟 | 调试候选 | 展示 / 平台 |
| --- | --- | --- | --- | --- | --- |
| [纯任务驱动源](task_source/README.md) | `task_source` | 宿主推进一次就真实交付一次out(1)，只有触发、没有PCM缓冲 | 根/释放根；可公开 Task | 原图、宿主 | 常用 / 无平台限制 |
| [定时器](timer/README.md) | `timer` | start 触发时装入 duration 并开始倒计时，tick 每收到一次触发推进一个时间步， 剩余步数归零时在 out 发一次触发并停止 | — | 未列入 | 常用 / 无平台限制 |
| [分频选拍器](trigger_selector/README.md) | `trigger_selector` | 按实际收到的触发循环读取拍型，从左至右，1放行、0跳过 | — | 原图 | 常用 / 无平台限制 |
| [触发计数器](trigger_counter/README.md) | `trigger_counter` | 每个 tick 计数加一，达到 target 时在 out 发一次触发 | — | 未列入 | 常用 / 无平台限制 |
| [单发延时](one_shot/README.md) | `one_shot` | start 触发后延时 delay 个 tick 在 out 发一次触发；delay=0 时同拍即发 | — | 未列入 | 常用 / 无平台限制 |
| [触发分频器](trigger_divider/README.md) | `trigger_divider` | 对实际收到的触发逐次计数，仅在计数相位匹配时同步交付out | — | 原图 | 常用 / 无平台限制 |

### 测试信号（4）

| 组件 README | 短 ID | 用途 | 时钟 | 调试候选 | 展示 / 平台 |
| --- | --- | --- | --- | --- | --- |
| [正弦信号源](signal_gen/README.md) | `signal_gen` | 按频率、幅度、采样率和时长产生多通道正弦音频；不是任意波形发生器，需要扫频时使用sweep_gen | 根/释放根 | 原图 | 常用 / 无平台限制 |
| [宿主音频正弦源](host_tone/README.md) | `host_tone` | host_audio 的离线替代源：同一 Task tick 驱动下按频率/幅度/偏置交付多通道正弦， 端口签名与 host_audio 完全一致，经 alter 组顶替宿主输入 | — | 原图、宿主 | 常用 / win |
| [扫频信号源](sweep_gen/README.md) | `sweep_gen` | 产生线性或对数扫频正弦音频，报告进度和当前频率；起止频率、时长、幅度和采样率可配置 | 根/释放根 | 原图 | 常用 / 无平台限制 |
| [常量信号源](constant_source/README.md) | `constant_source` | 按 Task 节拍交付可调的浮点常量，显式驱动本出口连接的下游 | 根/释放根 | 原图 | 常用 / 无平台限制 |

### 文件回放（2）

| 组件 README | 短 ID | 用途 | 时钟 | 调试候选 | 展示 / 平台 |
| --- | --- | --- | --- | --- | --- |
| [WAV 文件输入](wav_in/README.md) | `wav_in` | 离线WAV文件音频源，准备阶段读入文件后逐块输出；配置文件路径和通道数 | 根/释放根 | 原图 | 常用 / 无平台限制 |
| [MP3 文件输入](mp3_in/README.md) | `mp3_in` | 准备期解码并转换为图采样率/通道数，随后按真实调用输出与尾部补零；不在process读文件或解码 | 根/释放根 | 原图 | 高级 / 无平台限制 |

### 宿主数据入口（2）

| 组件 README | 短 ID | 用途 | 时钟 | 调试候选 | 展示 / 平台 |
| --- | --- | --- | --- | --- | --- |
| [宿主音频缓冲接口](host_audio/README.md) | `host_audio` | mode=0的in端口无上游时由宿主交付完整块并置ready，有上游时从该输入读取； 同一输入禁止宿主和上游同时供数 | — | 原图、宿主 | 高级 / 无平台限制 |
| [音频缓冲驱动源](buffer_source/README.md) | `buffer_source` | Buffer＋触发入口：宿主写入完整交错f32的samples并设置ready，再推进该源入口 | 根/释放根 | 原图 | 高级 / 无平台限制 |

### 硬件音频入口（3）

| 组件 README | 短 ID | 用途 | 时钟 | 调试候选 | 展示 / 平台 |
| --- | --- | --- | --- | --- | --- |
| [声卡音频输入](device_in/README.md) | `device_in` | PC宿主在推进前将真实采集块填入out缓冲；组件不做设备IO，校验后真实交付out(1) | 根/释放根 | 设备/合成 | 常用 / win |
| [SPORT/TDM 输入](sport_tdm_in/README.md) | `sport_tdm_in` | SPORT/TDM DMA slot 到图内交错 f32 的输入边界；物理 slot 映射和格式由工程顶层 sport_bindings 配置 | 根/释放根 | 生成回放 | 高级 / adsp21593 |
| [嵌入式音频输入](embed_in/README.md) | `embed_in` | 嵌入式平台完整块入口；宿主通过out的samples绑定提交交错f32并置ready， 再推进所属Task | 根/释放根 | 生成回放 | 高级 / dsp |

### 输入与输出（5）

| 组件 README | 短 ID | 用途 | 时钟 | 调试候选 | 展示 / 平台 |
| --- | --- | --- | --- | --- | --- |
| [WAV 文件输出](wav_out/README.md) | `wav_out` | 离线WAV终点，in到达仅缓存音频，不续调；宿主收尾调用destroy时落盘 | — | 原图 | 常用 / 无平台限制 |
| [声卡音频输出](device_out/README.md) | `device_out` | in为唯一驱动入口，校验本次真实交付；PC宿主在链返回后读取该输入缓冲交给播放设备 | — | 设备/合成 | 常用 / win |
| [确定性白噪声源](white_noise/README.md) | `white_noise` | 显式触发生成多通道均匀伪随机白噪声；固定种子可重复实验，通道使用独立随机流 | — | 未列入 | 常用 / 无平台限制 |
| [音频丢弃端](null_sink/README.md) | `null_sink` | 接收音频输入并丢弃，用于终止不需要的支路（如侧链电平检测） | — | 原图、宿主、设备/合成 | 常用 / 无平台限制 |
| [嵌入式音频输出](embed_out/README.md) | `embed_out` | 嵌入式平台完整块出口；in为唯一驱动入口，每次真实到达复制到samples并置valid | — | 未列入 | 高级 / dsp |

### 路由与混音（11）

| 组件 README | 短 ID | 用途 | 时钟 | 调试候选 | 展示 / 平台 |
| --- | --- | --- | --- | --- | --- |
| [通道索引路由](channel_router/README.md) | `channel_router` | 按0起点索引映射输入通道，负值或越界置正零；空CSV为顺序映射，非空必须恰好为输出通道数个int32 | — | 原图、宿主、设备/合成 | 常用 / 无平台限制 |
| [音频通道拆分](deinterleave/README.md) | `deinterleave` | 将一路 N 通道交错信号拆分为 N 路单声道输出（out0..outN-1），输出引脚数量随通道数变化 | — | 原图 | 常用 / 无平台限制 |
| [音频通道合并](interleave/README.md) | `interleave` | 将 N 路单声道输入（in0..inN-1）合并为一路 N 通道交错输出，输入引脚数量随通道数变化；未连接的输入引脚输出静音 | — | 原图 | 常用 / 无平台限制 |
| [双路加权混音](mixer/README.md) | `mixer` | 两路同通道音频分别乘gain0、gain1后相加；任一输入到达即计算并显式交付1号out， 不等待会合或去重 | — | 原图 | 常用 / 无平台限制 |
| [系数矩阵混音](matrix_mul/README.md) | `matrix_mul` | 以行优先BULK系数矩阵乘每帧音频向量，将cols路混为rows路；不内置系数渐变或额外输出增益，也不是任意两个数据矩阵相乘 | — | 原图 | 常用 / 无平台限制 |
| [多路音频选择](n_way_mux/README.md) | `n_way_mux` | 每次输入到达按当前位置选择当前可见候选，立即交付下游，不等待或合并多入口；零斜坡逐位拷贝，选择请求钳到实际输入路数 | — | 原图 | 常用 / 无平台限制 |
| [多路同拍音频切换器](same_tick_mux/README.md) | `same_tick_mux` | 候选音频只存块，提交触发按同一 epoch 和帧位置选路并交付一次 | — | 原图 | 高级 / 无平台限制 |
| [双源通道选择](channel_selector/README.md) | `channel_selector` | 按运行期整数索引从A后接B的逻辑通道空间选路，可选逐通道线性增益 | — | 原图、宿主、设备/合成 | 高级 / 无平台限制 |
| [M/S立体声宽度调整](spatial_enhancer/README.md) | `spatial_enhancer` | 同帧M/S空间增强：侧声展宽、高通清亮和单声混合；三旋钮逐样本平滑， 保留原高通递推与float32运算顺序 | — | 未列入 | 高级 / 无平台限制 |
| [固定索引通道选择](input_select/README.md) | `input_select` | 1起点通道映射，非正值和越界静音；空或短基础映射保留其余顺序通道，覆盖映射的0沿用基础值 | — | 原图 | 高级 / 无平台限制 |
| [静态矩阵路由](output_router/README.md) | `output_router` | 矩阵混音路由，按增益矩阵将输入混音到输出（matrix 为行优先逗号分隔增益，identity=对角直通） | — | 未列入 | 高级 / 无平台限制 |

### 增益与动态（16）

| 组件 README | 短 ID | 用途 | 时钟 | 调试候选 | 展示 / 平台 |
| --- | --- | --- | --- | --- | --- |
| [增益](gain/README.md) | `gain` | 音频增益处理：支持共享dB增益、共享线性目标或逐通道线性系数，并按所选模式平滑；不测量响度，也不自动计算补偿目标 | — | 原图、宿主、设备/合成 | 常用 / 无平台限制 |
| [线性增益](linear_gain/README.md) | `linear_gain` | 逐样本乘以线性增益，计算后在算法当前位置显式交付下游 | — | 原图、宿主、设备/合成 | 常用 / 无平台限制 |
| [左右声道平衡](balance/README.md) | `balance` | 左右平衡增益斜坡（偶数通道=左 奇数通道=右），balance=-1 全左 +1 全右 | — | 未列入 | 常用 / 无平台限制 |
| [静音渐变](mute/README.md) | `mute` | 增益斜坡静音（0=正常 1=静音），平滑过渡消除咔哒声 | — | 原图、宿主、设备/合成 | 常用 / 无平台限制 |
| [通断渐变](switch/README.md) | `switch` | 音频开关，enable&gt;=0.5为开，低于0.5为关；按交错样本推进原指数斜坡 | — | 未列入 | 常用 / 无平台限制 |
| [峰值增益限幅](limiter/README.md) | `limiter` | 共享/逐通道峰值包络，或双参数组的逐通道反馈增益限幅 | — | 原图、宿主、设备/合成 | 常用 / 无平台限制 |
| [饱和限幅](saturation/README.md) | `saturation` | 饱和限幅（limit 上限，soft=0 硬削波 / 1 软饱和曲线） | — | 未列入 | 常用 / 无平台限制 |
| [软削波](soft_clipper/README.md) | `soft_clipper` | tanh 软削波（drive 控制输入增益，小信号近似线性，大信号饱和） | — | 原图、宿主、设备/合成 | 常用 / 无平台限制 |
| [RMS音量均衡](loudness_normalizer/README.md) | `loudness_normalizer` | RMS 节目电平自动均衡（非标准 LUFS）：小声缓慢抬升、大声快速压低，带静音门与增益上下限 | — | 未列入 | 常用 / 无平台限制 |
| [RMS自动增益控制](loudness_gain_control/README.md) | `loudness_gain_control` | 依据线性RMS电平生成目标dB增益，包含检测平滑、静音门、上下限和快压慢抬；音频仅直通，增益需由下游应用 | — | 未列入 | 常用 / 无平台限制 |
| [联动压缩与前视峰值限幅](linked_dynamics/README.md) | `linked_dynamics` | 仅 in 驱动输出 | — | 未列入 | 常用 / 无平台限制 |
| [正弦与周期表调制](sine_mod/README.md) | `sine_mod` | AM按交错样本推进相位，周期表纯乘法按音频帧推进同通道游标； 每次in到达计算后显式交付1号out | — | 原图 | 常用 / 无平台限制 |
| [声道分组增益斜坡](gain_ramper/README.md) | `gain_ramper` | 块级dB请求、显式逐样本递推或帧内幂次包络，通道映射与旁路/静音 | — | 原图 | 高级 / 无平台限制 |
| [指数增益斜坡](exponential_gain/README.md) | `exponential_gain` | 显式目标、每样本乘数和剩余调用块数的指数增益核；不自动将毫秒转换为请求 | — | 原图 | 高级 / 无平台限制 |
| [逐样本增益包络](one_pole_envelope/README.md) | `one_pole_envelope` | 无跨调用状态；显式起始值按每样本(1-alpha)*target+alpha*gain递推，冻结时保持起始值 | — | 原图 | 高级 / 无平台限制 |
| [逐样本变化率限制](noise_slew/README.md) | `noise_slew` | 逐样本变化率限幅；每通道保存上次输出，按rise/fall速率限制本次增量 | — | 未列入 | 高级 / 无平台限制 |

### 滤波与均衡（10）

| 组件 README | 短 ID | 用途 | 时钟 | 调试候选 | 展示 / 平台 |
| --- | --- | --- | --- | --- | --- |
| [二阶滤波器（Biquad）](biquad/README.md) | `biquad` | 单段二阶IIR滤波，支持低通、高通、带通、陷波、峰值及搁架响应；频率、Q和增益确定系数，可选DF1或DF2T结构 | — | 原图、宿主、设备/合成 | 常用 / 无平台限制 |
| [低频音调控制](bass/README.md) | `bass` | 一阶低频搁架音调控制（直通+增益*低通），增益斜坡平滑，gain_db=0 平直 | — | 未列入 | 常用 / 无平台限制 |
| [中频音调控制](midrange/README.md) | `midrange` | 二阶带通搁架音调控制（Direct Form II Transposed + 增益斜坡），gain_db=0 平直 | — | 未列入 | 常用 / 无平台限制 |
| [高频音调控制](treble/README.md) | `treble` | 一阶高频搁架音调控制（直通+增益*高通），增益斜坡平滑，gain_db=0 平直 | — | 未列入 | 常用 / 无平台限制 |
| [FIR 滤波器](fir/README.md) | `fir` | 所有通道使用同一组系数的FIR卷积，保存各通道历史；系数数量决定抽头数，taps只读 | — | 原图、宿主、设备/合成 | 常用 / 无平台限制 |
| [双段二阶滤波器](biquad_bank/README.md) | `biquad_bank` | 两段级联二阶滤波，每段独立设置频率、Q和增益，也可提交五项原始系数；支持DF1或DF2T结构 | — | 原图、宿主、设备/合成 | 高级 / 无平台限制 |
| [级联二阶滤波器组](iir_bank/README.md) | `iir_bank` | 可配置级数的DF2T级联，五项系数顺序为[b0,b1,b2,a1,a2]；与直接型多项式iir不同 | — | 原图、宿主、设备/合成 | 高级 / 无平台限制 |
| [多通道FIR滤波器组](fir_bank/README.md) | `fir_bank` | 共享、逐通道或按索引选择系数集；保留反向累加与异构有效抽头，完成后显式交付下游 | — | 原图、宿主、设备/合成 | 高级 / 无平台限制 |
| [多输入多输出 FIR 矩阵](fir_matrix/README.md) | `fir_matrix` | 将每条输入至输出通路用独立的因果 FIR 建模，并将同一输出的各通路结果相加 | — | 未列入 | 高级 / 无平台限制 |
| [直接型任意阶IIR](iir/README.md) | `iir` | 归一化直接型II转置IIR，保持多项式阶数与状态递推，不转为二阶节级联 | — | 原图、宿主、设备/合成 | 高级 / 无平台限制 |

### 延迟与重采样（5）

| 组件 README | 短 ID | 用途 | 时钟 | 调试候选 | 展示 / 平台 |
| --- | --- | --- | --- | --- | --- |
| [音频延迟与干湿混合](delay/README.md) | `delay` | 以毫秒设置音频延迟，所有通道采用同一延迟量；mix控制干声与延迟声的混合 | — | 原图、宿主、设备/合成 | 常用 / 无平台限制 |
| [独立声道延迟](delay_line/README.md) | `delay_line` | 每通道独立延迟，支持BULK向量或运行期公共整数样本延迟；切换保留历史 | — | 原图、宿主、设备/合成 | 常用 / 无平台限制 |
| [有理倍采样率转换](rational_resample/README.md) | `rational_resample` | L/M多相FIR转换，in每次接收完整input_frames载荷后显式交付1号out； 输出长度为input_frames×up/down，须为正整数，不截断、不等待会合 | — | 原图 | 常用 / 无平台限制 |
| [整数倍降采样](resample/README.md) | `resample` | in按factor分组平均或选点并写入私有存储，写满不调用下游； tick独立读取output_frames帧并交付1号out | — | 原图 | 常用 / 无平台限制 |
| [共享池声道延迟](pool_delay/README.md) | `pool_delay` | 通道按当前延迟前缀和定位共享循环池；变长重解释旧池，不等同于独立通道历史 | — | 原图 | 高级 / 无平台限制 |

### 频域处理（9）

| 组件 README | 短 ID | 用途 | 时钟 | 调试候选 | 展示 / 平台 |
| --- | --- | --- | --- | --- | --- |
| [窗函数](window/README.md) | `window` | 每次交付从系数数组开头逐样本加权；single模式超窗长部分乘1， repeat模式按window_size周期重复 | — | 原图 | 常用 / 无平台限制 |
| [实数FFT](rfft/README.md) | `rfft` | 显式fft_size和batches的实数FFT；in完整载荷驱动一次，全部结果写完后依次交付out(1)、spectrum(2) | — | 原图 | 常用 / 无平台限制 |
| [实数IFFT](ifft/README.md) | `ifft` | 显式fft_size和batches的半复数实数IFFT，含1/N归一化 | — | 原图 | 常用 / 无平台限制 |
| [重叠音频分帧](circular_buffer/README.md) | `circular_buffer` | in每次接收hop_size*num_frames帧新样本，连同历史展开num_frames个frame_size帧窗口， 保存末尾历史后显式交付1号out | — | 原图 | 高级 / 无平台限制 |
| [重叠相加](overlap_add/README.md) | `overlap_add` | in驱动num_frames个完整时域帧，按hop_size重叠累加并保存跨调用尾部， 显式交付1号out的hop_size*num_frames帧 | — | 原图 | 高级 / 无平台限制 |
| [半复数频谱解包](halfcomplex_decode/README.md) | `halfcomplex_decode` | 显式布局桥接，不重复FFT、窗口、缩放或重采样 | — | 原图 | 高级 / 无平台限制 |
| [半复数频谱打包](halfcomplex_encode/README.md) | `halfcomplex_encode` | 显式实频谱布局桥，不执行IFFT、窗函数、缩放或重采样 | — | 原图 | 高级 / 无平台限制 |
| [复数功率与dB能量](complex_power/README.md) | `complex_power` | 对Re/Im交织BULK逐点计算re*re+im*im，保留两次乘法舍入；不融合乘加 | — | 原图 | 高级 / 无平台限制 |
| [复数增益与差值分流](complex_gain_split/README.md) | `complex_gain_split` | 每个复数点先以实数gain分别乘Re/Im得到reverb，再以原Re/Im减去已舍入乘积得到impulse | — | 原图 | 高级 / 无平台限制 |

### 测量与观测（12）

| 组件 README | 短 ID | 用途 | 时钟 | 调试候选 | 展示 / 平台 |
| --- | --- | --- | --- | --- | --- |
| [波形观察](probe_waveform/README.md) | `probe_waveform` | 持续保存第0通道最近1023帧按时间排序的波形，观测后显式交付直通音频；不是文件录制、延迟线或算法反馈存储 | — | 原图、宿主、设备/合成 | 常用 / 无平台限制 |
| [RMS电平表](probe_rms/README.md) | `probe_rms` | 对音频块所有通道的样本合并计算一个线性RMS，经rms读回；不是逐通道电平表 | — | 原图、宿主、设备/合成 | 常用 / 无平台限制 |
| [峰值电平表](probe_peak/README.md) | `probe_peak` | 对音频块所有通道的样本取一个绝对峰值，经peak读回；不是逐通道电平表 | — | 原图、宿主、设备/合成 | 常用 / 无平台限制 |
| [FFT频谱观察](probe_spectrum/README.md) | `probe_spectrum` | 累积第0通道的Hann窗口并读回1023点幅度频谱，观测后显式交付直通音频；仅用于界面观测，不提供频域算法数据端口 | — | 未列入 | 常用 / 无平台限制 |
| [RMS与峰值检测](level_detect/README.md) | `level_detect` | execution_mode=0保持原平滑峰值/RMS包络；execution_mode=1无平滑，按通道从首样本起顺序累加均方， 按通道声明顺序以小于比较归约，输出10log10(最大通道均方+db_epsi… | — | 原图 | 常用 / 无平台限制 |
| [数值数组观察](probe_bulk/README.md) | `probe_bulk` | Observe a contiguous f32 bulk array as a read-only runtime probe; copies on each explicit input delivery … | — | 未列入 | 高级 / 无平台限制 |
| [扫频响应记录](sweep_record/README.md) | `sweep_record` | 按配置时间线将每次真实交付首通道的RMS分箱，音频直通；不产生激励，不是标准传递函数或WAV录制 | — | 未列入 | 常用 / 无平台限制 |
| [音频窗口总能量](frame_energy/README.md) | `frame_energy` | 固定窗口内逐帧按通道声明顺序累加平方，再按帧顺序累加为一个f32 BULK标量 | — | 原图 | 高级 / 无平台限制 |
| [相干矩阵](coherence_matrix/README.md) | `coherence_matrix` | 显式fft_size载荷的逐通道FFT与交叉功率谱EMA；音频直通后交付，相干矩阵与历史在非实时getter中读取 | — | 未列入 | 高级 / 无平台限制 |
| [单端噪声特征检测](noise_detector/README.md) | `noise_detector` | 显式FFT窗口与批次的频谱平坦度、噪声底、同通道突刺与累计削波比；直通后交付，JSON仅在非实时getter中生成 | — | 未列入 | 高级 / 无平台限制 |
| [双端噪声与失真估计](noise_detector_ab/README.md) | `noise_detector_ab` | ref仅供数据，in驱动显式FFT批次的互功率谱与相干估计；逐窗统计噪声占比，直通后交付，JSON仅非实时生成 | — | 未列入 | 高级 / 无平台限制 |
| [NLMS残差分析](noise_detector_nlms/README.md) | `noise_detector_nlms` | ref仅供数据/in驱动NLMS学习线性路径，直通被测信号并报告残差/ERLE；残差含模型失配和未收敛误差，不等同标准THD+N | — | 未列入 | 高级 / 无平台限制 |

### 数学与数组（19）

| 组件 README | 短 ID | 用途 | 时钟 | 调试候选 | 展示 / 平台 |
| --- | --- | --- | --- | --- | --- |
| [音频反相](negate/README.md) | `negate` | 反相：out = -in | — | 原图 | 常用 / 无平台限制 |
| [逐样本平方](square/README.md) | `square` | 逐样本平方 y=x²（功率 / PSD / 相干计算用） | — | 原图、宿主、设备/合成 | 常用 / 无平台限制 |
| [逐样本乘法](sample_product/README.md) | `sample_product` | 两路同shape音频逐样本相乘，不存储包络或控制历史 | — | 原图 | 常用 / 无平台限制 |
| [浮点数组常量](bulk_constant/README.md) | `bulk_constant` | 显式触发后依次交付完整f32数组、首项、末项；三个出口独立编号，悬空不阻断其它出口 | — | 原图 | 常用 / 无平台限制 |
| [数组逐元素运算](bulk_math/README.md) | `bulk_math` | 同形数组逐元素运算，无历史、不广播 | — | 原图 | 常用 / 无平台限制 |
| [标量基础运算](scalar_math/README.md) | `scalar_math` | 单个f32 BULK基础运算：0最小、1最大、2大于、3不等、4选择(a非零取b否则c)、5直通a、 6加、7减、8乘、9除、10绝对值、11常用对数 | — | 原图 | 高级 / 无平台限制 |
| [浮点转32位整数](scalar_to_i32/README.md) | `scalar_to_i32` | 有限且在int32范围内的f32按C截断为i32；无状态，不隐式判真，非法值报错 | — | 原图 | 高级 / 无平台限制 |
| [数组标量缩放](bulk_scale/README.md) | `bulk_scale` | 同shape实数向量乘一个显式标量 | — | 原图 | 高级 / 无平台限制 |
| [数组有序求和](bulk_sum/README.md) | `bulk_sum` | 各通道独立按元素顺序求和，从第一项初始化，每次加法舍入为f32，不重排或补加初始零 | — | 原图 | 高级 / 无平台限制 |
| [线性与dB换算](bulk_db/README.md) | `bulk_db` | 同shape实数数据的功率/幅值dB换算 | — | 原图 | 高级 / 无平台限制 |
| [数组步进切片](bulk_slice/README.md) | `bulk_slice` | 将输入交错f32数据视作线性槽数组，out[i]=in[offset+i*stride]，再按输出通道数解释布局 | — | 原图 | 高级 / 无平台限制 |
| [数组通道拆分](bulk_deinterleave/README.md) | `bulk_deinterleave` | 将交错f32数组按通道拆为多路单通道数组；每路保留elements项及其顺序，不做音频重采样或改变调用周期 | — | 原图 | 高级 / 无平台限制 |
| [数组通道合并](bulk_interleave/README.md) | `bulk_interleave` | 将多路单通道f32数组按元素位置合为交错多通道数组；每路elements项，不做数学运算或改变调用周期 | — | 原图 | 高级 / 无平台限制 |
| [互补系数展开](complementary_coefficients/README.md) | `complementary_coefficients` | 对每行N通道系数x输出[x, total-x]，前N通道原位型复制，后N通道执行一次float32减法 | — | 原图 | 高级 / 无平台限制 |
| [音频帧取样](audio_sample/README.md) | `audio_sample` | 取交错音频中指定帧的各通道为独立f32标量，不平均、不保存历史、不改变节拍 | — | 原图 | 高级 / 无平台限制 |
| [数组逐元素相减](bulk_subtract/README.md) | `bulk_subtract` | 同shape的两份f32 BULK逐点执行a-b，结果舍入为f32，不裁剪、不融合到下游算术 | — | 原图 | 高级 / 无平台限制 |
| [正交解调低通](iq_demodulator/README.md) | `iq_demodulator` | 单路实信号乘同拍 cos/sin 共轭参考，逐样本一阶低通，发布复数基带实部和虚部 | — | 未列入 | 高级 / 无平台限制 |
| [I/Q 复幅值合成](iq_synthesizer/README.md) | `iq_synthesizer` | 同拍旧复幅值 U 已提交后，参考 cos/sin 驱动实际输出 Re(U·R)，不学习、不更新系数 | — | 未列入 | 高级 / 无平台限制 |
| [正交参考振荡器](quadrature_oscillator/README.md) | `quadrature_oscillator` | 输入数值乘频率比例及阶次得到Hz；连续积分相位，依次发布末频率、cos/sin参考块及完成触发 | — | 未列入 | 高级 / 无平台限制 |

### 控制与平滑（9）

| 组件 README | 短 ID | 用途 | 时钟 | 调试候选 | 展示 / 平台 |
| --- | --- | --- | --- | --- | --- |
| [参数查表插值](interp_lut/README.md) | `interp_lut` | 参数x在组件持有的x_axis/y_axis表中作一维线性插值，结果y可读回并显示历史；音频仅直通 | — | 未列入 | 常用 / 无平台限制 |
| [数据表线性插值](bulk_lookup/README.md) | `bulk_lookup` | 每次f32标量x交付时读取当前axis/values表，轴和值表本身不触发运算 | — | 未列入 | 高级 / 无平台限制 |
| [标量采样保持](scalar_memory/README.md) | `scalar_memory` | tick显式触发f32存储单元，in/update/initial均为latest侧输入 | — | 原图 | 高级 / 无平台限制 |
| [增量触发保持](delta_hold/README.md) | `delta_hold` | 每通道比较当前值与上一值，严格大于threshold时输出i32的1并清计数 | — | 原图 | 高级 / 无平台限制 |
| [数组指数平滑](bulk_one_pole/README.md) | `bulk_one_pole` | 每个元素独立递推y=(1-alpha)*x+alpha*y_prev；两次乘法各自舍入，不融合乘加 | — | 原图 | 高级 / 无平台限制 |
| [双系数梯形平滑](dual_trapezoid_smooth/README.md) | `dual_trapezoid_smooth` | 同一实向量的两组独立梯形递推：y=(x+x_prev)*((1-alpha)*0.5)+y_prev*alpha | — | 原图 | 高级 / 无平台限制 |
| [双路梯形平滑比值](trapezoid_ratio/README.md) | `trapezoid_ratio` | 对分子与分母数组分别作梯形递推平滑，再计算平滑分子/(平滑分母+epsilon)；可选直接除法或先倒数再乘 | — | 原图 | 高级 / 无平台限制 |
| [数组方向保持限速](bulk_guarded_slew/README.md) | `bulk_guarded_slew` | 每个元素每次交付推进一次，独立保存前输出、前delta和前change，不沿数组行递推 | — | 原图 | 高级 / 无平台限制 |
| [数组控制中继](bulk_relay/README.md) | `bulk_relay` | 固定容量、块边界原子提交的 float 数组控制源/目标 | — | 未列入 | 高级 / 无平台限制 |

### 驱动与缓冲（11）

| 组件 README | 短 ID | 用途 | 时钟 | 调试候选 | 展示 / 平台 |
| --- | --- | --- | --- | --- | --- |
| [选拍重分块](audio_reblock/README.md) | `audio_reblock` | 同采样率重分块；in 每次写入完整小块，tick 经选拍后读取完整输出块并交付 | — | 展开后检查 | 常用 / 无平台限制 |
| [音频重分块 FIFO](audio_reblock_fifo/README.md) | `audio_reblock_fifo` | 同 Task 内同步缓冲 | — | 原图、宿主 | 高级 / 无平台限制 |
| [按块时钟反馈记忆](audio_block_latch/README.md) | `audio_block_latch` | Read emits the previous committed block (initially zero); commit snapshots a latest numeric audio block. … | — | 未列入 | 高级 / 无平台限制 |
| [异步任务桥](async_bridge/README.md) | `async_bridge` | 跨 Task 的固定容量 SPSC 缓冲边界；生产任务写入，消费任务按自身块长读取 | — | 未列入 | 高级 / 无平台限制 |
| [双路缓冲合流](rate_sync/README.md) | `rate_sync` | 对两路已处于同一采样率的音频作FIFO缓冲，在可用时对齐读取并相加；缓冲长度按块长公倍数推导或显式设置 | — | 未列入 | 高级 / 无平台限制 |
| [音频数据快照](audio_bulk_snapshot/README.md) | `audio_bulk_snapshot` | 同次调用将音频块复制为只读计算数据快照，随后显式交付1号out | — | 原图 | 高级 / 无平台限制 |
| [数组环形历史](bulk_ring_delay/README.md) | `bulk_ring_delay` | 每批先将bins行完整写入各通道独立环形池，再从本批起点-delay_elements处读取bins行 | — | 原图 | 高级 / 无平台限制 |
| [音频组块器](downrate/README.md) | `downrate` | in每次接收一个完整小块并追加到私有存储，不调用下游； tick纯触发入口独立读取完整大块并交付1号out | — | 未列入 | 高级 / 无平台限制 |
| [音频拆块器](block_split/README.md) | `block_split` | 同采样率大块转小块 | — | 未列入 | 高级 / 无平台限制 |
| [同拍音频就绪检查](audio_checkpoint/README.md) | `audio_checkpoint` | 音频到达时仅存块，检查触发到达时核对代次与帧位置 | — | 未列入 | 高级 / 无平台限制 |
| [参考历史窗口](sample_history/README.md) | `sample_history` | 单样本节拍下发布当前和指定延迟的多通道历史窗口，窗口由最新向最早排列，初始历史全零 | — | 未列入 | 高级 / 无平台限制 |

### 自适应与降噪（5）

| 组件 README | 短 ID | 用途 | 时钟 | 调试候选 | 展示 / 平台 |
| --- | --- | --- | --- | --- | --- |
| [归一化最小均方](nlms/README.md) | `nlms` | 逐通道外部误差NLMS；ref每次到达计算旧权重输出，再用外部误差err更新；未接err时不更新也不泄漏 | — | 未列入 | 常用 / 无平台限制 |
| [FxLMS自适应FIR核心](adaptive_fir/README.md) | `adaptive_fir` | x每次到达以原始参考计算输出、以deriv更新权重；err为目标麦d，内部计算误差d-secondary_gain*y | — | 未列入 | 高级 / 无平台限制 |
| [谐波复权值学习](harmonic_weight_lms/README.md) | `harmonic_weight_lms` | 快拍read发布旧复权值；独立learn触发读取当前I/Q基带及频率，以可调次级路径复频响归一化梯度更新下一拍权值 | — | 未列入 | 高级 / 无平台限制 |
| [历史向量矩阵点积](history_matrix_dot/README.md) | `history_matrix_dot` | 将当前历史向量与最新矩阵权值相乘，输出每个通道的一个实时样本；不修改权值 | — | 未列入 | 高级 / 无平台限制 |
| [误差投影 NLMS 权值学习](projected_nlms_weights/README.md) | `projected_nlms_weights` | 显式读出旧权值，使用外部已对齐的误差投影和参考历史做逐拍归一化梯度更新；不生成反噪声 | — | 未列入 | 高级 / 无平台限制 |

### 工程与平台（4）

| 组件 README | 短 ID | 用途 | 时钟 | 调试候选 | 展示 / 平台 |
| --- | --- | --- | --- | --- | --- |
| [音频占位桩](placeholder/README.md) | `placeholder` | 可运行的音频骨架桩；没有模型算法 | — | 未列入 | 常用 / 无平台限制 |
| [访问桥](access_bridge/README.md) | `access_bridge` | 无音频端口的外部访问桥配置入口；保存为工程顶层 bridges，不参与音频执行 | — | 声明项 | 常用 / 无平台限制 |
| [平台资源钩子](platform_hook/README.md) | `platform_hook` | 声明式平台集成节点：不参与运行时执行，生成 init/read/write 钩子（USER CODE 填充），供用户程序引用（如 amixer/通信/传感器） | — | 声明项 | 高级 / 无平台限制 |
| [SPORT/TDM 输出](sport_tdm_out/README.md) | `sport_tdm_out` | 图内交错 f32 到 SPORT/TDM DMA slot 的输出边界；slot 映射和格式由工程顶层 sport_bindings 配置 | — | 未列入 | 高级 / adsp21593 |

### 基础/增益（1）

| 组件 README | 短 ID | 用途 | 时钟 | 调试候选 | 展示 / 平台 |
| --- | --- | --- | --- | --- | --- |
| [波形增益（图参数）](slot_gain/README.md) | `slot_gain` | 由音频驱动，在调用入口读取单元素增益和反相信号 | — | 原图 | 常用 / 无平台限制 |

### 平台与通信（1）

| 组件 README | 短 ID | 用途 | 时钟 | 调试候选 | 展示 / 平台 |
| --- | --- | --- | --- | --- | --- |
| [串口访问桥（旧入口）](uart_link/README.md) | `uart_link` | 非音频组件：生成 OLINK 串口访问桥；半双工由主机轮询观测，全双工可主动上报 | — | 声明项 | 隐藏兼容 / 无平台限制 |

### 控制（7）

| 组件 README | 短 ID | 用途 | 时钟 | 调试候选 | 展示 / 平台 |
| --- | --- | --- | --- | --- | --- |
| [边沿检测](edge_detect/README.md) | `edge_detect` | 每个 tick 采样 in 门控值（i32，非零视为有效电平）并与上一 tick 比较： mode=0 任意变化发触发，1 仅上升沿（0→非零），2 仅下降沿（非零→0） | — | 未列入 | 常用 / 无平台限制 |
| [变化检测](changed/README.md) | `changed` | 每个 tick 采样 in（f32）并与上一 tick 按位比较，任意位变化（含 NaN 载荷变化） 即在 out 发一次触发 | — | 未列入 | 常用 / 无平台限制 |
| [阈值越限](threshold_cross/README.md) | `threshold_cross` | 施密特比较器：每个 tick 采样 in（f32） | — | 未列入 | 常用 / 无平台限制 |
| [逻辑门](logic_gate/README.md) | `logic_gate` | i32 门控逻辑运算：0与、1或、2异或、3与非、4或非、5非（仅取 a） | — | 未列入 | 常用 / 无平台限制 |
| [参数源](parameter_source/README.md) | `parameter_source` | 由显式驱动调用，通过控制线提供保存的浮点、整数与布尔参数 | — | 原图 | 常用 / 无平台限制 |
| [标量状态源](scalar_source/README.md) | `scalar_source` | 按显式触发发布当前标量值；一个 f32 状态值，非音频采样信号，可在块边界热更新 | — | 未列入 | 常用 / 无平台限制 |
| [状态数组源](state_array_source/README.md) | `state_array_source` | 固定维度的 f32 latest 状态源；默认状态从初值加载，宿主通过现有 BULK 数据槽更新，并在下一次触发发布全量数组 | — | 未列入 | 高级 / 无平台限制 |

<!-- END GENERATED BUILTIN CATALOG -->
