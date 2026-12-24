# 调音数据包 v1（实验）

> 兼容策略更新（2026-12-23）：[ADR-0019](../../ADR/0019-portable-tuning-compatibility.md) 将普通 JSON/ORPHTUNE 来源模型指纹改为参考信息，当前有效参数交集决定可载入内容；原始 ORPHDUMP 与运行中的 Bridge 严格布局/会话身份保持。下方早期整图指纹拒绝的历史描述不再代表普通文件的导入条件。

工程设计、调音值与算法状态分别管理。决策见 [ADR-0014](../../ADR/0014-versioned-tuning-package.md)。

## 可读格式

UTF-8 JSON。以下为示意（指纹必须由实际模型导出，不能手填占位值；槽名、单位及类型均以模型实际声明为准）：

```json
{
  "version": 1,
  "compatibility": {
    "graph_sha256": "<实际模型的 64 位小写十六进制 SHA256>"
  },
  "groups": [
    {
      "id": "cabin.eq.front",
      "name": "前声场均衡",
      "metadata": {"revision": 1, "author": "engineer", "purpose": "试听候选"},
      "entries": [
        {"instance_path": ["audio", "front_eq"], "slot": "gain_db", "dtype": "f32", "shape": [], "value": -1.5}
      ]
    },
    {
      "id": "cabin.delay",
      "name": "声道延时",
      "metadata": {"revision": 1},
      "entries": [
        {"instance_path": ["audio", "delay"], "slot": "delays", "dtype": "i32", "shape": [2], "value": [12, 18]}
      ]
    }
  ]
}
```

shape=[] 为单值，[N] 为一维向量；不把不同形状、不同类型或量纲混用。f32 数值以 IEEE-754 单精度为语义，先量化到真实部署精度再比较。布尔不能当整数。未来多维矩阵可以用已声明的展平顺序，v1 不臆造矩阵布局。字符串、结构配置、文件引用另行定义，不拿数组字符串冒充 typed values。兼容信息可另有 plan_sha256、id_map_sha256；它们不是组 ID，也不取代实际槽校验。

## Binary wire v1

小端序、显式长度字段、无结构体 padding；和 JSON 共享同一个类型模型。头部：

| 字段 | 宽度 | 解释 |
|---|---:|---|
| magic | 8 | ASCII ORPHTUNE |
| version | u16 | 1 |
| flags | u16 | 0 |
| payload length | u32 | 后续字节数 |
| payload CRC32 | u32 | zlib 兼容 CRC32，用于发现损坏（不是数字签名） |

Payload：graph SHA256 原始 32 字节；兼容 flags u8（bit0 plan、bit1 id_map），按位依次附可选的 32 字节；u32 组数量。每组依次为 id、name、metadata（长度前缀 UTF-8 JSON 对象）及 u32 条目数量；每条先 u32 path 元素数量、各元素与 slot 为 u32 字节长度＋UTF-8、dtype u8、rank u8（0 或 1）、rank=1 时 u32 元素数量、原始类型化小端 payload。dtype 标签：1 f32、2 i32、3 u32、4 f64、5 i64、6 u64、7 bool（严格 0/1）。遵守防御性解析边界：64 MiB payload、单字符串 1 MiB、4096 组、65536 条目、路径最多 64 层、一维向量最多 1048576 项；具体实现以单一 codec 常量和跨语言兼容测试为准。禁止不认识的版本/位、非有限浮点、截断或尾随字节、重复 ID 及无效形状。

Metadata 可记录创建、来源、修订、目标场景、作者、评测记录 ID 等，保持可扩展，不作为实时处理输入。设备不在回调中做 JSON/文件解析；可在受控预处理阶段读取元数据，并在确认兼容后只交付有界的类型化值。

## 应用与组合

JSON Loader、Binary Loader 各负责格式解析；共同输出规范条目/分组，不必须把 JSON 再写成 binary 文件。Loader 不调用组件 setter。共同的 binder/packer 生成已验证目标与连续载荷，Dispatcher 消费同一结构，不保留 GUI 直接逐项 setter 的第二条路径。阶段性的 PC preflight 可以产出统一待应用包，但不代表已真正应用。加载前验证实际模型身份、实际注册槽的数据类别、预期形状/长度和绑定来源，选择组后检查目标碰撞，绝不无声跳过或覆盖。分别记录“能解析”“完成绑定和验证”“已应用”和“读回确认”状态。旧工程/预设保持兼容；调音包不能修改工程结构或把值偷偷写到复合定义的所有实例。编译计划包含实际实例地址而不是假设同名组件共享状态。


### 连续内存载荷（与文件编码独立）

- 按请求选择的组/条目顺序构建单个 staging arena。每个条目按元素自然宽度 1/4/8 字节对齐，填充置零，保存相对 offset、byte_length、dtype/rank/count 和可信目标索引，不存指针。
- 在完成所有绑定和边界检查后才发布整个待应用包；拒绝重叠目标、整数溢出、错误长度或内存超预算，失败不替换此前的有效包。
- 名字、metadata、实例字符串等保持独立，不混进数值 arena 或音频处理热路径。arena 用明确的小端表示，其他端序必须显式解码；实际 DMA/向量化所需对齐由部署目标资源契约确定，不把普通 staging buffer 当成已经满足硬件分配要求的指针。
- Dispatcher 负责从 staging offsets 到实际目标槽的绑定；冷启动载入与读回由实际 Runtime 执行；热更新的完整事务和跨 Task 快照边界另验。连续并不天然表示原子。

## 可复现性

调音候选与试听结果对应一个确切的包及组选择；记录输入/时钟、模型指纹、包哈希、软件/硬件环境、测量和人工偏好。没有真实设备声场证据时不宣称实体声学校准。首轮实验不替换生产部署，不直接热写。


## 当前可用入口与验收

```text
python -m orpheus_core.cli tuning-inspect path/to/project.yaml
python -m orpheus_core.cli tuning-preflight path/to/project.yaml tune.json --group cabin.eq.front
python -m orpheus_core.cli tuning-preflight path/to/project.yaml tune.bin --group cabin.eq.front
```

前两种文件格式经独立 Loader 解码交给同一个模型预检器；两者报告的目标、数值、对齐、offset 和 staging arena SHA256 应完全相同。可用 `--plan-output new-plan.json` 为支持现有初始化的标量生成独立离线 plan（输出必须为新文件，不回写工程）。它是验证候选的桥接能力，不是统一 Native Dispatcher 已经接入运行时的证据。

- Python 编解码/分组选取与合并：`orpheus_core/orpheus_core/tuning_package.py`。显式空组列表拒绝；缺省选择全部只允许入口明确展开组 ID，且不允许冲突。
- PC 模型接口预检与连续 staging 布局：`orpheus_core/orpheus_core/tuning_import.py`。
- Native 二进制加载、绑定及拼包：`orpheus_runtime/include/orpheus_runtime/tuning_bundle.h`。入口 `prepare_pack` 接受已加载包、可信模型标识、明确选择的组和运行侧可信目标表；`dispatch_prepared` 在验证 pack 后调用测试或宿主提供的 begin/stage/commit/abort 接口，不能拿不可信文件直接构造 PreparedPack。
- 第一阶段已通过 Python 编解码及模型绑定 23 项、Native CTest smoke（包含检查条件、对齐、完整事务模拟、失败不发布），跨语言 127 字节 golden 样本逐字节一致。当时仅验证标量启动 plan 可编译；最新真实宿主音频验收见下文。
- 现有编译 id_map 可能列出尚未注册的手工/条件 Bulk 槽，所以此类目标必须以 prepare 后的真实 Native 活动槽表确认，不能由静态 manifest 推定实际存在。已有单槽 setter 与 Bulk 接口并非全组事务。本文件下节说明真实 Native 冷启动入口；热切换、静态 generated 宿主和目标硬件资源限制另验。未接 GUI 或实际设备。

## Data ID 原生宿主与快速 dump

分类按用途而非另建一套权限机制：tuning（调音值）、runtime（通常运行时可配值）仍使用现有 Data ID。其它数据可由原 ID API 查询；观察状态与结构配置不混进调音导出。可读包的实例路径是可移植身份，编译计划的 Data ID 是实际定位身份。

```text
# 生成原图的编译计划及真实槽候选表（不改原图）
python -m orpheus_core.cli tuning-inspect PROJECT --host-plan-output host.plan.json
# 两种可移植格式、拆分与组合
python -m orpheus_core.cli tuning-convert tune.json tune.bin --format binary
python -m orpheus_core.cli tuning-select tune.bin eq.bin --group cabin.eq.front --format binary
python -m orpheus_core.cli tuning-compose eq.bin delay.bin --output combined.bin --format binary
# Native 冷启动：原有 runtime executable、组件目录与计划
orpheus_runtime host.plan.json COMPONENT_DIR --load-tuning tune.bin --tuning-group cabin.eq.front --dump-tuning snapshot.dump --dump-category tuning
orpheus_runtime host.plan.json COMPONENT_DIR --load-tuning snapshot.dump --dump-tuning snapshot2.dump --dump-category tuning
# 快速 dump 转可读或可移植二进制
python -m orpheus_core.cli tuning-dump-convert host.plan.json snapshot.dump exported.json --format json
```

命令中的 PROJECT、COMPONENT_DIR、运行程序路径、文件名和组 ID 均是示意，须替换为实际值；输出文件必须不存在。实际宿主命令仍遵循脚本/现有执行方式，例如附加离线块数和输出参数。未指定 --tuning-group 时选择包中全部可共同应用的组。dump-category 可选 tuning（默认）、runtime 或 all；只导出本次宿主可解析的声明数值槽，并保留快照组 id/name/metadata。它是当前冷启动数值快照，不是运行过程中的全状态快照。

Native 的 ORPHDUMP v1 采用与 ORPHTUNE 相同的 20 字节头结构及独立 magic，payload 为三个 32 字节结构/计划/ID 映射指纹、单个快照组的三个长度前缀 UTF-8 字符串（ID、name、JSON metadata）、u32 记录数、u32 arena 字节数，随后每条 20 字节索引：

| 字段 | 类型 |
|---|---|
| Data ID | u32 |
| dtype / rank | u8 / u8 |
| 保留字段（0） | u16 |
| 元素数量 / 偏移 / 字节长度 | u32 / u32 / u32 |

末尾为自然对齐的小端数值 arena，填充为 0；记录顺序与 arena 一致。快速格式绑定当前模型/ID 映射，非通用跨模型交换包。文件不包含任何 C/C++ 对象、进程地址、组件状态结构或裸指针。加载时按 Data ID 对实际注册槽验证后进入同一个 dispatcher；ORPHTUNE 则由路径先映射到相同槽。转换器使用匹配的 host plan 恢复可读路径及槽名，不凭 ID 猜测。

目前实际 Runtime 支持的调音通路以 f32、i32、bool 的注册数值槽为准，协议支持其它数值类型并不等同于 Runtime 已支持。静态清单中的条件 Bulk 仍由实际 Runtime.resolve 判定是否注册。每个连续数组以一次现有 write_bulk_id 调用写入，双 bank 在启动处理前提交，读回数值。不同槽可分散存储，不能把 module 状态区整体覆写。真正跨槽合并 memcpy 需要声明连续布局及相同更新语义，后续由编译布局决定。

### 真实示例验收（2026-12-22）

以仓库原有 `examples/04_speaker_management/recipe_crossover_lr4.yaml` 及原有 marker WAV 为输入，另用临时运行目录保存产物，不修改工程。Python 编解码、绑定、CLI 与真实原生宿主集成 **26/26** 通过，Native CTest `tuning_bundle_smoke` **1/1** 通过。

- 首次载入 ORPHTUNE：lr4.processing_enabled（Data ID 15，i32）一次标量写；peq.coefs（268435463，f32[80]，双 bank）一次 Bulk 写，两个槽均精确读回。冷启动提交不执行任何音频帧。
- 静态候选还包括 lr4.coefs（268435473），该条件槽本次未注册，因此不参加快照；真实快照实际含 3 槽（另有 peq.processing_enabled，ID 5）。
- ORPHDUMP 首次和重新加载后的二次导出均为 578 B、逐字节相同，SHA256：`2af4208026f4d01b374ef92740635731d56a0b737ad51a9dc6b409c2b3937327`。
- 同一快照转换后的 ORPHTUNE 为 615 B、可读 JSON 为 2447 B，三种内容解码一致。该大小只是该样例（三个数据槽）的实测，不是通用压缩率或速度结论。
- 另行运行相同输入的实际离线音频：从可移植包及从 dump 加载，输出 WAV 各 768044 B，逐字节一致，SHA256：`2504c786d94f89408ec948a9b88dea3b17984aad4f0b0c2e682c17bffe2bf458`。损坏 CRC、错误布局、重复 Data ID、未知组选取均拒绝。
- Native dispatcher 在冷启动分发中仅保留原连续 PreparedPack 的描述符，不为每槽额外拷贝 staging 载荷；小端宿主 Bulk 使用原连续切片调用既有 API，非小端才转换。连续数组整块复制已实际验证；跨槽物理区合并、CPU 耗时收益尚未测量。

当前 JSON 在 PC 通过 loader/转换器生成 ORPHTUNE 后交给原生宿主，原生直接接收 ORPHTUNE / ORPHDUMP，并走同一 prepare_pack/dispatcher。初版验证尚未覆盖 GUI 直接 JSON 导入、实时热切换、静态 generated 目标或实机验证。不能把冷启动快照称为运行中任意时刻的完整状态 dump。

## 编辑器操作（导入与导出）

打开工程后，在顶部运行区选择 **调音数据**。

1. 先保存图。选择 JSON、ORPHTUNE 二进制或 ORPHDUMP 文件。编辑器展示其中各组的 id、名称、metadata 与预检结果。
2. 勾选需要使用的数据组并确认选组。选择只作用于后续支持的本机动态启动，不改 project.yaml，也不是运行中热更新。历史加载回执与当前选择分别显示；改图、兼容性变化或失败不能假装已经生效。清除文件不会撤销已经运行的历史。
3. 启动时按当前实际编译计划重新核对所选组和 Data ID。JSON 由已有 Loader 转为规范包，二进制及 Dump 进入统一的 Runtime 分发。预检通过并不等于实际加载成功；以宿主回执为准。
4. 若只想导出，点击 **准备并读取调音数据**：基于已保存图准备独立 Runtime，有选组则使用通过预检的组，无选组则使用工程默认值。不会推进音频帧，不打开实际声卡；涉及外部 I/O 的组件存在支持边界。没有合适快照时不提供虚构的导出。
5. 在 **实际加载与快照** 中选择 JSON（可读）、ORPHTUNE（可移植二进制）或 ORPHDUMP（布局绑定快速导出），选择调音数据 TUNE、运行时参数 RTC 或两者，再点击 **导出实际快照**。查看快照时点：准备后、启动后处理前、运行结束后（宿主确认静止后）。历史/过期快照仍可识别，不代表当前工程状态。

### 可重放调音目标与瞬时有效值

平滑参数如 treble.gain_db，其 setter 更新目标，普通 getter 返回曲线平滑后的当前值。直接用当前值校验刚写入的目标会误判；dB 与线性值换算还可能产生舍入误差。调音包分发仍走既有 setter / Bulk 接口，冷启动校验和可重放目标导出只在确认 Runtime 独占或停止状态后，读取真实注册的持久数值槽并按原字节比较。普通 read_id、参数查询和算法平滑行为保持不变。并非所有组件声明的槽都实际注册，也不是每种槽都支持读取持久目标；错误和不可用槽按实际宿主报告，不能用图参数替代。

生成代码运行、串口接入、独立调试会话仍不支持编辑器调音包入口；应先清除选组或选择支持的本机动态运行模式。本机动态实时设备宿主在协商能力后支持显式「应用到当前运行」，见 [ADR-0016 热切换](hot-tuning-switch.md)。选组本身不会热写；实际回执才证明应用。真实设备测试与主观音质评价单独进行。

### 可重放槽的边界与回归验证（2026-12-22）

快照只包含真实宿主确认可重放的数据槽。prepare 前生效的 restart_required 标量不进入当前冷启动包；已注册且具备冷写能力的 Bulk 不因这一静态标记一律排除。组件可声明 replay_when（例如 gain_mode=0 只允许 gain_db，mode=1 只允许 gain_linear，mode=2 使用 gains 数组）。真实 Runtime 的条件登记 flag 必须与声明匹配；inactive 或缺少相应证明的旧 DLL 不接受该条件槽。物理 Data ID 布局兼容指纹不因筛选改变。导出 metadata 中 nonreplayable/unavailable 提示被排除槽，不代表这些槽的普通查询不可用；target_reads/effective_reads 区分持久目标和普通实际读值。

针对现有 StereoClarity 及现有 LR4 案例，test_tuning_smoothed_targets_native.py 与 test_tuning_runtime_native.py 合计 4 项原生集成测试通过。验证包含平滑 dB 目标精确读回、普通 getter 当前值不变、零处理帧冷启动、停止后快照、二次 dump 字节一致与两种加载的 WAV 字节一致，以及 gain mode 0/1/2 和伪造不可重放绑定拒绝。组件生成与规范化测试另有 529 项通过、225 项跳过（跳过不计为通过），并未验证真实硬件或运行期整组热切换。


> 在线热切换：见 [运行时调音热切换](hot-tuning-switch.md) 与 ADR-0016。下文/既有章节中冷加载事实仍然有效；在线整组加载另有能力协商、安全边界、真实应用回执，初版标量能力已扩展为 ADR-0017 的有界混合 scalar/连续 numeric Bulk，旧宿主或不安全槽拒绝，详见 HOW。

## 跨模型版本复用调音包（ADR-0019）

普通 JSON / ORPHTUNE v1 不要求整体模型指纹相同。用实例 ID 完整路径和槽名匹配当前模型的参数，检查类型、形状、数量、有效范围和槽是否可回放。当前数字 Data ID 总是由新编译计划重新解析。匹配到的合法值加载，其余列为文件独有、工程独有或不兼容；没有交集不能应用。界面中的预检结果是计划，实际载入看原生回执。原始文件及所有组保留。

原始 ORPHDUMP 仍依赖精确布局。跨图时，先用**旧** host.plan.json 执行 `tuning-dump-convert old-host.plan.json snapshot.opdump portable.ophtune --format binary`，再导入普通文件。实时 Bridge 仍校验当前运行会话的真实图/ID 绑定，不直接接受旧 Data ID。Win32/Qt 的同目标集合热切换继续使用既有事务和静音机制，目标集合不同时先停再应用。

详见 [ADR-0019](../../ADR/0019-portable-tuning-compatibility.md)。

## 数据片段（选中数据ID的可移植快照）

在编辑器「参数总览 → 数据片段」中选择来源：最近实际 Runtime 快照，或独立准备得到的模型默认值快照。默认捕获不会加载已导入的调音组，也不会清除选组或覆盖最近实际快照；实际捕获时间/模型版本与历史状态分开标识。准备读取仍遵循已保存工程、组件安全清单及本机 Runtime 模式限制，不保证任意自定义 prepare 无副作用，也不是实时内存快照。

从实际已捕获可重放的注册槽目录按实例路径、槽名、类别、形态或 ID 筛选，跨查询和分页多选几项后导出 JSON / ORPHTUNE。BULK 数据的预览可以截短，但文件包含所选槽完整数组。只读、结构性、未注册或无法回放的数据不会冒充合法片段。原始 ORPHDUMP 仍绑定实际模型布局，不用作便携的任意片段。

片段就是相同 v1 数据包中的一组所选 entries，不增加数据注入协议。使用已有「调音数据」入口上传、预检匹配、选组，再在支持的冷启动或显式在线事务中应用。这只会写入合法相交的 ID；未出现在包中的值不写，冷启动其余槽依照本次模型初始值，热应用其余槽保持当前运行值。多个独立数据文件的自动叠加和批量实验运行器不是本次功能。

脚本使用同一编辑器 API（修改/准备请求仍须现有编辑租约）：

- `POST /api/projects/{name}/tuning/prepare`，`{"generation":"<当前状态>","defaults_only":true}`：实际独立准备默认快照。省略 `defaults_only` 则按原机制准备当前选组。
- `GET /api/projects/{name}/tuning/fragments/catalog?source=default` 或 `source=current`：取得真实快照 run_id 与类型化、可选的数据目录；返回的数组预览仅供选择，不可替代完整值。
- `POST /api/projects/{name}/tuning/fragments/export`：`{"source":"default","snapshot_run_id":"<目录返回ID>","format":"json","entries":[{"instance_path":["core","mud"],"slot":"gain_db"}]}`。格式只允许 `json` 或 `binary`。空选、重复、未知/未捕获槽、变更后的 run_id 或不可回放值均拒绝，不做静默缩减；成功包使用捕获时稳定实例路径/slot，而非把源数字 Data ID 当作目标 ID。
- `GET /api/projects/{name}/tuning/export?source=default&format=json&category=all` 仍可导出整个默认值快照；既有省略 source 的全量/类别导出行为不变。

同一模型若需要恢复全部默认值，可清除额外选组后重新启动；或导入完整可回放的默认快照。不能承诺恢复未导出内部算法历史。
