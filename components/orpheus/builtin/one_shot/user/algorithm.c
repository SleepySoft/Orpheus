#include "component_state.h"
#include "component_api.h"

int orpheus_builtin_one_shot_validate(const orpheus_builtin_one_shot_Parameters* p) {
    return p->delay >= 0 ? ORPHEUS_OK : ORPHEUS_ERR_INVALID_ARG;
}

int orpheus_builtin_one_shot_reset(orpheus_builtin_one_shot_State* s) {
    s->algorithm.remaining = 0;
    s->algorithm.running = 0;
    return ORPHEUS_OK;
}

int orpheus_builtin_one_shot_algorithm(orpheus_builtin_one_shot_State* s,
    orpheus_builtin_one_shot_IO* io, const OrpheusProcessContext* ctx) {
    /* 同次调用多入口同时交付时按 reset > start > tick 结算。 */
    if (io->reset.delivery) {
        s->algorithm.remaining = 0;
        s->algorithm.running = 0;
    }
    if (io->start.delivery && !s->algorithm.running) {
        s->algorithm.running = 1;
        s->algorithm.remaining = s->delay;
    }
    int fired = 0;
    if (s->algorithm.running) {
        /* 仅在 tick 交付时推进；delay=0 时 start 同拍即发（remaining 已为 0）。 */
        const int advance = io->tick.delivery || !s->algorithm.remaining;
        if (advance && s->algorithm.remaining > 0) s->algorithm.remaining -= 1;
        if (advance && !s->algorithm.remaining) {
            fired = 1;
            if (s->repeat) s->algorithm.remaining = s->delay;  /* 周期单发 */
            else s->algorithm.running = 0;
        }
    }
    return fired ? orpheus_builtin_one_shot_emit_out(ctx, &io->out) : ORPHEUS_OK;
}
