#ifndef ORPHEUS_BUILTIN_TIMER_ALGORITHM_H
#define ORPHEUS_BUILTIN_TIMER_ALGORITHM_H
#include <stdint.h>
typedef struct orpheus_builtin_timer_AlgorithmState {
    int32_t remaining;
    int running;
} orpheus_builtin_timer_AlgorithmState;
#endif
