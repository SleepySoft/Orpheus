# 图参数槽批量迁移经验记录（2026-12-16）

> 背景：按试点（gain/linear_gain/mute，commit `1ae7c17`）的范式，把内置组件的
> 可绑定参数统一迁移为图参数槽（`<p>_slot` 可选 BULK 输入口）。本文记录过程经验，
> 供后续批次（如 workspace/ExperimentalModel）与后人参考。

## 迁移模式

每个可绑定参数新增一个可选输入口：

```yaml
- id: <p>_slot
  type: bulk
  optional: true
  data_type: f32        # 浮点用 f32，整数/布尔用 i32；布尔槽严格校验 0/1
  count: 1
  block_size: 1
  timing: latest
```

- 组件 `process` 中未连接槽口（指针为 NULL）时回退 setter 旧路径，**Runtime 不动**，
  只改组件。
- 迁移是机械工作，应脚本化（接口生成 + manifest 插入脚本），人工只审语义守卫。

## 语义守卫清单（脚本替代不了的部分，逐组件必读）

- **模式互斥**：如 limiter 的 `parameter_set`/`disabled` 仅 feedback 模式生效，
  `threshold`/`attack`/`release` 反之；gain_ramper 的 `gain_db` 槽仅隐式模式、
  `freeze` 槽仅显式模式。
- **读回变化**：如 exponential_gain 的 `remaining_blocks` 槽连接时倒计时不回写状态，
  UI 读回值与槽值语义不同。
- **钳位/优先级**：如 n_way_mux 的 `select_index` 槽优先于其他输入且做钳位。
- **容量校验**：如 delay_line 槽值走标量路径，仍需按 `max_delay_samples` 校验。
- **一次性消费**：如 interp_lut 槽值仅作本次输入，读回保持参数值不变。

建议：这类约束今后应在 manifest 或组件文档中显式声明，避免每次迁移重新挖掘。

## 明确不迁移的项

- 宿主类 `ready` 参数（生命周期语义，不是调参）。
- `parameter_source` 的值参数——它本身就是参数发布源。
- 复合组件（如 audio_reblock）——先迁移原子组件。

## 工作节奏

- 每批 8–16 个组件，批量构建（一次 `cli build` 列多个组件，约 60–85s），
  **不要每改一个跑全量测试**；按组件家族跑定向测试。
- 分批提交，commit message 注明批次与组件名单。

## 环境性失败定性纪律（重要）

遇到测试失败，**先 `git stash` 对照干净树**再归因，一次钉死根因，后续新失败
1 分钟内可归类。本次定性为预先存在的失败（与迁移无关）：

- 现象：`test_bulk_db.py`、`test_host_audio*.py`、`test_sample_gain.py`、
  `test_pool_delay.py`、`test_feedback_limiter.py`、`test_exponential_gain.py` 的
  four_entries 用例、`test_biquad_bank_interfaces.py[df1/df2t]` 等失败。
- 根因：`OrpheusMsvcDeps.cmake`（生成工程模板）设置 COMPILER_LAUNCHER 后，
  cmake 4.4.2 生成的工程有 build.ninja 但缺 `CMakeFiles/rules.ninja`
  （已二分证实去掉该 include 即恢复）；另需 `ComSpec`/`SystemRoot` 环境变量。
- 跑测试前需：
  `export PATH="/c/Program Files/CMake/bin:$PATH" ComSpec='C:\Windows\System32\cmd.exe' SystemRoot='C:\Windows' VSLANG=1033`

## 行尾陷阱：壳码配置摘要对行尾敏感

- 组件 codegen 壳配置摘要按字节级 sha256 校验，而 `.gitattributes` 对
  `component.yaml` 等强制 `eol=lf`。
- `git stash push/pop` 可能把工作区 yaml 字节改动，导致大量 stale_generated。
- **对策**：任何 stash 操作后，对迁移过的组件重跑
  `generate_component('components/orpheus/builtin/<名>/component.yaml')`
  （注意传 yaml 文件路径，传目录会 Permission denied），并可用
  `git show HEAD:...` 核对提交态哈希一致。
- 教训：新增校验摘要时应考虑规范化行尾，而不是裸 sha256 原始字节。

## 测试断言适配

迁移后默认图的 `plan.node_configs[node]["input_ports"]` 会多出 `<p>_slot`，
相关测试断言需改为"首口为音频口、其余均为 `*_slot`"
（见 `test_variable_ports.py`、`test_common_components_interfaces.py` 的改法）。

## 设计回顾（2026-12-16，对照控制组件家族设计）

按"参数无状态、执行靠 trigger、状态靠 probe 观测、setter 仅为工程入口"四条决议
复查全部已迁移组件，结论：

1. **观测类参数已正确声明 probe，无需调整**。loudness_normalizer/loudness_gain_control
   的 input_db/output_db、level_detect 的 level/rms_db/peak_db、limiter 的
   active_mask/gain、n_way_mux 的 select_pos 等均为 `kind: probe, access: read,
   persistent: false`——与决议一致。
2. **exponential_gain.remaining_blocks 是唯一"参数即状态"违规，已拆分**。
   参数保留为设置入口（含槽，槽路径不回写），新增 `remaining` 探针（kind: probe）
   每块写入实际倒计时，UI/控制链改从探针观测；参数读回不再假装反映倒计时。
   这是决议③的首次落地范例。
3. **设置即执行族（暂以"每块守卫"承接，长期应迁 trigger 端口）**：
   limiter 的 parameter_set/disabled（仅 feedback 模式）、gain_ramper 的
   gain_db/freeze（模式互斥）、interp_lut 的 y 载入等。当前槽路径逐块复制 setter
   守卫，语义正确但"每块重复执行一次性命令"的模型不自然。schema 已有
   `kind: command`（一次性命令）标签，后续配合 trigger 端口化时启用；
   UI 参数面板可按 kind 分类呈现（schema 描述已预留此意图）。
4. **剩余 5 个未迁移参数不属于标量槽家族，另行立项**：
   delay_line/pool_delay 的 delays_i32、fir_bank 的 filter_indices_i32（i32 数组，
   需 shape 化槽口设计）、bulk_relay 的 values（CSV 字符串槽不支持）、
   gain 的 gain_linear（update_policy=smoothed，槽值语义需先定义"绕过平滑"的契约）。
