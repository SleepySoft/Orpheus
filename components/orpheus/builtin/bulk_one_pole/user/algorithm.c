#include "component_state.h"
#include "component_api.h"
#include <math.h>
#include <stdlib.h>
#include <string.h>

int orpheus_builtin_bulk_one_pole_prepare(orpheus_builtin_bulk_one_pole_State* state,
    const OrpheusConfig* config) {
    (void)config;
    size_t count = (size_t)state->channels * state->elements;
    if (count > SIZE_MAX / sizeof(float)) return ORPHEUS_ERR_OUT_OF_MEMORY;
    float* history = (float*)calloc(count, sizeof(float));
    if (!history) return ORPHEUS_ERR_OUT_OF_MEMORY;
    free(state->algorithm.history);
    state->algorithm.history = history;
    state->algorithm.count = count;
    return ORPHEUS_OK;
}

int orpheus_builtin_bulk_one_pole_reset(orpheus_builtin_bulk_one_pole_State* state) {
    if (state->algorithm.history)
        memset(state->algorithm.history, 0, state->algorithm.count * sizeof(float));
    return ORPHEUS_OK;
}

int orpheus_builtin_bulk_one_pole_destroy(orpheus_builtin_bulk_one_pole_State* state) {
    free(state->algorithm.history);
    state->algorithm.history = NULL;
    state->algorithm.count = 0;
    return ORPHEUS_OK;
}

static bool overlap(const void* a, size_t na, const void* b, size_t nb) {
    uintptr_t x = (uintptr_t)a, y = (uintptr_t)b;
    return x >= y ? x - y < nb : y - x < na;
}

int orpheus_builtin_bulk_one_pole_algorithm(orpheus_builtin_bulk_one_pole_State* state,
    orpheus_builtin_bulk_one_pole_IO* io, const OrpheusProcessContext* ctx) {
    if (!ctx->frame_count) return ORPHEUS_OK;
    if (!state->algorithm.history || !io->in.buffer) return ORPHEUS_ERR_INVALID_ARG;
    size_t bytes = state->algorithm.count * sizeof(float);
    if (io->out.buffer && (overlap(io->in.samples, bytes, io->out.samples, bytes)
        || (io->update.buffer && overlap(io->update.samples, sizeof(int32_t), io->out.samples, bytes))))
        return ORPHEUS_ERR_INVALID_ARG;
    /* 图槽：已连接时用槽值替代 alpha / absolute_input。 */
    float alpha = (*state->tune.alpha);
    int absolute_input = state->absolute_input;
    if (io->alpha_slot.buffer) {
        if (!io->alpha_slot.samples || io->alpha_slot.buffer->frame_count != 1) return ORPHEUS_ERR_INVALID_ARG;
        alpha = io->alpha_slot.samples[0];
        if (!isfinite(alpha) || alpha < 0.0f || alpha > 1.0f) return ORPHEUS_ERR_INVALID_ARG;
    }
    if (io->absolute_input_slot.buffer) {
        if (!io->absolute_input_slot.samples || io->absolute_input_slot.buffer->frame_count != 1) return ORPHEUS_ERR_INVALID_ARG;
        const int32_t v = io->absolute_input_slot.samples[0];
        if (v != 0 && v != 1) return ORPHEUS_ERR_INVALID_ARG;
        absolute_input = v;
    }
    if (!io->update.buffer || io->update.samples[0]) {
        float factor = 1.0f - alpha;
        for (size_t i = 0; i < state->algorithm.count; ++i) {
            float value = absolute_input ? fabsf(io->in.samples[i]) : io->in.samples[i];
            volatile float feed = factor * value, feedback = state->algorithm.history[i] * (*state->tune.alpha);
            state->algorithm.history[i] = feed + feedback;
        }
    }
    if (!io->out.buffer) return ORPHEUS_OK;
    memcpy(io->out.samples, state->algorithm.history, bytes);
    return orpheus_builtin_bulk_one_pole_emit_out(ctx, &io->out);
}
