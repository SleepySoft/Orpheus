# 历史测试归档

`legacy_audio_adapter_contracts_2026_12_13.py` 保存已失效的自动组块、自动拆块、窗口静态调度和隐式帧长推导用例，不进入默认 pytest 收集。旧 SRC 链没有给上采样声明实际输入 96 帧，还假设普通节点会自动适配大块；不应为这些测试恢复隐式适配。

保留的有效回归及替代覆盖：

- `orpheus_core/tests/test_audio_adapters.py`：显式选拍重分块、整数抽取、动态/生成及全局/Task 一致性。
- `test_rational_resample_interfaces.py`：显式 416→96→416 帧、有理采样率、节点声明顺序、错误构造拒绝，以及独立卷积数值与四入口对照。
- `test_downrate_interfaces.py`、`test_block_split_interfaces.py`：只有显式 tick 才读，发布不自动读，欠载/覆盖检查。
- `test_overlap_interfaces.py`、`test_window_interfaces.py`：窗口历史、重叠求和、批量窗口数据及时间。

这里归档的是旧测试假设，不是停用相关组件或放宽编译器约束。
