#include "component_state.h"
#include "component_api.h"
#include <stdlib.h>
#include <string.h>

int orpheus_builtin_audio_reblock_fifo_validate(const orpheus_builtin_audio_reblock_fifo_Parameters* p) {
    return p->capacity_frames >= p->input_frames && p->capacity_frames >= p->output_frames
        ? ORPHEUS_OK : ORPHEUS_ERR_INVALID_ARG;
}

int orpheus_builtin_audio_reblock_fifo_reset(orpheus_builtin_audio_reblock_fifo_State* s) {
    s->algorithm.head = s->algorithm.level = s->algorithm.flags = 0;
    s->algorithm.frame = s->algorithm.epoch = 0;
    return ORPHEUS_OK;
}

int orpheus_builtin_audio_reblock_fifo_prepare(orpheus_builtin_audio_reblock_fifo_State* s,
    const OrpheusConfig* config) {
    (void)config;
    float* samples = malloc((size_t)s->capacity_frames * s->channels * sizeof(float));
    if (!samples) return ORPHEUS_ERR_OUT_OF_MEMORY;
    free(s->algorithm.samples);
    s->algorithm.samples = samples;
    return orpheus_builtin_audio_reblock_fifo_reset(s);
}

int orpheus_builtin_audio_reblock_fifo_destroy(orpheus_builtin_audio_reblock_fifo_State* s) {
    free(s->algorithm.samples);
    s->algorithm.samples = NULL;
    return ORPHEUS_OK;
}

int orpheus_builtin_audio_reblock_fifo_register_slots(orpheus_builtin_audio_reblock_fifo_State* s,
    const OrpheusRegistry* reg) {
#if defined(ORPHEUS_BUILDING_COMPONENT)
    /* 仅动态调试的只读帧计数。写位置由 (head + level) % capacity_frames 得出。
       注册失败只影响可观测性，不改变处理路径；不提供环内存，也不增加参数或桥地址。 */
    (void)ORPHEUS_REG_SLOT(reg,s,algorithm.head,ORPHEUS_SLOT_STATE,
        "head","读位置",ORPHEUS_VALUE_INT,.unit="帧",.flags=ORPHEUS_SLOT_READBACK);
    (void)ORPHEUS_REG_SLOT(reg,s,algorithm.level,ORPHEUS_SLOT_STATE,
        "level","已存帧数",ORPHEUS_VALUE_INT,.unit="帧",.flags=ORPHEUS_SLOT_READBACK);
#else
    (void)s;
    (void)reg;
#endif
    return ORPHEUS_OK;
}

int orpheus_builtin_audio_reblock_fifo_algorithm(orpheus_builtin_audio_reblock_fifo_State* s,
    orpheus_builtin_audio_reblock_fifo_IO* io, const OrpheusProcessContext* ctx) {
    orpheus_builtin_audio_reblock_fifo_AlgorithmState* fifo = &s->algorithm;
    const uint32_t capacity = (uint32_t)s->capacity_frames;
    const uint32_t out_frames = (uint32_t)s->output_frames;
    const size_t stride = (size_t)s->channels * sizeof(float);
    if (!fifo->samples) return ORPHEUS_ERR_PROCESSING;

    if (ctx->trigger_input == io->in.input_index) {
        const uint32_t frames = (uint32_t)s->input_frames;
        if (!ctx->delivery || !ctx->delivery->buffer || !io->in.samples ||
            io->in.buffer->frame_count != frames ||
            ctx->frame_index > UINT64_MAX - frames)
            return ORPHEUS_ERR_INVALID_ARG;
        if (frames > capacity - fifo->level || (fifo->flags & ORPHEUS_TIMELINE_EOS))
            return ORPHEUS_ERR_PROCESSING;
        if ((fifo->level && (ctx->frame_index != fifo->frame + fifo->level || ctx->epoch != fifo->epoch ||
                            (ctx->timeline_flags & ORPHEUS_TIMELINE_DISCONTINUITY))) ||
            ((ctx->timeline_flags & ORPHEUS_TIMELINE_EOS) && (fifo->level + frames) % out_frames))
            return ORPHEUS_ERR_INVALID_ARG;

        const uint32_t tail = (fifo->head + fifo->level) % capacity;
        const uint32_t first = frames < capacity - tail ? frames : capacity - tail;
        memcpy(fifo->samples + (size_t)tail * s->channels, io->in.samples, first * stride);
        if (first < frames)
            memcpy(fifo->samples, io->in.samples + (size_t)first * s->channels, (frames - first) * stride);
        if (!fifo->level) {
            fifo->frame = ctx->frame_index;
            fifo->epoch = ctx->epoch;
            fifo->flags = ctx->timeline_flags;
        } else {
            fifo->flags |= ctx->timeline_flags & ~ORPHEUS_TIMELINE_DISCONTINUITY;
        }
        fifo->level += frames;
        return ORPHEUS_OK;
    }

    if (ctx->trigger_input != io->tick.input_index || !ctx->delivery || ctx->delivery->buffer ||
        !io->out.samples || io->out.buffer->frame_capacity < out_frames)
        return ORPHEUS_ERR_INVALID_ARG;
    if (fifo->level < out_frames) return ORPHEUS_ERR_PROCESSING;

    const uint32_t first = out_frames < capacity - fifo->head ? out_frames : capacity - fifo->head;
    memcpy(io->out.samples, fifo->samples + (size_t)fifo->head * s->channels, first * stride);
    if (first < out_frames)
        memcpy(io->out.samples + (size_t)first * s->channels, fifo->samples, (out_frames - first) * stride);
    io->out.delivery.frame_index = fifo->frame;
    io->out.delivery.epoch = fifo->epoch;
    io->out.delivery.timeline_flags = fifo->flags;
    if (fifo->level > out_frames) io->out.delivery.timeline_flags &= ~ORPHEUS_TIMELINE_EOS;
    fifo->head = (fifo->head + out_frames) % capacity;
    fifo->level -= out_frames;
    fifo->frame += out_frames;
    fifo->flags &= ~ORPHEUS_TIMELINE_DISCONTINUITY;
    return orpheus_builtin_audio_reblock_fifo_emit_out(ctx, &io->out);
}
