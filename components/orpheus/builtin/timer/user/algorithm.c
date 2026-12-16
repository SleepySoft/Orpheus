#include "component_state.h"
#include "component_api.h"

int orpheus_builtin_timer_validate(const orpheus_builtin_timer_Parameters* p) {
    return p->duration >= 1 ? ORPHEUS_OK : ORPHEUS_ERR_INVALID_ARG;
}

int orpheus_builtin_timer_reset(orpheus_builtin_timer_State* s) {
    s->algorithm.remaining = 0;
    s->algorithm.running = 0;
    return ORPHEUS_OK;
}

int orpheus_builtin_timer_algorithm(orpheus_builtin_timer_State* s,
    orpheus_builtin_timer_IO* io, const OrpheusProcessContext* ctx) {
    /* 同次调用多入口同时交付时按 reset > start > tick 结算。 */
    if (io->reset.delivery) {
        s->algorithm.remaining = 0;
        s->algorithm.running = 0;
    }
    if (io->start.delivery) {
        s->algorithm.remaining = s->duration;
        s->algorithm.running = 1;
    }
    int fired = 0;
    if (io->tick.delivery && s->algorithm.running && s->algorithm.remaining > 0) {
        s->algorithm.remaining -= 1;
        if (!s->algorithm.remaining) {
            s->algorithm.running = 0;
            fired = 1;  /* 仅本次归零发一次，后续 tick 不再发 */
        }
    }
    if (io->remaining.buffer) {
        if (!io->remaining.samples) return ORPHEUS_ERR_INVALID_ARG;
        io->remaining.samples[0] = s->algorithm.remaining;
    }
    int rc = orpheus_builtin_timer_emit_remaining(ctx, &io->remaining);
    if (rc) return rc;
    return fired ? orpheus_builtin_timer_emit_out(ctx, &io->out) : ORPHEUS_OK;
}
