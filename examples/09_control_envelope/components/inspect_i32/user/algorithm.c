#include "component_state.h"
#include "component_api.h"

/* 教学观察器只记录当前数组的统计量，实时路径不分配或输出日志。 */
int example_s09_inspect_i32_algorithm(example_s09_inspect_i32_State* s, example_s09_inspect_i32_IO* io, const OrpheusProcessContext* ctx) {
    if (!ctx->frame_count) return ORPHEUS_OK;
    if (!io->in.buffer) return ORPHEUS_ERR_INVALID_ARG;
    size_t count = (size_t)s->channels * s->elements;
    s->first = (float)io->in.samples[0];
    s->last = (float)io->in.samples[count - 1];
    double sum = 0.0;
    for (size_t i = 0; i < count; ++i) sum += io->in.samples[i];
    s->sum = (float)sum;
    s->calls++;
    return ORPHEUS_OK;
}
