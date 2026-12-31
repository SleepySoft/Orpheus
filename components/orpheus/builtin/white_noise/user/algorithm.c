#include "component_state.h"
#include "component_api.h"
#include <math.h>
#include <string.h>

#define PCG_MULT UINT64_C(6364136223846793005)

/* PCG XSH-RR 64/32. Unsigned overflow is defined modulo 2^64. */
static uint32_t next_u32(uint64_t* state, uint64_t increment) {
    const uint64_t old = *state;
    *state = old * PCG_MULT + increment;
    const uint32_t x = (uint32_t)(((old >> 18u) ^ old) >> 27u);
    const uint32_t r = (uint32_t)(old >> 59u);
    return (x >> r) | (x << ((32u - r) & 31u));
}

static int valid(const orpheus_builtin_white_noise_State* s) {
    return s->channels >= 1 && s->channels <= ORPHEUS_WHITE_NOISE_MAX_CHANNELS &&
           s->seed >= 1 && isfinite(s->amplitude) && s->amplitude >= 0.0f &&
           s->amplitude <= 1.0f;
}

int orpheus_builtin_white_noise_reset(orpheus_builtin_white_noise_State* s) {
    if (!valid(s)) return ORPHEUS_ERR_INVALID_ARG;
    memset(&s->algorithm, 0, sizeof(s->algorithm));
    /* Distinct (seed, channel) pairs select distinct odd LCG increments.
       Seed widths ensure no stream-number collisions for channels 0..31. */
    for (int c = 0; c < s->channels; ++c) {
        const uint64_t stream = (uint64_t)(uint32_t)s->seed * 32u + (uint32_t)c;
        uint64_t* state = &s->algorithm.state[c];
        uint64_t inc = (stream << 1u) | 1u;
        s->algorithm.increment[c] = inc;
        (void)next_u32(state, inc);
        *state += (uint64_t)(uint32_t)s->seed;
        (void)next_u32(state, inc);
    }
    return ORPHEUS_OK;
}

int orpheus_builtin_white_noise_prepare(orpheus_builtin_white_noise_State* s,
                                      const OrpheusConfig* config) {
    (void)config;
    return orpheus_builtin_white_noise_reset(s);
}

int orpheus_builtin_white_noise_set_parameter(orpheus_builtin_white_noise_State* s,
                                             const char* key, const OrpheusValue* value) {
    (void)s;
    if (strcmp(key, "amplitude") != 0) return ORPHEUS_ERR_UNSUPPORTED;
    return value->type == ORPHEUS_VALUE_FLOAT && isfinite(value->value.f32) &&
           value->value.f32 >= 0.0f && value->value.f32 <= 1.0f
        ? ORPHEUS_OK : ORPHEUS_ERR_INVALID_ARG;
}

int orpheus_builtin_white_noise_algorithm(orpheus_builtin_white_noise_State* s,
                                        orpheus_builtin_white_noise_IO* io,
                                        const OrpheusProcessContext* ctx) {
    if (!valid(s) || !io->out.buffer ||
        io->out.buffer->channels != (uint32_t)s->channels ||
        ctx->frame_count > io->out.buffer->frame_capacity ||
        (ctx->frame_count && !io->out.samples)) return ORPHEUS_ERR_INVALID_ARG;
    const uint32_t channels = (uint32_t)s->channels;
    for (uint32_t f = 0; f < ctx->frame_count; ++f) {
        for (uint32_t c = 0; c < channels; ++c) {
            uint32_t u = next_u32(&s->algorithm.state[c], s->algorithm.increment[c]) >> 8;
            /* Midpoint grid: 24 bits, symmetric open (-1,1), exact zero mean. */
            float noise = (float)(((double)u + 0.5) * (1.0 / 8388608.0) - 1.0);
            io->out.samples[(size_t)f * channels + c] =
                s->amplitude == 0.0f ? 0.0f : s->amplitude * noise;
        }
    }
    io->out.buffer->frame_count = ctx->frame_count;
    return orpheus_builtin_white_noise_emit_out(ctx, &io->out);
}
