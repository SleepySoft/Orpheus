#include "component_state.h"
#include "component_api.h"
#include <string.h>

int orpheus_builtin_changed_reset(orpheus_builtin_changed_State* s) {
    s->algorithm.prev_bits = 0;
    s->algorithm.initialized = 0;
    return ORPHEUS_OK;
}

int orpheus_builtin_changed_algorithm(orpheus_builtin_changed_State* s,
    orpheus_builtin_changed_IO* io, const OrpheusProcessContext* ctx) {
    if (!io->in.buffer || !io->in.samples || io->in.buffer->frame_count != 1)
        return ORPHEUS_ERR_INVALID_ARG;
    uint32_t bits;
    memcpy(&bits, &io->in.samples[0], sizeof(bits));  /* 按位比较：值与 NaN 载荷变化均可见 */
    int fire = s->algorithm.initialized && bits != s->algorithm.prev_bits;
    s->algorithm.prev_bits = bits;
    s->algorithm.initialized = 1;
    return fire ? orpheus_builtin_changed_emit_out(ctx, &io->out) : ORPHEUS_OK;
}
