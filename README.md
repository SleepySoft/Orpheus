# Orpheus

> 首发范围：本仓库包含通用框架、组件和已审核的示例素材。私有工程及初发未审核的测试资源不包含在内。

整体发布许可尚未确定；公开可见不等于授予额外使用、复制或再分发许可。第三方依赖保留各自许可和说明。


[English](README.en.md) | 简体中文

An intuitive, easily extensible audio processing framework based on visual programming, suitable for teaching and research, casual home use, and embeddable deployment.


# 作者的话


## 我为什么要做Orpheus

目前我就职于一家（可以算是）世界顶级的音频公司，在这里我学习到了音频处理的各种知识，也接触到了商业应用的各种音频模型。

公司有一套基于Simulink的可视化音频模型构建工具以及基于它之上的代码生成与调音系统。当然，由于商业限制，这一套工具显然是封闭的。

市面上也有类似的软件，比如AWE。它同样基于Matlab，而且，很不幸地，它的License非常贵，并且你想用它还得先有Matlab的License。

但我更忍受不了的是这类软件那简陋工业风的界面、臃肿的架构和代码、以及完全封闭的生态。我想要一个现代的、免费的、开放的、直观的工具，并且这个工具要有可玩性，而非只能在DSP设备上上部署。

我也调查了音频相关的开源项目和软件，但无一例外的，虽说专业性没问题，但在这个AI时代下还是显得太陈旧了。

于是我便设计了这个Orpheus。


## Orpheus的特性

这并不是一个单纯的Demo和玩具。我在设计Orpheus的时候充分考虑了教学以及商业应用上的特性，从一开始我就将其视为商业软件的挑战者。

- 调试仿真
- 专业音频组件：基础音效控制、FIR/IIR、NLMS、FFT、功率谱、......
- 分平台代码生成
- 连续内存、无动态内存分配设计
- 统一编码的参数与资源ID
- 调音接口
- ......

而且更cool的是，它并非是一个“工业风”的项目，它完全可以作为音频爱好者的玩具，融入日常的使用中。


### 现代的界面设计

我选择网页前端作为软件界面，让观感和手感更为柔和，避免“工业风”的感觉。

上方为功能菜单，下方为状态和log输出栏；左侧为组件，右侧为参数面板，左右均可折叠以及扩大显示区域。



### 学习友好设计

所有组件都有说明文档，点击其右上角“</>”标记即可打开。 也可以从[内置组件总览与索引](components/orpheus/builtin/README.md)按用途查找，比较源的区别与调试方式。

![ui](docs/img_ui_components_detail.png)

同时工程和节点还支持项目级别的笔记，在项目笔记中可以描述该组件在本项目中的实际用途。


本项目内置各种观测组件，可以方便地看到音频在经过某个组件后产生的变化，直观地观察到组件的效果。

![ui](docs/img_ui_diagram.png)


### 可玩性设计

没错，这套工具可以直接在Windows上玩调音。你可以定制你自己的、在平时听歌中就能使用的音效模型！

当然，为本项目编写一个虚拟驱动是不明智的，在这里我们需要另外一个软件：[VB-CABLE](https://vb-audio.com/Cable/)

它实现了虚拟声卡的功能，我们只需要将播放器的输出指定为CABLE Input，同时在我们的“音频采集”（device_in）组件中指定采集设备为CABLE Input，Orpheus就能“接管”播放器的声音。

![ui](docs/img_win_audio_devices.png)


同时在“设备输出”（device_out）组件中指定输出的设备（如耳机），我们就能听到我们自己调制的音效了！


### 工业应用设计

+ 自动生成C代码。

+ 统一的调试桥，可调试运行也可连接嵌入式设备

+ 框架及内置组件0动态分配内存

+ 针对调音参数进行设计的连续内存分布及大块内存数据传输机制


### AI友好设计

+ 文档齐全，以README.md + AGENTS.md，WHY、WHAT、HOW组织。

+ 提供SKILL，AGENT使用本系统0障碍。


# 以下是AI编写的文档

## 文档

- [`docs/README.md`](docs/README.md) — WHY/WHAT/HOW 文档导航。
- [`docs/WHY/00-index.md`](docs/WHY/00-index.md) — 存在理由、关键取舍与设计原则。
- [`docs/WHAT/00-index.md`](docs/WHAT/00-index.md) — 产品目标、核心需求、成功标准与范围边界。
- [`docs/HOW/00-index.md`](docs/HOW/00-index.md) — 技术栈、架构方案、关键机制与落地路线图。
- [`docs/HOW/roadmap.md`](docs/HOW/roadmap.md) — 当前实现状态、近期优先级与验收进度。
- [`docs/HOW/reference/observation-adapter.md`](docs/HOW/reference/observation-adapter.md) — 观测点、外部 Adapter 与生成图模块边界。
- [编译宏](docs/HOW/reference/compile-macros.md)、[数据片段](docs/HOW/reference/tuning-package.md#数据片段选中数据id的可移植快照)、[连续观测](docs/HOW/reference/offline-observation.md) — 实验工作台的三项独立基础能力。
- [`docs/HOW/reference/access-bridge.md`](docs/HOW/reference/access-bridge.md) — Runtime/生成代码共用的控制与观测访问桥。
- [`docs/HOW/reference/bridge-protocol.md`](docs/HOW/reference/bridge-protocol.md) — 半双工基线、全双工升级、可替换 Adapter 与日志 Sink。
- [`docs/HOW/reference/hlos-transport.md`](docs/HOW/reference/hlos-transport.md) — stdio、子进程、TCP 与本地 Pipe Adapter。
- [`docs/HOW/reference/execution-model.md`](docs/HOW/reference/execution-model.md) — 执行实现、执行触发（含主动推进 pacing）与访问端点的统一术语。
- [`docs/HOW/reference/timeline.md`](docs/HOW/reference/timeline.md) — 绝对样本时间、epoch、EOS、延迟与跨域漂移的时间线演进。
- [`docs/HOW/reference/v1.md`](docs/HOW/reference/v1.md) — 高层概念草稿。

## 一句话介绍

在电脑上像剪映一样直观地搭建音频系统，生成的代码却像手工写的嵌入式模块一样干净可控。

## 快速开始（单命令模式）

### 0. 安装构建工具链

构建需要 **CMake + Ninja + C/C++ 编译器**（编译器二选一）：

- **CMake**：https://cmake.org/download/（安装时勾选「Add CMake to system PATH」）。
- **Ninja**：`winget install Ninja-build.Ninja`（或 `pip install ninja`）。Ninja 不随 CMake / VS Build Tools 自动加入 PATH；缺它时 `cli build` 会报 `ninja: not found`。
- **编译器**，二选一：
  - **方案 A（MinGW，推荐）**：安装 Strawberry Perl（自带 GCC）：https://strawberryperl.com/ ，并把 `C:\Strawberry\c\bin` 加入 PATH。注意：PATH 里 Perl 自带的老 gcc 4.9.2 不可用，请用 Strawberry 的版本。
    本机 Runtime 和调试宿主静态链接 MinGW 运行库，避免启动时误用其他软件附带的同名 DLL；旧宿主遇到 `0xC0000139` 时请重新构建。
  - **方案 B（MSVC）**：Visual Studio 2022 Build Tools：https://my.visualstudio.com/Downloads?q=visual%20studio%202022&wt.mc_id=o~msft~vscom~older-downloads（勾选「使用 C++ 的桌面开发」）。**首次**配置请在「x64 Native Tools Command Prompt for VS 2022」中运行一次 `python -m orpheus_core.cli build`；之后任意终端均可——`cli build` 检测到 MSVC 会自动加载 VS 环境（`vcvars64.bat`），无需手动切换。项目已支持 MSVC 构建（UTF-8 源码与 DLL 命名已兼容）。

仓库完整验证固定使用 **Python 3.12 + Node.js 20 + MSVC x64**。安装这些工具后可在普通 PowerShell 中运行：

```powershell
./scripts/verify.ps1 -Python C:\path\to\python.exe
```

该脚本依次安装依赖、构建组件/runtime/C 测试工具、运行 CTest 与 pytest、运行 Jest、生成 UI 生产构建并执行 Playwright；Windows CI 执行同一入口。Python 包本身仍声明兼容 3.10+，但提交前基线以 3.12 为准。

```powershell
# 1. 安装 Python 工具链（含 HTTP 服务依赖）
pip install -e orpheus_core

# 2. 构建组件与运行时（需要 cmake + ninja + 编译器，见上）
python -m orpheus_core.cli build

# 3. 构建一次 UI 静态文件（之后前端不改就无需重复）
cd ui; npm install; npm run build; cd ..

# 4. 一条命令启动后端 + 网页，并自动打开浏览器
python serve.py --open        # 或: python -m orpheus_core.cli serve --open
# → http://127.0.0.1:8000 同时提供 API (/api) 和 UI (/)
```

**组件生成与构建是两步，但首次安装不需要手动生成。** 内置组件的 `generated/` 源码已随仓库提交，第 2 步只校验这些文件并编译，不会重写它们。修改使用 `interfaces` 的源码组件配置或生成器后，如果构建提示「生成器输出已变化」或「组件配置已变化或尚未生成」，在仓库根目录用同一个 Python 环境重新生成报错的组件，再重跑第 2 步。例如：

```powershell
python .\scripts\generate_component.py .\components\orpheus\builtin\bulk_relay\component.yaml
```

把示例中的 `component.yaml` 路径换成实际报错的组件。维护内置组件时，请把更新后的 `generated/` 一并提交。

PyCharm 调试：直接对根目录 `serve.py` 右键 Debug 即可，断点可命中 `orpheus_core/orpheus_core/server/` 内所有路由与编译代码。

前端开发调试时改用热更新模式：`cd ui && npm start`（:3000，自动代理到 :8000 的 API）。

```powershell
cd ui; npm run test:e2e       # Playwright：真实后端 + 浏览器核心流程
cd ..; python scripts/benchmark_graph.py --nodes 128 --blocks 1000
```

UI 使用流程：左上角「导入示例…」导入示例工程 → 画布编辑（拖拽组件、连线、右侧改参数，1.5s 防抖自动保存 / Ctrl+S 手动保存）→「编译」检查图 → 选择执行实现：

- **▶ 运行**（动态 Runtime）：按有效图自动选择执行触发。含设备组件时由声卡 callback 外部触发并持续到停止；无设备图由执行器主动推进，默认全速完成。输入输出自由组合：系统声音→处理→WAV 就是录制，WAV→处理→声卡就是播放。
- **⚙ 编译后运行**（代码生成路径）：生成独立 C 工程 → 静态编译 → 运行；与动态加载路径的输出有逐字节一致性测试保障。

“真实时长”不是第三种执行方式，而是**主动推进器的 pacing 子配置**：关闭时全速处理，开启时按墙钟等待，便于连续观察 Probe。外部节拍触发没有该配置。它不放进 `wav_in/signal_gen` 等 source 参数，因为这是本次执行器策略，不是图或组件语义。工具栏的本机/串口是访问端点。完整三轴层级模型见 `docs/HOW/reference/execution-model.md`。

生成工程将产品图实现编成 `orpheus_graph` 静态库：`include/orpheus_graph.h` 是用户 main/音频中断需要的唯一图入口，`src/orpheus_graph.c` 是直线初始化链与调用链且不做宿主 IO。`src/main.c` 仅为最小集成示例；BULK、消息、Task、stdio 链路等 PC 验证能力独立放在 `src/host_cli.c` / `orpheus_generated_cli`。画布中的无端口「访问桥」节点保存为顶层 `bridges`，当前支持 `uart + olink`；旧 `uart_link` 自动兼容迁移。统一 Pipe/UART/SHM/callback Bridge 与纯观测点迁移按路线图继续实现，设计见 `docs/HOW/reference/access-bridge.md` 和 `docs/HOW/reference/observation-adapter.md`。

「下载 zip」可导出整个工程目录。

**设备通路**：`音频采集`/`设备输出` 组件支持选择设备（下拉，含虚拟声卡如 VB-Cable）；采集源可选「系统声音（Loopback）」拦截其他应用播放的音频进图处理。

**场景化示例**：从 [12 个学习系列](examples/README.md) 新建工程。播放器包含音色、平衡、音量、淡变和静音；系统 EQ 提供有效滤波预设；节目电平均衡自带大小声/静音素材。进阶系列覆盖频域、自适应、控制、重分块、双 Task 宿主与部署。旧示例归档保留，详见各系列 README。

**统一组件包**：在画布中框选一组节点 → 工具栏「包装为复合组件」→ 自动生成边界端口并替换为单个实例节点；**双击实例**在独立标签页中打开内部图。源码、二进制和复合实现统一以组件 ID 引用，工程 `imports` 负责从任意相对目录或全局组件库解析；物理目录与逻辑图层次无关，编译时递归展开为原子图（Runtime 无感知）。

**组件配色**：紫色表示可打开的子图包，不受归属影响。非子图组件用蓝灰色表示内置／通用组件，用浅绿色表示工程／自定义组件；包内节点仍按各自类型和归属着色。

节点多时，在主图或组件内部页点工具栏「自动排布」。ELK 按数据依赖从左到右分层；触发线只帮助摆放没有数据依赖的节点，不改变数据流方向。「调用返回后提交」的标量历史写回线不参与分层，作为虚线从上方绕回。操作和拖动一样只保存当前页的布局坐标，不改接线、执行顺序，也不展开下一级组件。

画布端口和音频 Buffer 的规格说明有固定的显示区，后台校验更新文字时不会挤动画布；悬停可查看完整信息。

**独立模块交付**：`imports` 可通过 `{package: ../模块目录, component: 组件ID}` 引用另一交付目录的公开定义。用 `module-check` 独立检查公开端口与内部数据接线；需要完整编译或运行时，由模块自己的验收工程提供输入、输出和时钟。参见[独立交付与集成](docs/HOW/reference/component-packages.md#独立交付与集成)。

复合组件可通过 manifest 的 `parameters[].maps_to/direction` 公开内部参数与控制点；实例参数可覆盖内部默认值，顶层控制链可跨递归子图映射。工程支持多 Task 独立入口，跨 Task 音频通过 `async_bridge` 固定容量 SPSC Ring Buffer 传递。带 `lesson` 的课程工程会显示「教学」入口，可执行结构化自动检查。

调试临时改线时可开启工具栏「调试旁路」（切换后立即保存）：完全孤立的节点，以及存在有效时钟源时未接入任何时钟源的残留音频流，会保留在画布与 `project.yaml` 中但不进入执行计划。保留执行的有效链路仍执行端口类型、通道、Task、时钟与平台校验；编译/运行日志会列出跳过的节点，关闭开关即恢复严格编译。
命令行可用 `python -m orpheus_core.cli compile <project.yaml> --debug` 临时开启，或用 `--strict` 临时覆盖工程设置；两者都不会改写工程文件。

- 工程持久化在 `workspace/<工程名>/`（已 gitignore）；`project.yaml` 保存顶层图和 imports，复合/源码/二进制组件定义及 assets 可放在工程内任意相对目录。
- 全局组件库与工程私有组件使用同一组件 ID/manifest 机制；物理目录不表达逻辑层次，Resolver 按 imports 解析并在编译前递归展开。
- 后端 API：`GET/PUT /api/projects/{name}`、`POST .../compile`、`POST .../run`、`GET .../download`、`GET /api/components` 等，见 `orpheus_core/orpheus_core/server/app.py`。
- 当前验证基线：pytest 266 项通过、1 项跳过、CTest 7 项通过、Jest 17 项通过、Playwright 2 项核心流程通过；以 CI 实际结果为准。
