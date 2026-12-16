#include "component_state.h"
#include "component_api.h"
#include <math.h>
#include <string.h>

static bool overlap(const void* a, const void* b, size_t bytes) {
    uintptr_t x = (uintptr_t)a, y = (uintptr_t)b;
    return x >= y ? x - y < bytes : y - x < bytes;
}

int orpheus_builtin_bulk_db_algorithm(orpheus_builtin_bulk_db_State* state,
    orpheus_builtin_bulk_db_IO* io, const OrpheusProcessContext* ctx) {
    if (!ctx->frame_count) return ORPHEUS_OK;
    if (!io->in.buffer) return ORPHEUS_ERR_INVALID_ARG;
    if (!io->out.buffer) return ORPHEUS_OK;
    size_t count = (size_t)state->channels * state->elements;
    if (overlap(io->in.samples, io->out.samples, count * sizeof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    const unsigned char* input = (const unsigned char*)io->in.samples;
    unsigned char* output = (unsigned char*)io->out.samples;
    /* 图槽：已连接时用槽值替代 mode / quantity / epsilon。 */
    int mode = state->mode, quantity = state->quantity;
    float epsilon = state->epsilon;
    if (io->mode_slot.buffer) {
        if (!io->mode_slot.samples || io->mode_slot.buffer->frame_count != 1) return ORPHEUS_ERR_INVALID_ARG;
        mode = io->mode_slot.samples[0];
        if (mode < 0 || mode > 1) return ORPHEUS_ERR_INVALID_ARG;
    }
    if (io->quantity_slot.buffer) {
        if (!io->quantity_slot.samples || io->quantity_slot.buffer->frame_count != 1) return ORPHEUS_ERR_INVALID_ARG;
        quantity = io->quantity_slot.samples[0];
        if (quantity < 0 || quantity > 1) return ORPHEUS_ERR_INVALID_ARG;
    }
    if (io->epsilon_slot.buffer) {
        if (!io->epsilon_slot.samples || io->epsilon_slot.buffer->frame_count != 1) return ORPHEUS_ERR_INVALID_ARG;
        epsilon = io->epsilon_slot.samples[0];
        if (!isfinite(epsilon) || epsilon < 0.0f) return ORPHEUS_ERR_INVALID_ARG;
    }
    const float factor = quantity ? 20.0f : 10.0f;
    for (size_t i = 0; i < count; ++i) {
        float value;
        memcpy(&value, input + i * sizeof(float), sizeof(float));
        if (mode) {
            volatile float exponent = value * 2.30258512f;
            exponent = exponent / factor;
            value = expf(exponent);
        } else {
            volatile float biased = value + epsilon;
            value = log10f(biased) * factor;
        }
        memcpy(output + i * sizeof(float), &value, sizeof(float));
    }
    return orpheus_builtin_bulk_db_emit_out(ctx, &io->out);
}
