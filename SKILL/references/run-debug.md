# 运行与调试参考

## 目录

- 运行入口与三轴分流
- 实时会话控制协议
- 日志约定（组件如何输出到 UI 日志窗口）
- 故障排查目录（症状→原因→修法）

## 运行入口与三轴分流

- `POST /api/projects/{name}/run`：动态 Runtime 执行。含 device_in/device_out → 外部声卡 callback 触发（rt_host 子进程）；否则执行器主动推进，默认全速跑完即退出。兼容响应字段仍为 `mode: realtime|offline`。
- `POST /api/projects/{name}/run?pace=1`：无设备图仍由同一 Runtime 执行，但按现实时间推进并周期上报 Probe；不是新的执行实现，也不是硬实时。
- `POST /api/projects/{name}/run_generated`：代码生成路径（生成 C 工程→静态构建→运行，块数按输入 WAV 长度计算）。
- UI：「▶ 运行」= 动态 Runtime；「⚙ 编译后运行」= 生成代码；执行触发由图与宿主推导；“真实时长”=主动推进的 pacing 子配置；本机/串口=访问端点。图内时钟域另见 `docs/HOW/reference/timeline.md`。

## 独立调试器：现有 API，而非普通实时 Bridge

前提：用户授权操作保存的原工程，持有本机编辑租约；先读取 `GET /api/projects/{name}/debug/status` 的 `input_options`、检查支持模式与当前状态。通过 UI 的“调试原输入”或 `POST /api/projects/{name}/debug/open` 打开；耗时打开也可用 `/jobs` 的 `operation: "debug-open"`，透传相同字段。使用 `capture_seconds` 明确限额；现有测试包含 `source: "synthetic"`、`source: "host_replay"`，不擅自将真实源改为 synthetic。具体可选输入取服务本次返回的能力，不猜字符串；查看 `orpheus_core/tests/test_debug_workbench_e2e.py` 的实际 API 用法和 `ui/src/api.js`。`compile --debug` 仅为未接入流裁剪，不启动独立调试宿主。

- 打开后的返回包含 `session_id`、`run_id`、`state` 和 `capabilities`；须确认实际得到 `READY_PAUSED` 等有效状态。调试读取和操作都带 `X-Orpheus-Edit-Token`。通过 `GET /api/projects/{name}/debug/status?since=0&limit=64` 分页式查询状态、当前事件及有界事件流；读后保存实际序号，不能假定永远保留历史。
- `POST /api/projects/{name}/debug/command` 的执行命令由 `op`、会话 ID、递增 `command_id`、当前 `run_id` 和需要时的 `pause_id` 组成。已实现测试使用 `watch`（`node,port`）、`breakpoint`（`node,kind:"ENTER"`）、`start`、`next_call`、`step_tick` 等。发送后轮询新状态，确认新 `pause_id`、同一 run、实际 `current`/`next_source_frame`；若超时或操作结果待核对，先查状态，不能盲重发不同命令 ID 或自行假定已前进。
- `snapshot` 查询使用真实事件返回的 `snapshot_id,seq,node,port,direction` 加 `session_id,run_id`；测试明确从 event.inspection 的对应 input/output 获取 snapshot_id。仅在保留范围、支持能力和状态满足时查询。触发无样本，bulk 按形状，音频按有效帧；没有样本/被淘汰/截断时显式报告。
- 正常收尾 `POST /api/projects/{name}/debug/close` body `{"session_id":"实际 ID"}`，查询状态确认会话已清理，并释放自己的租约。隔离调试不会写回工程，不能产出正式 `wav_out` 文件。普通运行获取 WAV、日志、probe 和故障；调试获得有限事件快照，两类证据都须注明来源。具体支持范围看 [实际工作台说明](../../docs/HOW/09-observation.md)，不要把详细设计稿内的所有规划能力当作已落地。

## 实时会话控制协议（rt_host stdin/stdout 文本行）

- stdin：`SET <node> <param> <value>`（纯数字→FLOAT，否则→STRING）/ `GET <node> <param>` / `STOP`（回车或 stdin EOF 同效）
- stdout：`LOG ...`（生命周期/警告）、`PROBE <node> <param> <value>`（每 200ms 上报 readback 参数）、`OK/ERR SET|GET ...` 回显
- stdout 额外：`PROBE_JSON __host__ rb {"level":N,"capacity":M,"primed":bool,"underruns":N,"overruns":N,"bridge":bool}`（每 200ms；异步桥上报环形缓冲水位，后端归入 probes["__host__"]["rb"]，UI 水位计读取；非桥模式 bridge=false）
- 后端 `RtSession` 读线程解析进日志环形缓冲（500 行）与 probes 字典；UI 每秒轮询 `rt/status`
- UI 运行中改参数：非 `restart_required` 的参数即时 `rt/param` 推送；restart_required 的提示需重启会话

## 日志约定

- 主机事件：`LOG ...` 行（启动参数、设备协商周期、停止）
- 组件日志：只允许在 create/prepare/destroy/set_parameter 里 printf（stdout 被捕获进 UI 日志窗口）；**process 里禁止任何输出**（实时线程）
- 运行中的组件数据输出：用 readback 参数 + PROBE 轮询，不要用 log
- 水位警告：`LOG WARN 播放欠载 xN/s`（播放取数不足，建议增大 buffer_size 或检查采集供数）/ `LOG WARN 采集溢出 xN/s`（采集过快或时钟漂移，建议增大 buffer_size 或共用设备）/ `LOG WARN 缓冲预充不足`（采集 2s 未填满水位：loopback 目标未播放或采集设备异常）/ `LOG 缓冲预充完成，开始播放`
- 缓冲预充（异步桥）：环形缓冲从空启动，先等采集填满至容量 1/3（prime_target）再让播放消费，避免一启动就拉空导致慢性欠载。预充期间播放输出静音；2s 未达标告警。水位计可在 UI 实时看到 level 是否增长。
- 设备能力校验：`LOG input/output device native|will convert|caps unknown: <name>: ...`--请求的通道/采样率是否为设备原生；非原生=会转换(告警)，取不到能力信息=unknown。
- 启动日志含 `in_channels`/`out_channels`（采集/播放各自独立，互不相关）。

## 故障排查目录

| 症状 | 原因 | 修法 |
|---|---|---|
| `LoadLibrary error=126` | DLL 文件名缺 `lib` 前缀或未用绝对路径 | loader 用 `lib<target>.dll` 绝对路径 |
| cmake configure 失败/crt2.o 找不到 | PATH 解析到 Perl 的 gcc 4.9.2 | 用主构建 CMakeCache 的 CMAKE_C_COMPILER（Strawberry） |
| 生成工程一跑就崩 | 多组件静态链接共用 `orpheus_get_interface` 符号 | 组件入口用 ORPHEUS_ENTRY_NAME 宏（已全量修复，新组件照抄） |
| 生成工程行为不对（参数无效） | 旧生成器不传参数 | 已修复：生成类型化参数表传入 prepare |
| 实时一停就崩 (0xC0000005) | 设备回调周期 > block_size 导致缓冲溢出 | 回调内按 block_size 分块（已实现）；勿回退 |
| 连续哒哒声 | 设备周期太小（如 2.7ms）欠载 | 已实现 10ms 周期下限；仍有则看 LOG WARN |
| 每隔几秒咔一声 | 采集/播放设备时钟漂移 | 走异步桥（指定设备或 loopback 即自动启用） |
| 调大缓冲仍杂音 | `buffer_size` 单位是帧不是 ms：填 100=100帧≈2ms（远小于自动的≈100ms） | UI「⚙ 设置」可按帧/按时间联动配置；0=自动(≈100ms)；按时间四舍五入到帧 |
| 调大缓冲仍欠载(哒哒声) | 异步桥缓冲从空启动、无预充，播放立即拉空 | 已实现预充：等水位达 1/3 再播放；若仍欠载看水位计 level 是否持续走低=真实时钟漂移，改用同一设备 in/out |
| 持续静音/预充不完成 | 采集未供数（loopback 目标未播放，或采集设备未启动/异常） | 确保 loopback 目标设备正在播放声音；水位计 level=0 即可确认；或改用同一设备 in/out |
| 设备名/日志中文乱码 | 子进程管道按 GBK 解码 UTF-8 | subprocess 加 encoding="utf-8"（已全部修复） |
| 子进程日志块状延迟 | MinGW 全缓冲 + Python 管道迭代预读 | 子进程 setvbuf(_IONBF)+unitbuf；Python 用 readline() |
| 调 gain 音乐不变 | 音乐没进图（device_in 在采集麦克风） | device_in 采集源改 Loopback，或用 VB-Cable 路由 |
| 自激啸叫 | 麦克风→扬声器声学反馈 | 用耳机/降增益；或改 loopback 采集 |
| `LOG WARN ... will convert` | 请求通道/采样率非设备原生 | 正常：miniaudio 自动转换；需原生请改通道/采样率或换设备 |
| `Failed to initialize audio device` | 设备不支持该配置(通道/采样率/独占模式) | 改参数或换设备；先看前面的 will convert 告警 |
| 运行失败无原因 | 进程死在被轮询发现前 | 已实现：退出时自动展开日志面板显示 exit code + 末尾日志 |
| 编译报 "not driven by any clock source" | 图中有不含时钟源的连通流 | 把该流接入时钟域（device_in/wav_in 驱动）或删除 |
| 编译报 "conflicting clock domains" | 同一连通流混入两个强时钟域 | 拆分时钟域；跨 Task 数据在目标 Task 插入 `async_bridge` |
| 编译报“跨 Task 连接必须经过异步任务桥” | 普通音频边跨 Task 直接共享 buffer | 在目标 Task 插入 `orpheus.builtin.async_bridge`；多速率合流可用 `rate_sync` |
| 编译报 "rate mismatch at node" | 节点两个输入分频比不同 | 用速率组件（downrate/resample）统一后再合流 |
| 重采样输出尾部少一截 | 块式抽取丢弃未完成的末尾输出块（≤1 块） | 正常边界行为；输入块数凑成 divisor 整数倍可避免 |
| 组件编译了但 scan 找不到 | manifest 校验失败（Registry 打印 skip 原因） | 看扫描输出，按 schema 修正 component.yaml |
| UI 改动不生效 | 忘了重新 `npm run build`（serve 托管的是 build 产物） | 重新 build；或开发时用 `npm start`（:3000 热更新） |
| PowerShell 改源码后中文坏了 | PS 5.1 默认 GBK 读写 | 用 UTF-8 感知工具编辑；`git checkout -- <file>` 恢复 |

### Device In 启动时 Bridge 写入失败（Errno 22 / Invalid argument）

- 这可能是 Native host 在 Bridge 握手前已经退出，而不是音频数据或 Data ID 参数错误。查看启动报错中的真实退出码与 stderr，以及工程 `logs/dynamic-device.log`，优先处理宿主首要错误（例如 `Input device not found`）；Bridge 写入异常仅为上下文。如未获得宿主自然退出码，勿推断设备故障。
- `device_in.source= microphone` 应选择 capture（麦克风/线路输入）设备，`loopback` 应选择 playback（系统播放）设备；`device_out` 也选择 playback。跨设备运行时，采集来源与实际播放出口应各自选择正确端点，回采系统输出时不要把处理后的信号再次送回同一被回采端点造成回授。
- 实证（2026-12-22）：以实际 空间处理研究模型 双耳工程为基，将 WAV 源换成 Device In，分别保留 WAV 输出、改为 Device Out；两种模型均为 48 kHz、128 帧、61 节点、1 Task，严格编译和 Native prepare-only 均通过。故意指定不存在设备，宿主在初始化音频设备前以 exit code 1 退出，stderr 为 `Input device not found`，旧 Bridge 症状正是 `[Errno 22] Invalid argument`。此测试不意味着任一真实硬件或另一台计算机的实际回调已经验证。


### Windows Native Host 在 Bridge 握手前退出（0xC0000139）

- `3221225785`（有时以有符号整数 `-1073741511` 表示）对应 NTSTATUS `0xC0000139 STATUS_ENTRYPOINT_NOT_FOUND`。Windows 无法解析可执行文件或依赖 DLL 所需的入口点；这不是声卡参数错误。若加载器在进入应用程序之前失败，stderr 可以为空，Bridge 的 EINVAL 仅是子进程已退出的后续症状。
- 先在故障机器的 Orpheus 根目录直接执行以下命令（设备枚举，不启动采集或播放）：

```powershell
& .\build\orpheus_rt_host.exe --list-devices
$LASTEXITCODE
Get-ChildItem .\build -Filter '*140*.dll'
Get-Item "$env:WINDIR\System32\msvcp140.dll","$env:WINDIR\System32\vcruntime140.dll","$env:WINDIR\System32\vcruntime140_1.dll" -ErrorAction SilentlyContinue | Select-Object Name,@{N='Version';E={$_.VersionInfo.FileVersion}}
```

- 若直接枚举同样失败，优先记录 Windows 弹窗的缺失函数名及 DLL 路径，检查实际宿主编译器（`build/CMakeCache.txt` 中的 `CMAKE_CXX_COMPILER`）与位数、编译器运行库以及宿主目录中的旧 DLL。MSVC x64 默认使用动态 VC++ 运行库：使用 Microsoft 官方与编译器工具集兼容的 x64 Visual C++ Redistributable（不要从非官方站点下载单个 DLL），并在停止相关服务后用同一套工具链重新构建宿主和组件。仅重建网页不更新原生二进制。使用 MinGW 时检查对应 GCC 运行库，不混用不同工具链的缓存/产物；当前本机三个 Native Host 已在 MinGW 下静态链接运行库（da85e5ff），旧宿主需重新构建以避免 PATH 里的同名 DLL 冲突。必要时使用独立构建目录而不是覆盖正在运行的构建。
- 本机验证（2026-12-22）：MSVC 14.44.35207 Release/Ninja 构建的 `orpheus_rt_host.exe` 的 PE 导入实际包含 MSVCP140、VCRUNTIME140、VCRUNTIME140_1 与 UCRT，System32 VC 运行库为 14.50.35719.0，本机设备枚举测试通过；未复现故障机器的 DLL 加载失败，因此不能断定具体缺失函数或 DLL。服务端在运行握手失败与设备枚举失败时同时显示原始退出码、NTSTATUS 名称与排查指引。
- 另在隔离的 build 测试目录构建一个有明确 DLL 导入符号的微型原生程序：正确 DLL 退出码 0，替换为不含该导出符号的合法 DLL 后，由 Windows 加载器实际返回 3221225785；stdout/stderr 均为空。通过 ProcessBridgeSession 重现相同的 Bridge EINVAL，确认新诊断显示 NTSTATUS 与实际宿主路径。该夹具不改正式宿主或 DLL，也不代表故障机器使用的具体 DLL 已锁定。

### 编辑器调音工作台

顶部「调音数据」支持上传 JSON/ORPHTUNE/ORPHDUMP、查看各组、确认选组并静态预检。只有对应实际本机动态宿主启动回执或独立热切换应用回执才证明相应加载成功；「准备并读取调音数据」是独立临时 Runtime 准备快照，不执行音频。导出真实快照可选 JSON、二进制或 Dump 和 TUNE/RTC 类别；先确认时点、是否历史/过期。不要将导入操作冒充热切换或向工程 YAML 写入调音包，不要为 AI 创建另一套 setter。详见 [调音数据包](../../docs/HOW/reference/tuning-package.md)。


### 在线整组调音（ADR-0016）

本机实时 Device Host 协商支持的情况下，顶部「调音数据」可在运行中导入文件、确认唯一组、显式应用到当前运行。后端一次 Bridge 调用，宿主内部协调实际 PCM 静音、统一提交和回读、恢复播放。不修改工程图，不假装静态预检是热应用。新版 ADR-0017 支持有界 scalar 及明确注册、安全连续 numeric Bulk 的同组事务，矩阵按 row-major flat 数值存储。旧 scalar-only Host、非在线或结构参数、多域未验证和超过实时预算需要冷启动；超时/故障结果不确定应停止重启，禁止逐项重试。见 [HOW 热切换](../../docs/HOW/reference/hot-tuning-switch.md)。
