# 宿主与双任务管线

宿主提交、推进生产 Task、推进消费 Task、读取；双 Task 不会自动创建线程。
1. 在仓库根运行 python scripts/run_example_host.py，编译并运行本目录 host.c。
2. 程序逐块比较输入/输出，并检查重复读取报错。
3. 修改宿主调度顺序观察欠载；连续生产超过容量观察溢出计数。
本例需要外部供数，不能点击普通运行就认为有输入。供数和处理之间不得并发改写同一块。

## 开始

从工程树打开模型或环境。双击环境里的模型盒子可查看内部处理链。工具栏「活动环境」决定运行与完整工程生成的目标，切换编辑页不会改变它。

推荐入口为 `project.yaml`。以下配方复用同目录模块和素材；不要单独上传依赖它们的裸 YAML。

要在界面中打开配方，在仓库根运行 `python scripts/materialize_example_recipe.py 11_host_multitask/recipe_buffer_source.yaml workspace/learn_11`，随后刷新工程列表。脚本复制完整系列并切换推荐入口，不覆盖已有目录；其它配方替换 YAML 路径即可。

## 替换与对照

### [源组件与纯 Buffer 的区别](recipe_buffer_source.yaml)

buffer_source 自己是源：写 samples、置 ready，再推进它自己的 Task。
运行 python scripts/run_example_host.py --buffer-source 使用同一宿主对照；不能把未更新的数据反复当作新块。

## 执行与边界

文件输出写入 `outputs/`。离线运行按素材时长限制块数；纯信号源也需指定时长。不要把编译成功视为已经试听或上板。

宿主验证在仓库根运行 `python scripts/run_example_host.py`；真实设备接入与此软件模拟分开验收。

在仓库根运行 `python scripts/validate_example_series.py --generate` 可复查导入、引用、参数、双后端图编译及 C 工程生成。素材为脚本确定性合成的 48 kHz/16-bit/双声道信号；WAV 导出为 PCM16，数值对照需计入截断量化。它们不是语音录音或实测声学响应。
