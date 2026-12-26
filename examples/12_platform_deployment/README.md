# 双平台部署与设备调音

同一增益和均衡模型，分别连接 Windows 声卡和 DSP 嵌入式边界。
1. Win 目标选择采集/播放设备，先以 -6 dB 验证音频。
2. 在工具栏选择活动环境「DSP 嵌入式」并保存，再生成图静态库与平台适配骨架；提交采集块后推进 Task，读取有效输出。
3. python scripts/run_example_host.py --deployment 用模拟宿主验证参数写入、BULK 系数提交、输出与 RMS 读回。
对照 SPORT 扩展的 slot、时钟域和触发组，接入真实 DMA 前先检查生成代码。
平台骨架和访问桥需要实际宿主/设备适配，不代表已经上板。缺输入必须报错，不能填零冒充采集成功。

## 开始

从工程树打开模型或环境。双击环境里的模型盒子可查看内部处理链。工具栏「活动环境」决定运行与完整工程生成的目标，切换编辑页不会改变它。

推荐入口为 `project.yaml`。以下配方复用同目录模块和素材；不要单独上传依赖它们的裸 YAML。

要在界面中打开配方，在仓库根运行 `python scripts/materialize_example_recipe.py 12_platform_deployment/recipe_sport.yaml workspace/learn_12`，随后刷新工程列表。脚本复制完整系列并切换推荐入口，不覆盖已有目录；其它配方替换 YAML 路径即可。

## 替换与对照

### [SPORT TDM 硬件扩展](recipe_sport.yaml)

完整 SPORT 绑定示例，目标 adsp21593。
仅承诺生成与软件模拟：核对 slot、字长、clock_domain、trigger_group 后再接 DMA；没有真实硬件时不要标注已试听。

### [保留接口后逐块替换实现](recipe_placeholder.yaml)

占位图用于讨论接口与 TODO；逐个替换真实算法。
占位可编译不代表算法或平台 IO 已实现。

### [访问桥与平台资源声明](recipe_access.yaml)

访问桥默认禁用，先设置端口、协议与实际设备；无音频端口，不承担音频传输。
生成后查看 board_controls 的 USER CODE，平台钩子只是待填充声明。调参、BULK 和探针往返需要真实 Bridge Endpoint，不能由模板存在推断已连设备。

## 执行与边界

文件输出写入 `outputs/`。离线运行按素材时长限制块数；纯信号源也需指定时长。不要把编译成功视为已经试听或上板。

宿主验证在仓库根运行 `python scripts/run_example_host.py --deployment`；真实设备接入与此软件模拟分开验收。

在仓库根运行 `python scripts/validate_example_series.py --generate` 可复查导入、引用、参数、双后端图编译及 C 工程生成。素材为脚本确定性合成的 48 kHz/16-bit/双声道信号；WAV 导出为 PCM16，数值对照需计入截断量化。它们不是语音录音或实测声学响应。
