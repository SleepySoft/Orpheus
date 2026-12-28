#include "component_state.h"
#include <math.h>
#include <string.h>

int orpheus_builtin_saturation_prepare(orpheus_builtin_saturation_State* s, const OrpheusConfig* config) {
    (void)s; (void)config;
    return ORPHEUS_OK;
}

int orpheus_builtin_saturation_reset(orpheus_builtin_saturation_State* s) {
    s->limit = 0.5f;
    s->soft = 0.0f;
    return ORPHEUS_OK;
}

int orpheus_builtin_saturation_set_parameter(orpheus_builtin_saturation_State* s,
        const char* key, const OrpheusValue* value) {
    float* field;
    if (strcmp(key, "limit") == 0) field = &s->limit;
    else if (strcmp(key, "soft") == 0) field = &s->soft;
    else return ORPHEUS_ERR_NOT_FOUND;
    if (value->type != ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
    *field = value->value.f32;
    return ORPHEUS_OK;
}

int orpheus_builtin_saturation_algorithm(orpheus_builtin_saturation_State* s,
        orpheus_builtin_saturation_IO* io, const OrpheusProcessContext* ctx) {
    if (!io->in.buffer || !io->out.buffer) return ORPHEUS_ERR_INVALID_ARG;
    float limit_param = (*s->tune.limit), soft_param = (*s->tune.soft);
    if (io->limit_slot.buffer) {
        if (!io->limit_slot.samples || io->limit_slot.buffer->frame_count != 1) return ORPHEUS_ERR_INVALID_ARG;
        limit_param = io->limit_slot.samples[0];
        if (!isfinite(limit_param)) return ORPHEUS_ERR_INVALID_ARG;
    }
    if (io->soft_slot.buffer) {
        if (!io->soft_slot.samples || io->soft_slot.buffer->frame_count != 1) return ORPHEUS_ERR_INVALID_ARG;
        soft_param = io->soft_slot.samples[0];
        if (!isfinite(soft_param)) return ORPHEUS_ERR_INVALID_ARG;
    }
    float limit = limit_param > 0.0f ? limit_param : 0.001f;
    float soft = soft_param < 0.0f ? 0.0f : (soft_param > 1.0f ? 1.0f : soft_param);
    for (uint32_t i = 0; i < ctx->frame_count * (uint32_t)s->channels; ++i) {
        float x = io->in.samples[i];
        float hard = x > limit ? limit : (x < -limit ? -limit : x);
        float soft_y = limit * tanhf(x / limit);
        io->out.samples[i] = (1.0f - soft) * hard + soft * soft_y;
    }
    io->out.buffer->frame_count = ctx->frame_count;
    return orpheus_builtin_saturation_emit_out(ctx, &io->out);
}
