# 编写 Orpheus 组件

## 目录

- 检查清单（照做即可）
- component.yaml 字段详解
- C 实现模式（含要点）
- 可变引脚组件
- UI 控件元数据
- 验证步骤

## 检查清单

1. 复制最相近的现有组件目录（`components/orpheus/builtin/<name>/`，4 个文件：component.yaml、src/x.c、include/x.h、CMakeLists.txt）
2. 改 id（`orpheus.builtin.<name>`，小写+下划线）、name（中文）、category
3. 声明 ports/parameters/memory/execution
4. 实现 C 函数表（见下，重点：入口宏、prepare 读参数、process 判空）
5. CMakeLists 改 COMPONENT_NAME 为 `orpheus_builtin_<name>`
6. `python -m orpheus_core.cli build`（顶层 CMake GLOB 自动发现新目录；build 会重新 configure）
7. 写一个示例工程跑通（见「验证步骤」）

## component.yaml 字段详解

```yaml
id: orpheus.builtin.example      # 必须匹配 ^[a-z0-9_]+(\.[a-z0-9_]+)+$
name: 示例组件                    # UI 中文显示名（必填）
category: 滤波与均衡              # 公共库使用既定12类；项目私有组件可自定多级分类
order: 10                        # 公共库显式排序，按10递增
palette_level: common            # common | advanced，仅影响组件库展示
description: 一句话说明
version: 1.0.0
abi_version: 1
package_type: source             # source | binary | composite
# codegen_template: uart_link    # 仅 execution.none 组件：代码生成模板（platform_hooks / uart_link），缺省按组件 id 回退
sources: [src/example.c]
headers: [include/orpheus_example.h]
ports:
  - id: in
    direction: input             # input | output
    type: audio                  # audio | control | bulk | debug
    sample_format: f32
    channels: param:channels     # 整数，或表达式 param:<参数id> / task:sample_rate / task:block_size / in:block_size
    count: param:channels        # 可选：可变引脚，展开为 in0..inN-1
parameters:
  - id: gain_db
    name: 增益
    type: float                  # float | int | bool | string
    default: 0.0
    range: [-96.0, 24.0]
    unit: dB
    update_policy: smoothed      # immediate|block_boundary|smoothed|transactional|restart_required
    affects_signature: false     # true=改变需重新编译（UI 通用参数区置顶；实时会话不推送）
    readback: false              # true=运行后可回读（探针值）
    widget: slider               # 可选 UI 控件：内置 number|text|slider|select|checkbox|file|placeholder_ports，
                                 # 或 UI 注册表里的可插拔控件名（如 segmented、n_select，见 ui/src/widgetRegistry.js）；
                                 # 未知名字 UI 回退到按 type 推断，不影响编译与执行
    options: [{value: a, label: 甲}]   # select/segmented 静态选项（2–4 项且未显式声明 widget 时自动用分段选择器）
    options_source: devices      # 动态选项（目前仅 devices）
    readonly: false
memory: { state_size: 0, scratch_size: 0, alignment: 8 }
execution:
  sample_rate_independent: true
  latency_samples: 0
  supports_inplace: true
  realtime_safe: true            # process 满足实时禁令才允许 true
```

## C 实现模式

照抄 `gain/src/gain.c` 的结构。必须正确的四点：

```c
/* 1. 入口：必须宏包裹（静态链接不冲突，动态加载用默认名） */
#ifndef ORPHEUS_ENTRY_NAME
#define ORPHEUS_ENTRY_NAME orpheus_get_interface
#endif
ORPHEUS_API const OrpheusComponentInterface* ORPHEUS_ENTRY_NAME(void) { return &iface; }

/* 2. prepare 必须读初始参数（只读 config->channels 不够） */
static int prepare(void* state, const OrpheusConfig* config) {
    for (uint32_t i = 0; i < config->param_count; ++i) {
        if (!config->param_ids[i]) continue;
        if (strcmp(config->param_ids[i], "gain_db") == 0 &&
            config->param_values[i].type == ORPHEUS_VALUE_FLOAT) { /* ... */ }
    }
    /* Runtime 传参规则：channels/sample_rate→INT；纯数字→FLOAT；其余→STRING */
}

/* 3. process 判空 + 实时禁令（无 malloc/锁/IO/printf） */
static int process(void* state, const OrpheusProcessContext* ctx) {
    if (ctx->input_count < 1 || !ctx->inputs[0]) return ORPHEUS_ERR_INVALID_ARG;
    /* ... */
}

/* 4. 参数更新：update_policy 非 restart_required 的参数应在 set_parameter 里生效
      （实时运行中 UI 改参数会推送 SET 命令） */
```

## 可变引脚组件（参考 interleave/deinterleave）

- manifest：端口加 `count: param:channels`，引脚展开为 `<id>0..<id>N-1`
- C 侧：描述符里该端口声明一次（is_variable=true, channels_param="channels"）；process 遍历 `ctx->outputs[i]` / `ctx->inputs[i]`，数量取 prepare 存的 channels，**逐槽判空**（未连接引脚为 NULL）
- 编译器和 UI 会自动展开/刷新引脚，无需额外工作

## UI 控件元数据

- 参数控件默认按 type 推断（float/int→number，string→text，bool→checkbox）；用 `widget` 显式指定
- 文件参数用 `widget: file`（UI 提供工程内浏览/上传）
- 枚举参数用 `options` 声明 value/label；2–4 个静态选项自动用分段选择器（segmented），更多选项或动态来源用下拉框（显式 `widget: select` 可覆盖）
- 可插拔控件：在 `ui/src/widgetExtras/` 新建文件并 `registerWidget(name, Component, { matches })`（widgetRegistry.js），import 进 `widgetExtras/index.js` 即接入；`matches(schema, ctx)` 可按组件/参数自动适配，manifest 零新增
- 节点本体扩展（如电平条）：在 `ui/src/nodeWidgets.js` 按组件 id 注册；回读值经 `data.probe` 传入

## 验证步骤

```powershell
python -m orpheus_core.cli build          # 编译出新 DLL
python -m orpheus_core.cli scan           # 确认被发现
# 写一个 examples/ 级别的小工程或用 UI 拖出来 → 编译 → 运行，确认行为正确
python -m pytest orpheus_core/tests/      # 回归
```

有探针参数（readback）时：离线运行后应出现在 run 响应 `probes` 和 UI 节点上。

## 公共库归属与学习说明

新增组件遵循[分类实施清单](../../docs/HOW/reference/component-library-plan.md)。不将模型固定布局、调音请求协议或兼容算法放进公共库；项目私有实现按imports显式导入。公共组件必须提供中文README，说明解决的问题、典型接线、参数单位/默认值/更新策略、端口shape、触发与侧输入、历史与reset，以及相近组件的选择依据。运行`python scripts/check_component_library.py`核对接口覆盖和引用闭合。


## 界面生成与构建、哈希记录

已有组件可从组件库或画布 `‹/›` 的资源浏览器中校验声明、生成 ABI 代码和构建；工程工具栏 `⋯ → 构建所用组件` 处理动态执行计划实际使用的源码，包括私有导入，不需要把工程组件搬到 builtin。

修改组件声明后先显式生成，再构建；只修改 `user/algorithm.*` 可直接构建。动态运行按输入与产物哈希检查新鲜度，不以 DLL 存在或源码时间戳判定最新。`build/.component_builds/` 只在成功且输入稳定时写入；没有记录的已有 DLL 会首次重建。生成保留已有算法，不能通过手改生成区绕过所有权校验。

界面操作携带最近看到的哈希，外部修改冲突应刷新后重试；不要自动覆盖用户文件来消除诊断。完整规则与检查结果见 [组件生命周期](../../docs/HOW/reference/component-lifecycle.md)。
