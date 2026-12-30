#pragma once
#include <stdint.h>
#include <stdbool.h>
typedef struct orpheus_builtin_harmonic_weight_lms_AlgorithmState {
    double re, im;
    uint64_t frame_index, epoch;
    bool generated, learned;
} orpheus_builtin_harmonic_weight_lms_AlgorithmState;
