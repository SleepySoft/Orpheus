#pragma once
#include <stdbool.h>
#include <stdint.h>
typedef struct orpheus_builtin_sample_history_AlgorithmState {
    float* ring;
    uint32_t cursor;
    bool valid;
    uint64_t epoch;
    uint64_t last_frame;
} orpheus_builtin_sample_history_AlgorithmState;
