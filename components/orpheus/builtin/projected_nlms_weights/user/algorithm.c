#include "component_state.h"
#include "component_api.h"
#include <math.h>
#include <float.h>
#include <limits.h>
#include <stdint.h>
#include <string.h>

static bool dimensions(int32_t references, int32_t speakers, int32_t length, int32_t columns) {
    return references >= 1 && references <= 8 && speakers >= 1 && speakers <= 8 &&
        length >= 1 && length <= 128 && columns == references * length;
}
static void increment(int32_t* value) { if (*value < INT32_MAX) ++*value; }
static float probe(double value) {
    return (float)(value > FLT_MAX ? FLT_MAX : value);
}
static bool overlap(const void* a, size_t bytes_a, const void* b, size_t bytes_b) {
    uintptr_t x = (uintptr_t)a, y = (uintptr_t)b;
    return x >= y ? x - y < bytes_b : y - x < bytes_a;
}
int orpheus_builtin_projected_nlms_weights_validate(const orpheus_builtin_projected_nlms_weights_Parameters* p) {
    return dimensions(p->references, p->speakers, p->length, p->weight_columns)
        ? ORPHEUS_OK : ORPHEUS_ERR_INVALID_ARG;
}
int orpheus_builtin_projected_nlms_weights_reset(orpheus_builtin_projected_nlms_weights_State* s) {
    memset(&s->algorithm, 0, sizeof(s->algorithm));
    s->weight_norm = s->reference_energy = s->gradient_norm = s->effective_mu = 0;
    s->learning_ticks = s->updates = s->limit_hits = 0;
    return ORPHEUS_OK;
}
int orpheus_builtin_projected_nlms_weights_prepare(orpheus_builtin_projected_nlms_weights_State* s, const OrpheusConfig* c) {
    if (!c || c->block_size != 1) return ORPHEUS_ERR_INVALID_ARG;
    return orpheus_builtin_projected_nlms_weights_reset(s);
}
int orpheus_builtin_projected_nlms_weights_algorithm(orpheus_builtin_projected_nlms_weights_State* s,
        orpheus_builtin_projected_nlms_weights_IO* io, const OrpheusProcessContext* ctx) {
    if (!ctx || !ctx->delivery || ctx->delivery->buffer || !dimensions(s->references, s->speakers, s->length, s->weight_columns))
        return ORPHEUS_ERR_INVALID_ARG;
    if (!ctx->frame_count) return ORPHEUS_OK;
    if (ctx->frame_count != 1) return ORPHEUS_ERR_INVALID_ARG;
    const size_t columns = (size_t)s->weight_columns, speakers = (size_t)s->speakers, count = columns * speakers;
    orpheus_builtin_projected_nlms_weights_AlgorithmState* a = &s->algorithm;

    if (ctx->trigger_input == io->read.input_index) {
        if (a->emitted && a->epoch == ctx->epoch && ctx->frame_index <= a->frame_index)
            return ORPHEUS_ERR_PROCESSING;
        if (!io->out.buffer || !io->out.samples ||
            io->out.buffer->channels != (uint32_t)speakers ||
            io->out.buffer->frame_count != (uint32_t)columns ||
            overlap(io->out.samples, count * sizeof(float), s, sizeof(*s)))
            return ORPHEUS_ERR_INVALID_ARG;
        /* A snapshot of the old state. Learning never writes this published buffer. */
        memcpy(io->out.samples, a->weights, count * sizeof(float));
        a->frame_index = ctx->frame_index;
        a->epoch = ctx->epoch;
        a->emitted = true;
        a->learned = false;
        return orpheus_builtin_projected_nlms_weights_emit_out(ctx, &io->out);
    }
    if (ctx->trigger_input != io->learn.input_index)
        return ORPHEUS_ERR_INVALID_ARG;
    if (!a->emitted || a->learned || a->frame_index != ctx->frame_index || a->epoch != ctx->epoch)
        return ORPHEUS_ERR_PROCESSING;
    if (!io->history.buffer || !io->history.samples || !io->error.buffer || !io->error.samples ||
        io->history.buffer->channels != (uint32_t)s->references ||
        io->history.buffer->frame_count != (uint32_t)s->length ||
        io->error.buffer->channels != (uint32_t)speakers || io->error.buffer->frame_count != 1 ||
        overlap(io->history.samples, columns * sizeof(float), s, sizeof(*s)) ||
        overlap(io->error.samples, speakers * sizeof(float), s, sizeof(*s)))
        return ORPHEUS_ERR_INVALID_ARG;
    if (!isfinite(s->step_size) || s->step_size < 0 || s->step_size > 2 ||
        !isfinite(s->retention) || s->retention < 0 || s->retention > 1 ||
        !isfinite(s->epsilon) || s->epsilon <= 0 ||
        !isfinite(s->weight_limit) || s->weight_limit < 0)
        return ORPHEUS_ERR_INVALID_ARG;

    double energy = 0, error_energy = 0;
    for (size_t k = 0; k < columns; ++k) {
        const double x = io->history.samples[k];
        if (!isfinite(x)) return ORPHEUS_ERR_INVALID_ARG;
        energy += x * x;
    }
    for (size_t j = 0; j < speakers; ++j) {
        const double q = io->error.samples[j];
        if (!isfinite(q)) return ORPHEUS_ERR_INVALID_ARG;
        error_energy += q * q;
    }
    const double denom = energy + s->epsilon;
    /* ||q Xg^T||_F = ||q||_2 ||Xg||_2. Diagnostic only, not an extra multiplier. */
    const double norm_gradient = sqrt(error_energy) * sqrt(energy) / denom;
    if (!isfinite(norm_gradient)) return ORPHEUS_ERR_PROCESSING;
    s->reference_energy = probe(energy);
    s->gradient_norm = probe(norm_gradient);
    s->effective_mu = 0;
    increment(&s->learning_ticks);
    a->learned = true;
    /* Freeze includes leakage and limiting; no-reference ticks also freeze. */
    if (!s->learning_enabled || s->step_size == 0 || energy == 0)
        return ORPHEUS_OK;

    const double mu = s->step_size / denom;
    double total_norm_squared = 0;
    for (size_t j = 0; j < speakers; ++j) {
        const double q = io->error.samples[j];
        double speaker_norm_squared = 0;
        for (size_t k = 0; k < columns; ++k) {
            const size_t offset = k * speakers + j;
            const double updated = s->retention * (double)a->weights[offset] - mu * q * io->history.samples[k];
            if (!isfinite(updated)) return ORPHEUS_ERR_PROCESSING;
            a->next[offset] = updated;
            speaker_norm_squared += updated * updated;
        }
        const double norm = sqrt(speaker_norm_squared);
        if (!isfinite(norm)) return ORPHEUS_ERR_PROCESSING;
        /* Per-output Euclidean projection onto a bounded ball. */
        double scale = 1;
        if (norm > s->weight_limit && norm > 0) {
            scale = s->weight_limit / norm;
            increment(&s->limit_hits);
        }
        for (size_t k = 0; k < columns; ++k) {
            const size_t offset = k * speakers + j;
            a->next[offset] *= scale;
            const float rounded = (float)a->next[offset];
            total_norm_squared += (double)rounded * rounded;
        }
    }
    for (size_t offset = 0; offset < count; ++offset)
        a->weights[offset] = (float)a->next[offset];
    s->weight_norm = probe(sqrt(total_norm_squared));
    s->effective_mu = probe(mu);
    increment(&s->updates);
    return ORPHEUS_OK;
}
