#include "component_state.h"
#include <string.h>
#include <math.h>

static const OrpheusPort ports[] = {
    {.id="read", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_TRIGGER, .sample_format=ORPHEUS_FORMAT_F32, .channels=0, .sample_rate=0, .block_size=0, .is_variable=false, .channels_param=NULL},
    {.id="history", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_BULK, .sample_format=ORPHEUS_FORMAT_F32, .channels=0, .sample_rate=0, .block_size=0, .is_variable=true, .channels_param="references"},
    {.id="error", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_BULK, .sample_format=ORPHEUS_FORMAT_F32, .channels=0, .sample_rate=0, .block_size=1, .is_variable=true, .channels_param="speakers"},
    {.id="learn", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_TRIGGER, .sample_format=ORPHEUS_FORMAT_F32, .channels=0, .sample_rate=0, .block_size=0, .is_variable=false, .channels_param=NULL},
    {.id="out", .direction=ORPHEUS_PORT_OUTPUT, .type=ORPHEUS_PORT_BULK, .sample_format=ORPHEUS_FORMAT_F32, .channels=0, .sample_rate=0, .block_size=0, .is_variable=true, .channels_param="speakers"},
};

static const OrpheusParameter params[] = {
    {.id="references", .name="参考通道数", .type=ORPHEUS_VALUE_INT, .default_value={.type=ORPHEUS_VALUE_INT, .value.i32=1}, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .readback=true, .persistent=true, .affects_signature=true, .min_i32=1, .max_i32=8},
    {.id="speakers", .name="控制输出通道数", .type=ORPHEUS_VALUE_INT, .default_value={.type=ORPHEUS_VALUE_INT, .value.i32=1}, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .readback=true, .persistent=true, .affects_signature=true, .min_i32=1, .max_i32=8},
    {.id="length", .name="每参考历史长度", .type=ORPHEUS_VALUE_INT, .default_value={.type=ORPHEUS_VALUE_INT, .value.i32=16}, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .readback=true, .persistent=true, .affects_signature=true, .min_i32=1, .max_i32=128},
    {.id="weight_columns", .name="权值列数（参考通道数×历史长度）", .type=ORPHEUS_VALUE_INT, .default_value={.type=ORPHEUS_VALUE_INT, .value.i32=16}, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .readback=true, .persistent=true, .affects_signature=true, .min_i32=1, .max_i32=1024},
    {.id="step_size", .name="归一化学习率", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=8.000000000e-02f}, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .readback=true, .persistent=true, .affects_signature=false, .min_f32=0.000000000e+00f, .max_f32=2.000000000e+00f},
    {.id="retention", .name="权值保留率", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=1.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .readback=true, .persistent=true, .affects_signature=false, .min_f32=0.000000000e+00f, .max_f32=1.000000000e+00f},
    {.id="epsilon", .name="能量正则量", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=1.000000000e-06f}, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .readback=true, .persistent=true, .affects_signature=false, .min_f32=1.000000000e-12f, .max_f32=1.000000000e+00f},
    {.id="weight_limit", .name="每控制通道权值范数上限", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=2.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .readback=true, .persistent=true, .affects_signature=false, .min_f32=0.000000000e+00f, .max_f32=1.000000000e+02f},
    {.id="learning_enabled", .name="学习使能", .type=ORPHEUS_VALUE_BOOL, .default_value={.type=ORPHEUS_VALUE_BOOL, .value.b=true}, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .readback=true, .persistent=true, .affects_signature=false},
    {.id="weight_norm", .name="全权值矩阵Frobenius范数", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=0.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .readback=true, .persistent=false, .affects_signature=false},
    {.id="reference_energy", .name="学习参考历史平方范数", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=0.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .readback=true, .persistent=false, .affects_signature=false},
    {.id="gradient_norm", .name="归一化梯度Frobenius范数", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=0.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .readback=true, .persistent=false, .affects_signature=false},
    {.id="effective_mu", .name="有效更新倍率 μ/(E+ε)", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=0.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .readback=true, .persistent=false, .affects_signature=false},
    {.id="learning_ticks", .name="学习调度次数", .type=ORPHEUS_VALUE_INT, .default_value={.type=ORPHEUS_VALUE_INT, .value.i32=0}, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .readback=true, .persistent=false, .affects_signature=false},
    {.id="updates", .name="权值更新次数", .type=ORPHEUS_VALUE_INT, .default_value={.type=ORPHEUS_VALUE_INT, .value.i32=0}, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .readback=true, .persistent=false, .affects_signature=false},
    {.id="limit_hits", .name="权值上限命中次数（按输出通道）", .type=ORPHEUS_VALUE_INT, .default_value={.type=ORPHEUS_VALUE_INT, .value.i32=0}, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .readback=true, .persistent=false, .affects_signature=false},
};

static const OrpheusComponentDescriptor descriptor = {
    .id="orpheus.builtin.projected_nlms_weights", .version="1.0.0", .abi_version=7,
    .ports=ports, .port_count=5,
    .params=params, .param_count=16,
    .state_size=sizeof(orpheus_builtin_projected_nlms_weights_State), .alignment=_Alignof(orpheus_builtin_projected_nlms_weights_State),
    .scratch_size=0, .latency_samples=0,
    .realtime_safe=true, .supports_inplace=false
};
static const OrpheusComponentDescriptor* get_descriptor(void) { return &descriptor; }

static void snapshot_parameters(const orpheus_builtin_projected_nlms_weights_State* s, orpheus_builtin_projected_nlms_weights_Parameters* p) {
    (void)s; memset(p, 0, sizeof(*p));
    p->references=s->references;
    p->speakers=s->speakers;
    p->length=s->length;
    p->weight_columns=s->weight_columns;
    p->step_size=s->step_size;
    p->retention=s->retention;
    p->epsilon=s->epsilon;
    p->weight_limit=s->weight_limit;
    p->learning_enabled=s->learning_enabled;
    p->weight_norm=s->weight_norm;
    p->reference_energy=s->reference_energy;
    p->gradient_norm=s->gradient_norm;
    p->effective_mu=s->effective_mu;
    p->learning_ticks=s->learning_ticks;
    p->updates=s->updates;
    p->limit_hits=s->limit_hits;
}
static void commit_parameters(orpheus_builtin_projected_nlms_weights_State* s, const orpheus_builtin_projected_nlms_weights_Parameters* p) {
    (void)s; (void)p;
    s->references=p->references;
    s->speakers=p->speakers;
    s->length=p->length;
    s->weight_columns=p->weight_columns;
    s->step_size=p->step_size;
    s->retention=p->retention;
    s->epsilon=p->epsilon;
    s->weight_limit=p->weight_limit;
    s->learning_enabled=p->learning_enabled;
    s->weight_norm=p->weight_norm;
    s->reference_energy=p->reference_energy;
    s->gradient_norm=p->gradient_norm;
    s->effective_mu=p->effective_mu;
    s->learning_ticks=p->learning_ticks;
    s->updates=p->updates;
    s->limit_hits=p->limit_hits;
}
static void default_parameters(orpheus_builtin_projected_nlms_weights_Parameters* p) {
    memset(p, 0, sizeof(*p));
    p->references=1;
    p->speakers=1;
    p->length=16;
    p->weight_columns=16;
    p->step_size=8.000000000e-02f;
    p->retention=1.000000000e+00f;
    p->epsilon=1.000000000e-06f;
    p->weight_limit=2.000000000e+00f;
    p->learning_enabled=true;
    p->weight_norm=0.000000000e+00f;
    p->reference_energy=0.000000000e+00f;
    p->gradient_norm=0.000000000e+00f;
    p->effective_mu=0.000000000e+00f;
    p->learning_ticks=0;
    p->updates=0;
    p->limit_hits=0;
}
static int update_parameter(orpheus_builtin_projected_nlms_weights_Parameters* p, const char* key, const OrpheusValue* value) {
    if (!p || !key || !value) return ORPHEUS_ERR_INVALID_ARG;
    if (strcmp(key, "references") == 0) {
        if (value->type!=ORPHEUS_VALUE_INT) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.i32<1 || value->value.i32>8) return ORPHEUS_ERR_INVALID_ARG;
        p->references=value->value.i32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "speakers") == 0) {
        if (value->type!=ORPHEUS_VALUE_INT) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.i32<1 || value->value.i32>8) return ORPHEUS_ERR_INVALID_ARG;
        p->speakers=value->value.i32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "length") == 0) {
        if (value->type!=ORPHEUS_VALUE_INT) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.i32<1 || value->value.i32>128) return ORPHEUS_ERR_INVALID_ARG;
        p->length=value->value.i32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "weight_columns") == 0) {
        if (value->type!=ORPHEUS_VALUE_INT) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.i32<1 || value->value.i32>1024) return ORPHEUS_ERR_INVALID_ARG;
        p->weight_columns=value->value.i32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "step_size") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.f32<0.000000000e+00f || value->value.f32>2.000000000e+00f) return ORPHEUS_ERR_INVALID_ARG;
        p->step_size=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "retention") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.f32<0.000000000e+00f || value->value.f32>1.000000000e+00f) return ORPHEUS_ERR_INVALID_ARG;
        p->retention=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "epsilon") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.f32<1.000000000e-12f || value->value.f32>1.000000000e+00f) return ORPHEUS_ERR_INVALID_ARG;
        p->epsilon=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "weight_limit") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.f32<0.000000000e+00f || value->value.f32>1.000000000e+02f) return ORPHEUS_ERR_INVALID_ARG;
        p->weight_limit=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "learning_enabled") == 0) {
        if (value->type!=ORPHEUS_VALUE_BOOL) return ORPHEUS_ERR_INVALID_ARG;
        p->learning_enabled=value->value.b;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "weight_norm") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        p->weight_norm=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "reference_energy") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        p->reference_energy=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "gradient_norm") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        p->gradient_norm=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "effective_mu") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        p->effective_mu=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "learning_ticks") == 0) {
        if (value->type!=ORPHEUS_VALUE_INT) return ORPHEUS_ERR_INVALID_ARG;
        p->learning_ticks=value->value.i32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "updates") == 0) {
        if (value->type!=ORPHEUS_VALUE_INT) return ORPHEUS_ERR_INVALID_ARG;
        p->updates=value->value.i32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "limit_hits") == 0) {
        if (value->type!=ORPHEUS_VALUE_INT) return ORPHEUS_ERR_INVALID_ARG;
        p->limit_hits=value->value.i32;
        return ORPHEUS_OK;
    }
    return ORPHEUS_ERR_NOT_FOUND;
}
static int set_parameter(void* state, const char* key, const OrpheusValue* value) {
    orpheus_builtin_projected_nlms_weights_State* s=(orpheus_builtin_projected_nlms_weights_State*)state;
    if (!s || !s->_orpheus_alive || !key || !value) return ORPHEUS_ERR_INVALID_ARG;
    if (strcmp(key, "weight_norm")==0) return ORPHEUS_ERR_UNSUPPORTED;
    if (strcmp(key, "reference_energy")==0) return ORPHEUS_ERR_UNSUPPORTED;
    if (strcmp(key, "gradient_norm")==0) return ORPHEUS_ERR_UNSUPPORTED;
    if (strcmp(key, "effective_mu")==0) return ORPHEUS_ERR_UNSUPPORTED;
    if (strcmp(key, "learning_ticks")==0) return ORPHEUS_ERR_UNSUPPORTED;
    if (strcmp(key, "updates")==0) return ORPHEUS_ERR_UNSUPPORTED;
    if (strcmp(key, "limit_hits")==0) return ORPHEUS_ERR_UNSUPPORTED;
    orpheus_builtin_projected_nlms_weights_Parameters before, candidate; snapshot_parameters(s, &before); candidate=before;
    int result=update_parameter(&candidate, key, value);
    if (result!=ORPHEUS_OK) return result;
    result=orpheus_builtin_projected_nlms_weights_validate(&candidate); if (result!=ORPHEUS_OK) return result;
    commit_parameters(s, &candidate); return ORPHEUS_OK;
}
static int get_parameter(void* state, const char* key, OrpheusValue* value) {
    orpheus_builtin_projected_nlms_weights_State* s=(orpheus_builtin_projected_nlms_weights_State*)state;
    if (!s || !s->_orpheus_alive || !key || !value) return ORPHEUS_ERR_INVALID_ARG;
    if (strcmp(key, "references")==0) {
        value->type=ORPHEUS_VALUE_INT; value->value.i32=s->references; return ORPHEUS_OK;
    }
    if (strcmp(key, "speakers")==0) {
        value->type=ORPHEUS_VALUE_INT; value->value.i32=s->speakers; return ORPHEUS_OK;
    }
    if (strcmp(key, "length")==0) {
        value->type=ORPHEUS_VALUE_INT; value->value.i32=s->length; return ORPHEUS_OK;
    }
    if (strcmp(key, "weight_columns")==0) {
        value->type=ORPHEUS_VALUE_INT; value->value.i32=s->weight_columns; return ORPHEUS_OK;
    }
    if (strcmp(key, "step_size")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->step_size; return ORPHEUS_OK;
    }
    if (strcmp(key, "retention")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->retention; return ORPHEUS_OK;
    }
    if (strcmp(key, "epsilon")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->epsilon; return ORPHEUS_OK;
    }
    if (strcmp(key, "weight_limit")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->weight_limit; return ORPHEUS_OK;
    }
    if (strcmp(key, "learning_enabled")==0) {
        value->type=ORPHEUS_VALUE_BOOL; value->value.b=s->learning_enabled; return ORPHEUS_OK;
    }
    if (strcmp(key, "weight_norm")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->weight_norm; return ORPHEUS_OK;
    }
    if (strcmp(key, "reference_energy")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->reference_energy; return ORPHEUS_OK;
    }
    if (strcmp(key, "gradient_norm")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->gradient_norm; return ORPHEUS_OK;
    }
    if (strcmp(key, "effective_mu")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->effective_mu; return ORPHEUS_OK;
    }
    if (strcmp(key, "learning_ticks")==0) {
        value->type=ORPHEUS_VALUE_INT; value->value.i32=s->learning_ticks; return ORPHEUS_OK;
    }
    if (strcmp(key, "updates")==0) {
        value->type=ORPHEUS_VALUE_INT; value->value.i32=s->updates; return ORPHEUS_OK;
    }
    if (strcmp(key, "limit_hits")==0) {
        value->type=ORPHEUS_VALUE_INT; value->value.i32=s->limit_hits; return ORPHEUS_OK;
    }
    return ORPHEUS_ERR_NOT_FOUND;
}
static int configure_parameters(orpheus_builtin_projected_nlms_weights_Parameters* p, const OrpheusConfig* config) {
    if (!config || (config->param_count && (!config->param_ids || !config->param_values)))
        return ORPHEUS_ERR_INVALID_ARG;
    default_parameters(p);
    for (uint32_t i=0; i<config->param_count; ++i) {
        int result=update_parameter(p, config->param_ids[i], &config->param_values[i]);
        if (result!=ORPHEUS_OK) return result;
    }
    return orpheus_builtin_projected_nlms_weights_validate(p);
}
static int cleanup(orpheus_builtin_projected_nlms_weights_State* s) {
    int result=ORPHEUS_OK;
    if (s->_orpheus_cleanup_pending) {
        s->_orpheus_cleanup_pending=false;
        memset(&s->algorithm, 0, sizeof(s->algorithm));
    }
    return result;
}
static int prepare(void* state, const OrpheusConfig* config) {
    orpheus_builtin_projected_nlms_weights_State* s=(orpheus_builtin_projected_nlms_weights_State*)state;
    if (!s || !s->_orpheus_alive) return ORPHEUS_ERR_INVALID_ARG;
    orpheus_builtin_projected_nlms_weights_Parameters candidate; int result=configure_parameters(&candidate, config);
    if (result!=ORPHEUS_OK) return result;
    result=cleanup(s); if (result!=ORPHEUS_OK) return result;
    commit_parameters(s, &candidate);
    s->_orpheus_cleanup_pending=true;
    result=orpheus_builtin_projected_nlms_weights_prepare(s, config);
    if (result!=ORPHEUS_OK) { (void)cleanup(s); return result; }
    return ORPHEUS_OK;
}
static int create(void** state, const OrpheusConfig* config) {
    if (!state) return ORPHEUS_ERR_INVALID_ARG;
    *state=NULL;
    if (!config || !config->state_block) return ORPHEUS_ERR_INVALID_ARG;
    if ((uintptr_t)config->state_block % descriptor.alignment) return ORPHEUS_ERR_INVALID_ARG;
    orpheus_builtin_projected_nlms_weights_Parameters candidate; int result=configure_parameters(&candidate, config);
    if (result!=ORPHEUS_OK) return result;
    orpheus_builtin_projected_nlms_weights_State* s=(orpheus_builtin_projected_nlms_weights_State*)config->state_block;
    memset(s, 0, sizeof(*s)); commit_parameters(s, &candidate);
    s->_orpheus_alive=true; *state=s; return ORPHEUS_OK;
}
static int destroy(void* state) {
    orpheus_builtin_projected_nlms_weights_State* s=(orpheus_builtin_projected_nlms_weights_State*)state;
    if (!s) return ORPHEUS_ERR_INVALID_ARG;
    if (!s->_orpheus_alive) return ORPHEUS_OK;
    int result=cleanup(s); s->_orpheus_alive=false; return result;
}
static int reset(void* state) {
    orpheus_builtin_projected_nlms_weights_State* s=(orpheus_builtin_projected_nlms_weights_State*)state;
    if (!s || !s->_orpheus_alive) return ORPHEUS_ERR_INVALID_ARG;
    return orpheus_builtin_projected_nlms_weights_reset(s);
}
static int register_slots(void* state, const OrpheusRegistry* reg) {
    orpheus_builtin_projected_nlms_weights_State* s=(orpheus_builtin_projected_nlms_weights_State*)state;
    if (!s || !s->_orpheus_alive || !reg || !reg->add) return ORPHEUS_ERR_INVALID_ARG;
    if (ORPHEUS_REG_SLOT(reg, s, references, ORPHEUS_SLOT_SETTING, "references", "参考通道数", ORPHEUS_VALUE_INT, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT | ORPHEUS_SLOT_AFFECTS_SIGNATURE, .min_i32=1, .max_i32=8)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, speakers, ORPHEUS_SLOT_SETTING, "speakers", "控制输出通道数", ORPHEUS_VALUE_INT, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT | ORPHEUS_SLOT_AFFECTS_SIGNATURE, .min_i32=1, .max_i32=8)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, length, ORPHEUS_SLOT_SETTING, "length", "每参考历史长度", ORPHEUS_VALUE_INT, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT | ORPHEUS_SLOT_AFFECTS_SIGNATURE, .min_i32=1, .max_i32=128)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, weight_columns, ORPHEUS_SLOT_SETTING, "weight_columns", "权值列数（参考通道数×历史长度）", ORPHEUS_VALUE_INT, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT | ORPHEUS_SLOT_AFFECTS_SIGNATURE, .min_i32=1, .max_i32=1024)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, step_size, ORPHEUS_SLOT_SETTING, "step_size", "归一化学习率", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .min_f32=0.000000000e+00f, .max_f32=2.000000000e+00f)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, retention, ORPHEUS_SLOT_SETTING, "retention", "权值保留率", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .min_f32=0.000000000e+00f, .max_f32=1.000000000e+00f)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, epsilon, ORPHEUS_SLOT_SETTING, "epsilon", "能量正则量", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .min_f32=1.000000000e-12f, .max_f32=1.000000000e+00f)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, weight_limit, ORPHEUS_SLOT_SETTING, "weight_limit", "每控制通道权值范数上限", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .min_f32=0.000000000e+00f, .max_f32=1.000000000e+02f)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, learning_enabled, ORPHEUS_SLOT_SETTING, "learning_enabled", "学习使能", ORPHEUS_VALUE_BOOL, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, weight_norm, ORPHEUS_SLOT_PROBE, "weight_norm", "全权值矩阵Frobenius范数", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .flags=ORPHEUS_SLOT_READBACK)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, reference_energy, ORPHEUS_SLOT_PROBE, "reference_energy", "学习参考历史平方范数", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .flags=ORPHEUS_SLOT_READBACK)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, gradient_norm, ORPHEUS_SLOT_PROBE, "gradient_norm", "归一化梯度Frobenius范数", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .flags=ORPHEUS_SLOT_READBACK)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, effective_mu, ORPHEUS_SLOT_PROBE, "effective_mu", "有效更新倍率 μ/(E+ε)", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .flags=ORPHEUS_SLOT_READBACK)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, learning_ticks, ORPHEUS_SLOT_PROBE, "learning_ticks", "学习调度次数", ORPHEUS_VALUE_INT, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .flags=ORPHEUS_SLOT_READBACK)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, updates, ORPHEUS_SLOT_PROBE, "updates", "权值更新次数", ORPHEUS_VALUE_INT, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .flags=ORPHEUS_SLOT_READBACK)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, limit_hits, ORPHEUS_SLOT_PROBE, "limit_hits", "权值上限命中次数（按输出通道）", ORPHEUS_VALUE_INT, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .flags=ORPHEUS_SLOT_READBACK)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    return ORPHEUS_OK;
}
static int valid_buffer(const OrpheusBuffer* buffer, uint32_t channels,
        OrpheusSampleFormat format, size_t sample_size, size_t alignment) {
    return !buffer || (buffer->format == format && buffer->interleaved
        && buffer->channels == channels && channels > 0
        && buffer->frame_count <= buffer->frame_capacity
        && (!buffer->frame_capacity || buffer->data)
        && (!buffer->data || (uintptr_t)buffer->data % alignment == 0)
        && (size_t)buffer->frame_capacity <= SIZE_MAX / sample_size / channels);
}
static int process(void* state, const OrpheusProcessContext* ctx) {
    orpheus_builtin_projected_nlms_weights_State* s=(orpheus_builtin_projected_nlms_weights_State*)state;
    orpheus_builtin_projected_nlms_weights_IO io={0};
    if (!s || !s->_orpheus_alive || !ctx) return ORPHEUS_ERR_INVALID_ARG;
    io.read.input_index=0;
    if (ctx->inputs && ctx->input_count>(0) && ctx->inputs[0])
        return ORPHEUS_ERR_INVALID_ARG;
    io.read.delivery=ctx->trigger_input==(0) ? ctx->delivery : NULL;
    if (io.read.delivery && io.read.delivery->buffer) return ORPHEUS_ERR_INVALID_ARG;
    double _orpheus_payload_history=(double)(s->length);
    if (!isfinite(_orpheus_payload_history) || _orpheus_payload_history < 1
            || _orpheus_payload_history > UINT32_MAX || _orpheus_payload_history != (uint32_t)_orpheus_payload_history)
        return ORPHEUS_ERR_INVALID_ARG;
    io.history.input_index=1;
    io.history.buffer=(ctx->inputs && ctx->input_count > (1)) ? ctx->inputs[1] : NULL;
    if (!valid_buffer(io.history.buffer, (uint32_t)(s->references),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.history.samples=io.history.buffer ? (const float*)io.history.buffer->data : NULL;
    if (io.history.buffer && io.history.buffer->frame_count != (uint32_t)_orpheus_payload_history)
        return ORPHEUS_ERR_INVALID_ARG;
    double _orpheus_payload_error=(double)(1);
    if (!isfinite(_orpheus_payload_error) || _orpheus_payload_error < 1
            || _orpheus_payload_error > UINT32_MAX || _orpheus_payload_error != (uint32_t)_orpheus_payload_error)
        return ORPHEUS_ERR_INVALID_ARG;
    io.error.input_index=2;
    io.error.buffer=(ctx->inputs && ctx->input_count > (2)) ? ctx->inputs[2] : NULL;
    if (!valid_buffer(io.error.buffer, (uint32_t)(s->speakers),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.error.samples=io.error.buffer ? (const float*)io.error.buffer->data : NULL;
    if (io.error.buffer && io.error.buffer->frame_count != (uint32_t)_orpheus_payload_error)
        return ORPHEUS_ERR_INVALID_ARG;
    io.learn.input_index=3;
    if (ctx->inputs && ctx->input_count>(3) && ctx->inputs[3])
        return ORPHEUS_ERR_INVALID_ARG;
    io.learn.delivery=ctx->trigger_input==(3) ? ctx->delivery : NULL;
    if (io.learn.delivery && io.learn.delivery->buffer) return ORPHEUS_ERR_INVALID_ARG;
    double _orpheus_payload_out=(double)(s->weight_columns);
    if (!isfinite(_orpheus_payload_out) || _orpheus_payload_out < 1
            || _orpheus_payload_out > UINT32_MAX || _orpheus_payload_out != (uint32_t)_orpheus_payload_out)
        return ORPHEUS_ERR_INVALID_ARG;
    io.out.active=true;
    io.out.drive_port_no=1u;
    io.out.buffer=(ctx->outputs && ctx->output_count > (0)) ? ctx->outputs[0] : NULL;
    if (!valid_buffer(io.out.buffer, (uint32_t)(s->speakers),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.out.samples=io.out.buffer ? (float*)io.out.buffer->data : NULL;
    if (io.out.buffer) {
        if ((uint32_t)_orpheus_payload_out > io.out.buffer->frame_capacity) return ORPHEUS_ERR_INVALID_ARG;
        io.out.buffer->frame_count=(uint32_t)_orpheus_payload_out;
    }
    io.out.delivery=(OrpheusDelivery){.buffer=io.out.buffer, .frame_index=ctx->frame_index,
        .epoch=ctx->epoch, .timeline_flags=ctx->timeline_flags};
    return orpheus_builtin_projected_nlms_weights_algorithm(s, &io, ctx);
}
static const OrpheusComponentInterface interface = {
    .get_descriptor=get_descriptor, .create=create, .destroy=destroy,
    .prepare=prepare, .reset=reset, .process=process,
    .set_parameter=set_parameter, .get_parameter=get_parameter, .register_slots=register_slots,
    .hook=NULL
};
#ifndef ORPHEUS_ENTRY_NAME
#define ORPHEUS_ENTRY_NAME orpheus_get_interface
#endif
ORPHEUS_API const OrpheusComponentInterface* ORPHEUS_ENTRY_NAME(void) { return &interface; }
