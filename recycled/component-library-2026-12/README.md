# 公共组件整理快照（2026-12）

本目录完整保存从公共库迁出的五个组件及对应测试。它是整理前实现的冻结快照，不是公共组件扫描根；没有丢弃算法、接口、生成代码或历史测试。历史组件 ID 暂时保留，归属由工程 `imports` 决定。

| 组件 | 迁出原因 | 当前使用位置 |
|---|---|---|
| `fade` | 四组包络、低频保留及前后淡化策略带有模型约定 | `workspace/ExperimentalModel/components/fade`；`workspace/symphony_sas_step0/components/fade` |
| `indexed_gain` | 固定索引域、偏移钳制及越表策略属于旧模型 | `workspace/ExperimentalModel/recycled/components/indexed_gain` |
| `psd` | 实际为平滑幅度显示谱，1023 点输出并非标准 PSD | `workspace/symphony_sas_step0/components/psd` |
| `spectral_reduce` | 使用音频块承载频谱并广播归约值的历史接口 | `workspace/ExperimentalModel/recycled/components/spectral_reduce` |
| `anc_fxlms` | 参考历史循环移位的简化教学次路模型 | [`examples/anc_fxlms_teaching`](../../examples/anc_fxlms_teaching/README.md) |

当前工程使用自己目录内的组件副本，并显式声明 package imports。不要把本目录加入默认全局注册表，也不要把 ID 中的 `builtin` 当作全局依赖。恢复旧组件时应先复制到消费者工程，再导入其 `component.yaml`。项目私有副本可以继续完善说明；本目录保留原始组件文件。

## 测试归属

`tests/` 保存五个 C ABI 冒烟测试，独立构建，不再占用框架公共测试目标：

```powershell
cmake -S recycled/component-library-2026-12/tests -B build/archived-components -G Ninja -DCMAKE_C_COMPILER=cl
cmake --build build/archived-components
ctest --test-dir build/archived-components --output-on-failure
```

Windows 请在 VS x64 开发环境运行，或通过框架的 `run_cmake_with_msvc_env` 加载 MSVC 环境。五项测试已在 MSVC 下通过；五个组件的 Python 接口用例共 21 项也全部通过，覆盖动态／生成与全局／Task 入口。

`tests/python/` 保存原组件接口、数值和端到端测试，改为显式装载快照，不要求重新公开这些组件。运行示例：

```powershell
.venv/Scripts/python.exe -m pytest recycled/component-library-2026-12/tests/python/test_fade_interfaces.py -q
```

依赖动态 DLL 的历史运行测试需先通过 `ORPHEUS_EXTRA_COMPONENT_DIRS` 显式构建相应快照；它们不属于默认公共测试集合。`anc_fxlms_demo.original.yaml` 是原 YAML 证据；可加载的私有组件工程在同目录的 `anc_fxlms_demo/` 和 `smoke_fade/`。

## 整理后的检查

公共库共 117 个 manifest：116 个可新建组件（56 常用、60 高级），另有 1 个隐藏的 `uart_link` 兼容入口。所有公共组件均有逐项参数说明；分类、排序、生成代码一致性与工程引用由下列脚本持续检查：

```powershell
.venv/Scripts/python.exe scripts/check_component_library.py
```

分类依据和迁移约束见[组件分类方案](../../docs/HOW/reference/component-library-plan.md)，实际检查结果与既有编译阻断见[实施记录](../../docs/HOW/reference/component-library-implementation.md)。
