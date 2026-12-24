# 运行时调音热切换（宿主外部能力）

设计依据：[ADR-0016](../../ADR/0016-hot-tuning-switch-and-platform-mute.md)。本功能不同于把一个参数实时写入，也不同于冷启动加载调音包。[调音数据包](tuning-package.md) 定义了数据、兼容指纹和 Loader。

## 编辑器操作

1. 使用本机、动态 Runtime 的实时设备模式打开并运行工程；保持原图及已保存版本不变。
2. 打开顶部「调音数据」。允许导入 JSON、ORPHTUNE、与当前图兼容的 ORPHDUMP；工具先归一化，不会因为导入就开始写。
3. 只选一个互斥组并确认选择。确认代表下次启动的选择，不代表已生效；运行中须显式点击「应用到当前运行」。当前真实运行的组与历史回执独立显示。取消选组不会撤销已应用音色。
4. Host 收到单个请求，输出先渐弱、静音，在线参数全集在同一安全图块边界提交，继续执行图并等待有界平滑期，最后渐强。实际成功需要真实 Data ID 写入、目标读回和恢复输出的完成回执；中途失败分别显示拒绝、回滚或故障/未知。若无法确认恢复，请停止当前宿主并重新启动；不自动重发。
5. 普通 JSON/ORPHTUNE 的来源模型指纹只作参考，按当前实例路径与槽名求交、显示匹配/非匹配/不兼容项；仅加载合法交集。服务端为运行中的真实 Bridge 会话生成当前三重指纹的私有事务包，原始 ORPHDUMP 仍必须匹配精确布局。新增节点、改图、重新编译不再必然要求重新导出；零交集不能应用。旧宿主或不支持的执行方式不得通过逐参数写入假冒整组热切换。见 [ADR-0019](../../ADR/0019-portable-tuning-compatibility.md)。

## 三个职责如何复用

- `orpheus_runtime/include/orpheus_runtime/tuning_switch.h` 是共用、无 Bridge/Windows/Qt 依赖的 C++ 公共头。 `HotScalarTransaction` 接受有界真实目标操作，先全部备份、再写、再验证；失败回滚并验证，无法确认则返回故障。它不读取调音文件或控制输出。
- `OutputMuteController` 对同一采样帧的所有通道使用同一增益；`ExternalMuteAdapter` 可接入平台自己的硬件申请与确认。这是最终输出边界能力，不是模型图中的组件。
- `TuningSwitchController` 按平台音频边界编排上述操作。非实时控制线程 prepare/stage、发起 begin；单一调度者在处理前 `before_block()`，在最终 PCM 后 `after_block(...)`；控制线程观察终态返回结果。请求上下文至少保持至终态确认，无法确认时保留至实际停止回调。外部适配请求/ack 不可阻塞，跨线程硬件动作应通过平台自己的协调机制排队。
- Native Host adapter 采用实际输出 PCM gate，覆盖单回调和异步输入 ring；Bridge 仅协商并传递请求，后端不会计算 mute 时序。生成式 Qt 模板复用同一个公共头，通过真实生成图 ID 访问器完成提交。用户自有 DSP/Linux 外部控制框架可使用同样的职责分离，但实际硬件 Mute 和多 Task 提交边界需独立验证。

## Bridge 扩展（本机适配）

- 独立能力位 `CAP_TUNING_HOT_APPLY = 1 << 11`；路由 `0xffff000a`。
- 请求为 u32 little-endian 路径字节长度、UTF-8 路径内容（补零至 4 字节）。路径由本机受信后端暂存单组 ORPHTUNE 后提供，而不是面向串口/通用客户端的任意文件系统加载能力。
- 响应三个 u32：status、written、verified，status 0=成功并完成恢复，1=未写入拒绝，2=已确认回滚并恢复，3=故障静音或结果不确定（需要停止重启，不代表实际硬件已经静音）。
- Python 先核验精确启动绑定、会话 ID、调音组选取 generation，单次调用无重试。进程侧超时由宿主按失败规则处理，客户端采用较长超时；迟到/无法核对不能标记成功。
- HTTP 入口 `POST /api/projects/{name}/tuning/hot_apply`，需要当前 `session_id`、`generation`。运行中的选择与真实回执单独记录，不影响原图 YAML。

## 历史：第一版标量热切边界（见文末当前混合事务）

- 只热写不超过 128 项的已注册、持久、在线数值 scalar（f32/i32/bool）；真正安全性由设备宿主和活体注册校验决定，不因此把所有 scalar 都宣称支持。
- 禁止覆盖图内控制写入、宿主 IO 资源、结构参数、非持久命令/探针或相互重叠存储，以及无法保证完整提交边界的运行方式。需要完整 bulk/双 bank 热更新的调音组先使用冷加载，同一格式及统一分发契约不变。下一阶段需对预分配的新/旧数据 arena、连续批量提交、active/shadow bank 的原子可见性、大小/时限上界、回滚做专项验证。
- 支持用外部静音封装，不在组件内部硬编码 Mute。PCM 静音仅保证数字 PCM 出口，实际 D/A、功放静音及听感需要在设备侧验证；通用接口不等于所有平台已接入。
- 平滑等待是基于配置的有界策略，而不是任意算法已经稳定的证明。输出渐变用于减轻突变，不能替代参数事务或者声学验证。
- Qt 若切换设备、源类型、直通状态或需要恢复不同目标集合的完整默认语义，保留原来的冷重启路径，明确反馈；不能把不完整目标集混合成新调音方案。

## 验证记录

## 本轮端到端证据（2026-12-23）

- Native Windows Release 隔离构建：实际 `orpheus_rt_host`、runtime 与 debug host 均成功；新宿主通过明确协商能力执行，旧宿主仍可走冷加载。
- 原生独立验证使用已编译的实际 双耳处理验证模型（48 kHz/128 frames、当前图与 ID map 指纹）和 `--test-pcm-clock` 无设备模式。该模式经过真实的 duplex / 异步 ring playback 回调及实际 Bridge、组件算法，仅以合成 PCM 代替声卡，并将最终 PCM 在回调外保存。两个运行各在同一 PID 内依序切换 Clear、Bright、Warm、Reference、Balanced，共 10 次、60 项真实目标写入及读回；等平滑后普通 getter 与配置误差 <0.002 dB。两个错误图指纹均被拒绝，0 写入；对应输出没有额外静音。
- 最终 20ms 渐弱/渐强、50ms 指数平滑目标保守等待 5τ=250ms。实际输出十次完全零 PCM 区间均为 12,225 帧（254.69ms，按 128 帧调度边界对齐），前后非零音频继续，无重新启动。该数字是 PCM 出口，不表示硬件功放静音、端到端声学延时或必然无可闻伪影。详细报告 `<local-validation-artifacts>`，测试脚本 `<local-validation-artifacts>`（忽略的本地实测产物）。
- 独立 MSVC 验证复用了同一公共头的 25 种 ramp/回调块长组合，验证外部静音延迟确认、双通道增益一致、静音后才统一写、回滚和无法回滚时保持数字静音。
- 实际 双耳处理验证模型 Qt 生成图（不是同一动态 Runtime）编译验证：5 个调音组冷加载及6个真实 ID，Reference→Clear 6/6 在线写入读回，提交前 PCM 零，模型继续 tick；热切稳态 RMS 0.00716950 vs 冷载 Clear 0.00716990（约 0.006% 差异），无物理声卡。证据 `<local-validation-artifacts>`。
- 第一版的非实时预检数据预算 1 MiB / 128 个 scalar。启动时冻结绑定，避免运行中换磁盘 plan；真实槽必须持久、在线、数值、非重叠、无 graph control/host I/O 覆盖且组件实际 descriptor 承诺 realtime_safe。对第三方 setter 的实时上界依赖其组件契约；不能机械证明。平滑目标采用 max(100ms, 5 × 已声明 ramp/smoothing/transition 时间)，超过 5s 的等待拒绝；无具体时间配置时 100ms 保底，不保证任意算法达到稳态。跨平台实际硬件、跨 Task 原子提交、BULK 热更新仍未验证/实现为此入口的承诺。


### 集成回归

- MSVC Release CTest：`tuning_switch_smoke`、`tuning_bundle_smoke`、`bridge_endpoint_smoke`、`bridge_bulk_smoke`、`bridge_bulk_concurrency`、`bridge_audio_status_smoke`，6/6 通过。现有调音包/编译绑定 pytest 26/26 通过；后端新增与相邻回归 22/22 通过。
- HTTP→Project Run（启动无调音包）→真实 ProcessBridgeSession→隔离 Native Host 无设备 fixture：实际 StereoClarity 两次运行中切换 core/side_high.gain_db（1→3 dB），同一进程/会话，真实 ID 读回、停止 exit0，旧冷快照被标为历史/过期（1/1）。
- React 完整 Jest 47 suites / 334 tests 通过；隔离生产构建 `build/ui-hot-tuning-20261223`。以生产 bundle 的 Chromium E2E 验证调音弹窗（受控模拟 HTTP host），运行中可导入、确认后才显式应用一次、故障禁用，不重启或逐参数写。真实 HTTP/Native 另由上一项验证，不混称一个真实硬件浏览器测试。
- Qt Win 模板实际生成/编译与控制验证涵盖真实 ID、互斥组、Bulk 冷加载回归、生成的槽集合重叠保护。热切回滚验证的是权威持久目标，不会恢复任意内部 DSP 历史或证明平滑有效值已经完全收敛；依赖组件在线 setter 契约。
- Qt 最终验收追加：最新模板真实 双耳处理验证模型 生成图在同一连续 graph 中依次应用 Balanced、Warm、Clear、Bright、Reference，tick 计数 311→422→533→644→755；每一次 6/6 真实写入与读回，合计 30 项，静音保持 12032 帧（250.67ms），未重新初始化或打开设备。证据 `<local-validation-artifacts>`。最终 Qt 模板测试 6/6 通过，相关生成代码与 Bulk 回归 8/8 通过。

# 2026-12-23 混合 Scalar / Bulk 连续内存事务（当前实现）

决策见 [ADR-0017](../../ADR/0017-contiguous-mixed-tuning-transaction.md)。此节取代上一版只允许 scalar 的当前限制；前节旧测量和原方案作为历史验证保留。

- 模型图、Mute 接口、协调状态机和编辑器操作完全不变。Native Host 和 Qt 生成应用使用同一个 HotTuningTransaction；能力不足的旧宿主仍显示 scalar 能力，新宿主额外协商 `CAP_TUNING_HOT_BULK = 1 << 12`，同一单次 Bridge 请求及相同回执语义。
- 控制侧根据真实 slot 和 bank 布局一次计算对齐大小，reserve 精确 target arena、backup arena 和描述符表，8 字节对齐 offset；实时边界只执行预绑定操作，不解析文件/分配/锁等待。每项标量备份权威目标，数值 Bulk 备份实际 active、shadow 及 pending，先全部备份，再连续分发并回读，任何写失败或回读不符逆序恢复全部已备份目标与 bank/pending；不能确认恢复则继续静音。**不**对整个组件状态做 dump 写回，也不假定相邻 Data ID 物理连续。
- PC 默认预算：选中 ORPHTUNE 文件不超过 1 MiB、1024 个真实 slot（128 个标量 setter）、对齐后的 target arena 64 KiB、target+backup arena 256 KiB。超过预算拒绝整组，不拆包隐式分步写。明确预算来自实际资源与测试边界，不是所有 DSP 硬件的普适时限。
- `bulk.update_policy:block_boundary` 声明在线数值槽，CSV 初始化器原策略与结构参数仍需重启。12 个内置组件的 26 个已有数值 array 明确声明（包括两组实际系数的 nonpersistent biquad；不将 PCM/relay/临时状态视为调音）：channel_selector、delay_line、fir_bank、gain、gain_ramper、iir、iir_bank、limiter、matrix_mul、pool_delay、window、biquad_bank。规范层与真实注册层同时核实是否在线、类型与长度和读回；旧 DLL 不具备新契约的拒绝，不把 manifest 当作实际能力。无条件开放非持久数据或外部 IO 是错误做法。
- 多轴 catalog shape（例如 6×192 FIR 系数或 M×N 矩阵）明确作为 row-major 连续槽，V1 包用 flat [count]，`catalog_shape`/array_layouts metadata 保留维数及布局；实际注册 extent 与 count 验证后可持久化及热切，嵌套任意结构、非连续或未声明布局拒绝。历史三指纹投影保持不变，原 双耳处理验证模型 五组包可继续导入。ORPHDUMP 实际启动注册 inventory 提供当前进程 Bulk 存在证据；最终成功还必须实际提交/读回。
- 跨独立调度域仍需额外全域边界；结构/资源/采样率、不可安全变更、未声明外部/图拥有参数不热切。数据的数值完整性及回滚不证明任意 IIR 递归系数稳定或主观听感。实际输出 faults 保持静音/停止，用户应独立验算算法并试听。

## 独立实际 空间处理研究模型 证据

使用同一真实 双耳处理验证模型 图（模型副本，使用原有 48kHz/128帧，原 graph/plan/id_map 兼容性未变；另外明确设置 on/off bank，故两测试 plan fingerprint 分别独立）。混合组含 4 个数组：HRIR L/R 各 [6,192]（1152 f32）、Pro L/R 矩阵各 [1,6]（6 f32），以及 scalar clarity_trim.gain_db；共 5 slots、2317 数值。连续应用 Reference→Alternate→Reference，Alternate 将两 HRIR、两 Pro matrix 各乘 0.5，同时 trim −3 dB。理论振幅比 0.25×10^(−3/20)=0.176986。

| 实际无设备回调 | Bank | 真实写入/回读 | 首段/切换后/恢复 RMS | 振幅比 | 每次精确数字静音 |
|---|---|---|---|---:|---:|
| 异步 ring | on | 15/15 slots | 0.02132646 / 0.00376963 / 0.02129597 | 0.17675829 | 12225 frames |
| duplex | off | 15/15 slots | 0.02130122 / 0.00377555 / 0.02130224 | 0.17724558 | 12225 frames |

合计 30 个实际槽写入和目标读回；通过 Bridge 单独回读所有数组（1152 元素超过单帧协议上限、使用真实分片回读）逐元素 f32 完全相同；附加标量有效值误差小于 .002dB。两种回调在同一进程中持续执行模型，振幅比与理论误差 <0.15%，恢复接近原 RMS，输出有限且每段有连续真实非零 PCM。物理声卡未打开。测试脚本 <local-validation-artifacts>，报告 <local-validation-artifacts>。测试没有把修改后的 HRTF 当成推荐音色，没有修改原 空间处理研究模型 工程。

## 公共事务预算独立基准

SleepyServer / MSVC Release /O2，使用同一公共事务、模拟真实连续 active/shadow 内存适配（不是 DSP setter/实际声学测试）；各 5000 次 commit。reserve 阶段恰好 3 次 C++ 分配，完整 append 未增加分配，commit 中 C++ new/new[] 调用为零。

| 组规模 | target / backup (对齐 bytes) | p50 / p95 / p99 (μs) | 最大 wall time |
|---|---:|---:|---:|
| 4×16KiB Bulk | 65536 / 131097 | 11.50 / 14.20 / 24.60 | 13.06ms |
| 1024 slots（含 128 scalar） | 58364 / 122876 | 32.80 / 40.90 / 78.30 | 17.15ms |

128帧/48kHz 是 2.67ms，测试最大 wall time 超过该帧周期；Windows 调度/并行编译可能引入长尾，未辨明所有耗时来源，不能宣称硬实时截止时间已证明。不同 DSP、优先级、第三方 setter、设备时钟及资源开销仍必须独立验证；不将平均值冒充 WCET。脚本 build/hot-bulk-budget-bench.cpp。

## 最终集成回归

- 12 个内置组件的生成壳全同步，隔离构建 12/12 DLL；新文件 SHA256 对测试树核实，正式构建未覆盖。组件 codegen、条件 Bulk、旧 tuning 包/绑定综合回归 576 通过、225 跳过；新增 numeric_bulk_policy_is_separate_from_initializer_identity_and_persistence 单独通过，验证旧指纹/初始化生命周期保持、真实 HOT_BULK 标记和非持久字段不强行改持久性。
- Native 独立真实 Gain 图单/双 bank 三次混合组热切（2 Bulk + 1 scalar），18 项真实目标写入/回读、冷启动 Dump exact、未完成的分片写/错误形状均零写拒绝；实际 RMS ratio .062459/.062398 vs 0.0625，恢复一致；隔离模拟回调记录。
- 编辑器后端相邻回归 31/31；最终优化版实际 HTTP→Bridge→Native 无声卡 fixture 2/2，混合组包含一个 scalar、Gain vector2、Matrix 2×2→4、FIR 2×3→6；两次切换 8 项真实 slot 写入/回读、每组 13 个数值，同 PID/session，正常停止。旧 host 与缺失活体注册的 BULK 按预期拒绝。
- 前端 47 套 336 项 Jest 通过；隔离生产构建 build/ui-hot-bulk-20261223，main.928b2af1.js。真实 Chromium 生产 bundle 的新旧 host 两种受控 HTTP 模拟 E2E 2/2；真实 HTTP Native 另由上一项验证。
- 原 双耳处理验证模型 旧 5 组包在 generated Qt 冷载 PCM hash 与标量-only 版本完全一致，真实 ID 75/79/84/89/94/98 不变，原 Reference→Clear 在线仍 6/6；矩阵 32×32（1024 元素）、两段 nonpersistent Biquad、i32 delay 和标量目标的生成图实际热事务及 rollback/pending 排除已验证。Qt 保留同目标集热切和不同端点/模型默认冷启动语义。

- 最终隔离 CTest：tuning_switch_smoke（预分配/1024 槽/混合回滚）、tuning_bulk_runtime_smoke（真实 active/shadow/pending 对象回滚、pending 零写拒绝和 shadow mismatch 验证）、tuning_bundle_smoke、bridge_endpoint_smoke、bridge_bulk_smoke、bridge_audio_status_smoke、bridge_bulk_concurrency，7/7 通过。
- 最终 Qt 一次预分配实测：两 Bulk+scalar 在 bank on/off 各 3/3 目标验证（ID 268435467/268435475/20），精准恢复 active/shadow/pending，12032 静音帧。32×32 matrix + 2 段 nonpersistent biquad + i32 delay + scalar 5/5（ID 268435465/268435477/268435478/268435485/30），四个实际双 Bank；hot steady RMS .0279773 vs cold .0279767；回滚及 pending 排除均通过。空间处理研究模型 已发行包 cold PCM hash 完全不变及 6/6 热切在最终 reserve 版重验。报告 <local-validation-artifacts>。无物理声卡。
- Qt final template suite: 9/9; adjacent Bulk control regression: 2/2; actual Qt Release compilation: PASS.
