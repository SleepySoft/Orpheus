# 控制链路与参数可视化连接 — 可行性评估

> 评估问题：在现有音频链路可视化基础上，加入"控制链路"（组件输出控制值 → 驱动另一组件的参数）的可视化连接；界面可开关控制连接的显示；控制连线与音频连线区别显示，线上标注参数形状，并做参数匹配检查（含数组/矩阵等随配置变化的签名）。

## 结论（TL;DR）

**第 0/1 期、同 Task BULK 数组控制及跨子图公开参数已落地。** 本文前九节保留最初的可行性分析与分期设计，当前实现状态以第十节为准：manifest/schema、compiler、runtime、generator、UI、标量与数组两相快照、子组件公开控制点和双路径一致性均已接通；跨 Task/Runtime 事务桥和连续 control-rate sidechain 仍属后续。

**与计算数据端口的区别**：`control_connections`更新组件参数。
当前 `task_sequence` 链按 `before_call` 在目标每次实际调用前读源、写入目标，
同一 Task 内重复调用也分别应用；不能把历史的一块延迟强加到这条路径。
旧隐式图路径暂保留块末两相快照，属于待移除的迁移脚手架。
将运行期参数改为图持有的值 slot、在调用入口绑定已提交快照的方案，
见 [ADR-0008](../../ADR/0008-graph-owned-parameter-slots.md)及[标量试点与兼容实施指南](graph-parameter-slots-implementation.md)。下文描述既有控制链行为。
当前链式契约见[Task 驱动设计](task-driven-execution-design.md)。
非音频`control/bulk/debug`端口传递算法中间数据，
可以同轮消费或显式读取最新值，不经过参数槽投递。后者的尺寸/调度契约及双路径
验收见[时钟调度](clock-scheduling.md#非音频计算数据2026-11)，两类连接不能互相冒充。

测试专用原子组件可在 manifest 声明 `test_fixture: true`。它不改变组件类型或控制链语义；
正式编译在展开复合实例后检查此标记，拒绝包含夹具的图并指出实例。调试编译可显式放行，
但代码生成不放行。组件库的显示分类不作为执行权限依据。

内置「参数测试夹具」和「参数源」各提供独立的 `float_value`、`int_value`、`bool_value` 控制输出。
在 Task 顺序模式中，先显式驱动它的 `tick`（纯触发）或 `audio_tick`（音频驱动），再调用读值的组件；控制线本身不负责添加驱动，
也不转换类型。画布上的「按目标类型连接」会选中匹配的实际输出口，保存的仍是普通控制线。
多个目标可以读取同一个值；若需要多个互不相同的同类型值，可以接入多个实例。
想让画布上仍然只有一个面板节点，可将任意数量的值源放进复合组件，
按现有的「公开运行期参数」操作把所需输出逐一映射到各实例。使用 `next → tick`
串起驱动顺序，并确保整组值源先于消费者调用。复合面板在暂停时双击会集中显示它公开的夹具值。
复合映射由[多路参数面板回归夹具](../../../orpheus_core/tests/fixtures/parameter_fixture_panel.yaml)覆盖，不作为正式示例。
正弦源调试暂停后可双击「参数测试夹具」修改当前会话的值，不回写工程，
目标下一次沿原控制链读值时才采用新值。「参数源」的初值随工程保存，允许正式编译和生成代码。
仅需调节普通增益或静音时，优先使用 [15 · 基础组件参数调试](../../../examples/15_parameter_slots_debug/README.md) 的图参数槽，无需接入夹具。

同一组件可以同时提供两类接口，但同功能输入的覆盖、备用或合成关系必须由组件
明确声明，不存在自动仲裁。声明字段及使用边界见
[组件模型：混合交互](../03-component-model.md#混合交互的使用边界)。

计算数据端口可用 `count: param:<开关>` 配合 `optional: true` 显式声明可选端口组：
数量为0时编译器和UI都省略，数量为1时仍按可变引脚规则命名为`<id>0`。
负数始终报错；未声明`optional: true`的普通端口数量仍须至少为1。
例如`gain_ramper.gain_output=1`启用`gain0`，输出所选`gain_channel`的**块末已应用线性增益**，
默认关闭，原音频/BULK行为不变；`level_detect.execution_mode=1`启用双dB标量端口。
`level_tracker.volume_gain`明确接收线性增益并转dB，`volume`明确接收dB；
两种数据输入同时连接时拒绝，单一数据输入优先于`volume_db`参数回退，
不能把线性值当成dB，也不能用块末参数链冒充这条同块数据依赖。
复合组件目录保留端口类型/尺寸，不把这些标量端口降格为音频端口。

`delay_line` 提供一个明确的标量/BULK 共存例子：旧 `delays_samples` 是逐通道
BULK 向量，新增整数 `delay_samples` 是公共样本延迟。其默认值 `-1` 保持逐通道
行为；非负值覆盖所有通道，但不修改或丢弃向量，回到 `-1` 即恢复向量控制。
公共参数必须是整数且不超过本实例 `max_delay_samples`，非法调用返回错误，
不做隐式浮点取整或静默截断。运行期切换不清历史、不移动写指针；
reset 清历史但保留配置。该组件不自动插值或淡化延迟跳变。
直接参数调用与 `control_connections` 的块末投递仍是不同触发边界，不增加新连线类型。

`delay_line.delay_vector_mode=1` 选择 `delays_i32`（int32 BULK）；默认 `0`
保留原 float32 `delays_samples`。`initial_delays_i32` 只负责初始化，必须提供
完整通道数量的整数 CSV，空串表示全零；运行期更新使用 typed BULK，不使用 CSV。
两个槽的有效元素数均为 `channels`，静态容量不代表可访问长度。
整数向量必须处于 `[0, max_delay_samples]`；非法写入整组拒绝，不破坏已排队的合法值。

Bridge/REST、动态和生成代码的 BULK 接口均按 ID 元数据的 `type/count` 传递
float32 或 int32，不再默认所有数组都是 float。动态命令行的 `--rwb/--rgb/--getbulk`
和生成验证宿主的 `--write-bulk[-id]/--read-bulk[-id]` 同样按槽类型解析和打印。
整数输入拒绝小数、溢出和垃圾后缀；数量错误、超容量或底层写入拒绝均报告 `ERR`
并非零退出。允许非空前缀更新，其余元素保持不变；双 bank 仍在下一块开始提交。
同 Task BULK 控制链在动态/生成的全局及 Task 入口均执行，读取或目标写入失败会
返回给调用者。失败发生在块末时，已处理音频和时间计数不回滚。

`pool_delay` 是另一种明确不同的通用存储语义，不能视为 `delay_line` 的省内存别名：
每实例使用 `pool_size_samples` 个 float32 样本的共享循环池，按当前
`delays_i32` 的前缀和定位通道。每次 process 先为全部通道读旧池及输入直达段，
再推进公共游标、写入各通道输入尾段。延迟初始全零，通过 int32 BULK 在块边界
更新；reset 清池/游标但保留延迟。逐项范围为 `[0, pool_size_samples]`。
它不检查或整理通道布局：总延迟超过容量时地址可以重叠，运行期变长会重解释旧池，
可能读到此前其它通道的数据。这是显式共享池语义，不是隐式隔离保证。
需要独立历史、改长度后仍按本通道绝对样本回溯的工程应使用 `delay_line`。
共享池按本次实际帧数推进，因此分块边界也属于其执行契约；源模型是32帧调用时，
应保留该调用粒度，不以任意重分块证明等价。组件 process 不分配内存，也不支持原地处理。

---

## 一、现状盘点（决定可行性的关键事实）

### 1.1 已预留的伏笔

| 位置 | 事实 |
|---|---|
| `orpheus_abi/include/orpheus_abi.h:70-73` | 端口类型枚举 `ORPHEUS_PORT_AUDIO=0 / CONTROL=1 / BULK=2 / DEBUG=3`，CONTROL 已预留未使用 |
| `schemas/component_manifest.schema.json:62` | 端口 `type` 枚举已含 `control|bulk|debug`，manifest 声明 control 端口**今天就能通过 schema 校验** |
| `compiler.py` | 对 control 端口不做特殊处理（仅类型相等校验），不会报错 |
| `ORPHEUS_ID_RTC`（orpheus_abi.h:131） | 32 位 ID 预留"实时信号输入"语义，未实现为图边 |

### 1.2 尚不存在的部分

- **图内参数驱动参数的机制完全不存在**：没有 sidechain / modulation / control_out 概念；`level_detect` 的电平只经 PROBE 上报到 UI 为止，无法回灌图内其它节点。
- **运行时无控制值投递路径**：组件间参数传递只有编译期特判硬编码（compiler.py:265-291，wav_out 跟随源采样率、sweep_record 跟随 sweep_gen）。
- **UI 无任何控制连线痕迹**：onConnect（App.js:506-520）唯一校验是"输入引脚独占"，无端口类型检查、无 isValidConnection、无自定义 edge、无 edge label。

### 1.3 参数"形状"的现状（本需求的最大缺口）

参数类型**只有 float/int/bool/string 四种**，数组/矩阵没有正式维度声明：

- 数组/矩阵 = `type: string, kind: bulk` 的逗号分隔文本（fir.coefficients、matrix_mul.matrix、iir_bank.coefs），维度由**独立的 int 参数**承载（matrix_mul 的 rows/cols，均 `affects_signature: true`）。
- `param:xxx` 引用目前只出现在**端口签名/调度表达式**（`channels: param:cols`、`count: param:channels`、`divisor: param:factor`），由 compiler `_resolve_value`（compiler.py:51-89）求值。
- plan.json 中参数是未求值的扁平键值串，矩阵就是 `"1, 0, 0, 1"` 字符串。

**结论：要做"线上标注参数形状 + 形状匹配检查"，必须先给参数（和控制端口）补 `shape` 元数据**，好在这可以复用端口表达式的同一套求值机制。

---

## 二、总体方案分层

```
第 0 期：可视化 + 静态检查（无运行时语义变化）
  ├─ manifest：参数/端口增加 shape 声明；参数标记可绑定（control target）
  ├─ UI：控制连线显示开关、区别化连线、形状标注、连接时匹配检查
  └─ compiler：控制连接的形状求值与校验（编译即报错）
第 1 期：块边界参数推送（runtime 语义，推荐首选）
  └─ 控制源（probe 类槽）每 N 块由 runtime 路由到目标 set_parameter
第 2 期：控制速率信号端口（sidechain，完整控制链路）
  └─ control 端口携带控制速率 float 缓冲，组件 process 内读取
```

第 0 期交付后，图上的控制连接是"带校验的声明"；第 1 期让它真正动起来。第 2 期是终态（音频rate/控制rate的连续调制），但工作量最大，且必须同时改动态加载与代码生成两条路径（仓库红线：两路径逐字节一致，有一致性测试卡着）。

---

## 三、数据模型设计（第 0 期核心）

### 3.1 manifest 扩展

**参数侧**（component_manifest.schema.json parameters 增加可选字段）：

```yaml
parameters:
  - id: matrix
    type: string
    kind: bulk
    shape: [param:rows, param:cols]   # 新增：形状表达式列表，复用端口表达式语法
  - id: gain
    type: float
    bindable: true                  # 新增：允许作为控制连接目标（缺省 false）
```

- `shape` 元素为整数常量或 `param:xxx` 表达式；缺省 = 标量 `[]`。
- `bindable: true` 隐含约束：`update_policy` 必须是 `immediate|smoothed|block_boundary`（`restart_required` 参数禁止作为控制目标，编译期校验）。

**端口侧**：控制输出复用已预留的端口类型：

```yaml
ports:
  - id: level
    name: 电平输出
    type: control
    direction: output
    shape: [param:channels]          # 同样支持参数化形状
```

`level_detect`、`probe_rms`、`anc_fxlms`（noise_reduction_db）等现有 probe 参数可平滑升级为控制输出端口。

### 3.2 工程文档（project.yaml）扩展

现有 `connections` 的 `from/to` 是 `"node:port"` 字符串，端口与参数同命名空间会歧义。**建议新增独立段**，不动现有 connections 格式：

```yaml
control_connections:
  - from: "level1:level"      # node:control_port
    to: "gain1:gain"          # node:param（bindable 参数）
```

独立段的好处：旧版加载器直接忽略（向后兼容）；compiler 单独校验；UI 的 graphToFlow/flowToGraph 往返映射简单。

### 3.3 形状求值

复用 compiler `_resolve_value` 的原子解析（`param:<id>` + 整数运算链），对控制连接两端分别求 shape：

- 源端：control 端口的 `shape` 按源节点 params 求值；
- 目标端：参数的 `shape` 按目标节点 params 求值（如 matrix_mul.matrix → `[rows, cols]` = `[2,2]`）；
- 标量参数 shape = `[]`，与 `[]` 或 `[1]` 的源匹配（规则需明确，建议 `[1]` 可连标量，反之不行）。

---

## 四、UI 设计（第 0 期核心）

### 4.1 显示开关

- 直接抄现有工具栏 checkbox 模式（自动保存、paceRun，App.js:1451-1454）：工具栏加「控制链路」勾选，状态存 localStorage（先例：`orpheus.leftWidth`）。
- **关闭时**：传给 ReactFlow 前过滤掉控制 edges，**且 OrpheusNode 不渲染控制 handle**（节点 data 注入全局标志或经 React context 下发）——界面与现在逐像素一致，满足"连控制连接点也不显示"。
- **开启时**：控制 handle 出现在节点上（建议输出控制口在右侧、可绑定参数做成左侧或参数行内的目标 handle），样式区别于音频圆点（如菱形/方形 + 不同颜色，如橙色 `#f0a24c`）。

### 4.2 连线区别显示 + 形状标注

- 引入自定义 edge 类型（目前无 `edgeTypes`，App.js 仅定义 nodeTypes）：控制边用**虚线/动画虚线 + 控制色**，与音频 bezier 实线区分。
- 边上 label 显示**求值后的形状**：如 `标量`、`[2]`、`[2×2]`。求值逻辑与 `resolveExprValue`（graphUtils.js:19-27）同源，按两端节点当前 params 计算；源/目标形状不一致时 label 变红并加 ⚠。

### 4.3 连接时匹配检查

在 `onConnect` 增加校验（目前只有输入独占检查）：

1. **类型检查**：控制 handle 只能连控制目标（bindable 参数 handle），音频口只能连音频口；跨类型直接拒绝。
2. **形状检查**：两端 shape 表达式按当前 params 求值，不匹配则拒绝并在 status bar 报中文原因（如「形状不匹配：[3] → [2×2]」）。
3. **策略检查**：`restart_required` 参数无 bindable handle，天然不可连。

### 4.4 动态签名的联动（本需求点名的难点）

仓库已有成熟机制可镜像：参数变化时 `onParamChange`（App.js:567-601）重算 `resolvePorts` 并**剪掉 handle 已失效的边**。控制链路照搬：

- 影响源端 shape 的参数变化（如 matrix_mul 的 rows/cols）→ 重算相关控制边两端形状 → 形状不再匹配的边**标红保留**（比直接剪线友好，用户改回参数即恢复；音频边维持现有剪线行为即可）。
- `affects_signature` 参数本就需要重编译，控制边校验也随编译 API 在后端复核（见下）。

### 4.5 持久化往返

- `graphToFlow`/`docToViews`：读 `control_connections` 段生成控制 edges（edge data 标记 `kind: 'control'`）。
- `flowToGraph`/`viewsToDoc`：控制 edges 单独写回 `control_connections`，音频 edges 维持原格式。
- 注意 `id` 生成规则避免与音频边 `e-<from>-<to>` 冲突。

### 4.6 后端校验 API

编译是唯一"校验"入口（`POST /api/projects/{name}/compile`）。compiler 在现有 `connections` 校验旁加 `control_connections` 校验（存在性、bindable、update_policy、shape 匹配），错误进编译报告，UI 编译时即可暴露失配。

---

## 五、运行时语义（第 1/2 期概要，本期不实施）

### 第 1 期：块边界参数推送（推荐先行）

- compiler 把控制连接编译进 plan 新段 `control_links: [{src_node, src_slot, dst_node, dst_slot, shape, divisor}]`。
- runtime 每块（或每 N 块）读源槽值（复用 probe_slots/get_parameter 路径），写目标 `set_parameter`。**RT 红线**：写动作必须与音频线程的关系明确——建议在音频回调块边界、同线程内调用，禁止跨线程锁；目标参数仅限 `immediate/smoothed`。
- 生成路径同步：generator 模板输出等价的静态轮询代码，跑一致性测试。
- 串行链路（SerialSession/OLINK）天然兼容：控制值本质就是 RW 槽写。

### 第 2 期：控制速率信号端口

- control 端口携带浮点缓冲（控制 rate，如每块 1 个值或 audio rate 全速率），runtime buffer 分配复用音频 buffer 路径，签名中 channels 即 shape 展平长度。
- 组件 process 判空读取控制输入（多端口组件"未连接引脚为 NULL"的既有约定直接适用）。
- 这是 sidechain 压缩、包络跟随调制的终态，但工作面最大。

---

## 六、工作量与风险

### 工作量粗估

| 期 | 范围 | 量级 |
|---|---|---|
| 0 | schema(shape/bindable) + UI(开关/handle/自定义edge/校验/持久化) + compiler 校验 + 2~3 个示例组件升级 | 中（UI 占 60%） |
| 1 | plan 新段 + runtime 块边界推送 + generator 模板 + 双路径一致性测试 | 中 |
| 2 | control 缓冲端口 + buffer 分配 + 组件改造 + 一致性测试 | 大 |

### 风险清单

1. **双路径一致性**（仓库红线）：第 1/2 期必须在动态加载与代码生成两条路径实现等价语义，`test_generated_run_matches_dynamic_run` 会卡。第 0 期无运行时语义，不受影响。
2. **RT 安全**：第 1 期 set_parameter 进音频线程需谨慎，组件实现内禁止 malloc/锁；先在 `block_boundary` 策略参数上试点。
3. **shape 表达式能力**：复用 `param:` 求值即可覆盖 rows/cols/channels 类场景；暂不引入新表达式语法，避免 compiler/UI 两套求值器发散。
4. **旧工程兼容**：`control_connections` 独立段 + manifest 新字段全可选，旧工程、旧组件零影响。
5. **UI 复杂度**：OrpheusNode 已承担端口行/徽标/探针染色/nodeWidgets，控制 handle 再加一层需注意可维护性，建议控制 handle 渲染独立成子组件。

## 七、建议的落地顺序

1. schema 加 `shape`/`bindable`（向后兼容）+ compiler 校验 + matrix_mul/fir/level_detect 三个组件试点声明；
2. UI 第 0 期全量（开关、handle、虚线 edge、形状 label、onConnect 校验、动态签名联动、持久化）；
3. 示例工程（level_detect → gain 的标量链路、probe_rms → matrix_mul 的矩阵链路）+ pytest（编译校验、往返序列化）；
4. 评估第 1 期运行时推送的真实需求强度后再动工。

---

## 八、关键设计决策（Q&A 沉淀）

### 8.1 代码生成形态：注入式，经标准 ABI 槽

**结论：注入式**，不用"全局变量+引用式"。生成代码在块循环中显式完成"读源槽 → 写目标参数"：

```c
/* ==== 控制链路（块边界执行，延迟固定 1 块） ==== */
static void control_tick(void) {
    /* level1.level [标量] -> gain1.gain */
    float ctl0;
    if (orpheus_get_parameter(&inst_level1, LEVEL1_LEVEL, &ctl0) == ORPHEUS_OK)
        orpheus_set_parameter(&inst_gain1, GAIN1_GAIN, &ctl0);

    /* probe1.rms [4] -> matrix1.matrix [2x2]（BULK 槽） */
    static float ctl1[4];   /* 形状生成期已知，静态分配，无 malloc */
    if (orpheus_read_bulk(&inst_probe1, PROBE1_RMS, ctl1, 4) == ORPHEUS_OK)
        orpheus_write_bulk(&inst_matrix1, MATRIX1_MATRIX, ctl1, 4);
}
```

理由：
1. **双路径一致性**：动态路径（runtime 块边界做同样的 get/set）与生成路径语义同构，逐字节一致性测试直接覆盖。全局变量+指针引用在动态路径无对应物，等于一个特性两套语义。
2. **组件零改动、封装不破**：`set_parameter` 仍是参数唯一写入口，范围钳制/校验/`update_policy` 检查天然生效（`restart_required` 天然连不进来）。
3. **反隐含**：全局变量式把数据泄漏到共享状态，写入时机与校验不可见。
4. 若未来需音频速率调制（第 2 期 sidechain），正解是 control 端口挂真实缓冲（显式连线），而非隐藏全局变量。

### 8.2 参数解析：声明为骨、求值为辅，零推断、零编译依赖

**核心立场：编译不产生新事实，只做校验；所有形状编辑期即时可知（反 AWE "编译一次才知道参数"）。**

| 内容 | 方式 | 说明 |
|---|---|---|
| 形状规则 | 声明（manifest `shape: [param:rows, param:cols]`） | 组件作者声明一次，复用端口表达式语法 |
| 具体形状值 | 自动**求值**（非推断） | UI 与 compiler 同一套 `param:` 表达式求值器，改参即时刷新，无需编译 |
| 可否被绑定 | 声明（`bindable: true`） | 作者明确意图，默认不可绑 |
| 类型/形状转换 | 禁止隐式 | 严格相等；需转换则显式放适配组件（`ctl_broadcast`/`ctl_pick`/`ctl_to_int`） |
| 连线目标 | UI 交互层辅助 | 拖到节点上若唯一匹配则自动选中，纯交互便利，无语义推断 |

机制保证：
- 工程 YAML 只存声明（`control_connections` 的 from/to），不存求值结果 → 派生数据不落盘，无陈旧真相。
- 求值确定性：`shape 表达式 + 当前参数 = 具体形状`；UI 端 `resolveExprValue` 与 compiler `_resolve_value` 同语义。连线上看到的 `[2×2]` 即编译期算出的 `[2×2]`。
- 编译退化为纯检查（形状失配/目标不可绑/restart_required），编译不通不影响图上信息完整性。

## 九、双平面语义：回环、反向传播与链路时序

### 9.1 拆成两个平面

| 平面 | 内容 | 时序 | 环 |
|---|---|---|---|
| 签名平面 | shape/采样率/通道数，表达式声明 | 编译期（=编辑期即时）拓扑求值 | 结构性禁止，成环即编译错误 |
| 控制平面 | bindable 参数的值流动 | 块边界两相快照，每链 1 块延迟 | 允许，闭环=延迟反馈环 |

### 9.2 签名平面：结构性无环

- `shape` 表达式只引用**本节点**参数，跨节点依赖不进表达式；
- **bindable 参数禁止 `affects_signature`**（签名参数必为 `restart_required`，与 bindable 要求的 `immediate/smoothed` 互斥）→ 运行期控制链改不动签名，形状编译后即为常量；
- **反向传播**（下游决定上游，如 wav_out 跟随源采样率的现有特判）泛化为编译期有向依赖图的拓扑求值：表达式可声明拉取上游端口签名（如 `upstream:in.sample_rate`）；输入全是编译期常量，即 DAG 约束求解，编辑期即时出结果；成环则 Kahn 拓扑排序余留节点即环，编译报错并列出环链（`a.channels → b.count → a.channels`）。

### 9.3 控制平面：闭环合法，每条链 = 单位延迟

闭环控制（AGC：`level_detect → gain → 音频 → level_detect`）合法且必须支持。语义：**每条控制链自带 1 块延迟**（单位延迟环节），闭环天然含延迟，无代数环问题——块 k 的目标值取决于源在块 k-1 的值，行为确定。

### 9.4 链路形式：快照式两相提交（解决 get/set 串链的顺序敏感）

裸 get/set 逐链执行时，多跳链（A→B→C）的传播延迟取决于生成代码行序——这是"不方便串成链路"的本质。解法是用语义消掉顺序，**先全读、后全写**：

```c
/* 控制帧：上一块边界的快照（可经 PROBE_JSON 整体观测，便于调试） */
typedef struct { float level1_level; float probe1_rms[4]; } CtlFrame;
static CtlFrame cf;

static void control_tick(void) {          /* 块边界调用一次 */
    /* 第一相：读 —— 全部源槽 → 快照 */
    orpheus_get_parameter(&inst_level1, LEVEL1_LEVEL, &cf.level1_level);
    orpheus_read_bulk(&inst_probe1, PROBE1_RMS, cf.probe1_rms, 4);
    /* 第二相：写 —— 快照 → 全部目标 */
    orpheus_set_parameter(&inst_gain1, GAIN1_GAIN, &cf.level1_level);
    orpheus_write_bulk(&inst_matrix1, MATRIX1_MATRIX, cf.probe1_rms, 4);
}
```

性质：
1. **顺序无关**：行序不构成语义，链路任意串联/扇出，A→B→C 确定两块延迟；
2. **闭环自动良定义**：每条边都是单位延迟，无需环检测（最多提示「闭环含 N 个单位延迟」）；
3. **双路径一致 trivial**：动态路径 runtime 做同样的两相操作；
4. **手工风**：直线代码、无表驱动间接层、静态分配、无 malloc。

### 9.5 零延迟链（可选演进）

默认 1 块延迟覆盖绝大多数场景。确需同块穿透时**显式声明** `latency: 0`：compiler 对零延迟边子图拓扑排序生成顺序代码，并对零延迟边子图查环报错（等同 Simulink direct-feedthrough 分析）。默认有延迟、零延迟须声明，符合"自动化但不隐含"。

---

## 十、实施状态（已落地，2026-08）

第 0 期与第 1 期已完整实现（框架 → 界面 → 代码生成全链路）：

- **schema/registry**：parameters 新增 `bindable`/`control_source`/`shape`（component_manifest.schema.json）；工程 schema 新增顶层 `control_connections`；`/api/components` 经 `parameters` 原样透传，UI 零后端改动拿到新字段。
- **compiler**：`_validate_control_links()` 全量中文校验（存在性/bindable/control_source/update_policy/非 affects_signature/类型严格相同/shape 两端求值后严格相等），并拒绝**重复目标**（同一参数被多条链驱动——两相快照下同块两写属模糊行为），产出 `plan.control_links`；subgraph flatten 与 resolve.py（alter）同步处理控制连接。
- **跨子图**：`subcomponents[].public_parameters` 声明 input/output 控制点及 `maps_to`。input 可由实例参数覆盖并作为控制目标，output 映射内部可读参数并作为控制源；flatten 后端点变为 `<实例>__<原子节点>:<参数>`，方向错误编译期拒绝。
- **runtime 动态路径**：`Runtime::control_tick`（runtime.cpp）挂载于 `process_block` 节点循环之后、块计数之前——rt_host 按 block_size 分块驱动，tick 恰为每图块一次；两相快照、字符串缓冲 load_plan 预分配（256B），process 路径零分配。
- **代码生成路径**：generator 在 `orpheus_generated_process` 末尾生成等价 `control_tick()`（快照静态数组 + 直线 get/set 代码，每链一行 `src [shape] -> dst` 注释）；win 宿主/dsp 骨架/文件时钟共用同一挂载点，模板零改动。
- **UI**：`ui/src/ControlEdge.js`（虚线动画 + 形状 label + 失配红）；OrpheusNode 控制区（`ctl:<param>` 方形橙 handle，开关门控）；App.js 工具栏开关（localStorage `orpheus.showControlLinks`，默认关）、onConnect 全量校验、参数改动后失配边标红保留；graphUtils `resolveShape`/`shapeText`/`shapeEquals` 与 `control_connections` 往返序列化。
- **试点组件**：gain.gain_db（bindable）、level_detect.level / probe_rms.rms（control_source）、matrix_mul.matrix（shape=[param:rows, param:cols]）。
- **测试**：`test_control_links.py` 16 项（含重复目标拒绝、扇出、多跳中继）+ `test_server.py` compile API 2 项（非法链 400 中文报错、合法链响应含 control_links）+ `ui/src/graphUtils.test.js`（jest 11 项：resolveShape/shapeText/shapeEquals/控制 handle/doc↔views 往返）+ `test_generated_run_matches_dynamic_run_with_control_link`（双路径逐字节一致 + 无链基线对照证明控制生效）；示例 `examples/control_link_demo.yaml`（电平闭环 AGC）。compile API 响应新增 `control_links` 字段（增量兼容）。

**2026-10 BULK 扩展**：

- 数组端点显式声明 `kind: bulk`、数值 `type`、`shape` 与 `bulk_slot`；初始化字符串参数与运行期数组槽不再混为同一类型。
- compiler 要求两端 shape/type 一致、slot 容量不小于 shape count、目标启用 double bank，并在 plan 标记 `transport: bulk` 与实际槽 ID。
- 动态 Runtime 在 load plan 时预分配快照并缓存 active/shadow 指针；块末先全读、后全写，下一块开始前 commit，实时路径零分配。
- generator 产出等价静态数组和 `orpheus_control_get_bulk/write_bulk` 直线代码；动态/生成两块传递集成测试通过。
- 新增 `orpheus.builtin.bulk_relay`，用于同 Task 数组快照、中继和多跳控制。
- 标准控制连接禁止跨 Task；跨 Task/Runtime 必须使用显式控制/事务 bridge，不能依赖全局入口的偶然调用顺序。

**当前边界**：运行期支持 float/int/bool 标量、string 透传和同 Task typed BULK；零延迟链（`latency: 0`）、跨 Task/Runtime 控制事务桥和第 2 期 control-rate 缓冲端口 sidechain 尚未实现。
