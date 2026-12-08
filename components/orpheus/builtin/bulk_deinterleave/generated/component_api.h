#pragma once
#include "orpheus_abi.h"

/* input_index、drive_port_no、active 由壳填写，算法不得改写。
   count 组仅 [0, <接口名>_count) 有效；零上界数组保留一个无效占位。 */

/* 非音频载荷按 block_size，缺省继承 ctx；不改写 Task 量子。 */

typedef struct orpheus_builtin_bulk_deinterleave_InputF32 {
    const OrpheusBuffer* buffer;
    const float* samples;
    uint32_t input_index;
} orpheus_builtin_bulk_deinterleave_InputF32;
typedef struct orpheus_builtin_bulk_deinterleave_OutputF32 {
    OrpheusBuffer* buffer;
    float* samples;
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_bulk_deinterleave_OutputF32;

typedef struct orpheus_builtin_bulk_deinterleave_InputI32 {
    const OrpheusBuffer* buffer;
    const int32_t* samples;
    uint32_t input_index;
} orpheus_builtin_bulk_deinterleave_InputI32;
typedef struct orpheus_builtin_bulk_deinterleave_OutputI32 {
    OrpheusBuffer* buffer;
    int32_t* samples;
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_bulk_deinterleave_OutputI32;

typedef struct orpheus_builtin_bulk_deinterleave_InputI16 {
    const OrpheusBuffer* buffer;
    const int16_t* samples;
    uint32_t input_index;
} orpheus_builtin_bulk_deinterleave_InputI16;
typedef struct orpheus_builtin_bulk_deinterleave_OutputI16 {
    OrpheusBuffer* buffer;
    int16_t* samples;
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_bulk_deinterleave_OutputI16;

typedef struct orpheus_builtin_bulk_deinterleave_InputTrigger {
    const OrpheusDelivery* delivery;
    uint32_t input_index;
} orpheus_builtin_bulk_deinterleave_InputTrigger;
typedef struct orpheus_builtin_bulk_deinterleave_OutputTrigger {
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_bulk_deinterleave_OutputTrigger;

#define ORPHEUS_BUILTIN_BULK_DEINTERLEAVE_DRIVE_OUT_BASE UINT32_C(1)
typedef struct orpheus_builtin_bulk_deinterleave_IO {
    orpheus_builtin_bulk_deinterleave_InputF32 in;
    orpheus_builtin_bulk_deinterleave_InputTrigger tick;
    orpheus_builtin_bulk_deinterleave_OutputF32 out[128];
    uint32_t out_count;
} orpheus_builtin_bulk_deinterleave_IO;

static inline int orpheus_builtin_bulk_deinterleave_emit_out(const OrpheusProcessContext* ctx,
        const orpheus_builtin_bulk_deinterleave_OutputF32* output) {
    if (!ctx || !output || !output->active || output->delivery.buffer != output->buffer
            || output->drive_port_no < UINT32_C(1)
            || output->drive_port_no > UINT32_C(128))
        return ORPHEUS_ERR_INVALID_ARG;
    return orpheus_emit(ctx, output->drive_port_no, &output->delivery);
}
