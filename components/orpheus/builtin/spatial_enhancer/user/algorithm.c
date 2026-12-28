#include "component_state.h"
#include "component_api.h"
#include <float.h>
#include <math.h>
#include <stdio.h>
#include <string.h>

int orpheus_builtin_spatial_enhancer_reset(orpheus_builtin_spatial_enhancer_State* s) {
    s->algorithm.width_smoothed = s->width;
    s->algorithm.air_smoothed = s->air;
    s->algorithm.mono_mix_smoothed = s->mono_mix;
    s->algorithm.hp_prev_side = 0.0f;
    s->algorithm.hp_prev_out = 0.0f;
    return ORPHEUS_OK;
}

int orpheus_builtin_spatial_enhancer_prepare(orpheus_builtin_spatial_enhancer_State* s,
    const OrpheusConfig* config) {
    const double rate = config->sample_rate;
    if (!isfinite(rate) || rate < 0.0 || rate > FLT_MAX) return ORPHEUS_ERR_INVALID_ARG;
    s->algorithm.mono_coeff = 1.0f;
    s->algorithm.air_unavailable = false;
    s->algorithm.hp_fb = s->algorithm.hp_gain = 0.0f;
    if (rate > 0.0) {
        float tau = 0.005f;
        s->algorithm.mono_coeff = 1.0f - expf(-1.0f / (tau * (float)config->sample_rate));
        if (s->algorithm.mono_coeff > 1.0f) s->algorithm.mono_coeff = 1.0f;
        float fc = s->air_fc < 500.0f ? 500.0f : s->air_fc;
        /* 原递推的极点 (1-cos(w))/(1+sin(w)) 在 w=3π/4 处达到 1。 */
        s->algorithm.air_unavailable = fc >= 0.375 * rate;
        if (!s->algorithm.air_unavailable) {
            float w = 2.0f * 3.14159265f * fc / (float)config->sample_rate;
            float cw = cosf(w), sw = sinf(w);
            float alpha = (1.0f - cw) / (1.0f + sw);
            s->algorithm.air_unavailable = !(fabsf(alpha) < 1.0f);
            if (!s->algorithm.air_unavailable) {
                s->algorithm.hp_fb = alpha;
                s->algorithm.hp_gain = (1.0f + alpha) * 0.5f;
            }
        }
        if (s->algorithm.air_unavailable) {
            fprintf(stderr, "spatial_enhancer: air_fc=%.9g Hz, Fs=%.12g Hz; 请将 air_fc 设在 3*Fs/8 以下，"
                "并保证 f32 极点稳定；重新配置前仅支持 air=0。\n", (double)fc, rate);
            if (s->air != 0.0f) return ORPHEUS_ERR_INVALID_ARG;
        }
    }
    return orpheus_builtin_spatial_enhancer_reset(s);
}

int orpheus_builtin_spatial_enhancer_set_parameter(orpheus_builtin_spatial_enhancer_State* s,
    const char* key, const OrpheusValue* value) {
    /* 壳已校验键和值。直接设置 air_fc 仅改读回值，重新准备以传入配置为准。 */
    if (!strcmp(key, "air") && s->algorithm.air_unavailable && value->value.f32 != 0.0f)
        return ORPHEUS_ERR_INVALID_ARG;
    return ORPHEUS_OK;
}

int orpheus_builtin_spatial_enhancer_algorithm(orpheus_builtin_spatial_enhancer_State* s,
    orpheus_builtin_spatial_enhancer_IO* io, const OrpheusProcessContext* ctx) {
    if (!ctx->frame_count) return ORPHEUS_OK;
    if (!io->in.buffer || !io->out.buffer || io->in.buffer->frame_count < ctx->frame_count)
        return ORPHEUS_ERR_INVALID_ARG;
    size_t bytes = (size_t)ctx->frame_count * 2 * sizeof(float);
    uintptr_t x = (uintptr_t)io->in.samples, y = (uintptr_t)io->out.samples;
    if (x >= y ? x - y < bytes : y - x < bytes) return ORPHEUS_ERR_INVALID_ARG;
    orpheus_builtin_spatial_enhancer_AlgorithmState* a = &s->algorithm;
    /* 图槽：已连接时用槽值替代 width / air / mono_mix。air 不可用时仅允许 0，与 set_parameter 守卫一致。 */
    float width = (*s->tune.width), air = (*s->tune.air), mono_mix = (*s->tune.mono_mix);
    if (io->width_slot.buffer) {
        if (!io->width_slot.samples || io->width_slot.buffer->frame_count != 1) return ORPHEUS_ERR_INVALID_ARG;
        width = io->width_slot.samples[0];
        if (!isfinite(width)) return ORPHEUS_ERR_INVALID_ARG;
    }
    if (io->air_slot.buffer) {
        if (!io->air_slot.samples || io->air_slot.buffer->frame_count != 1) return ORPHEUS_ERR_INVALID_ARG;
        air = io->air_slot.samples[0];
        if (!isfinite(air) || (a->air_unavailable && air != 0.0f)) return ORPHEUS_ERR_INVALID_ARG;
    }
    if (io->mono_mix_slot.buffer) {
        if (!io->mono_mix_slot.samples || io->mono_mix_slot.buffer->frame_count != 1) return ORPHEUS_ERR_INVALID_ARG;
        mono_mix = io->mono_mix_slot.samples[0];
        if (!isfinite(mono_mix)) return ORPHEUS_ERR_INVALID_ARG;
    }
    for (uint32_t n = 0; n < ctx->frame_count; ++n) {
        float left = io->in.samples[n * 2], right = io->in.samples[n * 2 + 1];
        float mid = (left + right) * 0.5f;
        float side = (left - right) * 0.5f;
        a->width_smoothed += a->mono_coeff * (width - a->width_smoothed);
        a->air_smoothed += a->mono_coeff * (air - a->air_smoothed);
        a->mono_mix_smoothed += a->mono_coeff * (mono_mix - a->mono_mix_smoothed);
        float side_hp = side;
        if (!a->air_unavailable) {
            float hp = a->hp_gain * (side - a->hp_prev_side) + a->hp_fb * a->hp_prev_out;
            a->hp_prev_side = side;
            a->hp_prev_out = hp;
            side_hp = side * (1.0f - a->air_smoothed) + hp * a->air_smoothed;
        }
        float side_eff = side_hp * a->width_smoothed;
        float side_out = side_eff * a->mono_mix_smoothed;
        io->out.samples[n * 2] = mid + side_out;
        io->out.samples[n * 2 + 1] = mid - side_out;
    }
    return orpheus_builtin_spatial_enhancer_emit_out(ctx, &io->out);
}
