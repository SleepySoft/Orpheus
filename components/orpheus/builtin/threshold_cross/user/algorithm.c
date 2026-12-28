#include "component_state.h"
#include "component_api.h"
#include <math.h>

int orpheus_builtin_threshold_cross_validate(const orpheus_builtin_threshold_cross_Parameters* p) {
    return isfinite(p->threshold) && isfinite(p->hysteresis) && p->hysteresis >= 0.0f
        && p->mode >= 0 && p->mode <= 2 ? ORPHEUS_OK : ORPHEUS_ERR_INVALID_ARG;
}

int orpheus_builtin_threshold_cross_reset(orpheus_builtin_threshold_cross_State* s) {
    s->algorithm.level = 0;
    s->algorithm.initialized = 0;
    return ORPHEUS_OK;
}

int orpheus_builtin_threshold_cross_algorithm(orpheus_builtin_threshold_cross_State* s,
    orpheus_builtin_threshold_cross_IO* io, const OrpheusProcessContext* ctx) {
    if (!io->in.buffer || !io->in.samples || io->in.buffer->frame_count != 1)
        return ORPHEUS_ERR_INVALID_ARG;
    const float v = io->in.samples[0];
    if (!isfinite(v)) return ORPHEUS_ERR_INVALID_ARG;
    const float lo = (*s->tune.threshold) - (*s->tune.hysteresis);
    if (lo > (*s->tune.threshold)) return ORPHEUS_ERR_INVALID_ARG;  /* hysteresis 使区间反转 */
    int level = s->algorithm.level, rose = 0, fell = 0;
    if (!s->algorithm.initialized) {
        level = v >= (*s->tune.threshold) ? 1 : (v < lo ? 0 : 0);
        s->algorithm.initialized = 1;
    } else if (!level && v >= (*s->tune.threshold)) {
        level = 1; rose = 1;
    } else if (level && v < lo) {
        level = 0; fell = 1;
    }
    s->algorithm.level = level;
    int fire = (s->mode == 2 && (rose || fell)) || (s->mode == 0 && rose) || (s->mode == 1 && fell);
    if (io->level.buffer) {
        if (!io->level.samples) return ORPHEUS_ERR_INVALID_ARG;
        io->level.samples[0] = level;
    }
    int rc = orpheus_builtin_threshold_cross_emit_level(ctx, &io->level);
    if (rc) return rc;
    return fire ? orpheus_builtin_threshold_cross_emit_out(ctx, &io->out) : ORPHEUS_OK;
}
