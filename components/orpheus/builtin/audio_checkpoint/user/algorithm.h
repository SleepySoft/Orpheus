#pragma once
#include <stdint.h>
#include <stdbool.h>
typedef struct {
    uint64_t epoch, frame;
    bool pending, seen;
} orpheus_builtin_audio_checkpoint_AlgorithmState;
