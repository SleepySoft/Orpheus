#pragma once
#include "orpheus_abi.h"

/* input_index、drive_port_no、active 由壳填写，算法不得改写。
   count 组仅 [0, <接口名>_count) 有效；零上界数组保留一个无效占位。 */

/* 非音频载荷按 block_size，缺省继承 ctx；不改写 Task 量子。 */

typedef struct orpheus_builtin_scalar_math_InputF32 {
    const OrpheusBuffer* buffer;
    const float* samples;
    uint32_t input_index;
} orpheus_builtin_scalar_math_InputF32;
typedef struct orpheus_builtin_scalar_math_OutputF32 {
    OrpheusBuffer* buffer;
    float* samples;
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_scalar_math_OutputF32;

typedef struct orpheus_builtin_scalar_math_InputI32 {
    const OrpheusBuffer* buffer;
    const int32_t* samples;
    uint32_t input_index;
} orpheus_builtin_scalar_math_InputI32;
typedef struct orpheus_builtin_scalar_math_OutputI32 {
    OrpheusBuffer* buffer;
    int32_t* samples;
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_scalar_math_OutputI32;

typedef struct orpheus_builtin_scalar_math_InputI16 {
    const OrpheusBuffer* buffer;
    const int16_t* samples;
    uint32_t input_index;
} orpheus_builtin_scalar_math_InputI16;
typedef struct orpheus_builtin_scalar_math_OutputI16 {
    OrpheusBuffer* buffer;
    int16_t* samples;
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_scalar_math_OutputI16;

typedef struct orpheus_builtin_scalar_math_InputTrigger {
    const OrpheusDelivery* delivery;
    uint32_t input_index;
} orpheus_builtin_scalar_math_InputTrigger;
typedef struct orpheus_builtin_scalar_math_OutputTrigger {
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_scalar_math_OutputTrigger;

enum {
    ORPHEUS_BUILTIN_SCALAR_MATH_INPUT_A = 0,
    ORPHEUS_BUILTIN_SCALAR_MATH_INPUT_B = 1,
    ORPHEUS_BUILTIN_SCALAR_MATH_INPUT_C = 2,
    ORPHEUS_BUILTIN_SCALAR_MATH_INPUT_TICK = 3,
    ORPHEUS_BUILTIN_SCALAR_MATH_INPUT_OPERATION_SLOT = 4,
    ORPHEUS_BUILTIN_SCALAR_MATH_INPUT_A_DEFAULT_SLOT = 5,
    ORPHEUS_BUILTIN_SCALAR_MATH_INPUT_B_DEFAULT_SLOT = 6,
    ORPHEUS_BUILTIN_SCALAR_MATH_INPUT_C_DEFAULT_SLOT = 7,
};
#define ORPHEUS_BUILTIN_SCALAR_MATH_DRIVE_OUT UINT32_C(1)
typedef struct orpheus_builtin_scalar_math_IO {
    orpheus_builtin_scalar_math_InputF32 a;
    orpheus_builtin_scalar_math_InputF32 b;
    orpheus_builtin_scalar_math_InputF32 c;
    orpheus_builtin_scalar_math_InputTrigger tick;
    orpheus_builtin_scalar_math_OutputF32 out;
    orpheus_builtin_scalar_math_InputI32 operation_slot;
    orpheus_builtin_scalar_math_InputF32 a_default_slot;
    orpheus_builtin_scalar_math_InputF32 b_default_slot;
    orpheus_builtin_scalar_math_InputF32 c_default_slot;
} orpheus_builtin_scalar_math_IO;

static inline int orpheus_builtin_scalar_math_emit_out(const OrpheusProcessContext* ctx,
        const orpheus_builtin_scalar_math_OutputF32* output) {
    if (!ctx || !output || !output->active || output->delivery.buffer != output->buffer
            || output->drive_port_no < UINT32_C(1)
            || output->drive_port_no > UINT32_C(1))
        return ORPHEUS_ERR_INVALID_ARG;
    return orpheus_emit(ctx, output->drive_port_no, &output->delivery);
}
