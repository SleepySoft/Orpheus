#pragma once
#include "component_api.h"
#include "../user/algorithm.h"

typedef struct orpheus_builtin_delay_line_Parameters {
    int32_t channels;
    int32_t max_delay_samples;
    char delays_samples[2048];
    int32_t delay_samples;
    int32_t delay_vector_mode;
    char initial_delays_i32[2048];
    int32_t delays_i32[64];
} orpheus_builtin_delay_line_Parameters;

/* validate 为非实时纯校验：候选参数有效后、任何既有 State 改动前调用。
   不得改写外部状态或保留候选指针；错误原样返回，不调用可变生命周期入口。 */

typedef struct orpheus_builtin_delay_line_State {
    int32_t channels;
    int32_t max_delay_samples;
    char delays_samples[2048];
    int32_t delay_samples;
    int32_t delay_vector_mode;
    char initial_delays_i32[2048];
    int32_t delays_i32[64];
    /* 初始化后这些指针直接指向所属实例的连续标定区。 */
    struct {
        float* delays_samples;
        int32_t* delays_i32;
    } tune;
#if defined(__cplusplus)
    alignas(8) bool _orpheus_alive;
#else
    _Alignas(8) bool _orpheus_alive;
#endif
    bool _orpheus_cleanup_pending;
    orpheus_builtin_delay_line_AlgorithmState algorithm;
} orpheus_builtin_delay_line_State;

#if defined(__cplusplus)
extern "C" {
#endif
int orpheus_builtin_delay_line_algorithm(orpheus_builtin_delay_line_State* state, orpheus_builtin_delay_line_IO* io, const OrpheusProcessContext* ctx);
static inline void orpheus_builtin_delay_line_bind_delays_samples(void* state, void* address) {
    ((orpheus_builtin_delay_line_State*)state)->tune.delays_samples=(float*)address;
}
static inline void orpheus_builtin_delay_line_bind_delays_i32(void* state, void* address) {
    ((orpheus_builtin_delay_line_State*)state)->tune.delays_i32=(int32_t*)address;
}
/* create 不调用用户 prepare；prepare 应用配置后调用用户入口，失败自动 destroy 收尾。
   set 先校验，再以旧 State 调用户 hook，成功提交当前字段，失败恢复生成参数。
   get 先调用户 hook，仅 NOT_FOUND 回退字段读取；用户必须填写返回值的 type。
   reset 入口可更新运行状态；未声明时清空 algorithm（有 destroy 时先收尾）。 */
int orpheus_builtin_delay_line_validate(const orpheus_builtin_delay_line_Parameters* parameters);
int orpheus_builtin_delay_line_prepare(orpheus_builtin_delay_line_State* state, const OrpheusConfig* config);
int orpheus_builtin_delay_line_reset(orpheus_builtin_delay_line_State* state);
int orpheus_builtin_delay_line_destroy(orpheus_builtin_delay_line_State* state);
int orpheus_builtin_delay_line_set_parameter(orpheus_builtin_delay_line_State* state, const char* key, const OrpheusValue* value);
int orpheus_builtin_delay_line_register_slots(orpheus_builtin_delay_line_State* state, const OrpheusRegistry* reg);
int orpheus_builtin_delay_line_register_delays_samples(orpheus_builtin_delay_line_State* state, const OrpheusRegistry* reg);
int orpheus_builtin_delay_line_register_delays_i32(orpheus_builtin_delay_line_State* state, const OrpheusRegistry* reg);
#if defined(__cplusplus)
}
#endif
