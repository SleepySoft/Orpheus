#pragma once
#include "orpheus_abi.h"

/* input_index、drive_port_no、active 由壳填写，算法不得改写。
   count 组仅 [0, <接口名>_count) 有效；零上界数组保留一个无效占位。 */

/* 非音频载荷按 block_size，缺省继承 ctx；不改写 Task 量子。 */

typedef struct orpheus_builtin_timer_InputF32 {
    const OrpheusBuffer* buffer;
    const float* samples;
    uint32_t input_index;
} orpheus_builtin_timer_InputF32;
typedef struct orpheus_builtin_timer_OutputF32 {
    OrpheusBuffer* buffer;
    float* samples;
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_timer_OutputF32;

typedef struct orpheus_builtin_timer_InputI32 {
    const OrpheusBuffer* buffer;
    const int32_t* samples;
    uint32_t input_index;
} orpheus_builtin_timer_InputI32;
typedef struct orpheus_builtin_timer_OutputI32 {
    OrpheusBuffer* buffer;
    int32_t* samples;
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_timer_OutputI32;

typedef struct orpheus_builtin_timer_InputI16 {
    const OrpheusBuffer* buffer;
    const int16_t* samples;
    uint32_t input_index;
} orpheus_builtin_timer_InputI16;
typedef struct orpheus_builtin_timer_OutputI16 {
    OrpheusBuffer* buffer;
    int16_t* samples;
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_timer_OutputI16;

typedef struct orpheus_builtin_timer_InputTrigger {
    const OrpheusDelivery* delivery;
    uint32_t input_index;
} orpheus_builtin_timer_InputTrigger;
typedef struct orpheus_builtin_timer_OutputTrigger {
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_timer_OutputTrigger;

enum {
    ORPHEUS_BUILTIN_TIMER_INPUT_TICK = 0,
    ORPHEUS_BUILTIN_TIMER_INPUT_START = 1,
    ORPHEUS_BUILTIN_TIMER_INPUT_RESET = 2,
};
#define ORPHEUS_BUILTIN_TIMER_DRIVE_OUT UINT32_C(1)
#define ORPHEUS_BUILTIN_TIMER_DRIVE_REMAINING UINT32_C(2)
typedef struct orpheus_builtin_timer_IO {
    orpheus_builtin_timer_InputTrigger tick;
    orpheus_builtin_timer_InputTrigger start;
    orpheus_builtin_timer_InputTrigger reset;
    orpheus_builtin_timer_OutputTrigger out;
    orpheus_builtin_timer_OutputI32 remaining;
} orpheus_builtin_timer_IO;

static inline int orpheus_builtin_timer_emit_out(const OrpheusProcessContext* ctx,
        const orpheus_builtin_timer_OutputTrigger* output) {
    if (!ctx || !output || !output->active || output->delivery.buffer != NULL
            || output->drive_port_no < UINT32_C(1)
            || output->drive_port_no > UINT32_C(1))
        return ORPHEUS_ERR_INVALID_ARG;
    return orpheus_emit(ctx, output->drive_port_no, &output->delivery);
}
static inline int orpheus_builtin_timer_emit_remaining(const OrpheusProcessContext* ctx,
        const orpheus_builtin_timer_OutputI32* output) {
    if (!ctx || !output || !output->active || output->delivery.buffer != output->buffer
            || output->drive_port_no < UINT32_C(2)
            || output->drive_port_no > UINT32_C(2))
        return ORPHEUS_ERR_INVALID_ARG;
    return orpheus_emit(ctx, output->drive_port_no, &output->delivery);
}
