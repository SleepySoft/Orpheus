# 组件库整理实施记录（2026-12-10）

## 分类与新建入口

按[分类清单](component-library-plan.yaml)逐项落实 12 个功能分类及分类内顺序。公共扫描目录现有 117 个 manifest：116 个可新建组件（56 常用、60 高级），以及隐藏的 `uart_link` 兼容入口。默认组件面板只展示常用项；勾选“显示高级组件”后展示全部，搜索始终包括高级项。私有组件继续置于当前工程分组。

高级不等于待废弃。数学、数组、低频使用的测量和调度组件仍有可学习、可组合的独立契约。`bulk_subtract`、`output_router`、`input_select`、`downrate`、`block_split` 五项仅列为有条件合并候选：错误、缓冲、触发与数值契约尚未全部对拍，因此本次保留其实现和 ID。

`noise_slew` 显示名改为“逐样本变化率限制”，`spatial_enhancer` 改为“M/S立体声宽度调整”，避免把特定操作误读成完整降噪或空间系统。未改组件默认参数、端口或算法。

## 迁移与保留

本轮 `indexed_gain`、`fade`、`psd`、`spectral_reduce`、`anc_fxlms` 已退出全局目录。原始 50 个组件文件逐文件与整理前 Git 版本比对，内容完全一致，保存在 [`recycled/component-library-2026-12`](../../../recycled/component-library-2026-12/README.md)。对应 C/Python 测试也一并归档，没有丢弃。

| 实现 | 当前依赖归属 |
|---|---|
| fade | ExperimentalModel 活动组件；symphony_sas_step0 私有副本 |
| indexed_gain、spectral_reduce | ExperimentalModel 历史组件 |
| psd | symphony_sas_step0 私有副本 |
| anc_fxlms | 自带组件的简化 ANC 教学示例；历史示例也改为自带组件目录工程 |

模型复合定义按真实依赖显式声明 package imports，共享导出表同步补齐；历史 ID 及 ABI 符号保留，不以 `builtin` ID 前缀推断实际归属。此前第一轮迁出的八项 BAF 实现仍保存在 `recycled/baf`，本轮没有恢复为公共组件。

`symphony_sas_step0` 原来引用不存在的 `baf_soft_clipper`，其 `xmin/xmax/p2` 参数与已保留的模型二次曲线实现相符，现改为本工程私有 `piecewise_soft_clipper`，保留原参数。该目录属于用户工作区，修改保存在本地；ExperimentalModel 是独立 Git 仓库，另行提交。

## README 补全

117 项公共／兼容组件全部有 README，其中新增原来缺失的 27 项。每项对照当前声明补全端口载荷、数据尺寸、触发条件、全部参数、默认值、范围／shape、生效策略与观测访问；重点补充用途、示例、状态边界和易混淆之处。

修复 `spatial_enhancer` 原有乱码，按 M/S 实现重写说明；修正 `adaptive_fir` 的误差定义：`err` 输入为期望信号 d，内部计算残差，不能把已经算好的残差再次当作 d。迁出组件的活动私有副本也补全说明，冻结快照保持原样。[公共目录索引](../../../components/orpheus/builtin/README.md)按分类链接各组件。

## 工程引用与执行检查

[`scripts/check_component_library.py`](../../../scripts/check_component_library.py)检查 manifest 载入、生成物所有权与配置指纹、README 参数覆盖、展示元数据，以及正式工作区和当前示例的全部已加载子定义引用和源文件。检查包含未实例化定义，不只覆盖当前主图。历史 `recycled`、生成目录和构建产物不混入正式工程集合。

本次最终检查：117 个公共 manifest、39 个正式工程／示例，通过；没有组件引用悬空。项目私有生成代码也纳入检查。发现 ExperimentalModel 既有 Windows CRLF 检出破坏生成区 SHA，按已登记哈希确认后恢复 LF，并增加 `.gitattributes`；七份原已失效的配置指纹重新生成，算法和生成 C 内容未变。

迁移前七个可编译工作区入口的完整 plan 所有字段保持一致：

- `headphone_music_player`
- `ExperimentalModel/model_ent`、`model_ent/audio_pilot`、`model_ent/audio_pilot_lf`、`model_ent/medusa`
- `ExperimentalModel/model_asm/smoke`、`ExperimentalModel/baf_skeleton/smoke`

运行 ENT Part 6、独立 Medusa、ENT 集成整链和全速支路，共 5 项通过；动态 Runtime／生成代码 × 全局／Task 四入口音频逐字节一致。独立研究测试显式指定组件包根目录，与真实工程加载约束一致。

组件引用闭合不意味着未完成的研究图已经可以执行。以下阻断保留：

| 工程 | 当前编译限制 |
|---|---|
| ASM 主图 | `study.acoustics.harmonic_inputs` 仍是未实现的车辆状态与高通边界，与迁移前相同 |
| BAF 旧骨架主图 | 接口级交付连接再次分频，仍被编译器拒绝，与迁移前相同 |
| symphony_sas_step0 | 补齐原悬空削波组件后，继续暴露 `buf_split` 32 帧到 `hf_est` 128 帧的不匹配；本次未更改算法块长 |

## 测试结果

- MSVC 全部公共组件、Runtime／Host 构建通过；UI 生产构建通过。
- 分类、组件导入、元数据、README、蒸馏映射、资源映射与可变端口定向测试：593 通过、222 跳过。
- ENT 动态／生成与全局／Task 整链：5 通过。
- 回收组件独立 C ABI 冒烟测试：5 通过。
- 前端全套：175 通过、1 失败；失败为未改动的 `interfaceModel.test.js` 对额外空 `edge_labels` 的断言。Palette 的 7 项全部通过。
- 根 CTest：83 通过、2 失败；未改动算法／测试的 `iir_freeze_smoke` 回调错误传播断言与 `bulk_channels_smoke` 分路处理断言失败。

后端全套使用 `--maxfail=10` 执行：36 通过、10 失败后停止，失败均在未改动的 `test_audio_adapters.py`，涉及历史分块／SRC／window 契约与运行状态断言，未完成剩余全套。回收组件 Python 接口测试：21 项全部通过，覆盖五项实现的动态／生成与全局／Task 入口。失败不通过删除覆盖或更改算法来掩盖。

## 复查命令

```powershell
.venv/Scripts/python.exe scripts/check_component_library.py
.venv/Scripts/python.exe -m pytest orpheus_core/tests/test_component_codegen.py orpheus_core/tests/test_component_imports.py orpheus_core/tests/test_builtin_ownership.py orpheus_core/tests/test_distill_import.py orpheus_core/tests/test_ids_and_memory_map.py orpheus_core/tests/test_variable_ports.py -q
.venv/Scripts/python.exe -m pytest workspace/ExperimentalModel/model_ent/tests/test_medusa_sum.py workspace/ExperimentalModel/model_ent/tests/test_medusa_full.py -q
ctest --test-dir build --output-on-failure
cd ui
npm test -- --watchAll=false
npm run build
```
