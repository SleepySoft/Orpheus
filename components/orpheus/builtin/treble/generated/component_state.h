#pragma once
#include "component_api.h"
#include "../user/algorithm.h"

typedef struct orpheus_builtin_treble_State {
    float gain_db;
    float fc;
    int32_t channels;
    float ramp_ms;
    /* 初始化后这些指针直接指向所属实例的连续标定区。 */
    struct {
        float* gain_db;
    } tune;
#if defined(__cplusplus)
    alignas(8) bool _orpheus_alive;
#else
    _Alignas(8) bool _orpheus_alive;
#endif
    bool _orpheus_cleanup_pending;
    orpheus_builtin_treble_AlgorithmState algorithm;
} orpheus_builtin_treble_State;

#if defined(__cplusplus)
extern "C" {
#endif
int orpheus_builtin_treble_algorithm(orpheus_builtin_treble_State* state, orpheus_builtin_treble_IO* io, const OrpheusProcessContext* ctx);
static inline void orpheus_builtin_treble_bind_gain_db(void* state, void* address) {
    ((orpheus_builtin_treble_State*)state)->tune.gain_db=(float*)address;
}
/* create 不调用用户 prepare；prepare 应用配置后调用用户入口，失败自动 destroy 收尾。
   set 先校验，再以旧 State 调用户 hook，成功提交当前字段，失败恢复生成参数。
   get 先调用户 hook，仅 NOT_FOUND 回退字段读取；用户必须填写返回值的 type。
   reset 入口可更新运行状态；未声明时清空 algorithm（有 destroy 时先收尾）。 */
int orpheus_builtin_treble_prepare(orpheus_builtin_treble_State* state, const OrpheusConfig* config);
int orpheus_builtin_treble_reset(orpheus_builtin_treble_State* state);
int orpheus_builtin_treble_set_parameter(orpheus_builtin_treble_State* state, const char* key, const OrpheusValue* value);
int orpheus_builtin_treble_get_parameter(orpheus_builtin_treble_State* state, const char* key, OrpheusValue* value);
#if defined(__cplusplus)
}
#endif
