#ifndef ORPHEUS_BUILTIN_CHANGED_ALGORITHM_H
#define ORPHEUS_BUILTIN_CHANGED_ALGORITHM_H
#include <stdint.h>
typedef struct orpheus_builtin_changed_AlgorithmState {
    uint32_t prev_bits;
    int initialized;
} orpheus_builtin_changed_AlgorithmState;
#endif
