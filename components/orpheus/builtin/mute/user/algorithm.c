#include "component_state.h"
#include <math.h>
#include <string.h>

int orpheus_builtin_mute_prepare(orpheus_builtin_mute_State* s, const OrpheusConfig* config) {
    s->algorithm.target_linear = s->mute > 0.5f ? 0.0f : 1.0f;
    s->algorithm.gain_linear = s->algorithm.target_linear;
    s->algorithm.smoothing_coeff = 1.0f;
    if (s->ramp_ms > 0.0f && config->sample_rate != 0) {
        float tau = s->ramp_ms / 1000.0f;
        s->algorithm.smoothing_coeff = 1.0f - expf(-1.0f / (tau * (float)config->sample_rate));
        if (s->algorithm.smoothing_coeff > 1.0f) s->algorithm.smoothing_coeff = 1.0f;
    }
    return ORPHEUS_OK;
}

int orpheus_builtin_mute_reset(orpheus_builtin_mute_State* s) {
    s->algorithm.target_linear = s->mute > 0.5f ? 0.0f : 1.0f;
    s->algorithm.gain_linear = s->algorithm.target_linear;
    return ORPHEUS_OK;
}

int orpheus_builtin_mute_set_parameter(orpheus_builtin_mute_State* s,
        const char* key, const OrpheusValue* value) {
    if (strcmp(key, "mute") != 0) return ORPHEUS_ERR_NOT_FOUND;
    float mute = value->value.f32;
    s->mute = mute;
    s->algorithm.target_linear = mute > 0.5f ? 0.0f : 1.0f;
    return ORPHEUS_OK;
}

int orpheus_builtin_mute_algorithm(orpheus_builtin_mute_State* s,
        orpheus_builtin_mute_IO* io, const OrpheusProcessContext* ctx) {
    /* 未填写 valid_frames 的旧调用按本次量子；显式短尾只处理有效前缀。 */
    const uint32_t frames = ctx->valid_frames && ctx->valid_frames < ctx->frame_count
        ? ctx->valid_frames : ctx->frame_count;
    if (!io->in.buffer || !io->out.buffer ||
        io->in.buffer->frame_count < frames) return ORPHEUS_ERR_INVALID_ARG;
    float target = s->algorithm.target_linear;
    if (io->mute_slot.buffer) {
        if (!io->mute_slot.samples || io->mute_slot.buffer->frame_count != 1) return ORPHEUS_ERR_INVALID_ARG;
        const int32_t mute = io->mute_slot.samples[0];
        if (mute != 0 && mute != 1) return ORPHEUS_ERR_INVALID_ARG;
        target = mute ? 0.0f : 1.0f;
    }
    /* 保留原核按交错样本推进包络的顺序，不改成逐帧斜坡。 */
    for (size_t i = 0; i < (size_t)frames * s->channels; ++i) {
        s->algorithm.gain_linear += s->algorithm.smoothing_coeff * (target - s->algorithm.gain_linear);
        io->out.samples[i] = io->in.samples[i] * s->algorithm.gain_linear;
    }
    io->out.buffer->frame_count = frames;
    return orpheus_builtin_mute_emit_out(ctx, &io->out);
}
