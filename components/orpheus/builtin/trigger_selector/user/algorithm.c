#include "component_state.h"
#include "component_api.h"

int orpheus_builtin_trigger_selector_validate(const orpheus_builtin_trigger_selector_Parameters* p) {
    if (!p->pattern[0]) return ORPHEUS_ERR_INVALID_ARG;
    for (uint32_t i = 0; p->pattern[i]; ++i) {
        if (p->pattern[i] != '0' && p->pattern[i] != '1') return ORPHEUS_ERR_INVALID_ARG;
    }
    return ORPHEUS_OK;
}

int orpheus_builtin_trigger_selector_reset(orpheus_builtin_trigger_selector_State* s) {
    s->algorithm.next = 0;
    return ORPHEUS_OK;
}

int orpheus_builtin_trigger_selector_algorithm(orpheus_builtin_trigger_selector_State* s,
    orpheus_builtin_trigger_selector_IO* io, const OrpheusProcessContext* ctx) {
    const uint32_t phase = s->algorithm.next;
    s->algorithm.next = s->pattern[phase + 1] ? phase + 1 : 0;
    return s->pattern[phase] == '1'
        ? orpheus_builtin_trigger_selector_emit_out(ctx, &io->out) : ORPHEUS_OK;
}
