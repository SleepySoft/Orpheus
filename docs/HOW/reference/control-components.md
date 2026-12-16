# 控制组件家族设计（2026-12-16）

> 动机：参数槽化迁移中发现的语义守卫问题（见 `param-slot-migration.md`）引出四条设计决议：
> ① setter/slot 共存，槽化不了的参数显式声明 `slot: false`；② "设置即执行"的参数改为
> 触发端口而非纯参数；③ 内部状态与参数分离，状态只经输出端口观测；④ 更新检测、
> 重置仲裁等业务语义在**图层面**用控制组件组合表达，不做进参数接口。
> 本文定义支撑决议②④的控制组件家族。参数语义决议见 `param-semantics.md`（待建）。

## 地基（已存在）

- `type: trigger` 纯触发端口：无载荷、不推进时间线、逐次计数（`process-wrapper-design.md`）。
- 单组件多 `process: true` 入口：壳提供本次入口标识，算法靠"哪个 delivery 非空"判定
  （参考 `scalar_math` 4 入口写法）。
- `scalar_memory`：tick/update/ready 握手雏形；`parameter_source`：control_source + next 链式。
- 既有拍型组件：`trigger_selector`（跳拍）、`trigger_divider`（分频）。

## 端口契约（全家族统一）

- 触发口：输入 `tick`/`start`/`reset`/`in`，输出 `out`/`next`/`ready`；纯触发不带载荷。
- 数据口：BULK、`block_size: 1`、`timing: latest`（控制信号不走音频缓冲语义）。
- 布尔一律 i32、严格 0/1 校验（与参数槽迁移守卫一致）。
- 纯控制组件 `sample_rate_independent: true`；`category: 控制`。
- 首个 tick 只登记不上报（边沿类组件统一约定，避免 prepare 后误触发）。

## 家族分层

### 第一层：信号 → 触发

| 组件 | 语义 | 状态 |
|---|---|---|
| `edge_detect` | i32 门控上升沿/下降沿/任意变化 → 触发 | **试点已实现** |
| `changed` | f32 按位比较（含 NaN 载荷）本块与上块不同 → 触发 | **已实现** |
| `threshold_cross` | f32 施密特比较（滞回）→ 触发 + 持续 i32 门 level | **已实现** |

### 第二层：触发 → 触发（时序形状）

| 组件 | 语义 | 状态 |
|---|---|---|
| `timer` | start 装入时长、tick 逐块倒计时、归零发一次触发、reset 中止；`remaining` 输出观测 | **试点已实现** |
| `trigger_counter` | 计数到 target 发触发，wrap 循环或停靶，count 输出观测 | **已实现** |
| `one_shot` | start 后 delay 步发一次（delay=0 同拍），repeat 周期单发 | **已实现** |
| `logic_gate` | i32 门控 与/或/异或/与非/或非/非，输出归一 0/1 | **已实现** |

### 第三层：触发 ↔ 数据

`scalar_memory`、`parameter_source` 坐镇；后续补 `select`（触发选择多路标量）。

## 设计要点

1. **组合优先于内置握手**：用户提出的"更新标志 + 获取清标记"握手，拆成
   `changed`/`edge_detect` + `timer.reset` 两个原子件，图上一连即成。
   组件保持纯函数化，静态调度与双路径逐字节一致性验证不开洞。
   顺序控制用 scalar_memory 的 write_after_call + ready/next 链式表达。
2. **多入口判定**：多 `process: true` 触发入口的组件，算法按
   `io-><port>.delivery != NULL` 判定本次哪些入口有交付（同次调用多个入口可同时交付，
   组件需定义结算顺序；timer 约定 reset > start > tick）。
3. **状态与参数分离示范**：timer 的 `duration` 是无状态配置参数，
   运行状态只经 `remaining` 输出口观测——参数不得同时为内部状态的具体落实。
4. **参考模型对齐**：家族定稿前应对照 `external-models/` 已验证映射核对命名与
   端口方向约定（比较器、计数器优先），避免模型对齐返工。

## 组合示例

- **更新才重置的定时器**：信号源 → `changed` → `timer.reset`；另一路触发接 `timer.start`。
- **limiter 模式触发**：UI/控制链给模式参数，`edge_detect` 检测模式值变化 →
  触发 limiter 的一次性 `parameter_set` 执行入口。
- **分频执行**：`trigger_divider` → `timer`，实现"每 N 拍后 M 块执行一次"。
