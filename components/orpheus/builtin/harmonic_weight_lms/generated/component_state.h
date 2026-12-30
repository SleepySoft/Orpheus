#pragma once
#include "component_api.h"
#include "../user/algorithm.h"

typedef struct orpheus_builtin_harmonic_weight_lms_State {
    float step_size;
    float retention;
    float estimated_gain;
    int32_t estimated_delay_samples;
    float epsilon;
    float weight_limit;
    bool learning_enabled;
    float weight_re;
    float weight_im;
    float weight_norm;
    float gradient_re;
    float gradient_im;
    float path_re;
    float path_im;
    float effective_mu;
    int32_t updates;
    int32_t learning_ticks;
    int32_t limit_hits;
#if defined(__cplusplus)
    alignas(8) bool _orpheus_alive;
#else
    _Alignas(8) bool _orpheus_alive;
#endif
    bool _orpheus_cleanup_pending;
    orpheus_builtin_harmonic_weight_lms_AlgorithmState algorithm;
} orpheus_builtin_harmonic_weight_lms_State;

#if defined(__cplusplus)
extern "C" {
#endif
int orpheus_builtin_harmonic_weight_lms_algorithm(orpheus_builtin_harmonic_weight_lms_State* state, orpheus_builtin_harmonic_weight_lms_IO* io, const OrpheusProcessContext* ctx);
/* create 不调用用户 prepare；prepare 应用配置后调用用户入口，失败自动 destroy 收尾。
   set 先校验，再以旧 State 调用户 hook，成功提交当前字段，失败恢复生成参数。
   get 先调用户 hook，仅 NOT_FOUND 回退字段读取；用户必须填写返回值的 type。
   reset 入口可更新运行状态；未声明时清空 algorithm（有 destroy 时先收尾）。 */
int orpheus_builtin_harmonic_weight_lms_prepare(orpheus_builtin_harmonic_weight_lms_State* state, const OrpheusConfig* config);
int orpheus_builtin_harmonic_weight_lms_reset(orpheus_builtin_harmonic_weight_lms_State* state);
#if defined(__cplusplus)
}
#endif
