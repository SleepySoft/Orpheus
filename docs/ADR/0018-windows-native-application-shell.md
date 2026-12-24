# ADR-0018：Windows 原生应用壳与界面无关的共享控制层

- 状态：已接受（分阶段验证，真实设备试听另行验证）
- 日期：2026-12-23
- 关联：[ADR-0015](0015-application-template.md)、[ADR-0016](0016-hot-tuning-switch-and-platform-mute.md)、[ADR-0017](0017-contiguous-mixed-tuning-transaction.md)

## WHY

Windows 音频处理器只有输入类型/设备、调音数据、输出设备、应用/停止和状态等少量控件。Qt 可提供跨平台 UI，但开发机需要 Qt SDK，产品分发需要额外运行库和平台插件；当前 Windows 壳没有必要为未来可能的 UI 复杂度承担这些依赖。应用模板应选择平台和界面适配，不应让它们复制算法、调音控制、设备线程和安全边界。

## WHAT / 决策

1. 新增 Windows native Win32 API 模板 `win.native.audio_processor`，Windows 默认显示/优先选择原生模板，保留 `win.qt.audio_processor` 供已有工程及需要 Qt UI 的场景使用。两者采用相同 model_io 模型边界、编译目标与产品图；不为 Win32 重写 DSP 或引入另一套模型。
2. 把共用 AudioHost、Model、图调用 shim、调音包/连续内存事务、实际 Data ID 验证工具、设备枚举和应用控制状态机独立放在 Windows 公共模板核心。平台音频使用同一 miniaudio/WASAPI adapter；Win32 和 Qt 的差别仅在窗口/UI 控件、文件对话框、资源加载、配置存储及各自发布方式。共享控制器决定 Apply/Stop、同端点热切、状态和失败恢复，不让两个 GUI 实现不同的安全规则。
3. Win32 使用系统原生 Unicode 控件、可缩放布局、DPI、独立设备刷新、输入类型筛选、稳定设备 ID、调音组选取、缓冲状态与错误。直通默认作为未启动的选项；不自动开启或默认切换实际声卡。控制线程负责文件读取和调用控制器，PCM 回调/线程职责完全不变。
4. 源导出时以共同核心 + 特定外壳组成自包含 CMake 工程；Win32 仅依赖 Windows SDK、MSVC x64、CMake/Ninja，无 Qt SDK/Qt runtime/plugin。文件 profile 和可选内嵌 compact binary 仍通过等价 Loader/Dispatcher，导出清单记录实际模板、compatibility 与 artifacts SHA。保留 Qt 老模板 ID、外部/内嵌包兼容和已验证的行为；不把 UI 资源存储差别变成模型 ID 差别。
5. 支持无音频设备的 verify command 和 smoke test，分别核实真实生成图/调音包与窗口控件。实际部署和声卡互操作性仍需现场验收，不能以 zip 打包或无声卡合成测试代替。

## 备选

- 删除 Qt：不采用，保留既有可用能力和已生成产品，用户可不再选 Qt。
- Qt 与 Win32 各复制完整运行代码：拒绝，易演变为不同设备/调音安全边界。
- 将 Win32 GUI 直接加进 Runtime 或模型代码：拒绝，模板/模型职责分离。
- 通过 WebView 代替 Qt：本轮不采用，会增加 web 运行依赖，且小型 Windows 选择界面可直接使用系统控件。

## HOW / 验证

在隔离目录分别导出同一真实模型的两种模板，验证共有文件字节一致、同 graph/plan/id-map 指纹，分别构建两个外壳，比较同一调音包的真实 Data ID 冷/热加载和合成 PCM 输出。Win32 检查 PE 依赖与发布清单，外部/内嵌 profile 可验证；Windows Native GUI smoke test 不启动音频，真实硬件播放需用户验收。

最终实现及证据见 HOW 应用模板章节。

实测同一 双耳处理验证模型 的 17 个共享源码/绑定/包完全相同；Win32 file/embedded 真实生成和构建、真实 Data ID 回读与原模型热切换、隐藏窗口 smoke 均通过。内嵌 EXE 约 1.46 MiB 且直接依赖仅 Windows 系统库。实际物理声卡未打开。详细路径、验证与发布方式见 [HOW 应用模板](../HOW/reference/application-templates.md)。
