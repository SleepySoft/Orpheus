#ifndef ORPHEUS_BUILTIN_WHITE_NOISE_ALGORITHM_H
#define ORPHEUS_BUILTIN_WHITE_NOISE_ALGORITHM_H

#include <stdint.h>

#define ORPHEUS_WHITE_NOISE_MAX_CHANNELS 32

typedef struct {
    uint64_t state[ORPHEUS_WHITE_NOISE_MAX_CHANNELS];
    uint64_t increment[ORPHEUS_WHITE_NOISE_MAX_CHANNELS];
} orpheus_builtin_white_noise_AlgorithmState;

#endif
