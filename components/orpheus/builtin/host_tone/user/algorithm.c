#include "component_state.h"
#include "component_api.h"
#include <limits.h>
#include <math.h>
#include <string.h>

/* host_audio 的替代源：宿主接口与 host_audio 完全一致（宿主提交完整块并置 ready，
   由生成壳写入 samples 存储），宿主喂数优先；缺宿主时正弦兜底并计数，不报错。
   图内 in 有上游时直通上游（与宿主喂数同时到达视为冲突报错）。 */

int orpheus_builtin_host_tone_reset(orpheus_builtin_host_tone_State* s) {
    memset(s->algorithm.data, 0, sizeof(s->algorithm.data));
    s->algorithm.phase = 0.0;
    s->ready = false;
    s->missing_blocks = 0;
    return ORPHEUS_OK;
}
int orpheus_builtin_host_tone_prepare(orpheus_builtin_host_tone_State* s, const OrpheusConfig* config) {
    (void)config;
    return orpheus_builtin_host_tone_reset(s);
}
int orpheus_builtin_host_tone_set_parameter(orpheus_builtin_host_tone_State* s,
    const char* key, const OrpheusValue* value) {
    /* 生成壳校验并提交声明中的块边界参数；这里无需重置振荡器相位。 */
    if (!strcmp(key, "ready")) return ORPHEUS_OK;
    if (!strcmp(key, "amplitude") || !strcmp(key, "offset"))
        return value->type == ORPHEUS_VALUE_FLOAT && isfinite(value->value.f32)
            ? ORPHEUS_OK : ORPHEUS_ERR_INVALID_ARG;
    return ORPHEUS_ERR_UNSUPPORTED;
}
int orpheus_builtin_host_tone_algorithm(orpheus_builtin_host_tone_State* s,
    orpheus_builtin_host_tone_IO* io, const OrpheusProcessContext* ctx) {
    if (!io->out.buffer || (ctx->frame_count && !io->out.samples))
        return ORPHEUS_ERR_INVALID_ARG;
    const uint32_t frames = ctx->frame_count;
    const uint32_t channels = io->out.buffer->channels;
    const size_t bytes = (size_t)frames * channels * sizeof(float);
    if (frames > s->_orpheus_config_frames || bytes > sizeof(s->algorithm.data))
        return ORPHEUS_ERR_INVALID_ARG;
    if (!frames) return orpheus_builtin_host_tone_emit_out(ctx, &io->out);
    if (io->in.buffer && s->ready) return ORPHEUS_ERR_INVALID_ARG; /* 宿主与上游同时供数 */
    if (io->in.buffer) {
        /* 图内上游直通；相位按块长累加，切回正弦时相位连续 */
        if (!io->in.samples || io->in.buffer->frame_count < frames)
            return ORPHEUS_ERR_INVALID_ARG;
        memcpy(io->out.samples, io->in.samples, bytes);
        if (ctx->sample_rate > 0.0 && s->frequency > 0.0)
            s->algorithm.phase = fmod(s->algorithm.phase
                + (double)frames * 2.0 * 3.14159265358979323846 * (double)s->frequency / ctx->sample_rate,
                2.0 * 3.14159265358979323846);
    } else if (s->ready) {
        /* 宿主已提交完整新块（host_binding 写入 samples 存储） */
        memcpy(io->out.samples, s->algorithm.data, bytes);
        s->ready = false;
    } else {
        /* 缺宿主：正弦兜底（幅度/直流偏置），按块计数供观测 */
        if (ctx->sample_rate <= 0.0 || s->frequency <= 0.0 || s->amplitude < 0.0f)
            return ORPHEUS_ERR_INVALID_ARG;
        if (s->missing_blocks < INT_MAX) ++s->missing_blocks;
        const double step = 2.0 * 3.14159265358979323846 * (double)s->frequency / ctx->sample_rate;
        float* dst = io->out.samples;
        double phase = s->algorithm.phase;
        const float amplitude = s->amplitude, offset = s->offset;
        for (uint32_t i = 0; i < frames; ++i) {
            const float sample = offset + (float)((double)amplitude * sin(phase));
            for (uint32_t c = 0; c < channels; ++c) dst[(size_t)i * channels + c] = sample;
            phase += step;
            if (phase >= 2.0 * 3.14159265358979323846) phase -= 2.0 * 3.14159265358979323846;
        }
        s->algorithm.phase = phase;
    }
    io->out.buffer->frame_count = frames;
    return orpheus_builtin_host_tone_emit_out(ctx, &io->out);
}
