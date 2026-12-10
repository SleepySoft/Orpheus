# 音频占位桩

## 用途与典型接线

在算法未完成时保留真实端口及显式模拟行为。interface声明端口，routes声明透传/置零；不能据此宣称算法等价，应保留节点TODO。

用同一个预编译组件搭建尚未实现的音频骨架。人工拖入即可使用，不需要为每个模型节点编写空 C 实现。

**它不是算法实现。** 画布显示“待蒸馏”，编译 plan 有 warnings，prepare 输出占位日志；透传/零值及其下游结果不能作为模型等价证据。既有 `package_type: placeholder` 研究组件仍不可编译。

manifest 以 `dynamic_interface: interface` 声明可变签名：端口不静态列在 manifest 里，
由 `interface` JSON 参数逐实例声明（1 至 64 个端口、每方向最多 32 个、通道 1–64），
编译器展开为真实端口并校验 routes；生成壳只透传位置化缓冲数组，
路由/置零语义由算法按槽位执行，显式路由允许输出与输入共享缓冲。

## 配置输入输出

参数面板的“占位接口”编辑器可增加/删除输入输出、修改名称和各自通道数；输入/输出可只有一侧，每方向最多 32 个端口，通道数 1–64，端口名称在整个模块中唯一。

接口在 `params.interface` 中保存为 JSON 字符串，例如：

```json
[
  {"id":"mic","direction":"input","channels":2},
  {"id":"processed","direction":"output","channels":2},
  {"id":"meter","direction":"output","channels":1}
]
```

目前只支持同 Task 的 f32 音频，采样率与块长沿用框架推导。不宣称支持任意数据类型、事件、控制事务或变速；这类需求先保留严格研究占位并记录能力缺口。

| 参数 | 默认 | 意义 |
|---|---|---|
| interface | 一个双通道输入和输出 | 按数组顺序分别确定输入、输出槽位 |
| mode | passthrough | 路由透传；silence 为所有输出置零 |
| routes | `"0"` | 按输出顺序填输入序号，0 起算，-1 置零 |

上面接口配 `routes: "0,-1"`，则 mic 透传至 processed，meter 置零。透传两端通道数必须相等，路由数量必须等于输出数量；不自动混音、缩放或补通道。被路由的输入断线会返回错误，不静默输出零。

单输出时 `routes: "0"` 表示透传第一个输入，`routes: "-1"` 表示置零；它们仍是字符串参数，Runtime 不应按文本外观转成数值。

只有输入的 sink 用空 routes；只有输出的 source 可用 silence 或全 -1 路由。占位模块自身不是时钟源。修改接口/行为后需重新编译或启动，不作实时参数更新。

## TODO 块与查找

选中节点，在参数面板填写 TODO：任务、源码索引、源 hash、意图、下一步、验收条件及阻塞。可有多项，状态为 pending/in_progress/blocked/done。蒸馏任务不要只留一句“待实现”，必须能让下一轮直接恢复。

TODO 写在 `graph.nodes[].todos`，不是参数或仅在节点笔记中；改换成真正组件时保留节点 ID 和 todos，验证后标 done：

```yaml
todos:
  - id: filter
    title: 抽取滤波算法并验证
    status: pending
    source_ref: "analysis/index.yaml#front；src/model.c:FrontProcess"
    source_hash: "源版本或 SHA-256"
    intent: 双通道独立状态滤波
    next_step: 对照 fir 的系数方向及跨块状态
    acceptance: 非零、多块、reset golden；动态/生成逐字节一致
    blocker: ""
```

查找全部开放项：

```powershell
python -m orpheus_core.cli todos workspace\my_model --json
python -m orpheus_core.cli todos workspace\my_model --all --json
python -m orpheus_core.cli todos workspace\my_model --check
```

也可使用左侧“TODO”面板（包含未保存编辑）或 `GET /api/projects/{name}/todos?include_done=true`（已保存工程）。

界面默认仅显示主图及实际引用子图的未完成项；可勾选“包含未使用子图”查看其它定义，
或勾选“显示已完成”查阅历史。筛选不删除或改写任何 TODO。
面板随左栏宽高伸缩，待办列表独立滚动，筛选和统计保持可见。

CLI/API 清单覆盖主图与所有加载的子图定义，包括未实例化定义；共享定义只列一次，不按展开实例重复。严格占位 blockers 同样可见。即使删除所有 TODO 或都标 done，只要节点仍是占位模块，清单仍有自动未实现项。`--check` 存在开放项返回 1。

清单不扫描任意源文件里的 TODO 注释；需要执行的外部文本待办应归并到结构化 TODO。独立节点笔记用于补充背景，不是另一个任务权威。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：工程与平台；组件库层级：常用。

### 处理与边界

可运行的音频骨架桩；没有模型算法。端口签名由 interface JSON 参数逐实例声明（可变签名），编译器展开为真实端口；通过节点 TODO 记录源码索引、下一步和验收条件。

### 端口

没有静态声明的数据端口。占位桩的实际端口由interface参数在实例中定义。

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `interface` | 占位接口 / string | "[{\"id\":\"in\",\"direction\":\"input\",\"channels\":2},{\"id\":\"out\",\"direction\":\"output\",\"channels\":2}]" | 以声明与算法校验为准 | 重新准备后生效；改变端口签名 |
| `mode` | 桩行为 / string | "passthrough" | 选项 passthrough, silence | 重新准备后生效 |
| `routes` | 输出路由（按输出顺序填输入序号，逗号分隔；-1 置零） / string | "0" | 以声明与算法校验为准 | 重新准备后生效 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
