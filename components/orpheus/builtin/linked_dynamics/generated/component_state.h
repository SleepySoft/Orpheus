#pragma once
#include "component_api.h"
#include "../user/algorithm.h"

typedef struct orpheus_builtin_linked_dynamics_State {
    int32_t channels;
    bool external_key;
    int32_t key_channels;
    float threshold_db;
    float ratio;
    float attack_ms;
    float release_ms;
    float ceiling_db;
    float peak_release_ms;
    float gain_reduction_db;
    float peak_reduction_db;
    /* 初始化后这些指针直接指向所属实例的连续标定区。 */
    struct {
        float* threshold_db;
        float* ratio;
        float* attack_ms;
        float* release_ms;
        float* peak_release_ms;
    } tune;
#if defined(__cplusplus)
    alignas(8) bool _orpheus_alive;
#else
    _Alignas(8) bool _orpheus_alive;
#endif
    bool _orpheus_cleanup_pending;
    orpheus_builtin_linked_dynamics_AlgorithmState algorithm;
} orpheus_builtin_linked_dynamics_State;

#if defined(__cplusplus)
extern "C" {
#endif
int orpheus_builtin_linked_dynamics_algorithm(orpheus_builtin_linked_dynamics_State* state, orpheus_builtin_linked_dynamics_IO* io, const OrpheusProcessContext* ctx);
static inline void orpheus_builtin_linked_dynamics_bind_threshold_db(void* state, void* address) {
    ((orpheus_builtin_linked_dynamics_State*)state)->tune.threshold_db=(float*)address;
}
static inline void orpheus_builtin_linked_dynamics_bind_ratio(void* state, void* address) {
    ((orpheus_builtin_linked_dynamics_State*)state)->tune.ratio=(float*)address;
}
static inline void orpheus_builtin_linked_dynamics_bind_attack_ms(void* state, void* address) {
    ((orpheus_builtin_linked_dynamics_State*)state)->tune.attack_ms=(float*)address;
}
static inline void orpheus_builtin_linked_dynamics_bind_release_ms(void* state, void* address) {
    ((orpheus_builtin_linked_dynamics_State*)state)->tune.release_ms=(float*)address;
}
static inline void orpheus_builtin_linked_dynamics_bind_peak_release_ms(void* state, void* address) {
    ((orpheus_builtin_linked_dynamics_State*)state)->tune.peak_release_ms=(float*)address;
}
/* create 不调用用户 prepare；prepare 应用配置后调用用户入口，失败自动 destroy 收尾。
   set 先校验，再以旧 State 调用户 hook，成功提交当前字段，失败恢复生成参数。
   get 先调用户 hook，仅 NOT_FOUND 回退字段读取；用户必须填写返回值的 type。
   reset 入口可更新运行状态；未声明时清空 algorithm（有 destroy 时先收尾）。 */
int orpheus_builtin_linked_dynamics_prepare(orpheus_builtin_linked_dynamics_State* state, const OrpheusConfig* config);
int orpheus_builtin_linked_dynamics_reset(orpheus_builtin_linked_dynamics_State* state);
#if defined(__cplusplus)
}
#endif
