#pragma once
#include "component_api.h"
#include "../user/algorithm.h"

typedef struct example_s09_inspect_i32_State {
    int32_t channels;
    int32_t elements;
    float first;
    float last;
    float sum;
    int32_t calls;
#if defined(__cplusplus)
    alignas(1) bool _orpheus_alive;
#else
    _Alignas(1) bool _orpheus_alive;
#endif
    bool _orpheus_cleanup_pending;
    example_s09_inspect_i32_AlgorithmState algorithm;
} example_s09_inspect_i32_State;

#if defined(__cplusplus)
extern "C" {
#endif
int example_s09_inspect_i32_algorithm(example_s09_inspect_i32_State* state, example_s09_inspect_i32_IO* io, const OrpheusProcessContext* ctx);
#if defined(__cplusplus)
}
#endif
