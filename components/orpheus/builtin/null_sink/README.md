# orpheus.builtin.null_sink — 空槽终端

## 功能
只有输入、无输出的安全终止组件。用于结束不需要输出的侧链（如 Audiopilot 的
level_detect 探针支路），避免下游组件收到 NULL 缓冲而崩溃。

## 端口
| id | 方向 | 类型 | 说明 |
|---|---|---|---|
| in | input | audio | `process: true`，上游交付时触发，输入音频直接丢弃 |

## 参数
| id | 类型 | 说明 |
|---|---|---|
| channels | int | 输入通道数（1~32） |

## 示例
```yaml
component: orpheus.builtin.null_sink
params:
  channels: 10
```

## 实时安全
- process 中仅判空并返回，无计算、无 IO、无阻塞。
- 作为终点不续调；必需输入未绑定时返回错误。

## 配置驱动组件壳

使用 ABI v7，接口唯一事实源是 [component.yaml](./component.yaml)；
手写实现位于 [user/algorithm.c](./user/algorithm.c)，生成区不可手改。
仓库根执行 `python scripts\generate_component.py components\orpheus\builtin\null_sink\component.yaml`
重新生成组件壳；构建前会拒绝过期或被修改的生成物。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：输入与输出；组件库层级：常用。

### 处理与边界

接收音频输入并丢弃，用于终止不需要的支路（如侧链电平检测）。

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `in` | input / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 实际到达可触发处理 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `channels` | 通道数 / int | 2 | 范围 [1, 32] | 重新准备后生效；改变端口签名 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
