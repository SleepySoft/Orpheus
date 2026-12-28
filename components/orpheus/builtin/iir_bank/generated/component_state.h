#pragma once
#include "component_api.h"
#include "../user/algorithm.h"

typedef struct orpheus_builtin_iir_bank_Parameters {
    int32_t channels;
    int32_t num_stages;
    char coefs_mode[16];
    char coefs[65536];
    char initial_coefs_per_channel[65536];
    int32_t processing_enabled;
    char stages_per_channel[1024];
} orpheus_builtin_iir_bank_Parameters;

/* validate 为非实时纯校验：候选参数有效后、任何既有 State 改动前调用。
   不得改写外部状态或保留候选指针；错误原样返回，不调用可变生命周期入口。 */

typedef struct orpheus_builtin_iir_bank_State {
    int32_t channels;
    int32_t num_stages;
    char coefs_mode[16];
    char coefs[65536];
    char initial_coefs_per_channel[65536];
    int32_t processing_enabled;
    char stages_per_channel[1024];
    /* 初始化后这些指针直接指向所属实例的连续标定区。 */
    struct {
        float* coefs;
        float* initial_coefs_per_channel;
    } tune;
#if defined(__cplusplus)
    alignas(8) bool _orpheus_alive;
#else
    _Alignas(8) bool _orpheus_alive;
#endif
    bool _orpheus_cleanup_pending;
    orpheus_builtin_iir_bank_AlgorithmState algorithm;
} orpheus_builtin_iir_bank_State;

#if defined(__cplusplus)
extern "C" {
#endif
int orpheus_builtin_iir_bank_algorithm(orpheus_builtin_iir_bank_State* state, orpheus_builtin_iir_bank_IO* io, const OrpheusProcessContext* ctx);
static inline void orpheus_builtin_iir_bank_bind_coefs(void* state, void* address) {
    ((orpheus_builtin_iir_bank_State*)state)->tune.coefs=(float*)address;
}
static inline void orpheus_builtin_iir_bank_bind_initial_coefs_per_channel(void* state, void* address) {
    ((orpheus_builtin_iir_bank_State*)state)->tune.initial_coefs_per_channel=(float*)address;
}
/* create 不调用用户 prepare；prepare 应用配置后调用用户入口，失败自动 destroy 收尾。
   set 先校验，再以旧 State 调用户 hook，成功提交当前字段，失败恢复生成参数。
   get 先调用户 hook，仅 NOT_FOUND 回退字段读取；用户必须填写返回值的 type。
   reset 入口可更新运行状态；未声明时清空 algorithm（有 destroy 时先收尾）。 */
int orpheus_builtin_iir_bank_validate(const orpheus_builtin_iir_bank_Parameters* parameters);
int orpheus_builtin_iir_bank_prepare(orpheus_builtin_iir_bank_State* state, const OrpheusConfig* config);
int orpheus_builtin_iir_bank_reset(orpheus_builtin_iir_bank_State* state);
int orpheus_builtin_iir_bank_register_slots(orpheus_builtin_iir_bank_State* state, const OrpheusRegistry* reg);
int orpheus_builtin_iir_bank_register_coefs(orpheus_builtin_iir_bank_State* state, const OrpheusRegistry* reg);
int orpheus_builtin_iir_bank_register_initial_coefs_per_channel(orpheus_builtin_iir_bank_State* state, const OrpheusRegistry* reg);
#if defined(__cplusplus)
}
#endif
