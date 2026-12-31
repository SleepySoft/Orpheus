#pragma once
#include <stdint.h>
#include <stdbool.h>
#define PROJECTED_NLMS_MAX_WEIGHTS (8u * 8u * 128u)
typedef struct orpheus_builtin_projected_nlms_weights_AlgorithmState {
    float weights[PROJECTED_NLMS_MAX_WEIGHTS];
    double next[PROJECTED_NLMS_MAX_WEIGHTS];
    uint64_t frame_index, epoch;
    bool emitted, learned;
} orpheus_builtin_projected_nlms_weights_AlgorithmState;
