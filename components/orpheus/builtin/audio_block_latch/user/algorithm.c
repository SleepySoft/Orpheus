#include "component_state.h"
#include "component_api.h"
#include <stdlib.h>
#include <string.h>

int orpheus_builtin_audio_block_latch_validate(const orpheus_builtin_audio_block_latch_Parameters* p) {
    return p->channels > 0 && p->frames > 0 && (size_t)p->channels * p->frames <= 524288u
        ? ORPHEUS_OK : ORPHEUS_ERR_INVALID_ARG;
}

int orpheus_builtin_audio_block_latch_reset(orpheus_builtin_audio_block_latch_State* s) {
    if (s->algorithm.samples)
        memset(s->algorithm.samples, 0, (size_t)s->channels * s->frames * sizeof(float));
    s->algorithm.awaiting_commit = s->algorithm.completed = false;
    s->algorithm.frame_index = s->algorithm.epoch = 0;
    return ORPHEUS_OK;
}

int orpheus_builtin_audio_block_latch_prepare(orpheus_builtin_audio_block_latch_State* s,
    const OrpheusConfig* config) {
    (void)config;
    float* samples = calloc((size_t)s->channels * s->frames, sizeof(float));
    if (!samples) return ORPHEUS_ERR_OUT_OF_MEMORY;
    free(s->algorithm.samples);
    s->algorithm.samples = samples;
    return orpheus_builtin_audio_block_latch_reset(s);
}

int orpheus_builtin_audio_block_latch_destroy(orpheus_builtin_audio_block_latch_State* s) {
    free(s->algorithm.samples);
    s->algorithm.samples = NULL;
    return ORPHEUS_OK;
}

int orpheus_builtin_audio_block_latch_algorithm(orpheus_builtin_audio_block_latch_State* s,
    orpheus_builtin_audio_block_latch_IO* io, const OrpheusProcessContext* ctx) {
    if (!s->algorithm.samples || !ctx->delivery || ctx->delivery->buffer)
        return ORPHEUS_ERR_INVALID_ARG;
    const size_t bytes = (size_t)s->channels * s->frames * sizeof(float);
    if (ctx->trigger_input == io->read.input_index) {
        if (s->algorithm.awaiting_commit || (s->algorithm.completed &&
                s->algorithm.frame_index == ctx->frame_index && s->algorithm.epoch == ctx->epoch))
            return ORPHEUS_ERR_PROCESSING;
        if (!io->out.samples || io->out.buffer->channels != (uint32_t)s->channels ||
            io->out.buffer->frame_count != (uint32_t)s->frames)
            return ORPHEUS_ERR_INVALID_ARG;
        if (ctx->timeline_flags & ORPHEUS_TIMELINE_DISCONTINUITY)
            memset(s->algorithm.samples, 0, bytes);
        memcpy(io->out.samples, s->algorithm.samples, bytes);
        s->algorithm.awaiting_commit = true;
        s->algorithm.frame_index = ctx->frame_index;
        s->algorithm.epoch = ctx->epoch;
        return orpheus_builtin_audio_block_latch_emit_out(ctx, &io->out);
    }
    if (ctx->trigger_input == io->commit.input_index) {
        if (!s->algorithm.awaiting_commit || s->algorithm.frame_index != ctx->frame_index ||
            s->algorithm.epoch != ctx->epoch) return ORPHEUS_ERR_PROCESSING;
        if (!io->in.samples || io->in.buffer->channels != (uint32_t)s->channels ||
            io->in.buffer->frame_count != (uint32_t)s->frames)
            return ORPHEUS_ERR_INVALID_ARG;
        memcpy(s->algorithm.samples, io->in.samples, bytes);
        s->algorithm.awaiting_commit = false;
        s->algorithm.completed = true;
        return ORPHEUS_OK;
    }
    return ORPHEUS_ERR_INVALID_ARG;
}
