---
name: orpheus
description: Orpheus 音频图引擎的开发指南：编写/修改 C 组件（C ABI、manifest、可变引脚、UI 控件元数据）、外部 C/C++ 模型的源码语义切分与功能架构蒸馏、跨核与多 Task 算法重组、Algorithm IR、图编译、Runtime、后端 API、UI 联动、实时音频宿主和代码生成。模型蒸馏以可考察、可学习为目标，优先拆为小组件乃至基础运算组件，用可展开复合图呈现计算与状态，避免整体定制黑盒。当任务涉及 AI 设计/创建音频工程、使用内置组件、离线运行、观测/记录、调试或参数迭代，或 Orpheus 组件开发、完整算法蒸馏、算法教学与基础组件拆解、生成代码局部分析、目录工程、执行/生成双路径或音频与控制链路建模时使用。
---

# Orpheus 开发指南

可视化音频处理框架：YAML 工程图 → 编译为执行计划 → C ABI 组件（DLL 动态加载或静态代码生成）。技术栈：C11/C++11（CMake+Ninja+本机工具链，Windows 优先 MSVC）、Python 3.12（FastAPI 后端）、React（CRA + React Flow UI）。

## 使用 Orpheus 设计、验证和观测音频工程（AI 操作入口）

如果用户要求设计音频图、选择组件、运行工程、记录或观察输出、迭代参数，先读 [AI 音频图设计与证据闭环](references/ai-graph-workflow.md)。这是使用者工作流；无需改动框架、重写 C 组件或蒸馏原模型即可开始。先确认目标、实际工程、组件契约与输入，再做严格验证、受控离线运行和证据核验；设计与调音分开，未实测的声学／听感结论不得宣称完成。

当前实验基础能力：同一普通图使用[编译宏](../docs/HOW/reference/compile-macros.md)选择有效分支；通过[调音数据片段](../docs/HOW/reference/tuning-package.md)选择并导出实际注册的可重放 ID、部分加载而不覆盖未选项；使用[连续观测](../docs/HOW/reference/offline-observation.md)记录明确的输出发布事件或离线块末数值快照。完整实验计划/批量网格与多进程工作台属于后续设计，不可将现有三项功能宣称为完整实验编排。

## 目录结构速查

| 路径 | 内容 |
|---|---|
| `orpheus_abi/include/orpheus_abi.h` | C ABI 契约（组件与 Runtime 之间唯一接口） |
| `components/orpheus/builtin/<name>/` | 组件：`component.yaml` + `src/*.c` + `include/*.h` + `CMakeLists.txt` |
| `orpheus_core/orpheus_core/` | Python：registry / compiler / builder / generator / subgraph / server / cli |
| `orpheus_runtime/` | C++：runtime 引擎、`orpheus_runtime.exe`（文件宿主）、`orpheus_rt_host.exe`（设备宿主） |
| `ui/src/` | React 前端（App.js 主控、widgets.js 控件注册表、nodeWidgets.js 节点本体注册表） |
| `examples/*.yaml` | 示例工程；`workspace/<name>/project.yaml` 用户工程（gitignored） |

## 常用命令

```powershell
python serve.py                    # 启动后端+UI（http://127.0.0.1:8000），PyCharm 可直接 Debug
python -m orpheus_core.cli build   # 构建全部组件 + runtime（cmake -G Ninja）
python -m pytest orpheus_core/tests/   # 后端全量测试（数量以 CI 输出为准）
cd ui; npm run build               # 前端改动后必须重新构建，serve 才托管新版本
cd ui; npm run test:e2e            # Playwright：真实后端 + 浏览器核心流程
```

环境注意（2026-08-06）：

- Python 必须 ≥3.10（`dev` conda 环境是 3.8，不可用；用 `py310` 或 `base`）。`orpheus_core` 需在目标环境 `pip install -e "orpheus_core[dev]"`。
- CMake/Ninja 由 VS 2022 自带（`Common7\IDE\CommonExtensions\Microsoft\CMake\{CMake\bin,Ninja}`），已加入用户 PATH；`cli build` 检测到 MSVC 后自动加载 vcvars64，普通终端可直接构建。
- `cli build`（无参数）会顺带重建 `orpheus_runtime`/`orpheus_rt_host`；组件与 runtime 必须同代重建，否则 ABI 不匹配（新组件读旧 runtime 的 `OrpheusConfig.state_block` 属越界读，会导致 balance 等组件行为异常）。

## 红线（违反必出 bug，都是踩过的坑）

1. **实时路径禁令**：组件 `process` 中禁止 malloc/free、阻塞锁、文件/网络 IO、printf、异常。日志只在 create/prepare/destroy/set_parameter 里输出。
2. **编码**：源码一律 UTF-8 无 BOM + LF。禁止用 PowerShell `Get-Content/Set-Content` 改源码（默认 GBK 会毁中文）。子进程管道必须 `encoding="utf-8"`。
3. **工具链**：PATH 里 Perl 自带的 gcc 4.9.2 不可用；用 Strawberry GCC（主构建 `build/CMakeCache.txt` 的 `CMAKE_C_COMPILER` 为准，生成工程 configure 要显式传）。
4. **组件入口符号**：组件 .c 的入口必须是 `ORPHEUS_ENTRY_NAME` 宏包裹的函数（缺省 `orpheus_get_interface`），否则静态链接时多组件符号冲突崩溃。新组件照抄现有组件写法。
5. **Buffer 绑定按端口 ID**：多端口组件的 `ctx->inputs[]/outputs[]` 槽位对应 manifest 端口声明顺序（可变端口展开后）；未连接引脚为 NULL，process 必须判空。
6. **设备回调周期 ≠ 图块长**：回调里必须按 block_size 分块处理（参考 rt_host.cpp），周期请求下限 10ms。
7. **ABI v2 状态结构体公开**：新组件（或迁移组件）状态结构体必须放进 `include/` 头文件并在 manifest 声明 `state_type`（生成器按类型拼接 `g_arena`）；`create` 使用 `config->state_block` 下发的内存块，`destroy` 不再 `free`。
8. **可寻址槽用一行宏注册**：`ORPHEUS_REG_SLOT` / `ORPHEUS_REG_ARRAY` 注册 SETTING/PROBE/BULK 等槽（key 与 manifest 参数 id 对齐）；标量槽由 Runtime 直读直写，数组槽回退 `get_parameter` 回调。详见 `references/abi-v2-registration.md`。
9. **生成路径三件事**：MSVC 生成工程必须 `/utf-8`（中文 STRING 字面量否则编译错）；float/int 参数按 manifest 类型下发（字符串会被 prepare 忽略）；节点 id 会清洗为合法 C 标识符（含 `.`），用户命名别用特殊字符。
10. **组件文档纪律**：凡需要外部配合才能正确工作的行为（如依赖外部 tick 驱动才推进、需要上游先交付再触发、前置端口/控制链依赖），以及一切不符合直觉的行为（同拍多入口的结算顺序、首拍只登记不上报、某值既是"未开始"又是"刚完成"、计时中重入被忽略等），必须在组件 README 的"参数如何理解与常见错误"一节写明，不能只在代码注释里。新组件/改语义时用 `build/write_component_readmes.py`（NOTES 字典按组件名登记三段叙述）重新生成 README。

## ABI v2：资源槽注册（2026-08-06 落地）

统一内存拼接分配：动态路径按 `descriptor.state_size` 切片下发，生成路径按 `state_type` 类型拼接 `g_arena`；组件在 `register_slots` 里用一行宏把"地址/类型/说明"注册给 Runtime，Runtime 建槽表并做边界校验。

- 设计全文：`docs/HOW/reference/registry.md`（槽模型、32 位 ID、边界检测、聚合布局、实证修正）。
- 现有内置组件均遵循公开状态/arena 契约；资源槽按组件需要注册，旧回调仅作为兼容兜底。
- 写新组件：见 `references/abi-v2-registration.md` 的检查清单。

## 模型蒸馏：源码切分 → 契约定界 → 递归展开 → 叶子实现 → 向上集成

当任务涉及外部/公司 C/C++ 模型、生成代码、TOP/RTC 参数、多个 Runtime/TID 或完整算法蒸馏时，**必须先读** `references/distill-model.md`。以下规则不可省略：

### 主流程与推进约束

**每一层只回答一种问题**：集成层只展示功能模块如何通过公开接口协作；
打开模块后再展示该职责如何分解。内部依赖、运算和调用顺序由模块自己维护，
不能把内部节点名或调度细节泄露到消费者。先用两层真实、可编译的图验证此原则。

**先确定蒸馏意图**：默认恢复功能与架构，不默认逐位复刻原部署。核、Runtime、线程和 TID
是源码定位与触发证据，不是目标组件边界。同一算法散落在不同入口时应重新聚合，
一个入口混装多个功能时应按功能拆开。除非用户要求兼容原时序，不把通信延迟、
物理握手、硬件中断或跨核打包变成目标图的必需模块。
开工前约定活动场景、必须保留的状态与时序、验证方式和交付级别；按功能职责、数据契约和状态归属划分子模块。
结构基线与完整蒸馏使用不同的收口条件，详见 [模型蒸馏参考](references/distill-model.md#7-完成条件与旧格式)。

**可学习性是蒸馏验收要求**：不仅要求结果正确，还要让使用者能展开图考察、
理解和修改算法。能拆成有教学意义的小组件乃至基础组件，就不封装为整体定制C核；
选择、比较、加减乘除、查表、限幅及有意义的状态更新应优先在图上显式表达。
对外用复合组件组织功能，对内保留真实运算和状态流向，说明历史由谁持有、
何时更新或冻结。先给出基础运算子图，再核验源码语义、实现并对拍；
保持同次调用内的原顺序，不因拆分引入额外块延迟。定制原子核必须说明为何
继续拆分不利于理解或无法可靠保持语义，不能以原代码是一个函数、实现方便
或数值已经对齐作为停止依据；已有定制核也应按此标准重新评估。
不要求机械展开所有FIR乘加或FFT蝶形，但不能用“原子算法”掩盖仍可学习的复合职责。

1. 首轮先工具扫描源码结构，按函数及函数内子系统/语法块划分分析单元，建立可再生的本地碎片文件和权威索引，见 `references/distill-model.md` 的 1.1～1.2。索引保留层次、用途、源码范围/hash、依赖、接口与状态；未知显式标记，不预先精读全模型。后续只读当前单元文件及必要直接依赖，不再通读原始大文件；碎片失效或缺失时局部重建，不能静默回退全量阅读。
2. 对每个模块递归执行“确认契约 → 判定叶子 → 非叶建立子图和连接 → 处理各子模块 → 返回父层验收”。外部接口明确不等于内部展开完成；函数只是初始定位，不强制一函数一节点，调用关系不是数据连接。
3. 可模拟的音频边界使用 `orpheus.builtin.placeholder`：配置端口名称/方向/各端口通道数，明确路由透传或置零，不为每个占位节点写 C。无法合法模拟的边界保留 `package_type: placeholder`，编译仍硬阻断。
4. 每个节点用 `todos` 记录源码索引、意图、下一步、验收与阻塞；每轮通过 `cli todos <工程> --json` 枚举，UI 左侧 TODO 可定位编辑。清单覆盖未实例化子图定义，不靠搜索注释猜任务。
5. 叶子必须有源码依据：已匹配标准组件，或职责/接口/状态明确、进一步拆分无有用架构的原子算法。尚未分析、已有TODO、源码长、预算不足均不是叶子理由；非叶占位必须继续展开，不能仅套一层子组件。结构状态与实现状态分开记录，候选不冒充 verified。
6. 按约定验证功能、接口和目标架构；静态骨架阶段不以逐块数据变化、原硬件时序或完整数值对拍作为接线前置。要求等价时再逐级对拍；骨架运行不是算法等价，动态/生成一致也不等于与外部参考一致。
7. 完整请求不得停在索引、报告或局部切片。每个工作单元交付实现/测试证据或明确 blocker；继续全部可推进项，局部阻塞不停止独立模块。无新证据不重复扫描全模型。
8. 递归沿功能归属层次，不沿反馈边无限追踪；共享定义和实例状态分别记录。工作项/父层返回检查/未展开前沿持久化到现有索引，当前只加载必要全局约束、父契约、本模块和直接依赖。长链按稳定数据契约切段，预算耗尽只保存断点，不改变叶子或完成判定。
9. 父层结构完成须所有范围内子模块结构明确且连接/状态覆盖闭合；实现完成还须子模块及父层集成验证。发现边界变化时修订契约，仅使相关依赖失效。按源码、契约版本、配置和状态实例复用已有结论，不凭函数名复用。

### 阶段 1：骨架验收

阶段 1 的交付不是入口清单或一张能打开的图。必须按 `references/distill-model.md` 的 **3.4 阶段 1 验收标准**逐项检查：

- 有足够的业务/算法层次、真实端口和有读写证据的串并联；已确认的连线不得因局部未知而整体留空。
- 遍历全部活动分支到有依据的叶子；每个复合占位都有展开结果或明确未完成边界。顶层连通、零孤立节点、TODO齐全均不能证明递归结构完整。
- 权威索引与节点 TODO 可恢复；“尚未检查”是待办，同一根因的阻塞只集中记录一次，不能当作多个框架缺口。
- 以非零输入实际验证桩的预期行为与输出契约；局部切片跑通不代替整图的结构验收，更不代表算法等价。
- 实测保存并重新加载，确认接口、连线与 TODO 保留；共享定义还要验证父/子工程看到同一修改。用户仍在使用的检查服务不得悄悄关闭。
- 按“通过 / 有条件通过 / 未通过”报告；严格研究边界尚未降解时，明确哪些结构与切片已验收、哪些整图运行未验收，不笼统宣称阶段或模型完成。

### 实现选择顺序

1. **已有通用组件直接复用**：先搜索 builtin、相邻示例和组件 README，确认语义、状态和数值边界都匹配。
2. **通用组件组合**：能由 FIR/IIR/matrix/mixer/delay/rate/bridge 等组合表达时，做 composite，不写专用 C。
3. **新增通用组件**：现有组件不够但算法可跨项目复用时，设计通用参数/端口/状态 API，放入 `components/orpheus/builtin/`，补 README、数值测试和动态/生成一致性测试。
4. **项目独有组件**：项目特有或组合代价不合理时使用，简短记录理由；不要为证明“无法泛化”无限消耗分析。手写源码必须放在非生成路径。平台加速实现替换为通用组件时，验证定点格式、舍入/饱和、系数/状态布局和延迟。

### 图语义红线

- 先画触发树：同一音频源派生的工作优先归入一个目标音频 Task，以分频、降采样、SRC、组块/窗口表达关系；原 TID 不自动成为独立时钟或异步 Task。独立设备时钟、外部事件或目标部署确需并发时，才按实际边界使用 Task/bridge。
- 区分 `downrate`（同采样率积累超块）、`resample`（整数降采样）、`rate_sync`（同速率不同批次对齐）及窗口/拆块。有理比 SRC、上采样不能拿整数降采样器代替；现有组件缺接口时用有端口的严格占位接出静态关系并记录缺口，不退回全图无连线。
- 用户明确“先关联音频”时，非音频估计、矩阵、参数反馈先记录生产者/消费者、类型/shape及 TODO；不伪造音频线，也不让这类待办阻止已确认的音频关联。
- 画布只允许框架已有的**标准音频链路**和**标准控制链路**，不得发明第三种 edge/handle/label 冒充算法关系。
- 跨 Runtime 事务中，音频字段必须导出为标准 audio ports 并写入 `graph.connections`；控制/状态字段只有具备 `control_source/bindable/shape/maps_to` 后才能写入 `control_connections`，否则留在 Algorithm IR。
- 物理打包长度（words/bytes）不是音频通道数；音频块必须保持 `[channels, frames]`。混合事务的原子性、sequence 和延迟单独记录，不能用伪处理组件或无行为回环表示。
- 未连接端口、跨 Task/跨速率音频、数组控制和事务桥必须遵守 Compiler/Runtime 现有契约；研究图不能绕过系统校验。

### 交付与同步

- 权威索引、提取工具、经验与节点 TODO 可提交；原始源码保持不动。源码碎片统一存本地 `analysis/source_fragments/`，须先写入所属仓库的 `.gitignore`，不得提交、强制添加或转存到报告/测试中规避忽略。下一轮从 TODO、源 hash、对应碎片及测试证据恢复，不重新全量分析。
- 生成/手工边界必须明确；`index-generate` 会清理生成组件目录，手工实现与 TODO 不可仅留在那里。
- 静态功能骨架按阶段 1 与用户约定范围验收；按父子关系汇总结构/实现状态及未展开前沿，不以外层封装隐藏内部未知。完整算法交付才要求占位清零、必需 TODO 完成、约定的功能/参考验证、动态/生成一致及目标验证通过。未经要求不把“逐位复刻原部署”升级为目标；近似与候选不冒充 verified，缺证据/语义未决/框架缺口及时报告。
- 严格 Algorithm IR 按复杂度增量补齐；旧 `model_tree`/一键导入仅兼容浏览，不能证明原模型接口或调度。

## 任务索引（按需加载 references/）

| 任务 | 读这个 |
|---|---|
| AI 音频图设计 / 运行 / 观测 / 输出记录 / 参数迭代 | `references/ai-graph-workflow.md` |
| 写 v2 组件（公开状态/注册槽/拼接内存） | `references/abi-v2-registration.md` |
| 写新组件 / 改组件 manifest / 可变引脚 / UI 控件定制 | `references/write-component.md` |
| 理解架构：两种执行模式、ABI、plan、宿主分工、API 面 | `references/architecture.md` |
| 运行/调试：实时会话协议、日志约定、故障排查目录 | `references/run-debug.md` |
| 工程 YAML 格式、子组件（sub:）、workspace 布局 | `references/project-format.md` |
| 模型蒸馏：轻量索引、可运行占位、结构化 TODO、逐模块替换与验证恢复 | `references/distill-model.md` |

> 当前状态与待办以 `docs/HOW/roadmap.md` 为准。

## 最小工作流

- **加组件**：复制最相近的现有组件目录 → 改 id/manifest/实现 → `cli build` → 写一个跑通的示例工程验证（参考 `references/write-component.md` 的检查清单）。
- **改 UI**：`ui/src/` 编辑 → `npm run build` → serve 托管即更新。参数控件走 `widgets.js` 注册表；节点本体定制走 `nodeWidgets.js`。
- **改编译/运行逻辑**：Python 侧改完跑 `pytest orpheus_core/tests/`；C++ 侧改完 `cmake --build build --target orpheus_runtime orpheus_rt_host`（实际分两条 target 命令）并跑相关 e2e 测试。

## 文档与笔记体系（2026-08-10）

Orpheus 把“可读性”视为核心能力。仓库里存在三类互补的文档，分别面向不同学习场景：

| 类型 | 文件位置 | 读者 | 内容要求 |
|---|---|---|---|
| **组件 README** | `components/orpheus/builtin/<name>/README.md` | 任何想用这个组件的人 | 这个组件到底做什么、参数怎么理解、常见坑、典型用法 |
| **工程笔记** | `workspace/<project>/notes.md` | 读/维护这个工程的人 | 工程整体意图、信号流解释、调参记录、设计取舍 |
| **节点笔记** | `workspace/<project>/node-notes.json` | 查看具体节点的人 | 这个节点在当前工程里为什么存在、参数为什么这么设 |

### 组件 README 写法

每个 `README.md` 都会被 UI 的节点 `ℹ` 按钮渲染。好的组件 README 不是把 `component.yaml` 照抄一遍，而是回答以下问题：

1. **这个组件解决什么问题？** 用一句话+一段例子说明。例如 `delay_line` 不是“一个延迟线”，而是“按通道独立延迟，用于扬声器时间对齐、人工混响预延迟或相位微调”。
2. **参数的真实含义是什么？** 单位、范围、更新策略、常见取值。例如 `gain_db` 是 dB，但 0 dB 是直通，-96 dB 近似静音；`smoothed` 更新会在 `smoothing_time_ms` 内渐变。
3. **端口签名如何变化？** 哪些参数影响引脚数量（如 `channels`、`count`），改变后需要重新编译。
4. **有什么坑？** 实时路径限制、NULL 输入必须判空、延迟/块长/采样率的隐含要求。
5. **典型连接方式？** 前面通常接什么、后面通常接什么，举一个小图片段。

模板参考（以 `channel_router` 为例）：

```markdown
# orpheus.builtin.<name> — 中文显示名

## 功能
一句话说明。再补充一段场景。

## 参数
| 参数 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| ... | ... | ... | ... |

## 端口
- `in`: 输入，N 通道音频。
- `out`: 输出，M 通道音频（由 `channels_out` 决定）。

## 注意事项
- ...

## 典型用法
```
...（小图或连接说明）
```
```

### 工程笔记与节点笔记

- **工程笔记 `notes.md`**：左侧“笔记”标签页可编辑/预览。用来自由书写：整体信号流、为什么这样分区、每个子系统的职责、调参记录、待办等。
- **节点笔记 `node-notes.json`**：选中节点后在参数面板编辑，自动按 `node_id` 切片保存。节点头部出现 📝 徽标。左侧“笔记”面板底部可汇总查看/编辑所有节点笔记。
- 两者都**不写入 `project.yaml`**，保持工程文件 diff 友好、编译无关。

### 给 示例工程/复杂工程写文档的原则

- **从“为什么”开始**：不要只写“这是一个 IIR 滤波器”，要写“这里用 13 级 poolIIR 做外周 EQ，因为 示例工程 需要按通道独立补偿车厢响应”。
- **按信号流组织**：工程笔记按 `音乐输入 → 预处理 → FDP → 混音 → EQ → 输出` 等章节展开。
- **参数讲究单独成段**：哪些参数来自 TOP 文件、哪些是经验默认值、调节时听感如何变化。
- **节点笔记聚焦实例**：只解释该节点在当前工程中的作用；通用组件行为留给组件 README。

### Application templates / application product export

For standalone products, do not change the graph to implement a GUI or direct mode. Prefer win.native.audio_processor for a Windows native shell (no Qt SDK; same model, AudioHost, AppController and tuning as the retained win.qt.audio_processor template). Use --embed-profiles for a single self-contained native executable when appropriate; verify via --verify-tuning <report> and safe --smoke-test <report>. See ADR-0018. Use the selected application template's platform and boundary contract: python -m orpheus_core.cli app-templates, app-export, then app-build (optionally --embed-profiles). Windows Qt v1 admits one reachable device_in/device_out, one Task, stereo 48 kHz/128 f32. JSON tuning files are converted with the existing codec; external and embedded binary use the same decoder/real generated Data IDs. Validate via the generated application's --verify-tuning <report.txt> without opening devices. Never claim physical sound or hot tuning without separate proof. See docs/HOW/reference/application-templates.md and ADR-0015.

- Tuning compatibility: JSON/ORPHTUNE v1 source fingerprints are advisory. Match by full instance ID path + slot key and current type/count/range/eligibility; report match/file-only/model-only/incompatible, bind current Data IDs, and never claim applied before actual receipt. Raw ORPHDUMP still requires exact original plan identity; convert with that plan before cross-model reuse. See docs/ADR/0019-portable-tuning-compatibility.md.
