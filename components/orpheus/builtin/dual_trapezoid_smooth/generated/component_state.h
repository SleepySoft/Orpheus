#pragma once
#include "component_api.h"
#include "../user/algorithm.h"

typedef struct orpheus_builtin_dual_trapezoid_smooth_State {
    int32_t channels;
    int32_t bins;
    int32_t batches;
    float fast_alpha;
    float slow_alpha;
    float initial;
    /* 初始化后这些指针直接指向所属实例的连续标定区。 */
    struct {
        float* fast_alpha;
        float* slow_alpha;
        float* initial;
    } tune;
#if defined(__cplusplus)
    alignas(8) bool _orpheus_alive;
#else
    _Alignas(8) bool _orpheus_alive;
#endif
    bool _orpheus_cleanup_pending;
    orpheus_builtin_dual_trapezoid_smooth_AlgorithmState algorithm;
} orpheus_builtin_dual_trapezoid_smooth_State;

#if defined(__cplusplus)
extern "C" {
#endif
int orpheus_builtin_dual_trapezoid_smooth_algorithm(orpheus_builtin_dual_trapezoid_smooth_State* state, orpheus_builtin_dual_trapezoid_smooth_IO* io, const OrpheusProcessContext* ctx);
static inline void orpheus_builtin_dual_trapezoid_smooth_bind_fast_alpha(void* state, void* address) {
    ((orpheus_builtin_dual_trapezoid_smooth_State*)state)->tune.fast_alpha=(float*)address;
}
static inline void orpheus_builtin_dual_trapezoid_smooth_bind_slow_alpha(void* state, void* address) {
    ((orpheus_builtin_dual_trapezoid_smooth_State*)state)->tune.slow_alpha=(float*)address;
}
static inline void orpheus_builtin_dual_trapezoid_smooth_bind_initial(void* state, void* address) {
    ((orpheus_builtin_dual_trapezoid_smooth_State*)state)->tune.initial=(float*)address;
}
/* create 不调用用户 prepare；prepare 应用配置后调用用户入口，失败自动 destroy 收尾。
   set 先校验，再以旧 State 调用户 hook，成功提交当前字段，失败恢复生成参数。
   get 先调用户 hook，仅 NOT_FOUND 回退字段读取；用户必须填写返回值的 type。
   reset 入口可更新运行状态；未声明时清空 algorithm（有 destroy 时先收尾）。 */
int orpheus_builtin_dual_trapezoid_smooth_prepare(orpheus_builtin_dual_trapezoid_smooth_State* state, const OrpheusConfig* config);
int orpheus_builtin_dual_trapezoid_smooth_reset(orpheus_builtin_dual_trapezoid_smooth_State* state);
int orpheus_builtin_dual_trapezoid_smooth_destroy(orpheus_builtin_dual_trapezoid_smooth_State* state);
#if defined(__cplusplus)
}
#endif
