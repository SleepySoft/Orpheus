#include "component_state.h"
#include "component_api.h"
#include <math.h>
#include <string.h>

int orpheus_builtin_scalar_source_set_parameter(orpheus_builtin_scalar_source_State* s,
                                                const char* key, const OrpheusValue* value) {
    (void)s;
    if (strcmp(key, "value") != 0) return ORPHEUS_ERR_UNSUPPORTED;
    return value->type == ORPHEUS_VALUE_FLOAT && isfinite(value->value.f32)
        ? ORPHEUS_OK : ORPHEUS_ERR_INVALID_ARG;
}

int orpheus_builtin_scalar_source_algorithm(orpheus_builtin_scalar_source_State* s,
                                          orpheus_builtin_scalar_source_IO* io,
                                          const OrpheusProcessContext* ctx) {
    if (!isfinite(s->value)) return ORPHEUS_ERR_INVALID_ARG;
    if (io->out.buffer) {
        if (!io->out.samples || io->out.buffer->channels != 1 ||
            io->out.buffer->frame_count != 1) return ORPHEUS_ERR_INVALID_ARG;
        io->out.samples[0] = s->value;
    }
    return orpheus_builtin_scalar_source_emit_out(ctx, &io->out);
}
