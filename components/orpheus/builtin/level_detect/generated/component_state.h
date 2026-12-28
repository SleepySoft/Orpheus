#pragma once
#include "component_api.h"
#include "../user/algorithm.h"

typedef struct orpheus_builtin_level_detect_Parameters {
    int32_t mode;
    float attack_ms;
    float release_ms;
    int32_t channels;
    float level;
    int32_t execution_mode;
    float db_epsilon;
    float rms_db;
    float peak_db;
    int32_t timing_mode;
} orpheus_builtin_level_detect_Parameters;

/* validate 为非实时纯校验：候选参数有效后、任何既有 State 改动前调用。
   不得改写外部状态或保留候选指针；错误原样返回，不调用可变生命周期入口。 */

typedef struct orpheus_builtin_level_detect_State {
    int32_t mode;
    float attack_ms;
    float release_ms;
    int32_t channels;
    float level;
    int32_t execution_mode;
    float db_epsilon;
    float rms_db;
    float peak_db;
    int32_t timing_mode;
    /* 初始化后这些指针直接指向所属实例的连续标定区。 */
    struct {
        float* attack_ms;
        float* release_ms;
    } tune;
#if defined(__cplusplus)
    alignas(8) bool _orpheus_alive;
#else
    _Alignas(8) bool _orpheus_alive;
#endif
    bool _orpheus_cleanup_pending;
    orpheus_builtin_level_detect_AlgorithmState algorithm;
} orpheus_builtin_level_detect_State;

#if defined(__cplusplus)
extern "C" {
#endif
int orpheus_builtin_level_detect_algorithm(orpheus_builtin_level_detect_State* state, orpheus_builtin_level_detect_IO* io, const OrpheusProcessContext* ctx);
static inline void orpheus_builtin_level_detect_bind_attack_ms(void* state, void* address) {
    ((orpheus_builtin_level_detect_State*)state)->tune.attack_ms=(float*)address;
}
static inline void orpheus_builtin_level_detect_bind_release_ms(void* state, void* address) {
    ((orpheus_builtin_level_detect_State*)state)->tune.release_ms=(float*)address;
}
/* create 不调用用户 prepare；prepare 应用配置后调用用户入口，失败自动 destroy 收尾。
   set 先校验，再以旧 State 调用户 hook，成功提交当前字段，失败恢复生成参数。
   get 先调用户 hook，仅 NOT_FOUND 回退字段读取；用户必须填写返回值的 type。
   reset 入口可更新运行状态；未声明时清空 algorithm（有 destroy 时先收尾）。 */
int orpheus_builtin_level_detect_validate(const orpheus_builtin_level_detect_Parameters* parameters);
int orpheus_builtin_level_detect_prepare(orpheus_builtin_level_detect_State* state, const OrpheusConfig* config);
int orpheus_builtin_level_detect_reset(orpheus_builtin_level_detect_State* state);
int orpheus_builtin_level_detect_set_parameter(orpheus_builtin_level_detect_State* state, const char* key, const OrpheusValue* value);
#if defined(__cplusplus)
}
#endif
