#pragma once
#include <stdbool.h>
#include <stdint.h>
typedef struct orpheus_builtin_audio_block_latch_AlgorithmState {
    float* samples;
    bool awaiting_commit;
    bool completed;
    uint64_t frame_index;
    uint64_t epoch;
} orpheus_builtin_audio_block_latch_AlgorithmState;
