#pragma once
#include <stdint.h>

enum { ORPHEUS_LINKED_DELAY = 48, ORPHEUS_LINKED_MAX_CHANNELS = 32, ORPHEUS_LINKED_KEY_MAX = 2048 };

typedef struct orpheus_builtin_linked_dynamics_AlgorithmState {
    float audio[ORPHEUS_LINKED_DELAY][ORPHEUS_LINKED_MAX_CHANNELS];
    float compression_db[ORPHEUS_LINKED_DELAY];
    float limit[ORPHEUS_LINKED_DELAY];
    float key_peak[ORPHEUS_LINKED_KEY_MAX];
    uint64_t key_epoch, key_frame;
    uint32_t key_frames, key_valid, head;
    double sample_rate;
    float ceiling, envelope_db, guard;
} orpheus_builtin_linked_dynamics_AlgorithmState;
