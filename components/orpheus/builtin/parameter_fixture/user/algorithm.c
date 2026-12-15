#include "component_state.h"
#include "component_api.h"

int orpheus_builtin_parameter_fixture_algorithm(orpheus_builtin_parameter_fixture_State* state,
    orpheus_builtin_parameter_fixture_IO* io, const OrpheusProcessContext* ctx) {
    (void)state;
    return orpheus_builtin_parameter_fixture_emit_next(ctx, &io->next);
}
