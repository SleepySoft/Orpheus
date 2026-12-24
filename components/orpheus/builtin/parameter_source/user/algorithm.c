#include "component_state.h"
#include "component_api.h"

int orpheus_builtin_parameter_source_algorithm(orpheus_builtin_parameter_source_State* state,
    orpheus_builtin_parameter_source_IO* io, const OrpheusProcessContext* ctx) {
    (void)state;
    return orpheus_builtin_parameter_source_emit_next(ctx, &io->next);
}
