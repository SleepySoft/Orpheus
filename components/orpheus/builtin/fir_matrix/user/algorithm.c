#include "component_state.h"
#include "component_api.h"
#include <ctype.h>
#include <errno.h>
#include <float.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

static bool valid_dimensions(int32_t inputs, int32_t outputs, int32_t taps) {
    return inputs >= 1 && inputs <= 8 && outputs >= 1 && outputs <= 8 && taps >= 1 && taps <= 256;
}

/* 严格解析矩阵：维数须相符；空串表示矩形对角单位冲激。 */
static int parse_coefficients(const char* text, uint32_t inputs, uint32_t outputs,
                              uint32_t taps, float* dst) {
    while (isspace((unsigned char)*text)) ++text;
    uint32_t count = inputs * outputs * taps;
    if (!*text) {
        if (dst) {
            memset(dst, 0, (size_t)count * sizeof(float));
            for (uint32_t i = 0; i < inputs && i < outputs; ++i)
                dst[(i * inputs + i) * taps] = 1.0f;
        }
        return ORPHEUS_OK;
    }
    for (uint32_t k = 0; k < count; ++k) {
        char* end;
        errno = 0;
        double v = strtod(text, &end);
        if (end == text || errno == ERANGE || !isfinite(v) || fabs(v) > FLT_MAX)
            return ORPHEUS_ERR_INVALID_ARG;
        if (dst) dst[k] = (float)v;
        while (isspace((unsigned char)*end)) ++end;
        if (k + 1 == count) return *end ? ORPHEUS_ERR_INVALID_ARG : ORPHEUS_OK;
        if (*end != ',') return ORPHEUS_ERR_INVALID_ARG;
        text = end + 1;
    }
    return ORPHEUS_ERR_INVALID_ARG;
}

int orpheus_builtin_fir_matrix_validate(const orpheus_builtin_fir_matrix_Parameters* p) {
    if (!valid_dimensions(p->inputs, p->outputs, p->taps)) return ORPHEUS_ERR_INVALID_ARG;
    return parse_coefficients(p->coefficients, p->inputs, p->outputs, p->taps, NULL);
}

/* Reset 只清历史；不恢复系数，以保留运行时调音。 */
int orpheus_builtin_fir_matrix_reset(orpheus_builtin_fir_matrix_State* s) {
    memset(s->algorithm.history, 0, sizeof(s->algorithm.history));
    s->algorithm.write_pos = 0;
    return ORPHEUS_OK;
}

int orpheus_builtin_fir_matrix_prepare(orpheus_builtin_fir_matrix_State* s, const OrpheusConfig* config) {
    (void)config;
    if (!valid_dimensions(s->inputs, s->outputs, s->taps)) return ORPHEUS_ERR_INVALID_ARG;
    int rc = parse_coefficients(s->coefficients, s->inputs, s->outputs, s->taps, s->algorithm.coefficients);
    return rc ? rc : orpheus_builtin_fir_matrix_reset(s);
}

static bool overlap(const void* a, size_t na, const void* b, size_t nb) {
    uintptr_t x=(uintptr_t)a, y=(uintptr_t)b;
    return x >= y ? x-y < nb : y-x < na;
}

int orpheus_builtin_fir_matrix_algorithm(orpheus_builtin_fir_matrix_State* s,
                                        orpheus_builtin_fir_matrix_IO* io,
                                        const OrpheusProcessContext* ctx) {
    const uint32_t n = ctx->frame_count;
    if (!n) return ORPHEUS_OK;
    const uint32_t inputs = (uint32_t)s->inputs, outputs = (uint32_t)s->outputs, taps = (uint32_t)s->taps;
    if (ctx->trigger_input != io->run.input_index || !valid_dimensions(s->inputs, s->outputs, s->taps)
        || !io->in.buffer || !io->out.buffer || !io->in.samples || !io->out.samples || !s->tune.coefficients
        || io->in.buffer->channels != inputs || io->out.buffer->channels != outputs
        || io->in.buffer->frame_count < n || io->out.buffer->frame_capacity < n)
        return ORPHEUS_ERR_INVALID_ARG;
    size_t in_bytes = (size_t)n * inputs * sizeof(float);
    size_t out_bytes = (size_t)n * outputs * sizeof(float);
    size_t coeff_bytes = (size_t)inputs * outputs * taps * sizeof(float);
    if (overlap(io->in.samples, in_bytes, io->out.samples, out_bytes)
        || overlap(io->out.samples, out_bytes, s, sizeof(*s))
        || overlap(io->out.samples, out_bytes, s->tune.coefficients, coeff_bytes))
        return ORPHEUS_ERR_INVALID_ARG;
    for (uint32_t f = 0; f < n; ++f) {
        uint32_t pos = s->algorithm.write_pos;
        for (uint32_t i = 0; i < inputs; ++i)
            s->algorithm.history[i*taps + pos] = io->in.samples[(size_t)f*inputs+i];
        for (uint32_t o = 0; o < outputs; ++o) {
            double sum = 0;
            for (uint32_t i = 0; i < inputs; ++i) {
                const float* coeff = s->tune.coefficients + (o*inputs+i)*taps;
                const float* hist = s->algorithm.history + i*taps;
                uint32_t p = pos;
                for (uint32_t l = 0; l < taps; ++l) {
                    sum += (double)coeff[l] * hist[p];
                    p = p ? p-1 : taps-1;
                }
            }
            io->out.samples[(size_t)f*outputs+o] = (float)sum;
        }
        s->algorithm.write_pos = pos+1 == taps ? 0 : pos+1;
    }
    io->out.buffer->frame_count = n;
    return orpheus_builtin_fir_matrix_emit_out(ctx, &io->out);
}
