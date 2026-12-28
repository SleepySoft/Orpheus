#pragma once
#include "component_api.h"
#include "../user/algorithm.h"

typedef struct orpheus_builtin_limiter_Parameters {
    char mode[16];
    float threshold_db;
    float attack_ms;
    float release_ms;
    char attack_coeffs[4096];
    char release_coeffs[4096];
    char k1[4096];
    char max_attack[4096];
    int32_t channels;
    int32_t parameter_set;
    bool disabled;
    char feedback_attack[4096];
    char feedback_release[4096];
    char feedback_k1[4096];
    char feedback_min_factor[4096];
    int32_t active_mask;
    float gain;
} orpheus_builtin_limiter_Parameters;

/* validate 为非实时纯校验：候选参数有效后、任何既有 State 改动前调用。
   不得改写外部状态或保留候选指针；错误原样返回，不调用可变生命周期入口。 */

typedef struct orpheus_builtin_limiter_State {
    char mode[16];
    float threshold_db;
    float attack_ms;
    float release_ms;
    char attack_coeffs[4096];
    char release_coeffs[4096];
    char k1[4096];
    char max_attack[4096];
    int32_t channels;
    int32_t parameter_set;
    bool disabled;
    char feedback_attack[4096];
    char feedback_release[4096];
    char feedback_k1[4096];
    char feedback_min_factor[4096];
    int32_t active_mask;
    float gain;
    /* 初始化后这些指针直接指向所属实例的连续标定区。 */
    struct {
        float* threshold_db;
        float* attack_ms;
        float* release_ms;
        float* feedback_attack;
        float* feedback_release;
        float* feedback_k1;
        float* feedback_min_factor;
    } tune;
#if defined(__cplusplus)
    alignas(8) bool _orpheus_alive;
#else
    _Alignas(8) bool _orpheus_alive;
#endif
    bool _orpheus_cleanup_pending;
    orpheus_builtin_limiter_AlgorithmState algorithm;
} orpheus_builtin_limiter_State;

#if defined(__cplusplus)
extern "C" {
#endif
int orpheus_builtin_limiter_algorithm(orpheus_builtin_limiter_State* state, orpheus_builtin_limiter_IO* io, const OrpheusProcessContext* ctx);
static inline void orpheus_builtin_limiter_bind_threshold_db(void* state, void* address) {
    ((orpheus_builtin_limiter_State*)state)->tune.threshold_db=(float*)address;
}
static inline void orpheus_builtin_limiter_bind_attack_ms(void* state, void* address) {
    ((orpheus_builtin_limiter_State*)state)->tune.attack_ms=(float*)address;
}
static inline void orpheus_builtin_limiter_bind_release_ms(void* state, void* address) {
    ((orpheus_builtin_limiter_State*)state)->tune.release_ms=(float*)address;
}
static inline void orpheus_builtin_limiter_bind_feedback_attack(void* state, void* address) {
    ((orpheus_builtin_limiter_State*)state)->tune.feedback_attack=(float*)address;
}
static inline void orpheus_builtin_limiter_bind_feedback_release(void* state, void* address) {
    ((orpheus_builtin_limiter_State*)state)->tune.feedback_release=(float*)address;
}
static inline void orpheus_builtin_limiter_bind_feedback_k1(void* state, void* address) {
    ((orpheus_builtin_limiter_State*)state)->tune.feedback_k1=(float*)address;
}
static inline void orpheus_builtin_limiter_bind_feedback_min_factor(void* state, void* address) {
    ((orpheus_builtin_limiter_State*)state)->tune.feedback_min_factor=(float*)address;
}
/* create 不调用用户 prepare；prepare 应用配置后调用用户入口，失败自动 destroy 收尾。
   set 先校验，再以旧 State 调用户 hook，成功提交当前字段，失败恢复生成参数。
   get 先调用户 hook，仅 NOT_FOUND 回退字段读取；用户必须填写返回值的 type。
   reset 入口可更新运行状态；未声明时清空 algorithm（有 destroy 时先收尾）。 */
int orpheus_builtin_limiter_validate(const orpheus_builtin_limiter_Parameters* parameters);
int orpheus_builtin_limiter_prepare(orpheus_builtin_limiter_State* state, const OrpheusConfig* config);
int orpheus_builtin_limiter_reset(orpheus_builtin_limiter_State* state);
int orpheus_builtin_limiter_set_parameter(orpheus_builtin_limiter_State* state, const char* key, const OrpheusValue* value);
int orpheus_builtin_limiter_register_feedback_attack(orpheus_builtin_limiter_State* state, const OrpheusRegistry* reg);
int orpheus_builtin_limiter_register_feedback_release(orpheus_builtin_limiter_State* state, const OrpheusRegistry* reg);
int orpheus_builtin_limiter_register_feedback_k1(orpheus_builtin_limiter_State* state, const OrpheusRegistry* reg);
int orpheus_builtin_limiter_register_feedback_min_factor(orpheus_builtin_limiter_State* state, const OrpheusRegistry* reg);
#if defined(__cplusplus)
}
#endif
