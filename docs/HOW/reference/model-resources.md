# 模型资源接口 v2

[ADR-0025](../../ADR/0025-model-resources-and-probes.md) 定义分类，[ADR-0026](../../ADR/0026-resource-id-encoding.md) 定义编码。新宿主从生成目录的 `model_resources.json` 和 `include/orpheus_resources.h` 开始。独立模型的 `orpheus_model.h` 已包含资源接口。

## 组件作者

在 `component.yaml` 的 `interfaces` 参数上显式声明。未标记的参数仍能参与编辑、初始化、内部连接和代码生成，产品字典不为它分配字段 ID。

```yaml
interfaces:
  channels: {export: true, type: int, default: 2, affects_signature: true, update_policy: restart_required}
  gain_db: {tune: true, type: float, default: 0.0, update_policy: immediate}
  level: {export: true, type: float, default: 0.0, kind: probe, access: read}
```

| 类别 | 来源 | 访问 |
| --- | --- | --- |
| EXPORT | 组件主动导出的配置、控制、状态和结果 | 按权限访问。命令只写，结构参数和受保护的快照接收槽只读 |
| TUNE | 特殊导出，单独写 `tune: true`，不再声明 export | 数值标量或数值数组。BULK 初始化接口以运行槽名称导出 |
| PROBE | 工程指定的监测点 | 只读。组件上原有的 `kind: probe` 描述槽用途，组件导出的观测量归 EXPORT |
| MEMORY | 声明状态类型的叶子实例 | 本地只读状态块，长度在初始化后查询。含私有布局和可能的指针值，不跟随指针，不提供跨构建解释 |

独立模型按叶子实例分组。默认借用当前模块号，可显式覆盖。每组最多 256 个标定基址，只有含字段起点的 256 字节区间占基址项。字典的 `bases` 和条目 `offset` 都相对整个标定区。偏移按 4 字节对齐。生成的 C 直接使用已解析的条目偏移，先查完整 ID，再检查权限、范围和绑定。每类独立编号，0 是有效 ID。模型变化后应重新取得字典。多个工程联调需协调分配互不重叠的组，框架不自动分核或建立跨核桥。

## 工程配置

例如在 `examples/01_music_player/project.yaml` 顶层添加以下配置，然后用 `--model example.s01.model` 生成。节点名采用展开后的实例名，可在首次生成的字典中查找。

```yaml
model_resources:
  example.s01.model:
    resource_groups: {model__tone__bass: 123}
    resource_memory: true
    resource_probes:
      - {id: channels, node: model__tone__bass, key: channels}
      - {id: samples, node: model__tone__bass, port: out, blocks: 2}
      - {id: first, node: model__tone__bass, offset: 0, size: 4}
```

整图运行或生成时把 `resource_groups`、`resource_memory`、`resource_probes` 直接放在工程顶层，并使用整图实例名。两种作用域独立。默认开放本地状态块，设 `resource_memory: false` 可裁掉 MEMORY 条目和内部切片来源。切片会作为 PROBE 对外可读，配置者须确认目标 ABI、偏移和可公开内容。越界切片会导致初始化失败。

- `key` 读可读导出项的实际槽。快照交付依靠组件槽和任务契约，删除用户探针不改变交付。
- `port` 在 f32 数据出口发布时复制，不依赖下游是否稍后重用缓冲。默认保留一块，最多 65535 块，内存开销为块数乘以单块字节数，另加每块元数据。未发布或已覆盖的序号会返回错误。
- `offset` 和 `size` 以字节计。内部切片只在读时取当前值。

## 宿主调用

在模型初始化后、任务停稳的串行控制边界调用，销毁后不能再读写。例如在示例 01 写入低音增益。

```c
#include "orpheus_model.h"

int set_bass(float db) {
    return orpheus_resource_write(ORPHEUS_TUNE_MODEL__TONE__BASS_GAIN_DB,
                                  0, sizeof(db), &db);
}
```

- `orpheus_resources` 枚举条目，四类宏分列在 `orpheus_{export,tune,probe,memory}_ids.h`。用 `orpheus_resource_info` 查询字节数和最新发布序号，再用 `orpheus_resource_read` 读取。端口历史用 `orpheus_probe_read` 按从 1 开始的序号读取，返回帧位置、epoch、通道数等。动态路径见 `Runtime::resource_read/write/info` 和 `Runtime::probe_read`。
- 访问长度不能为零。数值表示和字节序随目标 ABI。普通标量整项读写，普通 BULK 可分片读、整项写。TUNE 数组可分片读写，每次写都交付完整值。每段独立生效，多段或多项没有原子提交保证。
- TUNE 在初始化时从已注册槽填充连续标定镜像。读回的是最近接受的标定值，算法通过原 setter 或 BULK 双缓冲接收，仍遵循组件生效策略。镜像额外占用约 `tune_bytes`，算法私有存储仍保留。条件槽未激活时访问可能失败。旧控制接口和内部控制链写入不会反向同步镜像，同一标定项应统一使用一种写入路径。
- Python Bridge 检查工程身份及 `CAP_RESOURCES`，在执行结束或已停稳时调用 `read_resource(fingerprint, id, offset, size)` 或 `write_resource(fingerprint, id, offset, data)`。每次携带字典指纹，按通道帧上限分片。拒绝直接 MEMORY 访问。历史序号接口目前只在本地提供。
- 旧 `id_map`、工作台、调音文件和原有桥接路由仍走兼容路径。编号可能与 v2 重叠，禁止把旧 ID 传给新 API。未标记只表示未在 v2 按字段公开，不能作为禁用旧接口的安全措施。

回归入口见 `orpheus_core/tests/test_model_resources.py`，覆盖生成 C、动态 Runtime、双路径 Bridge、未标记参数和基址容量。
