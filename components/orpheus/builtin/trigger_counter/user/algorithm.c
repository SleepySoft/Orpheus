#include "component_state.h"
#include "component_api.h"

int orpheus_builtin_trigger_counter_validate(const orpheus_builtin_trigger_counter_Parameters* p) {
    return p->target >= 1 ? ORPHEUS_OK : ORPHEUS_ERR_INVALID_ARG;
}

int orpheus_builtin_trigger_counter_reset(orpheus_builtin_trigger_counter_State* s) {
    s->algorithm.count = 0;
    return ORPHEUS_OK;
}

int orpheus_builtin_trigger_counter_algorithm(orpheus_builtin_trigger_counter_State* s,
    orpheus_builtin_trigger_counter_IO* io, const OrpheusProcessContext* ctx) {
    int fire = 0;
    if (io->reset.delivery) s->algorithm.count = 0;
    if (io->tick.delivery && s->algorithm.count < s->target) {
        s->algorithm.count += 1;
        if (s->algorithm.count == s->target) {
            fire = 1;
            if (s->wrap) s->algorithm.count = 0;
        }
    }
    if (io->count.buffer) {
        if (!io->count.samples) return ORPHEUS_ERR_INVALID_ARG;
        io->count.samples[0] = s->algorithm.count;
    }
    int rc = orpheus_builtin_trigger_counter_emit_count(ctx, &io->count);
    if (rc) return rc;
    return fire ? orpheus_builtin_trigger_counter_emit_out(ctx, &io->out) : ORPHEUS_OK;
}
