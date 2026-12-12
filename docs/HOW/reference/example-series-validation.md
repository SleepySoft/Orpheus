# 示例系列实施与验证记录

2026-12-12，Windows / MSVC / ABI v7。入口见 [示例学习目录](../../../examples/README.md)，设计与逐组件去向见 [设计](example-series-plan.md)、[矩阵](example-series-coverage.md)。

## 04 扩展增量（2026-12-12）

- [扬声器工作台：复现与验收](speaker-workbench.md)。仍为 12 个入口，系列内增加 04B、04C、04D，合计 57 个配方、69 张图，实际引用 112 个内置组件。
- 重新导入并检查 69 张图，含不同目标在内共 142 次图编译、71 次 C 工程生成。工程生成不等于每个工程都已编译运行。
- 04A/B/C 用同一输入对照动态和生成两条路径，另检查冲激位置、复数和及相位、联动比例和峰值衰减；04D 采集图生成并构建，不启动声卡。宿主测量用合成 48 kHz 双通道 WAV，自检结果为 37 帧、−6.0206 dB、脉冲主峰 0.5。
- 下文保留原系列验证范围和历史结果，不将其当作本次全量重跑。

## 原 66 张图的交付范围

- 12 个推荐入口、54 个系列内配方，共 66 张图；菜单仅枚举 12 个系列。
- 自包含的素材、公开参数、可展开模块、滤波预设、README 与工程笔记。
- 111 个内置组件有实际引用；另外 6 个兼容声明不增加推荐应用。引用数量不是全部参数/行为的验证率。
- 29 个旧入口移入 `examples/recycled/legacy-2026-12/`。归档中的 51 个原文件与 2 份兼容素材有源提交和 SHA-256 清单；与原提交逐字节核对，旧检出 CRLF 统一为 LF。没有丢弃历史源码或私有组件。
- 配方可用 `materialize_example_recipe.py` 复制成完整 workspace 工程，再从界面打开；不要求用户上传缺少资源的裸 YAML。

## 已完成的检查

| 项目 | 结果与范围 |
|---|---|
| 独立导入 | 12 个系列经 ProjectManager 复制到临时 workspace，再加载全部 66 张图；组件与素材不依赖原 examples 目录；逐系列检查没有未引用的本地组件声明 |
| 编译与生成 | 全部 66 张图通过 dynamic/generated 图编译及 C 工程生成；部署图另检查 win/dsp，SPORT 按 adsp21593 生成 |
| 软件执行 | 59 个软件配方实际 prepare/执行；动态/生成音频文件逐字节一致，标量探针一致，显示数组通过完整数组指纹比对 |
| 数值预期 | 冲激通道/位置/增益、A/B 与混音调用次数、RMS 电平变化、数组计算、包络跨块连续性、重分块顺序与重采样时长有独立断言 |
| 频域基线 | N=256、hop=128；明确给足 256 项矩形窗。全 1 权重验证 128 帧启动延迟，2 秒节目后附 128 帧静音冲洗尾部；文件误差计入 PCM16 截断 |
| 系统辨识 | 固定种子宽带经已知短 FIR；ERLE 从首块约 3.8 dB 上升到末尾约 36 dB；不是实测声学 ANC 验收 |
| 测量 | 完整四秒扫频推进到约 16 kHz，进度为 1；波形/频谱/扫频数组在两路径一致 |
| 双 Task 宿主 | host_audio / buffer_source 两个变体各验证 20 块逐字节传递、一次性读取、故意欠载/溢出计数 |
| 部署模拟宿主 | DSP embed 供数/读回、增益参数写入、BULK 系数块边界提交及 RMS 探针读回通过；没有连接真实板卡 |
| 配方复制 | 本地模块和素材一起复制、替换 project.yaml 后双后端编译；拒绝覆盖已有目录 |
| 新界面流程 | Playwright 通过菜单数量、播放器创建、素材/模块复制、模块展开、配方复制后直接打开及编译检查 |

软件与数值测试采用全量执行后对修改点定向复验；上述结果是最终版本的分批覆盖，不把首次失败或仅编译通过算成执行成功。

## 旧回归中的已存在失败

依据修改行及调用关系选择了受迁移影响的旧测试，排除真实声卡会话，共执行 **50 项：43 通过、7 失败**。将修改前提交的原测试和原示例恢复为临时基线后，这 7 项以相同方式失败：

| 测试 | 基线失败现象 |
|---|---|
| `test_async_buffer_domains_are_separate_and_read_chain_propagates` | 仍用三字段字典严格匹配现已携带接口身份的调用边 |
| `test_generated_double_bank_auto` | 写入旧测试系数后推进时未取得预期 BULKVALUE |
| `test_runtime_message_protocol` | 旧 BULK 写入/推进组合未取得后续响应 |
| `test_runtime_map_tracks_registered_gain_mode[0/1/2]` | Runtime map 多出 `0x10060000`，与旧精确集合断言不符 |
| `test_runtime_resolve_and_map` | 同一 map 集合差异 |

另外，旧占位/嵌套工程的 **3 项 UI 测试失败**。用修改前原测试和原入口复验，仍然失败：占位测试假定未使用子图默认显示；嵌套测试复制中文目录后出现路径乱码，随后运行请求也失败。生产 UI 没有因此改动，新系列的 UI 用例单独通过。

临时基线文件已清理，旧入口仍只保留在 recycled；这些失败没有被改成跳过或降低断言后计入通过。本轮不声称全仓测试全绿。

## 复查命令

在仓库根、已配置本机组件工具链的环境执行：

```powershell
python scripts/build_example_series.py
python scripts/validate_example_series.py --generate --write-coverage
python -m pytest orpheus_core/tests/test_example_series.py -q
python scripts/run_example.py 07_spectral_processing/recipe_roundtrip.yaml --blocks 751
python scripts/run_example_host.py
python scripts/run_example_host.py --buffer-source
python scripts/run_example_host.py --deployment
python scripts/materialize_example_recipe.py 02_system_equalizer/recipe_fir_banks.yaml workspace/learn_eq
cd ui
npx playwright test e2e/example-series.spec.js
```

本机详细日志保留在 `build/example-series-*.log`、`build/example-migration-*.log`、`build/example-ui-baseline.log`；软件产物和探针报告在 `build/example-runs/`。真实声卡试听、Bridge 连接和 SPORT 上板需要对应设备验证。`workspace/ExperimentalModel` 未在本轮修改。
