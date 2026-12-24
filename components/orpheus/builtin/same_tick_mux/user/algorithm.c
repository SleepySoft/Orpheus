#include "component_state.h"
#include "component_api.h"
#include <math.h>
#include <stdlib.h>
#include <string.h>

int orpheus_builtin_same_tick_mux_validate(const orpheus_builtin_same_tick_mux_Parameters* p) {
    return p->base <= p->inputs && p->select <= p->inputs ? ORPHEUS_OK : ORPHEUS_ERR_INVALID_ARG;
}

int orpheus_builtin_same_tick_mux_reset(orpheus_builtin_same_tick_mux_State* s) {
    orpheus_builtin_same_tick_mux_AlgorithmState* a = &s->algorithm;
    memset(a->candidates, 0, sizeof(a->candidates));
    a->committed = false;
    a->current = a->target = (uint32_t)(s->base - 1);
    a->remaining = 0;
    return ORPHEUS_OK;
}

int orpheus_builtin_same_tick_mux_prepare(orpheus_builtin_same_tick_mux_State* s,
    const OrpheusConfig* config) {
    if (!isfinite(config->sample_rate) || config->sample_rate <= 0) return ORPHEUS_ERR_INVALID_ARG;
    const double ramp = ceil(config->sample_rate * s->ramp_ms / 1000.0);
    if (ramp > UINT32_MAX) return ORPHEUS_ERR_INVALID_ARG;
    float* samples = malloc((size_t)s->inputs * s->frames * s->channels * sizeof(float));
    if (!samples) return ORPHEUS_ERR_OUT_OF_MEMORY;
    free(s->algorithm.samples);
    s->algorithm.samples = samples;
    s->algorithm.ramp_samples = (uint32_t)ramp;
    return orpheus_builtin_same_tick_mux_reset(s);
}

int orpheus_builtin_same_tick_mux_destroy(orpheus_builtin_same_tick_mux_State* s) {
    free(s->algorithm.samples);
    s->algorithm.samples = NULL;
    return ORPHEUS_OK;
}

static bool ready(const OrpheusMuxCandidate* candidate, const OrpheusDelivery* delivery) {
    return candidate->pending && candidate->epoch == delivery->epoch && candidate->frame == delivery->frame_index;
}

static uint32_t stream_flags(const orpheus_builtin_same_tick_mux_AlgorithmState* a,
    uint32_t index, bool new_epoch) {
    uint32_t flags = a->candidates[index].flags;
    // 新候选的启动标记不代表已有输出时间线不连续。
    if (!new_epoch && index != a->current && (!a->remaining || index != a->target))
        flags &= ~ORPHEUS_TIMELINE_DISCONTINUITY;
    return flags;
}

int orpheus_builtin_same_tick_mux_algorithm(orpheus_builtin_same_tick_mux_State* s,
    orpheus_builtin_same_tick_mux_IO* io, const OrpheusProcessContext* ctx) {
    orpheus_builtin_same_tick_mux_AlgorithmState* a = &s->algorithm;
    const OrpheusDelivery* delivery = ctx->delivery;
    if (!delivery || !a->samples) return ORPHEUS_ERR_INVALID_ARG;
    if (a->committed && (delivery->epoch < a->epoch ||
        (delivery->epoch == a->epoch && delivery->frame_index <= a->frame)))
        return ORPHEUS_ERR_PROCESSING;
    const size_t samples = (size_t)s->frames * s->channels;
    if (ctx->trigger_input != io->tick.input_index) {
        const uint32_t index = ctx->trigger_input;
        if (index >= io->in_count || !io->in[index].samples || delivery->buffer != io->in[index].buffer)
            return ORPHEUS_ERR_INVALID_ARG;
        OrpheusMuxCandidate* slot = &a->candidates[index];
        if (slot->pending && delivery->epoch <= slot->epoch) return ORPHEUS_ERR_PROCESSING;
        memcpy(a->samples + index * samples, io->in[index].samples, samples * sizeof(float));
        *slot = (OrpheusMuxCandidate){delivery->epoch, delivery->frame_index, delivery->timeline_flags, true};
        return ORPHEUS_OK;
    }

    if (delivery->buffer || !io->out.samples) return ORPHEUS_ERR_INVALID_ARG;
    for (uint32_t i = 0; i < io->in_count; ++i) {
        const OrpheusMuxCandidate* slot = &a->candidates[i];
        if (slot->pending && (slot->epoch > delivery->epoch ||
            (slot->epoch == delivery->epoch && slot->frame > delivery->frame_index)))
            return ORPHEUS_ERR_PROCESSING;
    }
    const bool new_epoch = !a->committed || a->epoch != delivery->epoch;
    uint32_t current = new_epoch ? (uint32_t)(s->base - 1) : a->current;
    uint32_t remaining = new_epoch ? 0 : a->remaining;
    uint32_t target = remaining ? a->target : current;
    /* 图槽：已连接时用槽值替代 select（1..inputs，与 validate 一致）。 */
    int32_t select_param=s->select;
    if (io->select_slot.buffer) {
        if (!io->select_slot.samples || io->select_slot.buffer->frame_count!=1) return ORPHEUS_ERR_INVALID_ARG;
        select_param=io->select_slot.samples[0];
        if (select_param<1 || select_param>s->inputs) return ORPHEUS_ERR_INVALID_ARG;
    }
    const uint32_t requested = (uint32_t)(select_param - 1);
    if (!remaining && requested != current && ready(&a->candidates[requested], delivery)) {
        target = requested;
        remaining = a->ramp_samples;
        if (!remaining) current = target;
    }
    const OrpheusMuxCandidate* from = &a->candidates[current];
    const OrpheusMuxCandidate* to = &a->candidates[target];
    if (!ready(from, delivery) || (remaining && !ready(to, delivery))) return ORPHEUS_ERR_PROCESSING;
    if (remaining && ((from->flags ^ to->flags) & ORPHEUS_TIMELINE_EOS)) return ORPHEUS_ERR_PROCESSING;

    const float* left = a->samples + current * samples;
    const float* right = a->samples + target * samples;
    uint32_t flags = delivery->timeline_flags | stream_flags(a, current, new_epoch);
    if (remaining) flags |= stream_flags(a, target, new_epoch);
    size_t offset = 0;
    while (remaining && offset < samples) {
        --remaining;
        const float weight = (float)(a->ramp_samples - remaining) / (float)a->ramp_samples;
        for (int32_t c = 0; c < s->channels; ++c, ++offset)
            io->out.samples[offset] = remaining ? left[offset] * (1.0f - weight) + right[offset] * weight : right[offset];
    }
    if (offset < samples)
        memcpy(io->out.samples + offset, (offset ? right : left) + offset, (samples - offset) * sizeof(float));
    for (uint32_t i = 0; i < io->in_count; ++i) a->candidates[i].pending = false;
    a->epoch = delivery->epoch;
    a->frame = delivery->frame_index;
    a->committed = true;
    a->current = remaining ? current : target;
    a->target = target;
    a->remaining = remaining;
    io->out.delivery.timeline_flags = flags;
    return orpheus_builtin_same_tick_mux_emit_out(ctx, &io->out);
}
