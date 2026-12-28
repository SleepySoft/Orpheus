#pragma once
#include "component_api.h"
#include "../user/algorithm.h"

typedef struct orpheus_builtin_saturation_State {
    float limit;
    float soft;
    int32_t channels;
    /* 初始化后这些指针直接指向所属实例的连续标定区。 */
    struct {
        float* limit;
        float* soft;
    } tune;
#if defined(__cplusplus)
    alignas(8) bool _orpheus_alive;
#else
    _Alignas(8) bool _orpheus_alive;
#endif
    bool _orpheus_cleanup_pending;
    orpheus_builtin_saturation_AlgorithmState algorithm;
} orpheus_builtin_saturation_State;

#if defined(__cplusplus)
extern "C" {
#endif
int orpheus_builtin_saturation_algorithm(orpheus_builtin_saturation_State* state, orpheus_builtin_saturation_IO* io, const OrpheusProcessContext* ctx);
static inline void orpheus_builtin_saturation_bind_limit(void* state, void* address) {
    ((orpheus_builtin_saturation_State*)state)->tune.limit=(float*)address;
}
static inline void orpheus_builtin_saturation_bind_soft(void* state, void* address) {
    ((orpheus_builtin_saturation_State*)state)->tune.soft=(float*)address;
}
/* create 不调用用户 prepare；prepare 应用配置后调用用户入口，失败自动 destroy 收尾。
   set 先校验，再以旧 State 调用户 hook，成功提交当前字段，失败恢复生成参数。
   get 先调用户 hook，仅 NOT_FOUND 回退字段读取；用户必须填写返回值的 type。
   reset 入口可更新运行状态；未声明时清空 algorithm（有 destroy 时先收尾）。 */
int orpheus_builtin_saturation_prepare(orpheus_builtin_saturation_State* state, const OrpheusConfig* config);
int orpheus_builtin_saturation_reset(orpheus_builtin_saturation_State* state);
int orpheus_builtin_saturation_set_parameter(orpheus_builtin_saturation_State* state, const char* key, const OrpheusValue* value);
#if defined(__cplusplus)
}
#endif
