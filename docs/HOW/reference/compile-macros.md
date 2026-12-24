# 图的编译宏（P0）

Orpheus 允许一张图保留产品输入、实验输入、可选声学路径及观察设施，通过命名编译配置选择参与编译的组件。这里的编译宏不是普通分类标签、也不是运行时参数。

## 在编辑器中使用

1. 打开工程后点击画布上方 **编译宏配置**。填写注册宏（逗号分隔的标识符），再填写命名配置（每行“配置名: 宏, 宏”）。例如宏 TEST、RECORD，配置：
   ```text
   production:
   bench: TEST, RECORD
   ```
2. 选择单个/多个组件，在编译宏下拉中选择始终参与、TEST 或 !TEST。条件在常规工程/复合定义中保存。复合定义内的条件对所有该定义实例生效；给某个顶层复合实例设置条件，仅控制该实例自身。只读共享定义不允许编辑。
3. 明确画出两条候选线。例如普通输入与实验输入分别设置 !TEST / TEST，并各自连至下游输入。编辑器允许已证明互斥的候选源线；真正编译时仍按普通图的端口和驱动合同校验。
4. **编译配置** 选择真正的宏集合；**显示** 可选择全量、当前有效、始终参与或某个宏。显示不改变源图、连线、布局或编译配置。切换显示不删除任何节点；明确删除某个节点只按通常图编辑规则处理，不连带删除其它孤立节点。
5. 保存工程并检查图、运行、调试或生成。更换编译配置需要重新编译/生成/加载新模型，不存在运行时切宏。启动成功、调试能力或生成运行成功仍受已有宿主/组件限制。

## YAML 示例

在普通工程根添加：

```yaml
compile_macros:
  TEST: {}
  RECORD: {}
compile_configs:
  production: {defines: []}
  bench: {defines: [TEST, RECORD]}
active_compile_config: production
```

同一图中的普通节点可省略条件（始终参与）。候选节点使用：

```yaml
graph:
  nodes:
    - id: normal_source
      component: orpheus.builtin.signal_gen
      compile_condition: '!TEST'
      params: {frequency: 100, channels: 1}
    - id: test_source
      component: orpheus.builtin.signal_gen
      compile_condition: TEST
      params: {frequency: 300, channels: 1}
    - id: receiver
      component: orpheus.builtin.gain
      params: {channels: 1}
    - id: recording
      component: orpheus.builtin.wav_out
      compile_condition: RECORD
      params: {channels: 1, file_path: outputs/test.wav}
  connections:
    - {from: 'normal_source:out', to: 'receiver:in'}
    - {from: 'test_source:out', to: 'receiver:in'}
    - {from: 'receiver:out', to: 'recording:in'}
```

此片段仅展示宏与数据边；真正项目仍需合适的完整输出链、时钟和Task约束。若production配置不含RECORD，录音节点不属于有效图。未启用的节点和关联线仍在YAML内；active节点不会因其它节点不参与而自动消失。

P0支持一个宏名或否定，未声明条件为真。不支持任意布尔表达式、条件边、相同定义内按每个父实例设置不同局部宏集。宏名必须在工程注册。没有宏声明的旧工程保持原行为。

## 命令行

```powershell
python -m orpheus_core.cli validate path/to/project.yaml --json
python -m orpheus_core.cli compile path/to/project.yaml --strict --backend dynamic --compile-config bench
python -m orpheus_core.cli generate path/to/project.yaml path/to/generated --strict --compile-config production
```

compile/generate 的 --compile-config 用于本次命令，不会修改项目里保存的active_compile_config；省略使用已保存配置。validate默认检查已保存配置。CLI会写普通计划/生成产物，注意目标输出目录。

宏过滤发生在层级展开和正常编译之前，选择后的图仍走通常端口、平台、任务和资源检查。宏项目的计划/生成应用manifest记录 compile_selection（name、defines、excluded_instance_paths）；真正有效节点、连接、task和id_map才是运行/观察依据。不要复用另一个宏配置的裸数值ID；按当前Plan/实例路径解析。未被编译的节点没有运行时对象/可写ID；宏定义不会成为运行时选择器。

## 约束与排错

- 不会自动将断开的边接回其它候选节点，也不会凭条件自动旁路；必须显式连线。两条来源同时生效时若违反单写入合同，编译失败。无效图不能依赖debug_mode裁剪绕过。
- 关闭内部节点后，如复合公共接口仍映射到它，首版严格报错。用稳定有效的公共适配端点并明确连接候选路径。
- 现有platform alters仍采用原平台兼容检查和anchor映射规则；组成员需同一编译条件，全留或全关。不同宏分支采用各自显式连线，不混用alter自动重映射。宏不能让不支持平台的组件变成兼容。固定ENT PC兼容适配器的特殊入口/内部适配节点不接受编译条件，需正常原生Task释放路径。
- 显示全部时关闭节点仍可编辑、移动、查看；切换配置后不再选择之前隐藏的节点。运行/调试启动后不要改宏。隔离组件调试拒绝当前配置不参与的实例。
- 选择默认条件时，视图显示与真实compile无关；检测问题时以计划compile_selection、有效ID map以及实际运行证据为准。

验证记录（2026-12-23）：双合成源的同图配置产生100Hz与300Hz实际动态WAV，各4800帧，生成C源只包含有效源；原配置未被CLI改变。原ASM EHC测试图在隔离运行目录宏切换反馈闭环/零反馈，两组15秒720,000帧，末2秒总RMS比约−15.14236dB/0dB。实验路径和人工数据不代表真实车内效果。参考工作台长期设计见仓库notes中的实验工作台能力差距与设计。
