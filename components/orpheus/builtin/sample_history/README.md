# 参考历史窗口（sample_history）

单样本节拍（Task block_size=1）下接收 C 通道实数参考 x[n]。先交付被动 in，后由 run 触发；每拍入队当拍，向外发布两个 L 帧 × C 通道的 BULK 窗口：

- `current` 是最新至最旧的 X[n]=[x[n],x[n-1],…,x[n-L+1]]；
- `delayed` 是向过去偏移 D 样本的 X_g[n]=[x[n-D],…,x[n-D-L+1]]。

例如 C=2、L=3、D=1，输入两通道样本依次为 [1,10]、[2,20]、[3,30]，第三拍的 current 为 [3,30,2,20,1,10]，delayed 为 [2,20,1,10,0,0]。内存为 tap/frame-major，亦即索引 tap×channels+channel。窗口不是二次采样或另一种频率；它是在同一节拍下对历史的两个读取点。D 应与学习使用的误差/投影延迟匹配。

先发布 current，再发布 delayed，最后 tick。环形缓冲区容量为 (L+D)×C 个 float，在 prepare 分配、reset 与显式时间线断点清零，无逐拍分配。探针 current_energy、delayed_energy 为平方和（float 上限饱和）；filled_samples 是实际有效样本数，上限 L+D。未填满的历史自然为零；是否暂停学习由下游算法决定。通道、窗长、偏移修改后必须重启。

## 定向测试

在准备好本机 C 编译环境后，可独立测试历史窗口和矩阵点积两组件的算法层：

```sh
cmake -S components/orpheus/builtin/sample_history/tests -B build/history-pair-test
cmake --build build/history-pair-test
ctest --test-dir build/history-pair-test --output-on-failure -C Debug
```

覆盖双通道 16 拍历史环绕、初值填零、发布次序、重复触发拒绝、时间线断点清零、2×6 矩阵点积与非法 NaN 权值。
