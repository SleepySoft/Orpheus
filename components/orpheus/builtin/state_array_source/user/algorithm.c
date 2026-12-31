#include "component_state.h"
#include "component_api.h"
#include <ctype.h>
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

static bool valid_shape(int32_t channels, int32_t elements) {
    return channels > 0 && channels <= 128 && elements > 0 && elements <= 1024 &&
        (size_t)channels * elements <= 1024;
}
static int parse_exact(const char* text, size_t count, float* values) {
    for (size_t i = 0; i < count; ++i) {
        while (isspace((unsigned char)*text)) ++text;
        char* end;
        const float value = strtof(text, &end);
        if (end == text || !isfinite(value))
            return ORPHEUS_ERR_INVALID_ARG;
        if (values) values[i] = value;
        while (isspace((unsigned char)*end)) ++end;
        if (i + 1 < count ? *end != ',' : *end != '\0') return ORPHEUS_ERR_INVALID_ARG;
        text = i + 1 < count ? end + 1 : end;
    }
    return ORPHEUS_OK;
}
int orpheus_builtin_state_array_source_validate(const orpheus_builtin_state_array_source_Parameters* p) {
    if (!valid_shape(p->channels, p->elements)) return ORPHEUS_ERR_INVALID_ARG;
    return parse_exact(p->initial_values, (size_t)p->channels * p->elements, NULL);
}
int orpheus_builtin_state_array_source_reset(orpheus_builtin_state_array_source_State* s) {
    return parse_exact(s->initial_values, (size_t)s->channels * s->elements, s->algorithm.values);
}
int orpheus_builtin_state_array_source_prepare(orpheus_builtin_state_array_source_State* s, const OrpheusConfig* c) {
    (void)c;
    return orpheus_builtin_state_array_source_reset(s);
}
int orpheus_builtin_state_array_source_algorithm(orpheus_builtin_state_array_source_State* s,
        orpheus_builtin_state_array_source_IO* io, const OrpheusProcessContext* ctx) {
    if (!ctx || !ctx->delivery || ctx->delivery->buffer || ctx->trigger_input != io->tick.input_index ||
        !valid_shape(s->channels, s->elements)) return ORPHEUS_ERR_INVALID_ARG;
    if (!ctx->frame_count) return ORPHEUS_OK;
    const size_t count = (size_t)s->channels * s->elements;
    for (size_t i = 0; i < count; ++i)
        if (!isfinite(s->algorithm.values[i])) return ORPHEUS_ERR_INVALID_ARG;
    if (!io->out.buffer) return orpheus_builtin_state_array_source_emit_out(ctx, &io->out);
    if (!io->out.samples || io->out.buffer->channels != (uint32_t)s->channels ||
        io->out.buffer->frame_count != (uint32_t)s->elements) return ORPHEUS_ERR_INVALID_ARG;
    const uintptr_t a = (uintptr_t)io->out.samples, b = (uintptr_t)s;
    if (a >= b ? a - b < sizeof(*s) : b - a < count * sizeof(float)) return ORPHEUS_ERR_INVALID_ARG;
    memcpy(io->out.samples, s->algorithm.values, count * sizeof(float));
    return orpheus_builtin_state_array_source_emit_out(ctx, &io->out);
}
