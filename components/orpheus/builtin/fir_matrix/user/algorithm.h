#ifndef ORPHEUS_FIR_MATRIX_ALGORITHM_H
#define ORPHEUS_FIR_MATRIX_ALGORITHM_H
#include <stdint.h>
typedef struct {
    float coefficients[8*8*256];
    float history[8*256];
    uint32_t write_pos;
} orpheus_builtin_fir_matrix_AlgorithmState;
#endif
