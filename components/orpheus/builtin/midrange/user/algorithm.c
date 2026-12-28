#include "component_state.h"
#include <float.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

int orpheus_builtin_midrange_prepare(orpheus_builtin_midrange_State* s, const OrpheusConfig* config) {
    const double rate = config->sample_rate;
    if (!isfinite(rate) || rate < 0.0 || rate > FLT_MAX) return ORPHEUS_ERR_INVALID_ARG;
    s->algorithm.bypass_only = false;
    if (rate > 0.0 && s->fc < 0.5 * rate) {
        float w0 = 2.0f * 3.14159265358979f * s->fc / (float)config->sample_rate;
        float alpha = sinf(w0) / (2.0f * s->q);
        float a0 = 1.0f + alpha;
        s->algorithm.b0 = alpha / a0;
        s->algorithm.a1 = -2.0f * cosf(w0) / a0;
        s->algorithm.a2 = (1.0f - alpha) / a0;
        /* 以实际量化后的 f32 极点为准。 */
        s->algorithm.bypass_only = !(isfinite(s->algorithm.b0)
            && fabsf(s->algorithm.a2) < 1.0f
            && fabs((double)s->algorithm.a1) < 1.0 + (double)s->algorithm.a2);
    } else {
        s->algorithm.bypass_only = rate > 0.0;
        s->algorithm.b0 = s->algorithm.a1 = s->algorithm.a2 = 0.0f;
    }
    if (s->algorithm.bypass_only) {
        fprintf(stderr, "midrange: fc=%.9g Hz, Fs=%.12g Hz; 请将 fc 设在 Fs/2 以下，并保证 f32 极点稳定；"
            "重新配置前仅支持 gain_db=0。\n", (double)s->fc, rate);
        if (s->gain_db != 0.0f) return ORPHEUS_ERR_INVALID_ARG;
    }
    s->algorithm.target_boost = powf(10.0f, s->gain_db / 20.0f) - 1.0f;
    s->algorithm.boost = s->algorithm.target_boost;
    memset(s->algorithm.z1, 0, sizeof(s->algorithm.z1));
    memset(s->algorithm.z2, 0, sizeof(s->algorithm.z2));
    s->algorithm.smoothing_coeff = 1.0f;
    if (s->ramp_ms > 0.0f && config->sample_rate > 0) {
        s->algorithm.smoothing_coeff = 1.0f - expf(-1.0f / ((s->ramp_ms / 1000.0f) * (float)config->sample_rate));
        if (s->algorithm.smoothing_coeff > 1.0f) s->algorithm.smoothing_coeff = 1.0f;
    }
    return ORPHEUS_OK;
}

int orpheus_builtin_midrange_reset(orpheus_builtin_midrange_State* s) {
    memset(s->algorithm.z1, 0, sizeof(s->algorithm.z1));
    memset(s->algorithm.z2, 0, sizeof(s->algorithm.z2));
    return ORPHEUS_OK;
}

int orpheus_builtin_midrange_set_parameter(orpheus_builtin_midrange_State* s, const char* key, const OrpheusValue* value) {
    if (strcmp(key, "gain_db") != 0) return ORPHEUS_ERR_NOT_FOUND;
    if (s->algorithm.bypass_only && value->value.f32 != 0.0f) return ORPHEUS_ERR_INVALID_ARG;
    s->algorithm.target_boost = powf(10.0f, value->value.f32 / 20.0f) - 1.0f;
    return ORPHEUS_OK;
}

int orpheus_builtin_midrange_get_parameter(orpheus_builtin_midrange_State* s, const char* key, OrpheusValue* value) {
    if (strcmp(key, "gain_db") != 0) return ORPHEUS_ERR_NOT_FOUND;
    value->type = ORPHEUS_VALUE_FLOAT;
    value->value.f32 = 20.0f * log10f(s->algorithm.boost + 1.0f);
    return ORPHEUS_OK;
}

int orpheus_builtin_midrange_algorithm(orpheus_builtin_midrange_State* s, orpheus_builtin_midrange_IO* io, const OrpheusProcessContext* ctx) {
    if (!io->in.buffer || !io->out.buffer) return ORPHEUS_ERR_INVALID_ARG;
    float target_boost = powf(10.0f, *s->tune.gain_db / 20.0f) - 1.0f;
    if (io->gain_db_slot.buffer) {
        if (!io->gain_db_slot.samples || io->gain_db_slot.buffer->frame_count != 1) return ORPHEUS_ERR_INVALID_ARG;
        const float gain_db = io->gain_db_slot.samples[0];
        /* bypass_only 时仅允许 0 dB，与 set_parameter 的守卫一致。 */
        if (!isfinite(gain_db) || (s->algorithm.bypass_only && gain_db != 0.0f)) return ORPHEUS_ERR_INVALID_ARG;
        target_boost = powf(10.0f, gain_db / 20.0f) - 1.0f;
    }
    if (s->algorithm.bypass_only) {
        if (ctx->frame_count)
            memmove(io->out.samples, io->in.samples, (size_t)ctx->frame_count * s->channels * sizeof(float));
        io->out.buffer->frame_count = ctx->frame_count;
        return orpheus_builtin_midrange_emit_out(ctx, &io->out);
    }
    float b0 = s->algorithm.b0, a1 = s->algorithm.a1, a2 = s->algorithm.a2;
    for (uint32_t n = 0; n < ctx->frame_count; ++n) {
        s->algorithm.boost += s->algorithm.smoothing_coeff * (target_boost - s->algorithm.boost);
        for (uint32_t c = 0; c < (uint32_t)s->channels; ++c) {
            float x = io->in.samples[n * s->channels + c];
            float filt = b0 * x + s->algorithm.z1[c];
            s->algorithm.z1[c] = s->algorithm.z2[c] - a1 * filt;
            s->algorithm.z2[c] = (-b0) * x - a2 * filt;
            io->out.samples[n * s->channels + c] = x + s->algorithm.boost * filt;
        }
    }
    io->out.buffer->frame_count = ctx->frame_count;
    return orpheus_builtin_midrange_emit_out(ctx, &io->out);
}
