# 控制与包络工作台

显式保存每块末值，生成逐样本平滑包络再施加到音频。
1. 默认从 0 靠近 0.25，约 20 ms 达到目标变化的 63%；波形不应每块重新起坡。
2. 目标改 1 后重新运行，或改变 alpha 比较过渡；alpha=exp(-1/(48000×秒))。
3. 冻结请求默认 0，经 scalar_to_i32 显式转换；设为 1 并重新准备可比较保持。
先缓存音频，源 tick 准备目标/alpha/门，再读状态触发包络；gains 回写状态发生在下游调用返回后。
包络自身不记忆跨块状态。常量 CSV 是准备期参数；状态反馈不是控制参数的一块延迟链。

## 开始

从工程树打开模型或环境。双击环境里的模型盒子可查看内部处理链。工具栏「活动环境」决定运行与完整工程生成的目标，切换编辑页不会改变它。

推荐入口为 `project.yaml`。以下配方复用同目录模块和素材；不要单独上传依赖它们的裸 YAML。

要在界面中打开配方，在仓库根运行 `python scripts/materialize_example_recipe.py 09_control_envelope/recipe_relay.yaml workspace/learn_09`，随后刷新工程列表。脚本复制完整系列并切换推荐入口，不覆盖已有目录；其它配方替换 YAML 路径即可。

## 替换与对照

### [数组控制交付与二分频](recipe_relay.yaml)

100 Hz 发布四个控制值，二分频后 50 Hz 消费。
在 values 的活动 BULK 数组中修改一组数，consumer 应在调用前收到相同数组；检查 delivery=before_call。

### [标量公式与侧输入](recipe_formula.yaml)

标量公式与侧输入。
2×3 应为 6；operation=8 表示乘法，改一个侧输入确认只在最终触发后计算。
展开 observe 的探针读 first/last/sum/calls；每次源 tick 应只调用一次被测链。修改常量 CSV 后重新准备。

### [数据表与越界行为](recipe_lookup.yaml)

数据表与越界行为。
x=0.25 应输出 0.5；改 x=2 应输出 0，而参数型 interp_lut 会钳位端点。
展开 observe 的探针读 first/last/sum/calls；每次源 tick 应只调用一次被测链。修改常量 CSV 后重新准备。

### [每次调用的方向保持限速](recipe_slew.yaml)

每次调用的方向保持限速。
从 0 起每次向 1 增加不超过 0.1；100 Hz 与 50 Hz 源每秒推进次数不同。不是按采样率折算的逐样本限速。
展开 observe 的探针读 first/last/sum/calls；每次源 tick 应只调用一次被测链。修改常量 CSV 后重新准备。

### [双梯形平滑的首批与历史](recipe_trapezoid.yaml)

双梯形平滑的首批与历史。
initial=0，首批 fast 依次为 0、0.25、0.625、0.5625；跨调用保留历史，不是普通 EMA。
展开 observe 的探针读 first/last/sum/calls；每次源 tick 应只调用一次被测链。修改常量 CSV 后重新准备。

### [先平滑再求比](recipe_ratio.yaml)

先平滑再求比。
固定输入比值为 0.5；把分母改为 0 比较 epsilon 的边界处理，不要把逐项比值再平滑当作相同公式。
展开 observe 的探针读 first/last/sum/calls；每次源 tick 应只调用一次被测链。修改常量 CSV 后重新准备。

### [正向增量与批次保持](recipe_delta.yaml)

正向增量与批次保持。
冷启动首四批输出应为 0、1、1、0；下降不触发，等号也不触发。复位后才重新得到冷启动预期。
展开 observe 的探针读 first/last/sum/calls；每次源 tick 应只调用一次被测链。修改常量 CSV 后重新准备。

### [同次音频快照](recipe_snapshot.yaml)

同次音频快照。
标记脉冲在 128/256 帧；snapshot 保留整个交错块，audio_sample 只取所选的一帧/通道，不能当平均电平。

### [指定帧取样不是 RMS](recipe_sample.yaml)

指定帧取样不是 RMS。
标记脉冲在 128/256 帧；snapshot 保留整个交错块，audio_sample 只取所选的一帧/通道，不能当平均电平。

### [显式指数斜坡请求](recipe_exponential.yaml)

38 次 ×128 帧 =4864 帧，指数乘数预先计算。
观察 current_gain 与 remaining_blocks；这是显式请求，不会自动把毫秒转换成参数。

## 执行与边界

文件输出写入 `outputs/`。离线运行按素材时长限制块数；纯信号源也需指定时长。不要把编译成功视为已经试听或上板。

文件实验默认可全速完成。想观察探针随时间变化或边运行边调参，在“构建与运行”菜单打开“按现实时间推进”；这是主动推进的 pacing 配置，不改变算法和执行实现。

软件配方可在仓库根运行 `python scripts/run_example.py 09_control_envelope --blocks 750`；其它配方替换为对应 YAML 路径。该工具比较动态/生成输出，结果留在 `build/example-runs/`；设备入口请按上文专用步骤运行。

在仓库根运行 `python scripts/validate_example_series.py --generate` 可复查导入、引用、参数、双后端图编译及 C 工程生成。素材为脚本确定性合成的 48 kHz/16-bit/双声道信号；WAV 导出为 PCM16，数值对照需计入截断量化。它们不是语音录音或实测声学响应。
