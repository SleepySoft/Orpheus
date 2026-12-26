#pragma once
#include "orpheus_abi.h"

/* input_index、drive_port_no、active 由壳填写，算法不得改写。
   count 组仅 [0, <接口名>_count) 有效；零上界数组保留一个无效占位。 */

typedef struct orpheus_builtin_audio_checkpoint_InputF32 {
    const OrpheusBuffer* buffer;
    const float* samples;
    uint32_t input_index;
} orpheus_builtin_audio_checkpoint_InputF32;
typedef struct orpheus_builtin_audio_checkpoint_OutputF32 {
    OrpheusBuffer* buffer;
    float* samples;
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_audio_checkpoint_OutputF32;

typedef struct orpheus_builtin_audio_checkpoint_InputI32 {
    const OrpheusBuffer* buffer;
    const int32_t* samples;
    uint32_t input_index;
} orpheus_builtin_audio_checkpoint_InputI32;
typedef struct orpheus_builtin_audio_checkpoint_OutputI32 {
    OrpheusBuffer* buffer;
    int32_t* samples;
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_audio_checkpoint_OutputI32;

typedef struct orpheus_builtin_audio_checkpoint_InputI16 {
    const OrpheusBuffer* buffer;
    const int16_t* samples;
    uint32_t input_index;
} orpheus_builtin_audio_checkpoint_InputI16;
typedef struct orpheus_builtin_audio_checkpoint_OutputI16 {
    OrpheusBuffer* buffer;
    int16_t* samples;
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_audio_checkpoint_OutputI16;

typedef struct orpheus_builtin_audio_checkpoint_InputTrigger {
    const OrpheusDelivery* delivery;
    uint32_t input_index;
} orpheus_builtin_audio_checkpoint_InputTrigger;
typedef struct orpheus_builtin_audio_checkpoint_OutputTrigger {
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_audio_checkpoint_OutputTrigger;

enum {
    ORPHEUS_BUILTIN_AUDIO_CHECKPOINT_INPUT_IN = 0,
    ORPHEUS_BUILTIN_AUDIO_CHECKPOINT_INPUT_TICK = 1,
};
#define ORPHEUS_BUILTIN_AUDIO_CHECKPOINT_DRIVE_STORED UINT32_C(1)
#define ORPHEUS_BUILTIN_AUDIO_CHECKPOINT_DRIVE_READY UINT32_C(2)
typedef struct orpheus_builtin_audio_checkpoint_IO {
    orpheus_builtin_audio_checkpoint_InputF32 in;
    orpheus_builtin_audio_checkpoint_InputTrigger tick;
    orpheus_builtin_audio_checkpoint_OutputF32 stored;
    orpheus_builtin_audio_checkpoint_OutputTrigger ready;
} orpheus_builtin_audio_checkpoint_IO;

static inline int orpheus_builtin_audio_checkpoint_emit_stored(const OrpheusProcessContext* ctx,
        const orpheus_builtin_audio_checkpoint_OutputF32* output) {
    if (!ctx || !output || !output->active || output->delivery.buffer != output->buffer
            || output->drive_port_no < UINT32_C(1)
            || output->drive_port_no > UINT32_C(1))
        return ORPHEUS_ERR_INVALID_ARG;
    return orpheus_emit(ctx, output->drive_port_no, &output->delivery);
}
static inline int orpheus_builtin_audio_checkpoint_emit_ready(const OrpheusProcessContext* ctx,
        const orpheus_builtin_audio_checkpoint_OutputTrigger* output) {
    if (!ctx || !output || !output->active || output->delivery.buffer != NULL
            || output->drive_port_no < UINT32_C(2)
            || output->drive_port_no > UINT32_C(2))
        return ORPHEUS_ERR_INVALID_ARG;
    return orpheus_emit(ctx, output->drive_port_no, &output->delivery);
}
