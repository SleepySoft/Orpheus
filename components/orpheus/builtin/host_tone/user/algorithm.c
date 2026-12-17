#include "component_state.h"
#include "component_api.h"
#include <math.h>
#include <string.h>

/* 正弦替代源（host_audio 的 alter 成员）：同一 Task tick 驱动下交付多通道正弦。
   in 有上游时直通上游（保持 alter 切换时下游所见接口一致），相位仍按正弦累加；
   无上游时发正弦。不做设备 IO，不冒充宿主数据，仅用于无宿主喂数的离线验证。 */

int orpheus_builtin_host_tone_reset(orpheus_builtin_host_tone_State* s) {
    s->algorithm.phase = 0.0;
    return ORPHEUS_OK;
}
int orpheus_builtin_host_tone_prepare(orpheus_builtin_host_tone_State* s, const OrpheusConfig* config) {
    (void)config;
    return orpheus_builtin_host_tone_reset(s);
}
int orpheus_builtin_host_tone_algorithm(orpheus_builtin_host_tone_State* s,
    orpheus_builtin_host_tone_IO* io, const OrpheusProcessContext* ctx) {
    if (!io->out.buffer || (ctx->frame_count && !io->out.samples))
        return ORPHEUS_ERR_INVALID_ARG;
    const uint32_t frames = ctx->frame_count;
    const uint32_t channels = io->out.buffer->channels;
    if (!frames) return orpheus_builtin_host_tone_emit_out(ctx, &io->out);
    if (io->in.buffer) {
        if (!io->in.samples || io->in.buffer->frame_count < frames)
            return ORPHEUS_ERR_INVALID_ARG;
        memcpy(io->out.samples, io->in.samples, (size_t)frames * channels * sizeof(float));
        /* 相位按直通块长度累加，切回正弦时相位连续 */
        if (ctx->sample_rate > 0.0 && s->frequency > 0.0)
            s->algorithm.phase = fmod(s->algorithm.phase
                + (double)frames * 2.0 * 3.14159265358979323846 * (double)s->frequency / ctx->sample_rate,
                2.0 * 3.14159265358979323846);
    } else {
        if (ctx->sample_rate <= 0.0 || s->frequency <= 0.0 || s->amplitude < 0.0f)
            return ORPHEUS_ERR_INVALID_ARG;
        const double step = 2.0 * 3.14159265358979323846 * (double)s->frequency / ctx->sample_rate;
        float* dst = io->out.samples;
        double phase = s->algorithm.phase;
        const float amplitude = s->amplitude;
        for (uint32_t i = 0; i < frames; ++i) {
            const float sample = (float)((double)amplitude * sin(phase));
            for (uint32_t c = 0; c < channels; ++c) dst[(size_t)i * channels + c] = sample;
            phase += step;
            if (phase >= 2.0 * 3.14159265358979323846) phase -= 2.0 * 3.14159265358979323846;
        }
        s->algorithm.phase = phase;
    }
    io->out.buffer->frame_count = frames;
    return orpheus_builtin_host_tone_emit_out(ctx, &io->out);
}
