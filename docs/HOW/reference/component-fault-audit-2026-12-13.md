# 组件错误闭环的四项边界核实

核实日期：2026-12-13。基线：`bb618fcb9186615c00ac783d6f7e632b09a54aee`。

核实结论：四项均存在。第 3 项应精确表述为 **UI 主动停止时丢字段，后端保留旧缓存但缺最终快照**，不能说后端已经把所有记录删除。核实阶段仅补充证据；随后按用户“修复并回归”的要求实施了下文的修复跟进。前六节记录的是基线行为，不是当前修复后的行为。

## 1. 锁存拒发覆盖首因：已复现

位置：[orpheus_chain.h](../../../orpheus_abi/include/orpheus_chain.h)，`orpheus_chain_enter` 与 `orpheus_chain_continue/emit`。

隔离 MSVC 19.44 / Release 测试直接包含当前头文件，分别走 `continue` 与 `emit`。组件首块返回 `-1`；后续算法正常，返回出口调用的结果。已有锁存使出口直接返回 `ORPHEUS_ERR_PROCESSING (-5)`，执行包装又将其当作当前新错误写入地图：

| 块 | 返回码 | 地图错误码 | 次数 | generation | 帧位置 |
|---|---:|---:|---:|---:|---:|
| 0 | -1 | -1 | 1 | 1 | 0 |
| 1 | -5 | -5 | 2 | 2 | 8 |
| 2 | -5 | -5 | 3 | 3 | 16 |

两种出口结果相同。第三块前提交基于初次观察的 `generation=1` 清除请求，因为拒发已把版本推进到 2，该请求被忽略。

关键条件是组件向上传回出口的拒发码。若后续算法直接返回成功、完全不调用出口，现有 fallback 确实能保留原错误码；原先的故障测试主要覆盖了后一种情形，所以没有暴露此问题。

修复边界：区分新发算法/交付错误、下游传播错误，以及由旧故障造成的输出抑制。抑制不能新增次数、版本或覆盖首因位置。不能简单把所有后续 `-5` 都忽略，否则会漏掉真实的新错误。

## 2. 成功短交付重播旧尾部：两版真实回调均复现

位置：[动态宿主](../../../orpheus_runtime/src/rt_host.cpp) 的 `data_callback`、[生成宿主模板](../../../orpheus_core/orpheus_core/templates/host_win.c) 的 `host_data_callback`。

复用原有真实回调集成夹具，源首块交付 128 帧、每样本 `0.25`，第二次回调仍请求 128 帧，源成功交付 64 帧、每样本 `0.5`。两条执行实现的第二次设备输出均为：

- 前 64 帧：`0.5`，来自本次有效交付。
- 后 64 帧：`0.25`，来自上一块残留。

测试直接调用生产回调，不创建或启动声卡。独立故障支路沿用原夹具；被测音频出口两次均成功交付，故不是“处理失败后读取旧块”的旧用例。输出快照避免借用缓冲被随后改写，但没有解决宿主按请求帧数 `n` 而非本次交付帧数复制的问题。

修复边界：有效数据只允许复制 `min(请求长度, 本次交付长度)`。剩余设备帧必须由明确的输出边界策略处理；本核实没有选择静音、保持或淡出策略，也不据此宣告所有固定块组件都支持任意长度。异步 ring 播放回调中也有按请求长度复制的同类代码，应纳入后续回归；本次额外实验验证的是上述两版直接回调。

## 3. 主动停止丢失 UI 记录，且没有最终快照：均已复现

位置：[App.js](../../../ui/src/App.js) 的 `doRtStop`、[server/app.py](../../../orpheus_core/orpheus_core/server/app.py) 的 `rt_stop`、[BridgeSession](../../../orpheus_core/orpheus_core/bridge/core.py) 和 [ProcessBridgeSession](../../../orpheus_core/orpheus_core/server/bridge_process_session.py) 的 `stop`。

浏览器测试先收到故障、请求清除并看到历史记录，再点击停止。模拟的状态接口在停止后仍返回该历史记录，但 `doRtStop` 仅设置 `running/logs/probes`，丢弃 `faults`、能力和读取状态，故障面板消失。测试已断言这一消失行为。

后端另用真实 `BridgeSession` 与内存模拟端点核实：先缓存 generation 1，把端点更新为 generation 2，再调用停止 API。线上的系统请求只有 `STOP`，没有后续 FAULTS；状态 API 仍给出 generation 1、`fault_ready=true`，没有记录不完整的标记。

后端 manager 没有在单工程停止时移除 session，缓存本身还在。因此需要分别修复：UI 优先保留手头已见记录；后端提供“停处理并等待边界确认 → 读最终快照 → 断连接”的语义。现有 `STOP` 让 stdio 服务退出，不能靠在其后补一个普通查询保证完成；端点不支持或读取失败时应保留缓存并标明未获得最终快照。

## 4. 身份与刷新顺序不足：三个子项均成立

位置：[identity.py](../../../orpheus_core/orpheus_core/bridge/identity.py)、[BridgeSession](../../../orpheus_core/orpheus_core/bridge/core.py) 的 `connect/poll_faults/clear_fault`、[清除 API 请求模型](../../../orpheus_core/orpheus_core/server/app.py)。

### 控制表摘要不等于图身份

编译两张同节点、同控制表，采样率分别为 48000 和 44100 的图：

| 采样率 | graph_hash | id_map_hash |
|---|---:|---:|
| 48000 | 13480215830583725948 | 17614981098661271854 |
| 44100 | 4418371528501828832 | 17614981098661271854 |

这不是哈希碰撞：`id_map_hash` 本来只摘要控制表。握手虽已读出 `graph_hash/plan_hash`，`identity_verified` 却仅比较 `id_map_hash`；未传期望值时也直接通过。模拟端点返回任意图摘要 `0x11`，表摘要匹配即可获得写权限。

修复应利用图身份限制图实例映射和写操作。若要求确认具体部署，还需要定义构建/组件实现/资源等的部署身份：现有图或计划摘要不自动等同于二进制部署摘要。

### 清除没有运行会话约束

当前清除仅携带 index、generation、mask，generation 是实例局部版本。REST 实测在同名工程替换成新会话后，旧会话产生的清除请求仍转发给新会话；携带额外 `session_id` 也被现有请求模型忽略。两个会话若 index/generation 重合，版本检查无法识别请求属于旧运行。

修复应将请求绑定到当前运行会话；还需明确端点重启或图重载是否产生新的实例世代，不能把工作区编辑租约当作运行会话身份。

### 分页查询完成顺序可使缓存倒退

对真实 `poll_faults` 用模拟分页响应进行确定性交错：旧查询已拿到两页 generation 1，在解析最后一页时暂停；新查询完成两页 generation 2 并发布缓存；恢复旧查询后，缓存从 `[2,2]` 退回 `[1,1]`。暂停点在 CALL 返回后的解析阶段，没有占用 CALL 锁，所以半双工单请求串行化也不能防止此问题。

修复可以串行化整次刷新，或对刷新请求和会话身份编号，只接受仍有效的提交。另须区分“防止旧查询覆盖新缓存”和“整张分页地图来自同一时刻”：后者需要额外的端点快照语义，本次没有证明现有分页具备全图原子性。

## 复现与验证范围

本地隔离材料位于 `build/fault-review-2026-12-13/`（构建目录不提交）：

- `audit.py` / `result.log`：首因、双路径真实设备回调、图身份、查询交错、后端停止、跨会话清除。
- `fault-stop.spec.cjs` / `playwright.config.cjs` / `ui-result.log`：现有生产 UI 的停止丢记录复现，1 项通过。此处“通过”表示断言缺陷存在，而非修复已通过。
- `protocol-tests.log`：现有故障协议测试 8 项通过。
- `native-tests.log`：现有 `fault_snapshot_smoke` 1/1 通过。

隔离核实命令为 `.venv\Scripts\python.exe -X utf8 build/fault-review-2026-12-13/audit.py`，须配合上述基线源码使用。该脚本断言缺陷存在，不作为修复后的回归入口；当前回归已纳入下面列出的正式测试。隔离脚本借用仓库测试夹具，生成组件、独立 MSVC Release 构建和计划，不修改内置组件或用户正式工程。核实浏览器使用独立端口 19823 和临时工程，结束后删除临时工程。

没有连接实体声卡或 DSP 板，没有把日志发送到外部。没有把之前协议、批处理或快照冒烟测试通过视为这四个边界已正确的证据。尤其 2026-12-12 的“历史保留”“原错误码保持”“有效输出快照”验收范围不足，以上复现补充并限制了原实现说明。

## 修复跟进：2026-12-13

1. **首因**：chain node 单独记录本次抑制返回码。出口因既有锁存拒发时不写新错误，包装向上传回原错误码；空主动报告不当作新发报告。新的非抑制返回错误、非空主动报告仍入图。`fault_chain_suppression` 覆盖 continue/emit、普通返回/主动报告、重复抑制、有效版本清除及真正的新错误。仍不能仅凭同一个整数区分算法自行处理拒发后又产生的同码新错误，组件应主动报告这种歧义。
2. **短交付**：动态与生成宿主、直接与 ring 播放回调统一调用 `orpheus_copy_audio_output`，按本次有效帧与请求帧的较小值复制。未交付的设备帧沿用原有无有效输出的置零行为，避免上次残留，不实现淡出、保持或恢复。真实两版直接回调与零帧公共 helper 都有回归。
3. **停止与最终快照**：Runtime 与生成图使用共享的预分配原子处理门，关闭后拒绝新的处理入口；已进入的图/Task 调用自然完成，不在实时线程等待。Bridge 增加可协商 CAP_QUIESCE 和 EXECUTION 命令 1，状态 3 表示处理已停止、通信仍服务。后端等待该边界，再读取错误地图，最后 STOP；失败或旧端点无法保证时保留缓存并设置 `fault_final_complete=false/fault_final_error`。停止 API 和批处理响应都返回完整诊断字段。UI 不再丢弃字段，保留已见记录，显示不完整提示；停止前迟到的状态响应不能让会话重新变成在线。
4. **身份及顺序**：所有后端接入传入期望 graph_hash 与 id_map_hash，写操作与故障映射要求两者均已匹配；缺少期望身份不自动放行。状态携带随机运行 session_id，REST 清除必须携带相同 ID；Bridge 清除与重握手按刷新锁串行，再校验 generation。整次分页读取串行提交，旧查询不会覆盖新缓存；会话 ID 与地图一起从缓存读取。

图身份校验不是二进制部署认证。当前 session_id 是主机访问会话身份，串口设备重启或图重载必须重新握手/接入，不能把它当成实机 boot ID；本轮没有实现热重载/透明重连。运行中分页仍是逐实例一致，只有处理停止后才获得稳定最终地图。组件 ABI v7 的 descriptor/context/state 布局未改，Bridge Backend 的静态集成方需要重建；远端旧 Endpoint 没有 quiesce 回调时不会被误标为支持。

正式回归入口：

- `tests/fault_chain_suppression.cpp`、既有 `fault_snapshot_smoke` 和完整 CTest。
- `orpheus_core/tests/test_component_faults.py`：动态/生成、全局/Task、真实回调、初始化失败与最终快照。
- `test_fault_session_boundaries.py`：同控制表不同图、整次分页串行、等待停止边界、读取失败及旧端点兼容。
- `test_fault_protocol.py`：REST 会话约束与 uint32 范围。
- `test_fault_batches.py`：双路径正常/失败最终地图及 WAV 字节一致。
- `ui/src/runtimeFaults.test.js`、`RuntimeFaultPanel.test.js`、`ui/e2e/runtime-faults.spec.js`：完整/不完整停止、历史保留、迟到状态不复活、1024px 布局稳定。

本轮验证记录（不同分组有重叠，不将计数相加作一次全量结果）：

- 主构建成功，最终完整 CTest **88/88**。后加的零帧/短交付 helper、普通/主动报告空报告及处理门边界用例已重建并包含在最终 CTest 中，日志 `build/fault-fix-ctest-final.log`。
- 故障双路径和批处理第一轮 **9 passed**，包括两版真实设备回调的失败/64 帧短交付、初始化失败及 WAV 逐字节一致，日志 `build/fault-fix-integration.log`。
- 扩大相关回归首轮 **170 passed / 1 failed / 64 setup errors / 1 deselected**，日志 `build/fault-fix-regression.log`。1 项是生成代码新增内部 static 实现后，旧测试把公开入口和内部实现混为一谈，现已只校验公开入口仍可链接；64 项由同一 BULK 夹具产生：旧夹具直接给 cl 传 GCC 参数，修正后又暴露缺少显式触发输入声明。已改为沿用 MSVC CMake 环境并补声明，没有放宽产品编译校验。对应 BULK 与生成宿主重跑 **78 passed**，日志 `build/fault-fix-bulk-regression.log`。
- 最终补充边界分组 **17 passed**，实际 Endpoint 请求 quiesce 后，全局/Task 处理入口不再执行健康支路，覆盖动态/生成两条路径；会话/REST 再跑 **16 passed**，含重握手换 ID、同名工程新会话拒绝旧清除，日志 `build/fault-fix-boundary-final.log`、`build/fault-fix-session-final.log`。
- 前端相关 Jest **17 passed**；全量 Jest **222 passed / 1 failed**，仍是先前在基线复现的 `interfaceModel.test.js` 中 edge_labels 布局断言。生产构建成功；1024px Playwright 完整/不完整最终快照 **2 passed**，均验证历史保留、停止前迟到状态不复活、画布位置稳定。日志 `build/fault-fix-jest-final.log`、`build/fault-fix-jest-all.log`、`build/fault-fix-ui-build.log`、`build/fault-fix-e2e.log`。
- 全量后端门禁 `pytest orpheus_core/tests --failed-first --maxfail=1` 仍首先停在已知的 `test_audio_adapters::test_rational_src_exact_rate_and_clock`：有理 SRC 的非整数载荷块长被现有编译器拒绝，日志 `build/fault-fix-full-gate.log`。扩大分组排除了此前已在基线复现的 `test_build_and_graph_generation_reject_stale_shell_without_output`（构建锁创建 build 目录与旧断言不符）。因此不宣称全部后端测试全绿。

扩大分组包含现有声卡枚举与实时会话生命周期用例；真实回调的短交付复现与回归本身不启动设备。未验证 DSP 真机，未发送外部日志，未修改用户正式模型或回收/删除组件。

## 已知测试清理跟进：2026-12-13

上面的门禁失败是故障修复阶段的历史结果。按用户后续要求，对三处已知失败清理如下；没有修改产品算法、组件声明、编译器或锁机制来迁就测试：

1. 前端移除布局对象必须恰好只有三个字段的过时断言。仍验证引用布局转为内嵌布局、原文档不被修改以及公开端口 UI 往返保存；新增空 `edge_labels` 不应让此用例失败。
2. SRC 原构造确实错误：降采样后 96 帧，升采样却未配置 input_frames，使用默认 416，算出非整数 `416×13÷3`；普通 gain 还被假定能自动接收不同于 Task 量子的载荷。相关一组测试还依赖旧的自动组块/拆块/窗口调度，已归档到 `recycled/tests/legacy_audio_adapter_contracts_2026_12_13.py`，不再参与 pytest 收集。专用接口数值测试继续覆盖这些组件；新增显式 416→96→416 构造、反向节点声明顺序与错误 416 帧输入拒绝检查，并扩展独立卷积对照到 416→96 和 96→416 两种实际载荷。载荷尺寸检查读取 port_signatures，不混同节点的 Task 调用量子。
3. 构建锁必须先建 build 目录才能打开其中的 `.component_build.lock`，目录存在不代表已开始构建。移除“不允许 build 目录存在”的断言；保留陈旧生成物错误及生成目录不存在的检查，另断言 CMake 配置/编译方法未被调用、组件库不存在。

这次清理的回归结果：相关后端 **31/31 passed**（显式重分块、整数抽取、SRC 独立卷积、组块/拆块、窗口/重叠和陈旧生成物拒绝），前端全量 Jest **223/223 passed**。归档目录单独执行 collect-only 确认为零用例，不依靠 skip/xfail 隐藏失败。日志分别为 `build/legacy-tests-regression.log`、`build/legacy-tests-jest.log`。这是相关后端分组的结果，不宣称整个后端测试集全绿；未改产品运行代码，前端仅修改测试断言。
