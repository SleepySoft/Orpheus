#pragma once
#include "orpheus_abi.h"

/* input_index、drive_port_no、active 由壳填写，算法不得改写。
   count 组仅 [0, <接口名>_count) 有效；零上界数组保留一个无效占位。 */

/* 非音频载荷按 block_size，缺省继承 ctx；不改写 Task 量子。 */

typedef struct orpheus_builtin_dual_trapezoid_smooth_InputF32 {
    const OrpheusBuffer* buffer;
    const float* samples;
    uint32_t input_index;
} orpheus_builtin_dual_trapezoid_smooth_InputF32;
typedef struct orpheus_builtin_dual_trapezoid_smooth_OutputF32 {
    OrpheusBuffer* buffer;
    float* samples;
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_dual_trapezoid_smooth_OutputF32;

typedef struct orpheus_builtin_dual_trapezoid_smooth_InputI32 {
    const OrpheusBuffer* buffer;
    const int32_t* samples;
    uint32_t input_index;
} orpheus_builtin_dual_trapezoid_smooth_InputI32;
typedef struct orpheus_builtin_dual_trapezoid_smooth_OutputI32 {
    OrpheusBuffer* buffer;
    int32_t* samples;
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_dual_trapezoid_smooth_OutputI32;

typedef struct orpheus_builtin_dual_trapezoid_smooth_InputI16 {
    const OrpheusBuffer* buffer;
    const int16_t* samples;
    uint32_t input_index;
} orpheus_builtin_dual_trapezoid_smooth_InputI16;
typedef struct orpheus_builtin_dual_trapezoid_smooth_OutputI16 {
    OrpheusBuffer* buffer;
    int16_t* samples;
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_dual_trapezoid_smooth_OutputI16;

typedef struct orpheus_builtin_dual_trapezoid_smooth_InputTrigger {
    const OrpheusDelivery* delivery;
    uint32_t input_index;
} orpheus_builtin_dual_trapezoid_smooth_InputTrigger;
typedef struct orpheus_builtin_dual_trapezoid_smooth_OutputTrigger {
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_dual_trapezoid_smooth_OutputTrigger;

enum {
    ORPHEUS_BUILTIN_DUAL_TRAPEZOID_SMOOTH_INPUT_IN = 0,
    ORPHEUS_BUILTIN_DUAL_TRAPEZOID_SMOOTH_INPUT_TICK = 1,
    ORPHEUS_BUILTIN_DUAL_TRAPEZOID_SMOOTH_INPUT_FAST_ALPHA_SLOT = 2,
    ORPHEUS_BUILTIN_DUAL_TRAPEZOID_SMOOTH_INPUT_SLOW_ALPHA_SLOT = 3,
    ORPHEUS_BUILTIN_DUAL_TRAPEZOID_SMOOTH_INPUT_INITIAL_SLOT = 4,
};
#define ORPHEUS_BUILTIN_DUAL_TRAPEZOID_SMOOTH_DRIVE_FAST UINT32_C(1)
#define ORPHEUS_BUILTIN_DUAL_TRAPEZOID_SMOOTH_DRIVE_SLOW UINT32_C(2)
typedef struct orpheus_builtin_dual_trapezoid_smooth_IO {
    orpheus_builtin_dual_trapezoid_smooth_InputF32 in;
    orpheus_builtin_dual_trapezoid_smooth_InputTrigger tick;
    orpheus_builtin_dual_trapezoid_smooth_OutputF32 fast;
    orpheus_builtin_dual_trapezoid_smooth_OutputF32 slow;
    orpheus_builtin_dual_trapezoid_smooth_InputF32 fast_alpha_slot;
    orpheus_builtin_dual_trapezoid_smooth_InputF32 slow_alpha_slot;
    orpheus_builtin_dual_trapezoid_smooth_InputF32 initial_slot;
} orpheus_builtin_dual_trapezoid_smooth_IO;

static inline int orpheus_builtin_dual_trapezoid_smooth_emit_fast(const OrpheusProcessContext* ctx,
        const orpheus_builtin_dual_trapezoid_smooth_OutputF32* output) {
    if (!ctx || !output || !output->active || output->delivery.buffer != output->buffer
            || output->drive_port_no < UINT32_C(1)
            || output->drive_port_no > UINT32_C(1))
        return ORPHEUS_ERR_INVALID_ARG;
    return orpheus_emit(ctx, output->drive_port_no, &output->delivery);
}
static inline int orpheus_builtin_dual_trapezoid_smooth_emit_slow(const OrpheusProcessContext* ctx,
        const orpheus_builtin_dual_trapezoid_smooth_OutputF32* output) {
    if (!ctx || !output || !output->active || output->delivery.buffer != output->buffer
            || output->drive_port_no < UINT32_C(2)
            || output->drive_port_no > UINT32_C(2))
        return ORPHEUS_ERR_INVALID_ARG;
    return orpheus_emit(ctx, output->drive_port_no, &output->delivery);
}
