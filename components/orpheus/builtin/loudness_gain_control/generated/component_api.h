#pragma once
#include "orpheus_abi.h"

/* input_index、drive_port_no、active 由壳填写，算法不得改写。
   count 组仅 [0, <接口名>_count) 有效；零上界数组保留一个无效占位。 */

/* 非音频载荷按 block_size，缺省继承 ctx；不改写 Task 量子。 */

typedef struct orpheus_builtin_loudness_gain_control_InputF32 {
    const OrpheusBuffer* buffer;
    const float* samples;
    uint32_t input_index;
} orpheus_builtin_loudness_gain_control_InputF32;
typedef struct orpheus_builtin_loudness_gain_control_OutputF32 {
    OrpheusBuffer* buffer;
    float* samples;
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_loudness_gain_control_OutputF32;

typedef struct orpheus_builtin_loudness_gain_control_InputI32 {
    const OrpheusBuffer* buffer;
    const int32_t* samples;
    uint32_t input_index;
} orpheus_builtin_loudness_gain_control_InputI32;
typedef struct orpheus_builtin_loudness_gain_control_OutputI32 {
    OrpheusBuffer* buffer;
    int32_t* samples;
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_loudness_gain_control_OutputI32;

typedef struct orpheus_builtin_loudness_gain_control_InputI16 {
    const OrpheusBuffer* buffer;
    const int16_t* samples;
    uint32_t input_index;
} orpheus_builtin_loudness_gain_control_InputI16;
typedef struct orpheus_builtin_loudness_gain_control_OutputI16 {
    OrpheusBuffer* buffer;
    int16_t* samples;
    OrpheusDelivery delivery;
    uint32_t drive_port_no;
    bool active;
} orpheus_builtin_loudness_gain_control_OutputI16;

enum {
    ORPHEUS_BUILTIN_LOUDNESS_GAIN_CONTROL_INPUT_IN = 0,
    ORPHEUS_BUILTIN_LOUDNESS_GAIN_CONTROL_INPUT_LEVEL_SLOT = 1,
    ORPHEUS_BUILTIN_LOUDNESS_GAIN_CONTROL_INPUT_TARGET_DB_SLOT = 2,
    ORPHEUS_BUILTIN_LOUDNESS_GAIN_CONTROL_INPUT_MIN_GAIN_DB_SLOT = 3,
    ORPHEUS_BUILTIN_LOUDNESS_GAIN_CONTROL_INPUT_MAX_GAIN_DB_SLOT = 4,
    ORPHEUS_BUILTIN_LOUDNESS_GAIN_CONTROL_INPUT_GATE_DB_SLOT = 5,
    ORPHEUS_BUILTIN_LOUDNESS_GAIN_CONTROL_INPUT_DETECTOR_ATTACK_MS_SLOT = 6,
    ORPHEUS_BUILTIN_LOUDNESS_GAIN_CONTROL_INPUT_DETECTOR_RELEASE_MS_SLOT = 7,
    ORPHEUS_BUILTIN_LOUDNESS_GAIN_CONTROL_INPUT_GAIN_ATTACK_MS_SLOT = 8,
    ORPHEUS_BUILTIN_LOUDNESS_GAIN_CONTROL_INPUT_GAIN_RELEASE_MS_SLOT = 9,
};
#define ORPHEUS_BUILTIN_LOUDNESS_GAIN_CONTROL_DRIVE_OUT UINT32_C(1)
typedef struct orpheus_builtin_loudness_gain_control_IO {
    orpheus_builtin_loudness_gain_control_InputF32 in;
    orpheus_builtin_loudness_gain_control_OutputF32 out;
    orpheus_builtin_loudness_gain_control_InputF32 level_slot;
    orpheus_builtin_loudness_gain_control_InputF32 target_db_slot;
    orpheus_builtin_loudness_gain_control_InputF32 min_gain_db_slot;
    orpheus_builtin_loudness_gain_control_InputF32 max_gain_db_slot;
    orpheus_builtin_loudness_gain_control_InputF32 gate_db_slot;
    orpheus_builtin_loudness_gain_control_InputF32 detector_attack_ms_slot;
    orpheus_builtin_loudness_gain_control_InputF32 detector_release_ms_slot;
    orpheus_builtin_loudness_gain_control_InputF32 gain_attack_ms_slot;
    orpheus_builtin_loudness_gain_control_InputF32 gain_release_ms_slot;
} orpheus_builtin_loudness_gain_control_IO;

static inline int orpheus_builtin_loudness_gain_control_emit_out(const OrpheusProcessContext* ctx,
        const orpheus_builtin_loudness_gain_control_OutputF32* output) {
    if (!ctx || !output || !output->active || output->delivery.buffer != output->buffer
            || output->drive_port_no < UINT32_C(1)
            || output->drive_port_no > UINT32_C(1))
        return ORPHEUS_ERR_INVALID_ARG;
    return orpheus_emit(ctx, output->drive_port_no, &output->delivery);
}
