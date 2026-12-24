# AI 音频图设计、运行与证据闭环

本指南供使用 Orpheus 完成音频任务的 AI 使用，不是修改 Orpheus 框架的开发指南。以真实组件契约、工程验证和可复现实验为依据；无需大模型专用 MCP 或外部付费模型。以下入口来自仓库现有实现，不代表系统自己会自动设计、优化或完成专业听音验收。

## 1. 先明确设计任务，再选工具

- 定义场景和目标（路由、声道映射、增益、频率响应、延时、动态范围、噪声等），输入输出、采样率/块长、单位、声道顺序、平台、时钟域、允许延迟与资源预算。把未给出的物理条件标记为假设，而非测量事实。
- 先看 [内置组件目录](../../components/orpheus/builtin/README.md)，再读候选组件自己的 `component.yaml`、README 和必要的实现，或者用 `GET /api/components`（已有服务）及 `GET /api/projects/{name}/components` 查项目可用的包。核实组件 ID、实际端口类型、载荷形状、参数单位/范围、更新策略、时钟及发布顺序；不要凭中文组件名或通用 DSP 经验猜参数。
- 优先复用已有组件、复合图和示例，不为了一个工程修改通用 ABI/runtime。用 `project.yaml`（格式参考 [project-format](project-format.md) 与当前 schema）保存图；独立实验用明确的用户工程或试验目录，不覆盖已有模型、素材、输出。不把演示图替换为生产工程。图中区分 audio、bulk 数据、纯触发和参数控制：不要用音频线假装参数、不要把触发事件或数组画成音频声道；确认数据先准备再触发，跨 Task 的数据必须满足桥接/同步约束。时钟树与任务内调用树不同，查 [调度](../../docs/HOW/reference/task-trigger-routing.md) 和 [执行模型](../../docs/HOW/reference/execution-model.md)。
- 项目设计、验证、算法等价和调音验收是四种工作，分开标注结果。静态编译通过不等于所有输入下运行正确；软件输出也不能证明实际扬声器、车辆或房间内的声学效果。

## 2. 无 UI 的可重复验证

在仓库根、已经安装 `orpheus_core` 的 Python 环境执行。若使用源码目录而未安装，可先按项目环境准备说明安装。先运行 `--help` 确认使用本 checkout 的 CLI，不能虚构 `run`、`debug`、`tune` 子命令。

以下示例是现有软件配方，不需要声卡。替换为用户明确授权的项目路径时，先检查所需组件、文件资产和目标平台；不要静默切换到一个无关示例来冒充用户工程验收。

```powershell
python -m orpheus_core.cli validate examples/04_speaker_management/recipe_crossover_lr4.yaml --json
# compile 会写入同路径的 .plan.json；只在允许写产物的工作副本执行
python -m orpheus_core.cli compile examples/04_speaker_management/recipe_crossover_lr4.yaml --strict --backend dynamic
# 软件示例 runner，把产物放 build/example-runs/；本机须有可用 CMake 工具链
python scripts/run_example.py 04_speaker_management/recipe_crossover_lr4.yaml --blocks 32 --backend both
```

- `validate` 默认同时查 YAML、schema、引用和编译；`--no-compile` 不是完整验证。读取退出码和 `summary.invalid/errors/warnings`，不要只看有没有 JSON。`compile --strict` 禁止调试裁剪；记录 plan 的 `ignored_nodes`、`warnings`、调度与 `execution_order`。`--debug` 仅控制未接入流裁剪，不是断点调试。
- `scripts/run_example.py` 是现有示例/软件图验证工具，不是任意硬件工程的通用宿主。按块数推进，`--backend both` 比较动态与生成路径的实际 WAV 字节和 int/float probe 报告；产物目录 `build/example-runs/<父目录名>-<YAML 文件名>/result.json`，输入路径解析自配方目录，输出路径重定位为该目录下展平文件名。使用不同输出文件名；重复同配方可能覆盖旧产物，先保留基线。需要设备、embed、SPORT 或 host buffer 外部供数的图拒绝执行，按对应项目宿主的真实绑定走，不能替换为伪造源后仍宣称验证原图。构建会使用仓库 `build/`，不要与其他正在构建或运行的工作冲突。
- 同一输入、同样块数、配置和初态分别执行；比较峰值、RMS、延迟、通道、数值范围和预期结果，非有限/饱和/故障单独报告。字节一致只证明已执行两个后端的这一组输出一致，不证明算法正确或满足听感目标。

## 3. 已有工程服务 API（用户明确允许操作时）

使用已有受信任本地服务；不必打开 UI。不为测试杀掉用户服务。API 路径中 `{name}` 是 `GET /api/projects` 返回的实际工程名（嵌套目录也可能出现）；不要臆造路径。以 `orpheus_core/orpheus_core/server/app.py`、`edit_lease.py` 与 `ui/src/api.js` 的当前调用为准。

| 意图 | 现有接口与核验 |
|---|---|
| 读图 | `GET /api/projects/{name}` 保留 ETag；参考 `GET /api/projects/{name}/components` 和 `GET /api/projects/{name}/components/{component_id}/readme`。 |
| 创建或编辑 | `POST /api/projects`（`{"name":"..."}`）；`PUT /api/projects/{name}` 发送完整工程文档，带 `If-Match`（刚读到的 ETag）及 `X-Orpheus-Edit-Token`。遇到版本/租约冲突先重新读，绝不强制覆盖；编辑已有工程前确认范围，不能用旧快照覆盖用户同时修改。 |
| 获取写入权 | `POST /api/editor/acquire`，按返回 token 使用 `X-Orpheus-Edit-Token`；不默认 takeover=true，不能抢走用户编辑租约。完成后 `POST /api/editor/release` 释放自己的租约；长任务按当前编辑器续租机制维持。 |
| 编译 | `POST /api/projects/{name}/compile?backend=dynamic`；读取 `plan_path`、`execution_order`、`tasks`、`ignored_nodes`、`warnings`、`node_rates`。如需生成路径检查，使用 `backend=generated`。编译会写计划产物。 |
| 离线运行 | `POST /api/projects/{name}/jobs` body `{"operation":"run","pace":false}`；仅图无实时设备才是离线。对应生成执行 `{"operation":"run-generated"}`。同步接口为 `POST /api/projects/{name}/run` 和 `/run_generated`。打开实际硬件前先确认用户授权和音量/接线/保护条件，不在软件验证中自动启用声卡。 |
| 轮询 | `GET /api/jobs/{job_id}`，等待 `state=done` 或 `error`，查看 `error` 或 `result`。后台任务 done 也可能包含 `result.status=error`/非零 `returncode`；核验 `mode`、退出码、fault 字段、日志、实际块数、`ignored_nodes` 及输出，不把 started 或 job done 当作离线完成。 |
| 取输出 | `GET /api/projects/{name}/files?ext=.wav` 或读取 `result.outputs`；`GET /api/projects/{name}/files/{relpath}` 下载具体产物。返回目录列表可能包括此前运行的文件；对本次输出记录哈希/修改时间和运行结果，不能从列表存在推定本次已产生文件。 |

## 4. 真单步、观测和记录各自解决什么问题

普通运行后获得探针与故障快照不等于连续历史，`rt/status` 不是录波。独立调试器可以针对受支持源、组件和原图记录实际 ENTER（绑定输入）/PUBLISH（本次发布）/RETURN（返回状态）和单步；根据声明区分样本、数组和触发。通过同一拍的 `call_id`/事件顺序、帧位置和真实端口连接关联证据，调用顺序不是画布上的左到右排序。层层引出端口可用 [跨层端口追踪](../../docs/HOW/reference/cross-hierarchy-port-trace.md)。

详细 API 与限制见 [运行调试参考](run-debug.md)；不能把 `compile --debug`、普通实时 Bridge 或设计稿逻辑操作当作已实现断点／完整连续录波接口。保留调试会话的实际能力、输入模式、截断/未采样状态及真实快照。原图调试派生计划不落盘 `wav_out`，因此从调试所得快照和普通离线 WAV 文件是不同证据。

需要连续、类型化的本机离线记录时，可在保存工程后使用 [连续观测](../../docs/HOW/reference/offline-observation.md)：先通过 `POST /api/projects/{name}/observations/targets` 获取有效图的严格目标目录/版本/plan identity，再通过 `POST /api/projects/{name}/jobs` 提交普通 offline run 及 observation 选择。记录文件是独立 JSONL；核对尾部状态、处理帧数和每条轨的有效记录。发布事件和主块末快照具有不同的时序/新鲜度语义；记录器仅支持单时钟非 paced 动态离线运行，不支持实时设备、生成后端或任意未注册私有状态。

需要完整输出时在授权的离线实验图接 `orpheus.builtin.wav_out`，用工程相对路径 `outputs/run_a.wav`（不同实验用不同名字）。它只在正常 destroy 落盘，采用 PCM16、有钳位，最多 16,777,216 个 float 样本/实例（所有通道合计），不支持无限时长或无损 f32 持续录制；实际容量不足或退出异常不能被判断为静默成功。不要将裁剪后的 WAV 作为内部超满幅值或非有限值从未出现的证据；必要时检查调试快照/probe 与 fault。物理采集仍需真实设备、校准和许可。

频响可以用现有 `scripts/measure_transfer.py` 针对同一时钟、同一交错 WAV 的参考及被测通道，确认同步后使用 `--synchronous`；具体场景与参数看 [扬声器示例](../../examples/04_speaker_management/README.md) 及本地 `--help`。这是数字/正确采集条件下的传递函数估计，不能把未校准的 dBFS 转为声压 SPL；不同文件/时钟不能直接宣称相位或延时有效。测量需要明确有效帧数、激励范围、窗长、延时边界、参考/测量声道、缺口和饱和状态。

## 5. 调音与设计分开：当前能做与不能做

- 设计负责拓扑、接口、时序、资源和功能契约。调音在固定、明确版本的图上选择允许修改的算法参数及数值目标，保持采样率/分频/端口签名等结构约束；若必须改结构则重新编译、验证并做新的基线。按 manifest 每参数的范围、类型、shape、bindable/readback 和 update_policy 行事，`restart_required` 不当成可实时安全修改。
- 需要只保存少量值时，使用参数总览的数据片段或对应 tuning fragment API；以实际快照目录中的实例路径+slot 选择 ID，不导出猜测的图显示值。默认值快照由跳过选中调音组的独立 prepare-only 得到，与最近实际运行快照分开。片段沿用 JSON/ORPHTUNE 可移植格式、原预检与事务装载，未出现 ID 保持不变；ORPHDUMP 仍绑定原计划布局。导入前查看匹配/不相交/不兼容项，实际加载后核验回读。
- 当前可以由 AI 使用上述 CLI/API 编排确定性试验，读取已暴露 probe/离线 WAV、调试快照，记录不同候选，依据用户给出的明确指标比较。生成候选不代表已经取得实际设备或真实听感的证据。声学实测、听音、人耳偏好与安全验收必须分别提供证据；不能自行外放高电平扫频，也不能伪造听测或校准结果。
- 已有独立调音包 v1、可读 JSON / 可移植 binary、组拆分/组合、真实 Data ID 绑定，用 `tuning-inspect`、`tuning-preflight`、`tuning-convert`、`tuning-select`、`tuning-compose` 管理候选。操作详见 [调音包 HOW](../../docs/HOW/reference/tuning-package.md)。Native 冷启动可加载 ORPHTUNE 或绑定布局的 ORPHDUMP、读回并导出数值快照；当前 PC JSON 先经工具转换，不等于原生宿主直接解析 JSON。不得把静态 preflight 当作实际写入，也不把冷启动读回当成实时热更新。仍无已验证的通用自动调音闭环、跨硬件自动部署或任意内部变量全量读出。

每轮报告至少保存：用户任务/目标与误差容限；工程、组件/构建及图版本/hash；参数候选与前后差异；输入素材 hash、采样率、声道和时钟、实际帧数/块数及初态；运行后端、目标、验证命令和退出码；probe/trace/输出文件及定位；指标方法、数值、限制/故障，以及建议和待验证项。分开标记「静态设计通过」「软件仿真/实际运行通过」「参考算法等价」「物理/主观验收」；未执行、不支持、未观察、缺失和零值都不是同一结论。

### 编译宏配置

同一普通图可保留互斥测试/产品路径；节点使用 compile_condition（单宏或 !宏），工程声明 compile_macros、compile_configs、active_compile_config。compile/generate 可用 --compile-config 选择本次构建（不改保存配置）；普通 Run/Debug 使用保存的实际配置。必须查看有效 plan.node_configs、真实 ID map 和 compile_selection，不能把UI隐藏当编译关闭、不能运行中切宏或直接 patch Plan。见 [编译宏指南](../../docs/HOW/reference/compile-macros.md)。
