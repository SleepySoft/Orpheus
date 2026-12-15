#include "component_state.h"
#include "component_api.h"

int orpheus_builtin_slot_gain_algorithm(orpheus_builtin_slot_gain_State* state,
    orpheus_builtin_slot_gain_IO* io, const OrpheusProcessContext* ctx) {
    if (!io->in.buffer || !io->out.buffer) return ORPHEUS_ERR_INVALID_ARG;
    float gain = io->gain.buffer ? io->gain.samples[0] : 1.0f;
    if (io->invert.buffer && io->invert.samples[0]) gain = -gain;
    for (size_t i = 0; i < (size_t)ctx->frame_count * state->channels; ++i)
        io->out.samples[i] = io->in.samples[i] * gain;
    io->out.buffer->frame_count = ctx->frame_count;
    return orpheus_builtin_slot_gain_emit_out(ctx, &io->out);
}
