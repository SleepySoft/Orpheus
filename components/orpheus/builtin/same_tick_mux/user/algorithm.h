#ifndef ORPHEUS_BUILTIN_SAME_TICK_MUX_ALGORITHM_H
#define ORPHEUS_BUILTIN_SAME_TICK_MUX_ALGORITHM_H

#include <stdbool.h>
#include <stdint.h>

typedef struct {
    uint64_t epoch, frame;
    uint32_t flags;
    bool pending;
} OrpheusMuxCandidate;

typedef struct orpheus_builtin_same_tick_mux_AlgorithmState {
    float* samples;
    OrpheusMuxCandidate candidates[32];
    uint64_t epoch, frame;
    uint32_t current, target, ramp_samples, remaining;
    bool committed;
} orpheus_builtin_same_tick_mux_AlgorithmState;

#endif
