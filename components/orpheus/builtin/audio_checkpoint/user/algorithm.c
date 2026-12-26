#include "component_state.h"
#include "component_api.h"
#include <string.h>

int orpheus_builtin_audio_checkpoint_reset(orpheus_builtin_audio_checkpoint_State* s) {
    memset(&s->algorithm, 0, sizeof(s->algorithm));
    return ORPHEUS_OK;
}

int orpheus_builtin_audio_checkpoint_algorithm(orpheus_builtin_audio_checkpoint_State* s,
    orpheus_builtin_audio_checkpoint_IO* io, const OrpheusProcessContext* ctx) {
    orpheus_builtin_audio_checkpoint_AlgorithmState* a = &s->algorithm;
    const OrpheusDelivery* d = ctx->delivery;
    if (!d) return ORPHEUS_ERR_INVALID_ARG;
    if (ctx->trigger_input == io->in.input_index) {
        if (!io->in.samples || !io->stored.samples || !d->buffer ||
            !d->buffer->frame_count || d->buffer->frame_count != io->stored.buffer->frame_capacity)
            return ORPHEUS_ERR_INVALID_ARG;
        /* 重复交付和时间倒退均拒绝，禁止用旧块补足本拍。 */
        if (a->seen && (d->epoch < a->epoch || (d->epoch == a->epoch &&
            (a->pending || d->frame_index <= a->frame)))) return ORPHEUS_ERR_PROCESSING;
        memcpy(io->stored.samples, io->in.samples, (size_t)d->buffer->frame_count * s->channels * sizeof(float));
        io->stored.buffer->frame_count = d->buffer->frame_count;
        a->seen = a->pending = true;
        a->epoch = d->epoch;
        a->frame = d->frame_index;
        int rc = orpheus_builtin_audio_checkpoint_emit_stored(ctx, &io->stored);
        if (rc || !s->self_tick) return rc;
    } else if (!io->tick.delivery || s->self_tick) return ORPHEUS_ERR_INVALID_ARG;
    if (!a->pending || d->epoch != a->epoch || d->frame_index != a->frame)
        return ORPHEUS_ERR_PROCESSING;
    a->pending = false;
    return orpheus_builtin_audio_checkpoint_emit_ready(ctx, &io->ready);
}
