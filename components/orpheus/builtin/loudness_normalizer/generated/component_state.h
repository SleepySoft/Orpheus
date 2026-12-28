#pragma once
#include "component_api.h"
#include "../user/algorithm.h"

typedef struct orpheus_builtin_loudness_normalizer_State {
    float target_db;
    float min_gain_db;
    float max_gain_db;
    float gate_db;
    float detector_attack_ms;
    float detector_release_ms;
    float gain_attack_ms;
    float gain_release_ms;
    int32_t channels;
    float input_db;
    float gain_db;
    float output_db;
    /* 初始化后这些指针直接指向所属实例的连续标定区。 */
    struct {
        float* target_db;
        float* min_gain_db;
        float* max_gain_db;
        float* gate_db;
        float* detector_attack_ms;
        float* detector_release_ms;
        float* gain_attack_ms;
        float* gain_release_ms;
    } tune;
#if defined(__cplusplus)
    alignas(8) bool _orpheus_alive;
#else
    _Alignas(8) bool _orpheus_alive;
#endif
    bool _orpheus_cleanup_pending;
    orpheus_builtin_loudness_normalizer_AlgorithmState algorithm;
} orpheus_builtin_loudness_normalizer_State;

#if defined(__cplusplus)
extern "C" {
#endif
int orpheus_builtin_loudness_normalizer_algorithm(orpheus_builtin_loudness_normalizer_State* state, orpheus_builtin_loudness_normalizer_IO* io, const OrpheusProcessContext* ctx);
static inline void orpheus_builtin_loudness_normalizer_bind_target_db(void* state, void* address) {
    ((orpheus_builtin_loudness_normalizer_State*)state)->tune.target_db=(float*)address;
}
static inline void orpheus_builtin_loudness_normalizer_bind_min_gain_db(void* state, void* address) {
    ((orpheus_builtin_loudness_normalizer_State*)state)->tune.min_gain_db=(float*)address;
}
static inline void orpheus_builtin_loudness_normalizer_bind_max_gain_db(void* state, void* address) {
    ((orpheus_builtin_loudness_normalizer_State*)state)->tune.max_gain_db=(float*)address;
}
static inline void orpheus_builtin_loudness_normalizer_bind_gate_db(void* state, void* address) {
    ((orpheus_builtin_loudness_normalizer_State*)state)->tune.gate_db=(float*)address;
}
static inline void orpheus_builtin_loudness_normalizer_bind_detector_attack_ms(void* state, void* address) {
    ((orpheus_builtin_loudness_normalizer_State*)state)->tune.detector_attack_ms=(float*)address;
}
static inline void orpheus_builtin_loudness_normalizer_bind_detector_release_ms(void* state, void* address) {
    ((orpheus_builtin_loudness_normalizer_State*)state)->tune.detector_release_ms=(float*)address;
}
static inline void orpheus_builtin_loudness_normalizer_bind_gain_attack_ms(void* state, void* address) {
    ((orpheus_builtin_loudness_normalizer_State*)state)->tune.gain_attack_ms=(float*)address;
}
static inline void orpheus_builtin_loudness_normalizer_bind_gain_release_ms(void* state, void* address) {
    ((orpheus_builtin_loudness_normalizer_State*)state)->tune.gain_release_ms=(float*)address;
}
/* create 不调用用户 prepare；prepare 应用配置后调用用户入口，失败自动 destroy 收尾。
   set 先校验，再以旧 State 调用户 hook，成功提交当前字段，失败恢复生成参数。
   get 先调用户 hook，仅 NOT_FOUND 回退字段读取；用户必须填写返回值的 type。
   reset 入口可更新运行状态；未声明时清空 algorithm（有 destroy 时先收尾）。 */
int orpheus_builtin_loudness_normalizer_prepare(orpheus_builtin_loudness_normalizer_State* state, const OrpheusConfig* config);
int orpheus_builtin_loudness_normalizer_reset(orpheus_builtin_loudness_normalizer_State* state);
#if defined(__cplusplus)
}
#endif
