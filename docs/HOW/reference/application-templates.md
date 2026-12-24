---

> 兼容策略更新（2026-12-23）：[ADR-0019](../../ADR/0019-portable-tuning-compatibility.md) 将普通 JSON/ORPHTUNE 来源模型指纹改为参考信息，当前有效参数交集决定可载入内容；原始 ORPHDUMP 与运行中的 Bridge 严格布局/会话身份保持。下方早期整图指纹拒绝的历史描述不再代表普通文件的导入条件。
title: 应用模板与 Windows Audio Processor 产品化设计
type: HOW
up: '[[00-index]]'
related:
  - '[[pc-generated-app]]'
  - '[[tuning-package]]'
tags: [orpheus/how, deployment, application-template]
---

# 应用模板：由模型生成独立产品

状态：2026-12-23 Windows Qt v1 已实现并实证独立程序的 Data ID 控制，真实物理 I/O 与干净 VM 待验。见 [ADR-0015](../../ADR/0015-application-template.md)。

## 1. 产品与名称

Application Template / 应用模板：选择模板即指定生成平台；在模型外提供运行、界面、配置、交付和平台适配规则；不是另一个音频模型，也不是运行时组件类型。
Windows Audio Processor (Qt) 是历史上的首个模板；当前优先选择 Windows 原生 Win32 模板（见文末），ID 为 win.qt.audio_processor。最终 app 产品名、图标、版本、版权及方案由发布配置提供，可称 StereoClarity、StereoClarity Pro 等。未来 linux.qt.audio_processor、dsp.<board>.audio_processor 或嵌入式自动生成模板复用合同而不必复用窗口。

| 对象 | 职责 | 何时变化 |
|---|---|---|
| 模型 | 算法节点、PCM/控制数据、时钟、参数和状态 | 编辑器修改图 |
| 编译/生成 | 解析目标、静态计划、图 C/组件及 ID map | 图/目标变更 |
| 应用模板 | 生命周期、设备/板卡、旁路、调音包、UI、发布 | 模板升级版本 |
| 应用发布配置 | 产品身份、选择模板、哪些已验证预置文件/组和资源 | 发布工程师调整 |
| 用户设置 | 输入/输出端点的稳定 ID、已选方案、使用偏好 | 终端运行时，和模型全分离 |

## 2. 图到程序

```text
工程 YAML（原图） + 调音包（JSON/binary 分组） + 应用发布配置
                        |
           选择模板（同时确定目标平台）
                        |
              按平台编译 / 模板兼容检查
                        |
       orpheus_graph 静态 C 库 + 组件 + ID/map、元数据 + 预置归一化
                        |
                选定 Application Template
                  /                   \
     可复用 Host/Graph/Tuning adapter   产品界面 Qt（Windows）
                  \                   /
            CMake Release build + 分发依赖/资源
                        |
                独立可部署产品 (exe + 必要 DLL)
```

生成工程保留经典 CLI 宿主目标，新增模板目标，不推翻现有 generate/Run。Qt 链接生成的 orpheus_graph 静态库，不能将此前 host_win.c 的 main 和 Qt main 链进同一目标。提取 miniaudio 宿主生命周期到非 UI 库；miniaudio 实现只编译一次，Qt 不同时用 QAudioSource/QAudioSink 再占用设备。工程端调试 Bridge 可显式启用，但用户版不默认监听网络端口。

## 3. 模板注册和兼容合同

建议仓库 application_templates/<template-id>/template.yaml 或等价固定目录；模板由仓库受控安装，不接受任意项目提供的可执行脚本。描述字段：contract_version, template_id, template_version, target, platform/architecture, io_boundary, boundary_roles, required_host_capabilities, supported_features, build_target, bundle_hook, ui_schema, artifacts。描述只是设计，实际 schema 不应在实现前宣称已存在。

模板的 target 是生成时的有效平台；工程原 target 是编辑/调试默认值，不另作产品部署选择。先按模板指定目标编译，再由 checker 消费最终执行计划并返回 supported / unsupported、结构化问题码和实例路径。不能只按原 YAML 字符串搜索；复合图及 alter 需先扁平化和平台解析。原图不做为匹配模板而改写。
### 两类 I/O 边界

| 模式 | 物理 I/O 所属 | 模型形式 | 界面职责 |
|---|---|---|---|
| template_pcm | 模板提供输入 PCM 并消费输出 PCM，同时拥有设备/时钟 | 显式公开 PCM/host buffer 输入输出，模型不打开同一设备 | 控制模板自身 I/O，选择方案 |
| model_io | 模型声明 I/O 组件，宿主/板卡适配按组件契约实现 | 模型具有 audio in/out 类组件 | 通过实例、接口与配置控制组件，不二次打开设备 |

两种模式共享图编译和调音数据，不混用同一物理端点；模板必须声明允许哪些模式。现有 device_in/device_out 是可复用的 model_io 边界，embed_in/out 或公开 PCM buffer 可作为 template_pcm 候选，但具体契约须验证，不能自动互换。

### 首个 Windows Qt 模板 model_io 检查

- 恰好一个有效、可达 device_in（音频源）与一个 device_out（音频输出）；不能采用当前宿主的“取第一个”规则。
- 输入输出 f32、图内固定采样率和块长、通道数相等、合法 PCM 布局；先验 2 通道 48k/128。任意其他通道数/采样率须验证后开放；非同通道图须等明确的旁路映射合同。
- 拒绝第二个硬件/文件 I/O、未满足外部资源、缺连接、没有可用 root、需要未实现的 Task release adapter、无支持平台实现的组件。内部数学组件、被同一源驱动的子图/控制信号可用，不能用这条规则禁止内部正常处理。
- 兼容性不等于硬件当前可打开；部署时再次按真实端点/格式和资源有效性核验。任何不能证明的特性显示不兼容及原因，禁止自动选择错端点。

首版 checker 可独立 CLI/单元测试，编辑器“生成应用”只列出兼容模板或显示禁用原因；用户选择模板（确定平台）、产品名、预置文件/组、模板所允许的架构变体及输出目录 → 预检 → 生成 → CMake 编译 → package。最终输出路径/退出码真实可核查。

## 4. UI

单列三个主要选择，底部 Apply，状态行始终可见，诊断默认折叠。

```text
StereoClarity                         ● 直通中

输入
  采集类型       ( 系统回采 ▾ )      [刷新]
  来源设备       ( Virtual Audio ▾ )

调音方案
  ( 直通，无 DSP ▾ )
  方案简介 / 版本（候选）；可选 Balanced / Clear / Wide 等

输出
  播放设备       ( Headphones ▾ )     [刷新]

               [ 应用 ]    [ 停止 ]
生效：直通 · 48kHz · 2ch · 设备运行中
▸ 详细状态：处理耗时 / 实际格式 / 水位 / 欠载溢出 / 错误
```

实际候选方案名取发布 package，不硬编码 Balanced 等。首个模板 UI 将输入和输出字段绑定到编译计划中两个真实 I/O 组件的实例及可控配置；UI 只调用统一生命周期/配置接口。template_pcm 模板则绑定其自己的设备适配器，二者不共用错误的组件路径。Qt 界面遵守 pending!=active；Apply 期间不可重复应用，失败保留错误和真实旧状态。设备按稳定 OS/backend ID 枚举，分别显示录音端点、系统回采（播放端点）、输出播放端点；刷新重新枚举、不静默换设备。保存用户配置时使用稳定 ID，名称只做展示，不能用名称子串匹配同名设备；不自动回退到默认端点。首次启动选择暂存项，只有 Apply 后开启采播；用户可明确选择恢复上次有效配置，恢复时再次验证，默认处理模式为旁路。输入为 loopback 时拒绝同一实际输出端点（包括默认设备解析后相同）并给出明确建议。设备拔出/切换不默默外放。

## 5. 共享宿主契约与直通

```text
Capture / loopback -> 输入格式归一/时钟桥 -> 固定图块
                            |              |
                            |       GeneratedGraphAdapter
                            |        init / submit / process / read
                            |              |
                            +-> dry    wet-+
                                ModeSelector / transition
                                          |
                              输出统一格式 -> Output
```

建议最小宿主 C/C++ API：enumerateDevices(), validate(config), start(config), stop(), apply(config), getStatus()；GraphAdapter 绑定编译生成的 init/process/teardown、input/output buffer 和图错误、slot 分发。设备适配器与 Qt 控件双向转换固定 DTO，不跨 UI 暴露图内存。

现有 miniaudio 两种工作方式：默认 duplex 或异设备/loopback capture→ring→playback 主时钟。保留相关机制及观测；分离时钟异设备的长时漂移需专门验收，不把环形缓冲等同于时钟同步。新宿主用块拼接把任意设备回调帧数转为完整图 tick，剩余部分缓存，不把部分块交给要求固定 block 的组件；输出积压要有界，报告延迟、丢块、下溢、溢出，验证长时间异源运行后决定是否需要异步采样率补偿（不得让缓冲无界增长）。

旁路是应用级 PCM 路由，只在模板拥有 PCM 或 model_io 提供已声明可访问的 PCM 边界时实现；不保证任意真硬件组件可旁路。首个 device_in/out 生成路径已有 host PCM buffer，适宜作为接入基础；dry 不是模型里的 compare=1，也不是调音包“全部参数为零”。不在图上添加节点，不改图哈希；保持同一设备和数据钟。初始旁路可不运行模型，在处理态启动完成后再选择 wet；若已运行健康模型，短暂旁路可保持 wet shadow 处理使状态连续，但先验证 CPU 和资源，故障时退出 faulted 模型；当前首版不保证保持历史状态。
- 已知且验证固定处理延迟时，可对 dry 补偿后做短 crossfade（如 20ms）；不具备固定延迟时不混相，采用淡出→切换/短静音→淡入，不承诺无缝。
- 对非法/陈旧输出、处理失败或设备异常，优先静音并显示错误；仅在输入/输出合同仍有效且用户明确同意此故障策略时回直通。故障不得自动把信号送去另一设备。
- 直通保留宿主的格式转换、缓冲和安全音量，不宣称硬件零延迟或 bit-perfect；无隐藏美化、无无条件额外增益。允许输出浮点到设备的有界安全保护，但与图内 limiter 不混淆。

## 6. 预置数据与应用事务

第一阶段从外部文件加载用户已保存、审查的 tuning package，一个文件可以有多组，亦可有多个文件（可提供产品预置目录和 manifest，Qt 首版通过方案列表选择）。可读 JSON 或 binary 使用既有相应 Loader，必要时在构建时使用既有工具转换可读文件；目标端不以文件格式重写 Data ID 语义。第二阶段把已验证的 compact binary 作为只读 Qt resource、C 字节数组或目标端连续区嵌入产品；FileLoader 与 EmbeddedLoader 只负责提供类型化数据，继续通过同一 codec/preflight/真实 Data ID dispatcher。不为 profile 定义第二套参数 ID。一个方案由 stable profile ID、name、metadata、模型/计划/slot 兼容信息、选组及资源 hash 描述。同一图一个方案可由互不覆盖的组组合；存在重叠、缺失、结构参数误用则拒绝。不同候选各自在同一默认基线完整应用，省略字段回到模型默认值；不继承上一个方案残留。发布时生成绑定指纹；若图结构变化须重新验证预置。

现有动态 Runtime 的 ORPHTUNE 路径已可冷加载；当前 generated host 不支持 editor 选组直接运行，静态图必须先接入统一加载和分发，支持真实槽类型、写入、bulk commit 及读回/确认，不能把 JSON 数值直接写入全局内存或把“预检通过”当已加载。复用 ADR-0014，不新建协议。

首版状态机（控制线程负责，不在音频回调中解析文件/分配内存/操作设备）：
1. 编辑 pending config；预检端点、图契约及预置完整性。
2. 若仅切换旁路与已有效的 wet，可在安全边界选择；更改设备或预置进入重新配置。
3. 淡出并停回调，安全释放旧图/设备；保留上一 active 的配置快照。
4. 初始化图（单全局实例，禁止两个独立 graph 的 state 并行复用）；完整验证及写入选定方案、提交 Bulk、核对持久目标。
5. 打开设备、预充和开始回调；确认真实输出与图/时钟状态，淡入。成功更新 active 及实际已应用的 profile ID/hash，而不是点击即成功。
6. 失败撤销 candidate，尽力重建上一配置并报告真实恢复状态；若无法恢复则保持停止/静音，不假装运行。
热切换独立于应用模板，通过 [ADR-0016 公共切换器](hot-tuning-switch.md) 复用。Windows Qt 模板的热切换限定同一激活图和端点、可安全提交的在线 scalar/明确注册连续 numeric Bulk、回读与失败回退；实际单/双 bank 已验证，跨 Task 或结构 reinit 另验。详见 ADR-0017。不要仅因参数可 runtime write 就声称整组热事务已完成。

## 7. 构建与发布

第一版 Qt 6 Widgets + CMake（建议，待工具链实际验证）；编译器 ABI 与 Qt Kit 一致，MSVC 对 MSVC、MinGW 对 MinGW，禁止混用不同工具链的运行库。SDK 是构建时依赖，不是用户要求安装的开发环境。首版发布目录包含产品 exe、外部调音文件和分组索引、静态生成图已链接、Qt 运行 DLL/platform plugin、所需运行库、必要许可和资源、release_manifest；内嵌 binary 为后续优化，非首版门槛。单文件 exe 不作为第一阶段要求；便携目录可在无 Python、Node、Orpheus 源码环境运行。Qt 打包工具和运行库依赖需实际验证；不要假设 Qt 已安装。共享库/静态链接的许可取舍另行记录。

发布 manifest 复用已有 orpheus_app_manifest.json 的 graph/plan/id-map 信息并追加独立产品 release 描述：产品/模板版本、目标/架构/工具链、图身份、支持设备能力、方案 ID+hash、artifact hash、依赖资源和实际编译 capability。运行时不得信任可篡改/缺失 bundle；至少验证 hash/version/边界和内置预置完整性。用户设置存用户目录，与安装目录及模型分离。

## 8. 平台演进

Windows Qt 模板的产品 UI 和音频宿主可相互替换；Linux 可先复用相同 Qt UI/配置 DTO，替换后端设备适配器和部署依赖；DSP 一般无屏幕/Qt，采用 SPORT/ADC buffer 和 Task release adapter、统一 Data ID 调音、flash 中的 binary profiles、物理按键/控制协议；仍按模板能力验证，不能将 PC I/O 节点强加至 DSP。应用模板带编译 target，选择模板即选择平台实现与产品形态；一个目标可有多个模板，编译器仍负责模型的平台解析及冲突诊断。

## 9. 建议的实现和验收顺序

| 阶段 | 产出及通过标准 |
|---|---|
| P0 | 模板 descriptor（含目标与 io_boundary）/ checker / 导出集成；对 StereoClarity Pro 通过、单缺端/多端、跨平台不支持和非法 Bypass mapping 拒绝；CLI 与编辑器使用同一 checker。 |
| P1 | 抽出设备宿主和 generated graph adapter（保持旧 host 回归）；无硬件 PCM harness，同图 wet 与现有 generated 对拍、dry 与输入对拍、任意回调长度不乱帧、故障静音；代际/块级指标。 |
| P2 | generated Data ID tuning 外部文件多组冷加载，文件/组匹配、整组校验/回滚、目标读回；至少两个同图预置的数学结果不同且重载可复现。 |
| P3 | Qt 原型只提供选择输入/方案/输出/Apply/状态；真实设备枚举、选择、loopback 同设备拒绝、拔插恢复、不占用已停止设备；默认 bypass。 |
| P4 | 编辑器一键生成含外部预置文件的 Release 出包，独立复制另一个空目录甚至干净 Windows VM，运行、听感/电平、设备切换、故障、长时间 buffer 水位及性能；不需要 Python/Node。 |
| P5 | 从同一经验证的文件包序列化 compact binary 并内嵌、和文件加载对拍；按产品实测优化热切换、异源同步、其他平台模板、签名安装包；未验证的特性不宣称支持。 |

## 10. 本轮源代码核实与实测证据

- generator.py 已生成静态 orpheus_graph 库、init/process/teardown/device buffer accessors、ID map、控制/Bulk、Bridge 和 CMake。
- templates/host_win.c 的 main 内绑定编译时设备宏，枚举用名称子串，负责 duplex/异步环形缓冲、回调及 Bridge serve。需要提取/改造而非仅换一个 main；建议重用低层共享函数，保留旧 CLI 行为。
- generator.py 的 _generate_host_config 当前多 device_in/out 取第一个。应用模板必须更严格。生成时 graph tick 和设备回调尾部可能不同；新壳需要明确完整块契约。
- server/app.py 的 run_generated 当前对 editor tuning 选组有拒绝 guard；native dynamic 的冷导入成功不能自动转义到 generated。
- 在 b317565b 使用 examples/17_stereo_clarity_pro/project.yaml 执行 CLI generate --target win --strict，输出 build/app-template-stereoclarity-proof-20261223。MSVC 19.44/Ninja Release 56 步成功，链接 orpheus_graph.lib 和 orpheus_generated_app.exe（658944 bytes）；没有打开设备。源/输出宏 1/1、2/2、48000/128、无 release adapter，证实现有静态库和旧设备宿主可构建，非 Qt 成品。未确定 Qt SDK，尚无 Qt 模板构建或设备证据。

## 11. 当前可操作入口（2026-12-23）

编辑器：**构建与运行 → 应用模板**。选择模板即选择平台；输入产品名，可选择多个 JSON/.ophtune 文件。每个 group 是单独可选方案，文件可组合但组 ID 不可重复。无文件时仍有 Direct/Model defaults。选择可编译源码 ZIP 或独立程序 ZIP；本机找到 Qt SDK 才允许后者，独立程序可以勾选内嵌调音。操作要求保存后的精确工程版本；生成、构建和发布在独立目录，不覆盖原图、普通 generated 目录或编辑器调音选择，也不自动开设备。

命令行（在项目根目录激活 .venv）：

~~~powershell
python -m orpheus_core.cli app-templates
python -m orpheus_core.cli app-export examples/17_stereo_clarity_pro/project.yaml build/my_stereo_app --template win.qt.audio_processor --profile examples/17_stereo_clarity_pro/application_profiles.json --product-name "StereoClarity Pro"
python -m orpheus_core.cli app-build build/my_stereo_app
python -m orpheus_core.cli app-build build/my_stereo_app --embed-profiles
~~~

Qt 6.5+（本轮验证 6.8.3 MSVC2022 x64）、MSVC/Ninja/CMake 为构建依赖。app-build 可用 --qt-prefix 指定 SDK 根（含 lib/cmake/Qt6），或者 ORPHEUS_QT_PREFIX；当前机器临时 SDK 位于 build/app-qt-sdk-20261223/6.8.3/msvc2022_64。构建完成后 release-file 或 release-embedded 是交付目录，双击 orpheus_audio_processor.exe。发布目录含 Qt/平台插件及 MSVC app-local 运行库，无需 Python、Node、Orpheus 编辑器或 Qt SDK。按 [Qt 官方部署说明](https://doc.qt.io/qt-6/cmake-deployment.html) 使用 CMake 部署。对外商业发布前另行完成 Qt/第三方许可、签名、版本和安装程序验证；本轮只是本地开发验收。

### 代码职责

| 层 | 实现 | 责任/禁止 |
|---|---|---|
| 描述与导出 | app_templates.py / cli.py / server | 模板目标、严格兼容检查、可信指纹、包组合、编译发布 |
| 生成图 | 原有 orpheus_graph 静态库、graph_shim.c | 生命周期、精确 128 帧推进、真实 ID 读写；不包含 Qt |
| 调音 | model.cpp、原有 tuning_bundle.cpp | 同一 binary decode/prepare_pack、实际注册槽校验、冷写入/提交/回读；不操作设备 |
| 平台 | audio_host.cpp | WASAPI/miniaudio 设备枚举/稳定 ID、完整块、环形缓冲、状态、错误静音；不认识 Qt |
| 表现 | main.cpp | 输入方式/端点、调音方案、输出端点、Apply/Stop、刷新、状态；不直接访问图内存 |
| 编辑器 | ApplicationTemplateDialog.js | 选择模板/文件/发布形式、下载；不承担运行时 DSP |

设备 input/source 和 output/device 字符串本质上是宿主配置，不是声学调音参数。Qt 选择真实 WASAPI 端点，驱动模型已有 device_in/out PCM 缓冲接口；不通过 ID 硬改结构参数。实际 DSP 的内部 scalar 和 BULK 参数才走 Data ID 的统一分发边界。

### 本轮真实验收

| 项目 | 结果 |
|---|---|
| 外部文件发布 EXE | Qt 6.8.3/MSVC x64，独立目录，去除 SDK/Python/Node PATH 后退出码 0 |
| 内嵌发布 EXE | 无外部 .ophtune 文件，资源内读取，退出码 0 |
| 原图 ID | 65603，core/pro_presence.gain_db，两个组分别实际写入和精确读回 1.6、5.0 dB |
| 输出 | 2300Hz 双声道、500×128 帧，RMS 0.0161269、0.0235947；全输出 PCM 哈希在两种发布方式中逐组完全一致 |
| 切换 | 回到初组逐样本完全一致；错误指纹与未知组拒绝，失败后不再输出；直通逐样本相同 |
| BULK | 独立真实 Gain 图 mode 2，0.5 与 2.0 两个双通道数组，读回正确，输出 RMS 比 4 |
| 声卡枚举 | WASAPI 实机 2 个采集，5 个播放，未打开真实设备 |
| 发布 | manifest SHA256 核对通过；文件版 28 个、内嵌版 27 个清单文件（不含 manifest 自身） |

本机发布目录：build/app-template-v1-20261223/release-file-v2 和 release-embedded-v2，实际 EXE 支持 --verify-tuning <report.txt> 验证两组调音 / DSP（不启动声卡），报告在 build/app-template-v1-20261223/verify-file-v2.txt、verify-embedded-v2.txt。

**明确剩余**：真实声卡录音/播放、长时双设备时钟漂移、响度匹配、切换无声隙、干净机器验证和模板自带 PCM 的第二类产品尚未验证/实现。此版本通过停止重建整图而不是热事务切组；新设备启动有淡入，故障后保持静音停止。默认无自动换设备、没有开放 Bridge/网络控制。旧 host_win 仍保留，今后可将两个宿主共有的 miniaudio 适配进一步归并。

独立发布 ZIP：同一 build 目录下 StereoClarityPro-file.zip、StereoClarityPro-embedded.zip，各约 29.34 MB，ZIP 自检通过。StereoClarity Pro 的 dynamic 与 generated 调音 graph/plan/id_map 三个 SHA256 指纹完全一致。

回归：应用模板专项 5/5（包含真实编辑器发布包），原前端 330/330，新增界面测试和邻接 25/25，生产构建成功；调音/生成控制邻接 28 通过、1 失败。失败是旧 test_generated_double_bank_auto：--run 1 后进程退出 1、无 BULKVALUE；通过在同一环境加载 HEAD 原始 generator.py 再编译复现相同失败，非本轮新引入，根因未进一步确定。未修改该旧测试或组件行为。

## Windows 原生 Win32 App（当前首选）

[ADR-0018](../../ADR/0018-windows-native-application-shell.md) 记录本轮决策。

- `win.native.audio_processor`：Windows x64 原生 Win32 API 窗口与系统控件，不需要 Qt。编译工具：MSVC x64 + Windows SDK + CMake + Ninja；Release 整个生成工程一致使用静态 MSVC CRT（/MT），不是混用运行库。
- `win.qt.audio_processor`：保留已有 ID 及 Qt 窗口，要求 Qt 6 MSVC x64 SDK。应用模板管理页默认优先 Native，可显式选择 Qt。
- 两个模板严格采用相同模型接入约束（一进一出 Device I/O、同一 48 kHz / 128 帧 stereo f32 Task），共享 `win_audio_processor_common` 中 Model、AudioHost、AppController、图 shim、真实 Data ID 验证、统一调音包与混合连续内存事务、进程生命周期。导出时复制同一个公共核心文件到应用源码，再提供所选 shell 的窗口/resource/CMake；不修改 project.yaml、拓扑、模型 ID 或调音包兼容指纹。
- 选择输入源类型和真实设备→选择调音方案（Direct/Model defaults/文件组）→选择输出设备→Apply；默认仅选择直通、不自动打开设备。Refresh 独立更新，按稳定 ID 保留选择，区分 microphone 和系统播放 loopback；禁止同一回放端点同时做回环输入输出。模型与设备不变时在线切换使用同一 Mute/事务/回读；设备/输入类型/直接模式变更仍走已定义的冷启动，失败不会自动降级。状态、水位、欠载/溢出由共同控制器提供。
- 外部 `profiles.ophtune` 随 EXE；内嵌方式 Native 使用 Windows RCDATA 资源 101 保存原样序列化 binary，Qt 使用自身 resource，解码/分发完全一致。GUI 文件对话框加载 binary；工具在发布时将可读 JSON 转为同一格式。

### 导出你的模型

在 Orpheus 仓库根目录运行（将 <external-project> 替换为实际目录）：

```powershell
python -m orpheus_core.cli app-export "<external-project>/project.yaml" build/my-native-processor --template win.native.audio_processor --profile "<external-project>/profiles.ophtune" --product-name "Audio Processor"
python -m orpheus_core.cli app-build build/my-native-processor --embed-profiles
````

输出 `build/my-native-processor/release-embedded/orpheus_audio_processor.exe` 及审计 manifest。省略 `--embed-profiles` 得到 release-file，文件包可替换；已有输出目录保护不覆盖。编辑器「构建与运行 → 应用模板」可选择 Windows 原生模板、产品名、调音包和发布方式并按现有 ZIP 接口导出。无需 ORPHEUS_QT_PREFIX 或下载 Qt SDK。

### 实际验证（2026-12-23）

- 真实 双耳处理验证模型 源导出：Qt 与 Win32 的 17 个公共代码/绑定/调音包文件逐字节相同，三个模型指纹与原发布包相同。两种 Win32 模式均 MSVC Release 编译、安装、artifact SHA 校验及 ZIP testzip 成功。共同控制器状态机测试（模拟 AudioSession，无声卡）通过；Qt 同样生成图的编译与实际 verify 通过。
- Win32 文件版 EXE 1,524,224 bytes，内嵌版 EXE 1,527,808 bytes（约 1.46 MiB）。内嵌 ZIP 648,509 bytes，仅 EXE 与发布 manifest；外部 ZIP 648,619 bytes，另含 profiles.ophtune。PE dumpbin /dependents 查询两模式只有系统 COMCTL32、COMDLG32、SHELL32、ADVAPI32、USER32、GDI32、KERNEL32 直接导入；无 Qt、VC runtime DLL、Python/Node 私有依赖。WASAPI 等系统服务由同一 native audio adapter 使用。其他 Windows 版本和干净 VM 未实测。
- 文件版与内嵌版 `--verify-tuning` 均退出0，报告内容完全相同：5组各 6 个实际 Data ID 75/79/84/89/94/98 冷加载回读与 DSP PCM 哈希，Reference→Clear 在线真实 6/6、图连续计算、静音保持 12032 frames、实际输出恢复、直通、错误指纹拒绝与重置。与既有 Qt 模板使用相同模型控制核心。
- 两版 `--smoke-test <report>` 均退出0：20 个 native controls、重复名称/重排/消失的稳定 ID、最小和扩大窗口 bounds、Direct 默认、2个固定选项+5组方案通过，未枚举、打开或播放实际音频设备；窗口 smoke 是安全布局/事件验证，不代表实际播放体验验收。
- 实验/发布产物：`<local-validation-artifacts>`，包括两份 ZIP 与独立报告 verify-file.txt、verify-embedded.txt、smoke-file.txt、smoke-embedded.txt、independent-report.json，未将二进制提交仓库。

补充最终回归：实际 Qt Release 的 双耳处理验证模型 verify 报告与 Win32 文件/内嵌版 790 字节文本逐字一致。单独从 PE RCDATA 101 读取 2468 bytes 与发布外部 profiles.ophtune 逐字节相等（不是仅凭文件大小猜测）。另有实际原生 Gain 模型测试验证 Unicode 产品名和含中文/空格安装路径、文件/内嵌/无包启动、两类发布 API，以及真实混合调音、单/双 Bank、多轴与旧版 Qt 等编译回归 7/7；额外来源/能力/构建测试与最新综合测试通过。完整编辑器 Jest 47 suites / 337 tests 通过，隔离生产构建 build/ui-win32-application-20261223（main.180be54e.js）通过；未覆盖正在使用的前端。静态 CRT 原生版的源码生成组件全部统一 /MT；用户提供的外部 /MD 预编译静态库可能与之不兼容，按真实链接错误处理，不静默混用 CRT。未分别验证干净 VM、其他 Windows 版本、实际设备试听。
