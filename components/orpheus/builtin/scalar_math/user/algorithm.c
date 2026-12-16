#include "component_state.h"
#include "component_api.h"
#include <math.h>
#include <string.h>

int orpheus_builtin_scalar_math_algorithm(orpheus_builtin_scalar_math_State* s,
    orpheus_builtin_scalar_math_IO* io, const OrpheusProcessContext* ctx) {
    if (!ctx->frame_count) return ORPHEUS_OK;
    /* 图槽：已连接时用槽值替代 a_default / b_default / c_default / operation。 */
    float v[] = {s->a_default, s->b_default, s->c_default};
    int operation = s->operation;
    if (io->a_default_slot.buffer) {
        if (!io->a_default_slot.samples || io->a_default_slot.buffer->frame_count != 1) return ORPHEUS_ERR_INVALID_ARG;
        v[0] = io->a_default_slot.samples[0];
        if (!isfinite(v[0])) return ORPHEUS_ERR_INVALID_ARG;
    }
    if (io->b_default_slot.buffer) {
        if (!io->b_default_slot.samples || io->b_default_slot.buffer->frame_count != 1) return ORPHEUS_ERR_INVALID_ARG;
        v[1] = io->b_default_slot.samples[0];
        if (!isfinite(v[1])) return ORPHEUS_ERR_INVALID_ARG;
    }
    if (io->c_default_slot.buffer) {
        if (!io->c_default_slot.samples || io->c_default_slot.buffer->frame_count != 1) return ORPHEUS_ERR_INVALID_ARG;
        v[2] = io->c_default_slot.samples[0];
        if (!isfinite(v[2])) return ORPHEUS_ERR_INVALID_ARG;
    }
    if (io->operation_slot.buffer) {
        if (!io->operation_slot.samples || io->operation_slot.buffer->frame_count != 1) return ORPHEUS_ERR_INVALID_ARG;
        operation = io->operation_slot.samples[0];
        if (operation < 0 || operation > 11) return ORPHEUS_ERR_INVALID_ARG;
    }
    const OrpheusBuffer* inputs[] = {io->a.buffer, io->b.buffer, io->c.buffer};
    for (unsigned i = 0; i < 3; ++i) {
        if (!inputs[i]) continue;
        if (io->out.buffer) {
            uintptr_t a = (uintptr_t)inputs[i]->data, b = (uintptr_t)io->out.samples;
            if ((a >= b ? a - b : b - a) < sizeof(float)) return ORPHEUS_ERR_INVALID_ARG;
        }
        memcpy(v + i, inputs[i]->data, sizeof(float));
    }
    float result;
    switch (operation) {
        case 0: result = fminf(v[0], v[1]); break;
        case 1: result = fmaxf(v[0], v[1]); break;
        case 2: result = v[0] > v[1] ? 1.0f : 0.0f; break;
        case 3: result = v[0] != v[1] ? 1.0f : 0.0f; break;
        case 4: memcpy(&result, &v[v[0] != 0.0f ? 1 : 2], sizeof(result)); break;
        case 6: result = v[0] + v[1]; break;
        case 7: result = v[0] - v[1]; break;
        case 8: result = v[0] * v[1]; break;
        case 9: result = v[0] / v[1]; break;
        case 10: result = fabsf(v[0]); break;
        case 11: result = log10f(v[0]); break;
        default: memcpy(&result, v, sizeof(result)); break;
    }
    if (io->out.buffer) memcpy(io->out.samples, &result, sizeof(result));
    return orpheus_builtin_scalar_math_emit_out(ctx, &io->out);
}
