# 状态数组源（state_array_source）

用于最新状态（例如传感器标量、向量、矩阵配置）的固定形状 f32 数组。不是音频源和独立时钟；每次 `tick` 显式触发后，将目前生效的整组状态复制到 `out` BULK 数据并发布。channels × elements 必须不超过 1024，按 elements 优先、channels 最内层的连续布局。初始化严格解析等长逗号分隔 finite float32 列表；reset 恢复初值。

宿主使用现有 `values` BULK typed slot，通过标准 bulk write 写完整数组。在双 bank 开启时，Task 块边界将影子数组提交至 active；未开启时必须确保宿主在 Task 不运行时串行写入。无论如何，状态通过下一次显式触发发布；写入不触发模型、不增加采样率，也无逐拍 ready/消费语义。不得跨任务并发更新；调用者需串行化。无逐拍临时分配。通用底层 slot 允许短数组写入，模型边界生成 API 则要求整数组等长写入、所有元素 finite。形状、默认值改变需要重启。
