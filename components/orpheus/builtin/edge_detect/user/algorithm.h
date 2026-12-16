#ifndef ORPHEUS_BUILTIN_EDGE_DETECT_ALGORITHM_H
#define ORPHEUS_BUILTIN_EDGE_DETECT_ALGORITHM_H
#include <stdint.h>
typedef struct orpheus_builtin_edge_detect_AlgorithmState {
    int32_t prev;
    int initialized;
} orpheus_builtin_edge_detect_AlgorithmState;
#endif
