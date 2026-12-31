# 连续观测（Offline Observation）

## WHY

断点调试中的单次快照和音频录制服务于人工定位；它们不能代替长时间、可重复、类型明确的离线实验观测。连续观测应直接读取编译后的实例及其真实端口/注册数据 ID，而不是修改算法或依赖专用 C++ trace。

## WHAT：当前能力

- 编辑器「构建与运行 → 音频调试 → 连续观测」选择已编译实例的完整路径、输入/输出端口或数据 ID。
- 支持 F32/I32 音频与 bulk（最多每条 32768 个元素）、可读标量/数值数组 ID。标量 bool 亦可记录。不能观察任意未注册的算法私有变量。
- 选择 **每次实际发布**（有明确 drive port 的输出）或 **主块末快照**；可设每 N 次取一次、指定时长、记录容量上限。
- 点击「运行并记录」，使用正常本机离线动态编译、启动调音选择、组件构建及运行流程。实时声卡、paced、外部 Bridge 目标、多个独立 Task/时钟以及生成代码暂不支持**此 JSONL 离线记录器**。按现实时间推进的 F32 音频连续采集另见 [实时连续观测与录波](live-observation.md)，重用相同目标选择与实际发布钩子，采用有界异步二进制记录。
- 每次输出一个独立 `outputs/observations/<run_id>.jsonl` 文件及对应的 `<run_id>.request.json`。后续普通运行不会覆盖它。UI 可下载并报告实际记录数、错误、容量截断。数据量可能很大，未在浏览器中一次性读取全部时序。

## HOW：调用

编辑器与脚本使用相同后台任务：
1. `POST /api/projects/{name}/observations/targets` 获取当前有效图目录 `targets`、`revision` 及 `plan_identity`（完整实例路径，不含被编译宏关闭的节点）。
2. `POST /api/projects/{name}/jobs`，请求示例：

```json
{"operation":"run","pace":false,"observation":{
  "schema":1,
  "duration_seconds":60,
  "max_bytes":134217728,
  "tracks":[
    {"node":"asm__harmonic__adapt__weights","kind":"output","name":"old_weights","mode":"publication","every":1},
    {"node":"asm__harmonic__adapt__weights","kind":"input","name":"retention","mode":"block_end","every":8}
  ]
}}
```

实际编辑器同时绑定目标目录中的 `revision`、`plan_identity`，旧图选择在新版本上不静默绑定。脚本可提供这两项一致性检查。`plan_identity` 中的 64 位 Bridge hash 为十进制字符串，须原样回传；禁止转换为 JavaScript Number，否则高位精度丢失会触发严格拒绝。未知节点/端口、重复 selector、错误采样模式、非法资源上限等先拒绝，不替换为第一个端口、不静默跳过。输入端口候选只列已连接的公开端口；注册数据 ID 可读性由实际 Runtime 再确认。

3. `GET /api/jobs/{job_id}` 等待结果。正常返回 `result.observation`，包括 `status`、`artifact`、`request`、`processed_frames`、`track_summary`。图运行成功不等于录制完整（例如 `byte_budget`）；某条实际未发布的 track 会有 0 条记录。
4. 使用工程文件下载接口取得 JSONL。请求文件记录实际配置、图身份和计划 SHA256；JSONL 头记录 Runtime 当前图、计划、ID map 指纹与实际绑定元数据。

底层 CLI 同样可直接使用已有 plan：
```powershell
orpheus_runtime.exe plan.json build/components --observe-config observation.json --observe-output trace.jsonl
```
CLI 配置的时长字段是 `duration_frames` 而非 HTTP 的 `duration_seconds`。输出必须不存在；CLI 与 paced/探针线程/其它 ID 命令不能混用。若图包含文件源，实际 EOF 可早于请求时长。仅单时钟本机离线宿主。

## 时间与值语义

- 首行为 `record=header`；中间 `record=sample` 每行为一个完整采样事件；最后 `record=footer` 记录完成状态、运行返回码、处理帧数、各 track 的总数、无效数及首末图帧。缺尾部属于 incomplete，不当作成功。
- `boundary=publication` 在成功的显式命名出口交付且下游尚未执行时拷贝借用 buffer。 `frame`、`rate`、`epoch`、`flags` 来自该交付及节点时钟。 `graph_frame` 是此交付所在主块的起始帧，`graph_tick` 为主块调用序号，`sequence` 是该 track 的真实交付序号（从 1 起，跳过采样时也递增）。
- `boundary=block_end` 在整次主调度及 control tick 后由同一处理线程拷贝当前注册槽/绑定端口 buffer。`frame`/ `graph_frame` 表示主块**末尾**，`rate` 为图采样率。它不是该端口的实际发布时刻，也可能是上一次值；明确标记 `freshness=snapshot_unknown`。对有不同时间域或借用交付缓冲的端口，精确数据优先用 publication，不能把块末快照冒充新鲜交付。
- 每条记录包括实际 `channels`、`frames`、是否有效和 `values`，布局与头部 interleaved 声明一致。有效性指传输形状/读取成功，不代表数值有限或算法质量。浮点 NaN/+Inf/-Inf 用明确的字符串保存，而非静默转零；有限 F32 用可精确回转的 JSON 数字，I32 保持整数。空/失败记录有原因及空数组。
- 每条轨使用严格匹配的实例及端口/slot，注册槽通过该图重新绑定到 Data ID（不是跨图复用数值 ID）。

## 资源与安全

每次最多32条轨、100万条记录、128 MiB（含尾部）。达到上限停止记录但继续 DSP 执行，尾部区分 `row_budget`、`byte_budget`、`capture_error`、`write_error`、`run_error`、`interrupted` 和 `complete`；异常退出的前缀不能冒充完整。部署前检查可用磁盘空间。用户可以减少轨数或增加 N 降低采集量。

**不安装到实时音频回调。** 记录器在单所有者离线执行线程中同步接收发布和块末状态；复制与文件写入有 I/O 开销。当前不承诺无锁实时捕获、多个独立 Task 时钟或跨线程无竞态任意读。普通实时/生成/调试路径不启用录制钩子。

## 验证

已使用 主动降噪研究模型 合成实验台的实际 native plan，运行 48 kHz、24帧/快拍、60秒（2,880,000帧），捕获 `old_weights` 的 15,000 个真实慢拍发布（各80个F32）和 `retention` 的 15,000 个主块末快照（各40个F32，每8拍），无无效记录、权值出现非零、完整 JSONL，约28.24MB。此为合成模型实验、非实车测量。Web API 与编辑器测试另用普通已构建离线图，可复现采集及容量截断。
