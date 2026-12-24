#include "component_state.h"

int orpheus_builtin_square_prepare(orpheus_builtin_square_State* s, const OrpheusConfig* config) {
    (void)s; (void)config;
    return ORPHEUS_OK;
}

int orpheus_builtin_square_reset(orpheus_builtin_square_State* s) {
    /* 无递推历史。reset 不得改变已编译端口的通道签名。 */
    (void)s;
    return ORPHEUS_OK;
}

int orpheus_builtin_square_set_parameter(orpheus_builtin_square_State* s,
        const char* key, const OrpheusValue* value) {
    (void)s; (void)key; (void)value;
    return ORPHEUS_ERR_NOT_FOUND;
}

int orpheus_builtin_square_algorithm(orpheus_builtin_square_State* s,
        orpheus_builtin_square_IO* io, const OrpheusProcessContext* ctx) {
    /* 未填写 valid_frames 的旧调用按本次量子；显式短尾只处理有效前缀。 */
    const uint32_t frames = ctx->valid_frames && ctx->valid_frames < ctx->frame_count
        ? ctx->valid_frames : ctx->frame_count;
    if (!io->in.buffer || !io->out.buffer ||
        io->in.buffer->frame_count < frames) return ORPHEUS_ERR_INVALID_ARG;
    for (size_t i = 0; i < (size_t)frames * s->channels; ++i)
        io->out.samples[i] = io->in.samples[i] * io->in.samples[i];
    io->out.buffer->frame_count = frames;
    return orpheus_builtin_square_emit_out(ctx, &io->out);
}
