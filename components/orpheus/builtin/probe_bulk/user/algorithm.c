#include "component_state.h"
#include "component_api.h"
#include <string.h>
int orpheus_builtin_probe_bulk_validate(const orpheus_builtin_probe_bulk_Parameters* p) {
    return (p->channels > 0 && p->elements > 0 && (size_t)p->channels*p->elements <= 1024u) ? ORPHEUS_OK : ORPHEUS_ERR_INVALID_ARG;
}
int orpheus_builtin_probe_bulk_reset(orpheus_builtin_probe_bulk_State* s) {
    memset(s->values, 0, sizeof(s->values));
    return ORPHEUS_OK;
}
int orpheus_builtin_probe_bulk_prepare(orpheus_builtin_probe_bulk_State* s,const OrpheusConfig* config) {
    (void)config;
    return orpheus_builtin_probe_bulk_reset(s);
}
int orpheus_builtin_probe_bulk_algorithm(orpheus_builtin_probe_bulk_State* s, orpheus_builtin_probe_bulk_IO* io,const OrpheusProcessContext* ctx) {
    (void)ctx;
    if (!io->in.samples || io->in.buffer->channels != (uint32_t)s->channels ||
        io->in.buffer->frame_count != (uint32_t)s->elements) return ORPHEUS_ERR_INVALID_ARG;
    memcpy(s->values,io->in.samples,(size_t)s->channels*s->elements*sizeof(float));
    return ORPHEUS_OK;
}
