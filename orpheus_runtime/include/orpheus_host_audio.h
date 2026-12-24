#ifndef ORPHEUS_HOST_AUDIO_H
#define ORPHEUS_HOST_AUDIO_H

#include <string.h>

/* 固定大小的 miniaudio 回调使用此周期，不能把尾部不足一块的帧交给图。 */
static ma_uint32 orpheus_device_period_frames(ma_uint32 sample_rate, ma_uint32 block_size) {
    const ma_uint32 minimum = sample_rate / 100;
    if (block_size >= minimum || block_size == 0) return block_size ? block_size : minimum;
    return ((minimum - 1) / block_size + 1) * block_size;
}

/* 主机音频辅助，不属于组件 ABI。调用方先包含 miniaudio.h。
 * acquire 只返回一段连续内存；必须循环到请求完成或真正无数据/空位。
 * 仅处理宿主已配置的交错 f32，不分配、不等待、不输出日志。 */
static ma_uint32 orpheus_pcm_rb_write_f32(ma_pcm_rb* rb, const float* input,
                                         ma_uint32 frames) {
    ma_uint32 done = 0;
    const ma_uint32 channels = ma_pcm_rb_get_channels(rb);
    while (done < frames) {
        ma_uint32 count = frames - done;
        void* destination = NULL;
        if (ma_pcm_rb_acquire_write(rb, &count, &destination) != MA_SUCCESS || !count)
            break;
        memcpy(destination, input + (size_t)done * channels,
               (size_t)count * channels * sizeof(float));
        if (ma_pcm_rb_commit_write(rb, count) != MA_SUCCESS) break;
        done += count;
    }
    return done;
}

static ma_uint32 orpheus_pcm_rb_read_f32(ma_pcm_rb* rb, float* output,
                                        ma_uint32 frames) {
    ma_uint32 done = 0;
    const ma_uint32 channels = ma_pcm_rb_get_channels(rb);
    while (done < frames) {
        ma_uint32 count = frames - done;
        void* source = NULL;
        if (ma_pcm_rb_acquire_read(rb, &count, &source) != MA_SUCCESS || !count)
            break;
        memcpy(output + (size_t)done * channels, source,
               (size_t)count * channels * sizeof(float));
        if (ma_pcm_rb_commit_read(rb, count) != MA_SUCCESS) break;
        done += count;
    }
    return done;
}

#endif
