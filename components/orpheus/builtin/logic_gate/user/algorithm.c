#include "component_state.h"
#include "component_api.h"

int orpheus_builtin_logic_gate_validate(const orpheus_builtin_logic_gate_Parameters* p) {
    return p->operation >= 0 && p->operation <= 5 ? ORPHEUS_OK : ORPHEUS_ERR_INVALID_ARG;
}

int orpheus_builtin_logic_gate_reset(orpheus_builtin_logic_gate_State* s) {
    (void)s;
    return ORPHEUS_OK;
}

int orpheus_builtin_logic_gate_algorithm(orpheus_builtin_logic_gate_State* s,
    orpheus_builtin_logic_gate_IO* io, const OrpheusProcessContext* ctx) {
    int32_t va = s->a_default, vb = s->b_default;
    if (io->a.buffer) {
        if (!io->a.samples || io->a.buffer->frame_count != 1) return ORPHEUS_ERR_INVALID_ARG;
        va = io->a.samples[0];
    }
    if (io->b.buffer) {
        if (!io->b.samples || io->b.buffer->frame_count != 1) return ORPHEUS_ERR_INVALID_ARG;
        vb = io->b.samples[0];
    }
    const int A = va != 0, B = vb != 0;
    int r;
    switch (s->operation) {
    case 0: r = A && B; break;
    case 1: r = A || B; break;
    case 2: r = (A != B); break;
    case 3: r = !(A && B); break;
    case 4: r = !(A || B); break;
    default: r = !A; break;
    }
    const int32_t out = r ? 1 : 0;
    if (io->out.buffer) {
        if (!io->out.samples) return ORPHEUS_ERR_INVALID_ARG;
        io->out.samples[0] = out;
    }
    return orpheus_builtin_logic_gate_emit_out(ctx, &io->out);
}
