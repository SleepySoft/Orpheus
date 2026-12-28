#pragma once
#include "component_api.h"
#include "../user/algorithm.h"

typedef struct orpheus_builtin_threshold_cross_Parameters {
    float threshold;
    float hysteresis;
    int32_t mode;
} orpheus_builtin_threshold_cross_Parameters;

/* validate 为非实时纯校验：候选参数有效后、任何既有 State 改动前调用。
   不得改写外部状态或保留候选指针；错误原样返回，不调用可变生命周期入口。 */

typedef struct orpheus_builtin_threshold_cross_State {
    float threshold;
    float hysteresis;
    int32_t mode;
    /* 初始化后这些指针直接指向所属实例的连续标定区。 */
    struct {
        float* threshold;
        float* hysteresis;
    } tune;
#if defined(__cplusplus)
    alignas(8) bool _orpheus_alive;
#else
    _Alignas(8) bool _orpheus_alive;
#endif
    bool _orpheus_cleanup_pending;
    orpheus_builtin_threshold_cross_AlgorithmState algorithm;
} orpheus_builtin_threshold_cross_State;

#if defined(__cplusplus)
extern "C" {
#endif
int orpheus_builtin_threshold_cross_algorithm(orpheus_builtin_threshold_cross_State* state, orpheus_builtin_threshold_cross_IO* io, const OrpheusProcessContext* ctx);
static inline void orpheus_builtin_threshold_cross_bind_threshold(void* state, void* address) {
    ((orpheus_builtin_threshold_cross_State*)state)->tune.threshold=(float*)address;
}
static inline void orpheus_builtin_threshold_cross_bind_hysteresis(void* state, void* address) {
    ((orpheus_builtin_threshold_cross_State*)state)->tune.hysteresis=(float*)address;
}
/* create 不调用用户 prepare；prepare 应用配置后调用用户入口，失败自动 destroy 收尾。
   set 先校验，再以旧 State 调用户 hook，成功提交当前字段，失败恢复生成参数。
   get 先调用户 hook，仅 NOT_FOUND 回退字段读取；用户必须填写返回值的 type。
   reset 入口可更新运行状态；未声明时清空 algorithm（有 destroy 时先收尾）。 */
int orpheus_builtin_threshold_cross_validate(const orpheus_builtin_threshold_cross_Parameters* parameters);
int orpheus_builtin_threshold_cross_reset(orpheus_builtin_threshold_cross_State* state);
#if defined(__cplusplus)
}
#endif
