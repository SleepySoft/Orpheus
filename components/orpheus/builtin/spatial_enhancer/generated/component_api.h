#pragma once
#include "orpheus_abi.h"

/* input_index、drive_port_no、active 由壳填写，算法不得改写。
   count 组仅 [0, <接口名>_count) 有效；零上界数组保留一个无效占位。 */

/* 非音频载荷按 block_size，缺省继承 ctx；不改写 Task 量子。 */

typedef struct orpheus_builtin_spatial_enhancer_InputF32 {
    const OrpheusBuffer* buffer;
    const float* samples;
    uint32_t input_index;
} orpheus_builtin_spatial_enhancer_InputF32;
typedef struct orpheus_builtin_spatial_enhancer_OutputF32 {
    OrpheusBuffer* buffer;
    float* samples;
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_spatial_enhancer_OutputF32;

typedef struct orpheus_builtin_spatial_enhancer_InputI32 {
    const OrpheusBuffer* buffer;
    const int32_t* samples;
    uint32_t input_index;
} orpheus_builtin_spatial_enhancer_InputI32;
typedef struct orpheus_builtin_spatial_enhancer_OutputI32 {
    OrpheusBuffer* buffer;
    int32_t* samples;
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_spatial_enhancer_OutputI32;

typedef struct orpheus_builtin_spatial_enhancer_InputI16 {
    const OrpheusBuffer* buffer;
    const int16_t* samples;
    uint32_t input_index;
} orpheus_builtin_spatial_enhancer_InputI16;
typedef struct orpheus_builtin_spatial_enhancer_OutputI16 {
    OrpheusBuffer* buffer;
    int16_t* samples;
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_spatial_enhancer_OutputI16;

enum {
    ORPHEUS_BUILTIN_SPATIAL_ENHANCER_INPUT_IN = 0,
    ORPHEUS_BUILTIN_SPATIAL_ENHANCER_INPUT_WIDTH_SLOT = 1,
    ORPHEUS_BUILTIN_SPATIAL_ENHANCER_INPUT_AIR_SLOT = 2,
    ORPHEUS_BUILTIN_SPATIAL_ENHANCER_INPUT_MONO_MIX_SLOT = 3,
};
#define ORPHEUS_BUILTIN_SPATIAL_ENHANCER_DRIVE_OUT UINT32_C(1)
typedef struct orpheus_builtin_spatial_enhancer_IO {
    orpheus_builtin_spatial_enhancer_InputF32 in;
    orpheus_builtin_spatial_enhancer_OutputF32 out;
    orpheus_builtin_spatial_enhancer_InputF32 width_slot;
    orpheus_builtin_spatial_enhancer_InputF32 air_slot;
    orpheus_builtin_spatial_enhancer_InputF32 mono_mix_slot;
} orpheus_builtin_spatial_enhancer_IO;

static inline int orpheus_builtin_spatial_enhancer_emit_out(const OrpheusProcessContext* ctx,
        const orpheus_builtin_spatial_enhancer_OutputF32* output) {
    if (!ctx || !output || !output->active || output->delivery.buffer != output->buffer
            || output->drive_port_no < UINT32_C(1)
            || output->drive_port_no > UINT32_C(1))
        return ORPHEUS_ERR_INVALID_ARG;
    return orpheus_emit(ctx, output->drive_port_no, &output->delivery);
}
