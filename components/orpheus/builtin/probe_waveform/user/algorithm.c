#include "component_state.h"
#include "component_api.h"
#include <string.h>

int orpheus_builtin_probe_waveform_prepare(orpheus_builtin_probe_waveform_State* s, const OrpheusConfig* config) {
    (void)config;
    s->algorithm.head = 0;
    memset(s->waveform, 0, sizeof(s->waveform));
    return ORPHEUS_OK;
}

int orpheus_builtin_probe_waveform_reset(orpheus_builtin_probe_waveform_State* s) {
    (void)s;
    return ORPHEUS_OK;
}

int orpheus_builtin_probe_waveform_algorithm(orpheus_builtin_probe_waveform_State* s,
    orpheus_builtin_probe_waveform_IO* io, const OrpheusProcessContext* ctx) {
    if (!ctx->frame_count) return ORPHEUS_OK;
    if (!io->in.buffer || io->in.buffer->frame_count < ctx->frame_count) return ORPHEUS_ERR_INVALID_ARG;
    /* The registered PROBE is the public, chronological window, not a ring
       backing array. Bridge bulk snapshots copy this fixed slot at the block
       boundary; move the retained tail at most once per delivery. */
    const uint32_t capacity = (uint32_t)(sizeof(s->waveform) / sizeof(s->waveform[0]));
    const uint32_t appended = ctx->frame_count < capacity ? ctx->frame_count : capacity;
    const uint32_t retained = capacity - appended;
    const uint32_t first = ctx->frame_count - appended;
    if (retained)
        memmove(s->waveform, s->waveform + appended, (size_t)retained * sizeof(float));
    if (s->channels == 1) {
        memcpy(s->waveform + retained, io->in.samples + first, (size_t)appended * sizeof(float));
    } else {
        for (uint32_t f = 0; f < appended; ++f)
            memcpy(s->waveform + retained + f,
                   io->in.samples + (size_t)(first + f) * s->channels, sizeof(float));
    }
    if (io->out.buffer)
        memmove(io->out.samples, io->in.samples, (size_t)ctx->frame_count * s->channels * sizeof(float));
    return orpheus_builtin_probe_waveform_emit_out(ctx, &io->out);
}
