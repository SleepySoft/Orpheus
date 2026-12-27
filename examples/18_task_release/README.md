# 分频与任务释放

导入 `18_task_release`，双击环境中的 `engine`，打开「时钟树」。模型只有一个主动型入口 A。参考速率为 48 kHz，A 每拍推进 24 帧。

| 来源 | 模型内部实际接线 | 目标 | 8 拍 A 内的执行位置 |
|---|---|---|---|
| A，2000 Hz | fast 二分频，相位 1 → release_B | B，1000 Hz | 2、4、6、8 |
| B，1000 Hz | slow 四分频，相位 3 → release_C | C，250 Hz | 8 |

相位从 0 计，表中拍号从 1 计。C 驱动标量运算。模型端口中的「任务释放」选择来源和目标驱动，接线决定实际发出时机。改动分频后要同步修改下游驱动的帧长。

## 切换环境

- **直接调用**。环境只给 A 接时钟。在环境面板中查看两条直接交付。运行 0.1 秒，A 执行 200 次、B 执行 100 次、C 执行 25 次。三者各有入口和计数器，可共用线程。
- **软中断适配**。将该环境设为活动环境后生成工程。通过 `orpheus_graph_set_release_handler` 注册回调，接收上下文、调度端点、任务 ID 和从 1 开始的序号。SWI_0 对应 B，SWI_1 对应 C。回调只通知宿主并返回 0，宿主在当前图调用返回后串行调用相应的 `orpheus_graph_process_task_<id>(0)`。未接适配器不能直接运行。端点名称本身不配置硬件。

每个目标至多有一个待处理请求。提前执行、重复执行、请求积压均会返回错误。串行调用约束同样适用于高优先级中断。实际中断配置、抢占控制及队列由宿主负责。

## 独立模型的具名回调

在已加载 MSVC x64 环境的 PowerShell 中，进入仓库根目录执行以下命令。导出目录应选用新的目录，复制示例会替换生成的最小调用程序。

```powershell
python -m orpheus_core.cli generate examples/18_task_release/project.yaml build/control-demo --model example.s18.control
Copy-Item examples/18_task_release/host.c build/control-demo/src/main.c
cmake -S build/control-demo -B build/control-demo/build -G Ninja -DCMAKE_C_COMPILER=cl
cmake --build build/control-demo/build --target orpheus_generated_app
./build/control-demo/build/orpheus_generated_app.exe
```

Windows 下请使用已加载 MSVC 环境的开发者终端。查看生成的 `include/orpheus_model.h` 和 [host.c](host.c)。注册完整回调表后，宿主只主动驱动 A，按值保存回调请求，再串行执行下表中的配对入口。

| 来源 | 回调 | 请求类型 | 来源成功返回后的交付入口 |
|---|---|---|---|
| A | `on_release_B` | `OrpheusRequest_B` | `orpheus_model_run_B` |
| B | `on_release_C` | `OrpheusRequest_C` | `orpheus_model_run_C` |

退出码 0 表示八拍内完成 B 四次、C 一次。示例中的拍号判断只用于验证次数，调用由请求驱动。注册具名回调后不能用旧的序号入口代替请求交付。参见[模型头文件与交付约束](../../docs/HOW/reference/model-ports.md#从模型头文件对接任务)。
