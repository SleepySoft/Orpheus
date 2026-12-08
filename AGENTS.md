# AGENTS.md — Orpheus 仓库上下文

> 给在此仓库工作的 AI/人类协作者：先读本文，再按需深入 `docs/` 与 `SKILL/SKILL.md`。

## 项目是什么

**Orpheus** 是一个基于可视化编程的音频处理框架：用户在图形界面（React + React Flow）上拖放组件、连线、调参，工程以 YAML 描述；编译为执行计划（plan）后，由 C++ Runtime 动态加载 C ABI 组件（PC 实时/离线运行），或生成独立、可读、可编译的 C/C++ 工程（嵌入式部署路径）。

一句话定位：*"在电脑上像剪映一样直观地搭音频系统，生成的代码却像手工写的嵌入式模块一样干净可控。"*

中文优先：组件显示名（`name`）、提示与错误信息均为中文。

## 技术栈

| 层 | 选型 |
|---|---|
| UI | TypeScript 风格 React 18 + React Flow 11（CRA，`ui/`） |
| 后端/编排 | Python 3.10+，FastAPI + uvicorn（`orpheus_core/`） |
| 实时运行时 | C++11，CMake + Ninja + MSVC（`orpheus_runtime/`；builder 自动定位 vcvars64） |
| 组件 | C11（入口经 `ORPHEUS_ENTRY_NAME` 宏导出 C ABI），允许 C++11 |
| 音频后端 | miniaudio（vendored，`third_party/`） |
| 工程格式 | 目录工程（`project.yaml` + imports + 组件定义 + assets）+ JSON Schema 校验 |
| 测试 | pytest（Python）、C++ ABI smoke test、动态/生成双路径一致性测试 |

## 目录结构速查

| 路径 | 内容 |
|---|---|
| `orpheus_abi/include/orpheus_abi.h` | **C ABI 契约**：组件与 Runtime 之间唯一接口（descriptor / ports / parameters / process） |
| `orpheus_abi/{include,src}/orpheus_olink.*` | **OLINK 成帧层**（COBS+CRC16，C99 无依赖）：消息上串口；Python 镜像在 `orpheus_core/link/olink.py` |
| `components/orpheus/builtin/<name>/` | 组件：`component.yaml` + `src/*.c` + `include/*.h` + `CMakeLists.txt` |
| `orpheus_core/orpheus_core/` | Python：`registry` / `compiler` / `builder` / `generator` / `subgraph` / `server` / `link`（OLINK+串口） / `cli` |
| `orpheus_core/tests/` | pytest 测试（server API、子组件展开、可变引脚、时钟/速率） |
| `orpheus_runtime/` | C++：`runtime.cpp`（执行引擎）、`rt_host.cpp`（实时设备宿主）、`main.cpp`（文件宿主）、`wav_io` |
| `ui/src/` | React 前端：`App.js` 主控、`widgets.js` 参数控件注册表、`nodeWidgets.js` 节点本体注册表、`graphUtils.js` |
| `examples/*.yaml` | 示例工程（可导入 UI） |
| `workspace/<name>/` | 用户目录工程：`project.yaml` 顶层图，imports 指向组件定义与资源（已 gitignore） |
| `docs/` | `WHAT.md`（需求）、`HOW.md`（架构+实现记录）、`IMPLEMENTATION_PLAN.md`、`implementation_log.md` |
| `SKILL/SKILL.md` | 仓库专用开发技能：组件开发、调试、红线清单 |

## 核心架构要点（先理解再动手）

### 两条执行路径（共享同一份组件源码与 ABI）

1. **动态加载路径（UI「▶ 运行」）**：图编译只产出 plan.json（拓扑、Buffer 分配、端口签名），组件预编译为 DLL，`orpheus_runtime` / `orpheus_rt_host` LoadLibrary 经 C ABI 调用。编辑-运行循环零 C 编译。
2. **代码生成路径（UI「⚙ 编译后运行」）**：`cli generate [--target win|dsp]` 展开为独立 C 工程（CMake），静态编译，无 DLL、无 Python 依赖，可交叉编译。产品图实现为独立 `orpheus_graph` 静态库（`orpheus_graph.c/.h`，无宿主 IO）；`main.c` 是最小示例，复杂 PC 验证在 `host_cli.c`。宿主形态由平台解析决定：**win**（图含 device_in/out）→ miniaudio 实时宿主（`orpheus_core/orpheus_core/templates/host_win.c` 模板，协议与 rt_host 一致，生成即可 PC 直连声卡运行）；**dsp**（embed_in/out）→ 文件时钟骨架 + `platform_io.c` 适配模板。观测边界见 `docs/HOW/reference/observation-adapter.md`，Runtime/生成代码统一访问桥见 `docs/HOW/reference/access-bridge.md`。

两条路径要求**逐字节一致**（有自动化一致性测试：`test_generated_run_matches_dynamic_run`）。

运行术语使用三轴层级模型（`docs/HOW/reference/execution-model.md`）：执行实现=动态 Runtime/生成代码；执行触发=外部节拍/主动推进（由图与宿主推导），主动推进再含 pacing=全速/按现实时间；访问端点=本机/串口/其它 Bridge。`clock_source/clock_domain` 属于图时间线（`docs/HOW/reference/timeline.md`），不是运行模式。禁止把“串口”“真实时长”或“WAV”称为第三种执行方式。

### 组件模型

- 每个组件有 `component.yaml` manifest：id/name/category、sources、ports、parameters（含 `update_policy`、`affects_signature`）、memory、execution。
- 端口可引用参数实现可变签名：`channels: param:channels`、`count: param:channels`，编译期展开（如 `out0..outN-1`）。影响签名的参数必须是 `restart_required`。
- 多端口组件：`ctx->inputs[]/outputs[]` 槽位按 manifest 端口声明顺序绑定；**未连接引脚为 NULL，process 必须判空**。
- 统一组件包：图节点始终以裸组件 ID 引用；source/binary/composite 仅实现形式不同。`imports` 可从任意工程内相对路径或全局组件 ID 解析定义，物理目录不表达逻辑层次；`flatten_project` 递归展开 composite 为纯原子图。旧 `sub:`/内嵌 `subcomponents` 仅保留兼容读取。

### 运行时与宿主

- 时钟域：组件 manifest 声明 `clock_source: true` + `clock_domain`（device/file）；时钟源组件是域根。Task 在 plan 中显式建模为 `tasks[]`，各自有节点拓扑序、tick 与 period；旧全局调度入口继续保留。
- 速率调整：`scheduling.divisor` 表达式让节点每 N 块触发一次（`downrate` / `resample` 组件）。
- **静态调度表**：compiler 把每个节点的触发间隔折算为图速率帧（`frames×图速率/节点流速率`），推导 `plan.schedule = {tick: GCD, periods: {node: 周期}}` 落入 plan；宿主（main/rt_host/生成宿主）按 `tick` 推进，runtime/生成代码按 `(block_counter+1) % period == 0` 触发。单速率图 tick==block_size、period==divisor（行为不变）。跨速率合流（`scheduling.merge`，如 rate_sync）的输入边标记 `rate_bridge`：深度=合流量子（LCM），生产者写 staging、骨架按写游标滚入桥接 buffer，merge 节点同步点整块读。时钟链不匹配编译期报错。设计：`docs/HOW/reference/clock-scheduling.md`；测试 `orpheus_core/tests/test_static_schedule.py`。
- **绝对块时间**：ABI v4 的 `OrpheusProcessContext` 含 `frame_index/epoch/valid_frames/timeline_flags`；动态 Runtime 与生成图按节点所属速率域填写本地绝对帧，`timestamp` 由帧位置和采样率派生，首次实际触发带 `DISCONTINUITY`。reset/seek/EOS 和跨桥时间元数据仍按 `docs/HOW/reference/timeline.md` 后续阶段实现。
- **多 Task 与异步桥**：plan 同时保留全局兼容调度和 `tasks[]` 局部入口；Runtime 提供 `process_task`，生成工程导出 `orpheus_generated_process_task_<id>`。普通跨 Task 音频边编译期拒绝，必须接入 `async_bridge`（或既有 `rate_sync` 合流点）；桥接数据面为固定容量 SPSC Ring Buffer，带水位/欠载/溢出探针。设计：`docs/HOW/reference/multitask-runtime.md`；测试 `orpheus_core/tests/test_async_bridge.py`。
- **SPORT Boundary 与外部触发**：`adsp21593` 目标支持 `sport_tdm_in/out` + 顶层 `clock_domains/trigger_groups/sport_bindings`；生成具名 DMA IO wrapper 和带 `epoch/frame_index/sequence` 的 Task 入口，slot/格式转换静态展开。多时钟图必须调用各 Task 入口，不可使用全局 process。设计：`docs/HOW/reference/sport-boundary.md`；测试 `orpheus_core/tests/test_sport_integration.py`。
- `rt_host` 实时协议：stdin `SET <node> <param> <value>` / `GET` / `STOP`；stdout `LOG ...` 为生命周期日志，`PROBE <node> <param> <value>` 为探针上报。生成的 win 宿主（host_win.c）讲同一协议，生成 exe 可直接接入 RtSession/UI 实时面板。
- **目标平台与 alter**：组件 manifest 可选 `platforms`（如 device_in/out=[win]、embed_in/out=[dsp]，缺省=全平台）；工程顶层 `target`（auto/win/dsp），节点级 `alters` 声明替代组（同接口、占同一槽位，按平台激活一个成员）。`resolve.py` 做合规校验与整链平台可达性判定（并集→交集→选成员→边重映射），编译器 `compile(project, target)` 先解析后编译。UI 自动按 alters 连通组绘制「N 选 1」框；Windows/DSP 节点分别使用蓝/琥珀色条和文字徽标。示例：`examples/pc_dsp_dual_target.yaml`。
- **Access Bridge（设备调音）**：工程顶层 `bridges` 是部署事实，画布无端口「访问桥」节点是配置投影；legacy `uart_link` 自动迁移。统一 Bridge 以半双工单 outstanding CALL 为最低基线，全双工按能力开启主动通知与流水化；Transport/Codec/Log Sink 可替换。当前 Python `BridgeSession` 核心与 `uart + olink` 已贯通；HLOS 已提供 stdio/process、TCP、Windows Named Pipe/POSIX Unix Socket Adapter 和 LengthPrefixCodec，运行日志写入工程 `logs/`；本机文本 `RtSession` 后续由二进制 Pipe Endpoint 替换。设计见 `docs/HOW/reference/access-bridge.md` / `docs/HOW/reference/bridge-protocol.md` / `docs/HOW/reference/hlos-transport.md`。
- **控制参数链路**：工程顶层 `control_connections`（`node:param` → `node:param`）声明参数驱动；manifest 参数可声明 `bindable`（目标，禁 affects_signature/restart_required）/ `control_source`（源，须可读）/ `shape`（维度表达式，如 `matrix_mul.matrix: [param:rows, param:cols]`）。compiler 校验（策略/签名约束、类型与 shape 严格相等、禁隐式转换、目标唯一不重复）后产出 `plan.control_links`；**动态路径** runtime 每图块末尾两相快照 `control_tick`（先全读后全写，每链 1 块延迟，闭环合法）；**生成路径** generator 在 `orpheus_generated_process` 末尾生成等价 `control_tick()`（静态分配、直线代码），双路径逐字节一致（`test_generated_run_matches_dynamic_run_with_control_link`）。运行期执行 float/int/bool 标量 + string 透传（256B 上限），count>1 数组链仅编译期校验。UI：工具栏「控制链路」开关（默认关=界面与旧版一致），控制 handle 为橙色方形（`ctl:<param>` id）、虚线动画边 + 形状标注（失配标红），onConnect 做源/目标/类型/shape 校验。示例 `examples/control_link_demo.yaml`；设计 `docs/HOW/reference/control-links.md`；测试 `orpheus_core/tests/test_control_links.py`。UI 控件注册表在 `widgets.js`/`nodeWidgets.js`，控制边组件在 `ui/src/ControlEdge.js`。
- **复合组件公开参数**：component manifest 的 `parameters[].maps_to/direction` 把实例参数/控制点映射到直接子实例；允许递归穿透到原子参数，flatten 后映射为 `<实例>__<节点>:<参数>`。
- **外部参考模型 模型对齐**：ASM 与 参考工程 B out 生成代码的已验证映射、字段数量和哈希见 `docs/HOW/reference/external-models/model-alignment.md`。新增 `rnc_mimo_nlms`（12×8×125）与 `soft_clipper`，TOP 数组统一用 `scripts/extract_external_model_top.py` 提取。
- **教学包**：工程顶层 `lesson` 可声明 `steps` 与结构检查 `checks`；后端 `/api/projects/{name}/lesson/check` 在扁平图/plan 上执行规则，UI 仅对含 lesson 的工程显示「教学」入口。参考工程 A 示例自带 5 条可执行检查。
- **调试旁路**：工程顶层 `debug_mode: true` 时，compiler 在工程副本上裁剪完全孤立节点和未接入有效时钟源的残留流，plan 通过 `ignored_nodes` 报告；画布/YAML 不删除节点，保留执行的有效流仍走完整硬校验。默认关闭。

## 常用命令（Windows PowerShell）

```powershell
python serve.py                       # 启动后端+UI：http://127.0.0.1:8000（同域 API + ui/build）
python -m orpheus_core.cli build      # 构建全部组件 + runtime（cmake -G Ninja）
python -m orpheus_core.cli compile <project.yaml> [--target win|dsp] [--debug|--strict]
python -m orpheus_core.cli generate <project.yaml> <out_dir> [--target win|dsp] [--debug|--strict]   # 生成独立 C 工程
python -m pytest orpheus_core/tests/  # 全部后端测试
cd ui; npm run build                  # 前端改动后必须重新构建，serve 才托管新版本
cd ui; npm test -- --watchAll=false   # 前端纯函数测试（jest，如 graphUtils.test.js）
cd ui; npm run test:e2e               # Playwright 核心流程（自动启动 :8000）
python scripts/benchmark_graph.py --nodes 128 --blocks 1000  # 大图编译/块延迟基线
cd ui; npm start                      # 前端热更新（:3000，代理到 :8000 API）
```

## 开发红线（踩过的坑，违反必出 bug）

1. **实时路径禁令**：组件 `process` 中禁止 malloc/free/new/delete、阻塞锁、文件/网络 IO、printf、异常传播。日志只在 create/prepare/destroy/set_parameter 中输出；实时线程内输出走 PROBE 上报。
2. **编码**：源码一律 UTF-8 无 BOM + LF。禁止用 PowerShell `Get-Content`/`Set-Content` 改写源码（默认 GBK 会毁中文注释/字符串）；Python 子进程管道必须 `encoding="utf-8"`。
3. **工具链**：首选 MSVC（`cli build`/builder 自动定位 vcvars64；以 `build/CMakeCache.txt` 的 `CMAKE_C_COMPILER` 为准；生成工程 configure 需显式传编译器）。PATH 里 Perl 自带的 gcc 4.9.2 不可用。MSVC C 模式无 C11 `_Atomic` 关键字：C 源码用 atomics 需照抄 `orpheus_abi/src/bridge_bulk.c` 的 Interlocked 兼容层；强制包含头文件 MSVC 用 `/FI`（cl 忽略 `-include`）。
4. **组件入口符号**：组件 .c 的 ABI 入口必须用 `ORPHEUS_ENTRY_NAME` 宏包裹（缺省 `orpheus_get_interface`），否则静态链接多组件符号冲突崩溃。新组件照抄现有组件写法。
5. **设备回调周期 ≠ 图块长**：rt_host 回调里必须按 block_size 分块处理（参考 `rt_host.cpp`），设备周期请求下限 10ms。
6. **编码中文注释**：所有新代码注释/字符串按仓库惯例用中文。
7. **固定选拍与同速重分块优先复用内置组件**：纯触发分频/跳拍用 `trigger_selector`；同一 Task 内按选定节拍把音频改为另一固定块长并交付，用 `audio_reblock`。已有组件能满足契约时不得另造实现、在算法内计数跳拍，或改变 Task 基础节拍迁就局部支路。例外须说明现有组件不能满足的具体契约，见[驱动入口与 Buffer 分离设计](docs/HOW/reference/drive-entry-buffer-design.md#选拍重分块音频供数与纯触发合成交付)。

## 典型工作流

- **提交约定**：今后每次完成修改并通过相应验证后，自动在对应 Git 仓库提交本次改动，无需再次询问；涉及独立研究工程时分别提交。只提交本任务相关改动，不混入他人编辑。用户明确要求暂不提交时除外；默认不推送远端，验证失败须如实说明。
- **加组件**：复制最相近的现有组件目录（如 `components/orpheus/builtin/gain/`）→ 改 id/name/manifest/实现 → `cli build` → 写示例工程验证（对照 `examples/`）。
- **改 UI**：编辑 `ui/src/` → `npm run build` → serve 托管即更新。参数控件走 `widgets.js` 注册表；节点本体定制走 `nodeWidgets.js`。
- **改编译/运行逻辑**：Python 侧改完跑 `pytest orpheus_core/tests/`；C++ 侧改完用 `cmake --build build` 重建 runtime/host 并跑相关 e2e/一致性测试。
- **改后端 API**：路由集中在 `orpheus_core/orpheus_core/server/app.py`（前缀 `/api`），测试在 `orpheus_core/tests/test_server*.py`。

## 测试约定

- 后端：`python -m pytest orpheus_core/tests/`（覆盖 server API、子组件展开、可变引脚、时钟/速率、平台解析与 win 宿主生成、双路径一致性）。
- C++：`tests/abi_smoke.c` ABI 冒烟测试；组件一致性靠 Python e2e 脚本（`scripts/`）。
- 新增组件应有数值正确性验证（示例工程或 pytest）。

## 深入阅读

- `docs/README.md`：WHY/WHAT/HOW 文档导航。
- `docs/WHY/00-index.md`：存在理由、关键取舍与设计原则。
- `docs/WHAT/00-index.md`：产品目标、核心需求、成功标准、非目标。
- `docs/HOW/00-index.md`：技术栈、架构、ABI、控制协议、代码生成、已实现特性（v0.1 ~ v1）。
- `docs/HOW/reference/execution-model.md`：执行实现、执行触发（含主动推进 pacing）、访问端点的统一运行术语。
- `docs/HOW/reference/timeline.md`：绝对样本时间、epoch/EOS、延迟和跨域漂移的时间线演进。
- `docs/HOW/reference/bridge-protocol.md`：半双工 Core Profile、全双工/HLOS 扩展、Adapter 与日志职责。
- `docs/HOW/reference/hlos-transport.md`：HLOS stdio/process、TCP、本地 Pipe Adapter 与 REST 接入。
- `docs/HOW/implementation-plan.md` + `docs/HOW/implementation-log.md`：阶段计划与进度。
- `SKILL/SKILL.md`：开发技能（红线清单、任务索引）。
