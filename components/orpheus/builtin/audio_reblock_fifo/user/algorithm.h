#ifndef ORPHEUS_BUILTIN_AUDIO_REBLOCK_FIFO_ALGORITHM_H
#define ORPHEUS_BUILTIN_AUDIO_REBLOCK_FIFO_ALGORITHM_H

#include <stdint.h>

typedef struct orpheus_builtin_audio_reblock_fifo_AlgorithmState {
    float* samples;
    uint32_t head, level;
    uint64_t frame, epoch;
    uint32_t flags;
} orpheus_builtin_audio_reblock_fifo_AlgorithmState;

#endif
