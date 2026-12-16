#include "component_state.h"
#include "component_api.h"

int orpheus_builtin_edge_detect_validate(const orpheus_builtin_edge_detect_Parameters* p) {
    return p->mode >= 0 && p->mode <= 2 ? ORPHEUS_OK : ORPHEUS_ERR_INVALID_ARG;
}

int orpheus_builtin_edge_detect_reset(orpheus_builtin_edge_detect_State* s) {
    s->algorithm.prev = 0;
    s->algorithm.initialized = 0;
    return ORPHEUS_OK;
}

int orpheus_builtin_edge_detect_algorithm(orpheus_builtin_edge_detect_State* s,
    orpheus_builtin_edge_detect_IO* io, const OrpheusProcessContext* ctx) {
    if (!io->in.buffer || !io->in.samples || io->in.buffer->frame_count != 1)
        return ORPHEUS_ERR_INVALID_ARG;
    const int32_t v = io->in.samples[0];
    int fire = 0;
    if (s->algorithm.initialized) {
        const int32_t prev = s->algorithm.prev;
        /* 非零视为有效电平：上升沿=0→非零，下降沿=非零→0，变化=任意不等。 */
        switch (s->mode) {
        case 0: fire = v != prev; break;
        case 1: fire = prev == 0 && v != 0; break;
        default: fire = prev != 0 && v == 0; break;
        }
    }
    s->algorithm.prev = v;
    s->algorithm.initialized = 1;
    return fire ? orpheus_builtin_edge_detect_emit_out(ctx, &io->out) : ORPHEUS_OK;
}
