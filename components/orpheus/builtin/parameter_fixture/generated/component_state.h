#pragma once
#include "component_api.h"
#include "../user/algorithm.h"

typedef struct orpheus_builtin_parameter_fixture_State {
    int32_t channels;
    float float_value;
    int32_t int_value;
    bool bool_value;
#if defined(__cplusplus)
    alignas(8) bool _orpheus_alive;
#else
    _Alignas(8) bool _orpheus_alive;
#endif
    bool _orpheus_cleanup_pending;
    orpheus_builtin_parameter_fixture_AlgorithmState algorithm;
} orpheus_builtin_parameter_fixture_State;

#if defined(__cplusplus)
extern "C" {
#endif
int orpheus_builtin_parameter_fixture_algorithm(orpheus_builtin_parameter_fixture_State* state, orpheus_builtin_parameter_fixture_IO* io, const OrpheusProcessContext* ctx);
#if defined(__cplusplus)
}
#endif
