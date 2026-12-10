# 嵌入式音频输入

## 用途与典型接线

将嵌入式宿主采集的完整f32块提交到图。先提交samples并置ready，再推进Task；组件不配置DMA或编解码器，设备适配在平台层完成。

`platforms: [dsp]` 的完整块输入边界，不包含 ADC/DMA IO 或内部定时器。
`clock_source: true`、`clock_domain: embed`；`sample_rate` 声明图速率。
唯一事实源是 [component.yaml](component.yaml)，独立脚本生成接口壳。

## 交付契约

- 宿主通过 `out` 的 `host_binding` 写入 `samples`，再提交 `ready=true`。
  生成工程使用公开 API，无需访问组件 State：

  ```c
  int rc = orpheus_audio_submit("adc", "out", dma_block, ORPHEUS_AUDIO_adc_out_SAMPLES);
  if (rc != ORPHEUS_OK) return rc;
  ```

- 提交只供数、不触发；外部推进 Task 后，组件消费一次完整块，先清 `ready`，
  再真实 `emit out(1)`。下游错误直接传播，不回滚消费、不补发。
- 缺块返回 `ORPHEUS_ERR_PROCESSING`，`underruns` 饱和累计到 `INT_MAX`。
  **不再重复旧块或自动补零**。需要明确静音时，平台主动提交完整零块。
- 零帧不消费、不交付；正帧必须等于配置帧数，通道数/格式/容量/采样率必须匹配，
  拒绝输出与组件私有存储别名。输出未连接时仍消费；`reset` 清数据、ready 与欠载探针。

## 规格与平台适配

`channels` 为 1..32，`sample_rate` 为 1000..192000 Hz；均为重启/签名参数。
有效存储数量是 `config:frames × channels`，上限 65536 个 f32 样本，
超限配置明确拒绝；物理私有数组为 256 KiB，启用双 bank 时另有影子存储。

[平台适配模板生成器](../../../../orpheus_core/orpheus_core/generator.py) 提供：

- `int orpheus_platform_io_init(void)` 初始化硬件；
- `int orpheus_platform_io_pre_block(const char* task)` 在所属 Task 前提交真实采集块；
- `int orpheus_platform_io_post_block(const char* task)` 读取输出。

`task=NULL` 表示全图入口，其它值为 Task ID；模板按节点所属 Task 分区。
pre 钩子成功后才提交本次 BULK，因此本次输入在本次 Task 中生效，不多延迟一块。
三个钩子的错误均传播到图错误信息。默认模板不供数、不伪造成功结果。
平台端口操作必须与 Task 串行；硬件中断应先交给平台缓冲，不能并发修改组件。
重新生成会覆盖模板，硬件实现请另存并合并。

动态 Runtime 同样通过公开宿主端口提交，不能再转换旧 `EmbedInState` 或注入 `src` 指针。
实时 process 仅检查、复制、更新探针与同步交付，无分配、锁或 IO。

<!-- ORPHEUS_DECLARED_INTERFACE_REFERENCE -->

## 完整接口与参数对照

下面按当前组件声明列出接口、默认值与更新边界。`重新准备`意味着停止后重新配置/编译；运行期改值是否可连控制链，还需同时满足bindable/control_source和类型、shape要求。端口交付与块末参数控制链是两条不同的调用路径。

所属分类：输入与输出；组件库层级：高级。

### 处理与边界

嵌入式平台完整块入口；宿主通过out的samples绑定提交交错f32并置ready， 再推进所属Task。消费一次后清ready并真实交付out；不重复旧块、不补零冒充采集。 缺块累计underruns并报错。平台适配与Task串行，无硬件IO或内部定时器。

### 端口

| 端口 | 方向与载荷 | 通道与每次数据量 | 触发及使用条件 |
|---|---|---|---|
| `out` | output / audio f32 | param:channels通道 × 跟随有效输入/配置项 | 交付编号1；宿主供数/交付协议见绑定声明 |

### 参数与观测

| 参数 | 含义与类型 | 默认值 | 范围或形状 | 生效与访问 |
|---|---|---|---|---|
| `channels` | 通道数 / int | 2 | 范围 [1, 32] | 重新准备后生效；改变端口签名 |
| `sample_rate` | 采样率 / int | 48000 | 单位 Hz；范围 [1000, 192000] | 重新准备后生效；改变端口签名 |
| `ready` | 宿主已提交完整新块 / bool | false | 以声明与算法校验为准 | 立即更新；可读回 |
| `underruns` | 欠载次数 / int | 0 | 以声明与算法校验为准 | 立即更新；只读；可读回 |
| `audio_storage` | 平台输入存储 / string | "" | shape ['config:frames', 'param:channels'] | 块边界更新；数组资源 |

### 与相近组件的选择

先按本页输入输出、shape和更新策略选择，再核对上游数据是否已准备。实际组件源码与声明位于同目录；不要仅凭显示名推定它会等待其它输入、自动补齐数据或更改Task节拍。
