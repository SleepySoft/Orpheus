# 组件资源浏览器

组件资源浏览器现已集成[生成、构建与内容哈希状态](component-lifecycle.md)。阅读区仍为只读，顶部操作区可显式处理磁盘组件。

## 从哪里打开

组件库条目和画布节点右上角都有 `‹/›` 按钮，悬停提示为“浏览组件资源（源码 / YAML / 说明）”。工程定制组件、导入的复合组件和内嵌子组件使用同一入口；不需要先运行或编译图。资源浏览不要求编辑权。

默认优先打开 `user/algorithm.c`，其次是随包源码、原始声明或其它可用资源。没有手写源码时会提示，可继续阅读声明与说明。点击“源码／声明／说明／生成代码／构建”或左侧文件名切换。

## 阅读方式

左侧按用途分组，支持文件名筛选；右侧是独立滚动的阅读区。源码支持 C、C++、YAML、JSON、Python、CMake、Markdown 高亮，保留跨行注释状态，显示行号。可调整 11–20 px 字号、切换自动换行、复制当前完整文件。

`Ctrl+F`（macOS 为 `⌘F`）在当前文件中查找，不区分大小写；命中行高亮并可用上下按钮逐行跳转。结果计数指“匹配行”，同一行多个命中计为一行。切换文件时重置搜索。`Esc` 关闭并恢复原入口焦点；Tab 焦点限制在阅读器内。

README 默认为排版预览，可切回原文。搜索 README 时自动显示带行号的原文。文档中指向同组件已收录文件的链接会在阅读器内打开，外部网页在新标签中打开，其它相对链接只显示文字，避免意外离开工程。

从画布实例进入时额外提供“实例”页，展示打开窗口当时的节点 ID、组件 ID 及画布参数快照；这不是组件默认值、运行期探针或调音读回。窗口打开后不跟随外部修改，关闭再打开可取得新快照。

## 声明与实现的边界

- 文件组件：声明页读取磁盘上真正的 `component.yaml` 或 `*.component.yaml`，保留源文本，不把规范化后的 manifest 冒充原始 YAML。
- 项目私有／共享组件：通过当前工程的组件注册表定位真实包，保留历史 `builtin` ID 的私有实现也能读取；不会按 ID 前缀强行读取全局同名目录。
- 内嵌子组件：没有独立文件时，显示从当前画布提取的结构化 JSON，并明确标注“当前画布 · 内嵌声明”。JSON 也属于 YAML 可读语法，但此页是结构快照，不声称保留原文件的注释或格式。
- 生成代码：与手写源码分组，底部提示“由声明生成”，避免把 ABI 壳当作算法实现。
- 二进制组件：只展示随包提供的声明、头文件、说明等文本，未提供的实现不会显示为可读源码。

代码阅读区只读，不提供直接保存源码的功能。已有组件可在顶部显式校验、生成和构建；创建与配置仍可使用“新建源码组件”流程。具体修改范围和哈希保护见组件生命周期说明。

## 接口与文件范围

```text
GET /api/components/{id}/resources
GET /api/components/{id}/resources?file=user/algorithm.c
GET /api/projects/{name}/components/{id}/resources
GET /api/projects/{name}/components/{id}/resources?file=component.yaml
```

工程名继续使用现有 URL 编码约定，嵌套目录以冒号编码。目录响应给出组件名、归属、实现类型及文件路径／分组／语言／字节数；文件按需读取，不一次性把全部代码塞入组件列表。切换文件时旧请求即使晚完成，也不会覆盖新文件。

资源只来自解析出的组件包内允许的文本文件，不开放任意路径读取。隐藏项、构建产物目录、DLL 等二进制扩展名、符号链接及越出包根的路径不收录。平铺在 `definitions/` 的复合组件只公开自身声明及关联布局，避免暴露同目录其它定义。最多收录 1000 项，单文件上限 2 MiB；超限、非 UTF-8、含 NUL 或读取失败时显示明确错误。大文件请在本地工具中阅读。

原有 README API 保留，已有消费者不受影响。资源读取接口保持只读；生成和构建使用独立的生命周期 POST 接口。

## 实现与验证

- `server/component_resources.py`：文件目录与按需读取；`server/app.py`：全局和工程路由。
- `ui/src/ComponentResources.js` 与 `.css`：资源树、Prism 语法阅读、Markdown、实例快照与键盘操作。
- App、Palette、OrpheusNode 共用同一窗口；窗口只接收打开时快照，不改变图或实例。

新增接口测试 11 通过，1 项符号链接测试因 Windows 当前账号无法创建链接而跳过。前端资源浏览器与关联入口／API 定向测试 25 通过。实际 Edge 浏览器端到端 2 通过，覆盖组件库、实例、源码高亮、声明、README、查找、字号、换行、生成代码与内嵌子组件，确认浏览前后工程文档一致。UI 生产构建通过。

扩展回归中，后端资源／导入／Server 测试共 70 通过、1 跳过、1 失败；失败为未改动的 `test_wav_out_sample_rate_auto_follows_input`，128→32 帧接口不匹配。前端全套 182 通过、1 失败，仍为已有 `interfaceModel.test.js` 的空 `edge_labels` 布局断言。未通过改写这些断言掩盖失败。

```powershell
.venv/Scripts/python.exe -m pytest orpheus_core/tests/test_component_resources.py -q
cd ui
npm test -- --watchAll=false --runInBand ComponentResources Palette api
npm run build
npx playwright test component-resources.spec.js
```

本机 Playwright 默认 Chromium 未安装，实际端到端检查通过临时配置使用已安装 Edge；测试源码不强制指定浏览器，CI 可继续使用标准 Playwright Chromium。
