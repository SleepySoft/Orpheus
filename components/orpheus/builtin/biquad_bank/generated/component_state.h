#pragma once
#include "component_api.h"
#include "../user/algorithm.h"

typedef struct orpheus_builtin_biquad_bank_State {
    float fc0;
    float q0;
    float gain_db0;
    float fc1;
    float q1;
    float gain_db1;
    int32_t channels;
    char form[8];
    char bq0_coefs[256];
    char bq1_coefs[256];
    /* 初始化后这些指针直接指向所属实例的连续标定区。 */
    struct {
        float* bq0_coefs;
        float* bq1_coefs;
    } tune;
#if defined(__cplusplus)
    alignas(8) bool _orpheus_alive;
#else
    _Alignas(8) bool _orpheus_alive;
#endif
    bool _orpheus_cleanup_pending;
    orpheus_builtin_biquad_bank_AlgorithmState algorithm;
} orpheus_builtin_biquad_bank_State;

#if defined(__cplusplus)
extern "C" {
#endif
int orpheus_builtin_biquad_bank_algorithm(orpheus_builtin_biquad_bank_State* state, orpheus_builtin_biquad_bank_IO* io, const OrpheusProcessContext* ctx);
static inline void orpheus_builtin_biquad_bank_bind_bq0_coefs(void* state, void* address) {
    ((orpheus_builtin_biquad_bank_State*)state)->tune.bq0_coefs=(float*)address;
}
static inline void orpheus_builtin_biquad_bank_bind_bq1_coefs(void* state, void* address) {
    ((orpheus_builtin_biquad_bank_State*)state)->tune.bq1_coefs=(float*)address;
}
/* create 不调用用户 prepare；prepare 应用配置后调用用户入口，失败自动 destroy 收尾。
   set 先校验，再以旧 State 调用户 hook，成功提交当前字段，失败恢复生成参数。
   get 先调用户 hook，仅 NOT_FOUND 回退字段读取；用户必须填写返回值的 type。
   reset 入口可更新运行状态；未声明时清空 algorithm（有 destroy 时先收尾）。 */
int orpheus_builtin_biquad_bank_prepare(orpheus_builtin_biquad_bank_State* state, const OrpheusConfig* config);
int orpheus_builtin_biquad_bank_reset(orpheus_builtin_biquad_bank_State* state);
int orpheus_builtin_biquad_bank_set_parameter(orpheus_builtin_biquad_bank_State* state, const char* key, const OrpheusValue* value);
int orpheus_builtin_biquad_bank_register_bq0_coefs(orpheus_builtin_biquad_bank_State* state, const OrpheusRegistry* reg);
int orpheus_builtin_biquad_bank_register_bq1_coefs(orpheus_builtin_biquad_bank_State* state, const OrpheusRegistry* reg);
#if defined(__cplusplus)
}
#endif
