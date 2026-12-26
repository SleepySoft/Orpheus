# 可展开频域处理

频带衰减后重建，逐层看清 FFT 布局、权重和重叠相加。
1. 默认只处理左声道；2 kHz 以上乘 0.25，听高频变暗并比较频谱。
2. 运行 recipe_roundtrip.yaml 的全 1 权重，核对 128 帧延迟、初始历史和尾部冲洗。
3. 展开分析与重建；权重长度为 129，复数布局是逐点 Re/Im，不是探针显示数组。
N=256、hop=128、batch=1；窗显式给足 256 项全 1（单个 1 不会广播）。矩形窗与 0.5 归一化配套；非矩形窗不能沿用该归一化。窗口或尺寸需重新准备。

## 开始

从工程树打开模型或环境。双击环境里的模型盒子可查看内部处理链。工具栏「活动环境」决定运行与完整工程生成的目标，切换编辑页不会改变它。

推荐入口为 `project.yaml`。以下配方复用同目录模块和素材；不要单独上传依赖它们的裸 YAML。

要在界面中打开配方，在仓库根运行 `python scripts/materialize_example_recipe.py 07_spectral_processing/recipe_roundtrip.yaml workspace/learn_07`，随后刷新工程列表。脚本复制完整系列并切换推荐入口，不覆盖已有目录；其它配方替换 YAML 路径即可。

## 替换与对照

### [单位权重与群延迟基线](recipe_roundtrip.yaml)

全部权重为 1；输出对齐输入左声道后比较误差。
自带两秒节目加 128 帧静音；前 128 帧为启动历史，末尾静音用于冲洗历史。
运行 python scripts/run_example.py 07_spectral_processing/recipe_roundtrip.yaml --blocks 751；输出从第 128 帧起对应输入节目，最后有效样本不能丢。

### [复功率、频带和 dB](recipe_band_energy.yaml)

复功率、频带和 dB。
功率应为 25、1、4；前两点和为 26，功率 dB 应约 14.1497。没有 FFT 归一化，不把它称作 PSD。
展开 observe 的探针读 first/last/sum/calls；每次源 tick 应只调用一次被测链。修改常量 CSV 后重新准备。

### [数组权重、缩放与互补](recipe_weights.yaml)

数组权重、缩放与互补。
乘法后为 0.2、0.2、0；缩放后 0.1、0.1、0。互补分组两组之和逐项为 1，总和应为 3。
展开 observe 的探针读 first/last/sum/calls；每次源 tick 应只调用一次被测链。修改常量 CSV 后重新准备。

### [EMA 与整批历史](recipe_history.yaml)

EMA 与整批历史。
首批历史为零；第二批看到上一批 EMA 的 0.5、1、1.5；重复调用渐近 1、2、3。延迟单位是数组元素，不是 PCM 帧。
展开 observe 的探针读 first/last/sum/calls；每次源 tick 应只调用一次被测链。修改常量 CSV 后重新准备。

### [数组交错拆合与调用次数](recipe_array_layout.yaml)

数组交错拆合与调用次数。
合并为 1,10,2,20,3,30；右支应为 10,20,30，sum=60。若移除输入边的驱动阻断，每次到达都会执行，calls 会改变。
展开 observe 的探针读 first/last/sum/calls；每次源 tick 应只调用一次被测链。修改常量 CSV 后重新准备。

## 执行与边界

文件输出写入 `outputs/`。离线运行按素材时长限制块数；纯信号源也需指定时长。不要把编译成功视为已经试听或上板。

文件实验默认可全速完成。想观察探针随时间变化或边运行边调参，在“构建与运行”菜单打开“按现实时间推进”；这是主动推进的 pacing 配置，不改变算法和执行实现。

软件配方可在仓库根运行 `python scripts/run_example.py 07_spectral_processing --blocks 750`；其它配方替换为对应 YAML 路径。该工具比较动态/生成输出，结果留在 `build/example-runs/`；设备入口请按上文专用步骤运行。

在仓库根运行 `python scripts/validate_example_series.py --generate` 可复查导入、引用、参数、双后端图编译及 C 工程生成。素材为脚本确定性合成的 48 kHz/16-bit/双声道信号；WAV 导出为 PCM16，数值对照需计入截断量化。它们不是语音录音或实测声学响应。
