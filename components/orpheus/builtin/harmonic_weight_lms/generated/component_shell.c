#include "component_state.h"
#include <string.h>
#include <math.h>

static const OrpheusPort ports[] = {
    {.id="read", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_TRIGGER, .sample_format=ORPHEUS_FORMAT_F32, .channels=0, .sample_rate=0, .block_size=0, .is_variable=false, .channels_param=NULL},
    {.id="baseband", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_BULK, .sample_format=ORPHEUS_FORMAT_F32, .channels=1, .sample_rate=0, .block_size=2, .is_variable=false, .channels_param=NULL},
    {.id="frequency", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_BULK, .sample_format=ORPHEUS_FORMAT_F32, .channels=1, .sample_rate=0, .block_size=1, .is_variable=false, .channels_param=NULL},
    {.id="learn", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_TRIGGER, .sample_format=ORPHEUS_FORMAT_F32, .channels=0, .sample_rate=0, .block_size=0, .is_variable=false, .channels_param=NULL},
    {.id="out", .direction=ORPHEUS_PORT_OUTPUT, .type=ORPHEUS_PORT_BULK, .sample_format=ORPHEUS_FORMAT_F32, .channels=1, .sample_rate=0, .block_size=2, .is_variable=false, .channels_param=NULL},
};

static const OrpheusParameter params[] = {
    {.id="step_size", .name="归一化学习率", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=1.800000000e-02f}, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .readback=true, .persistent=true, .affects_signature=false, .min_f32=0.000000000e+00f, .max_f32=2.000000000e+00f},
    {.id="retention", .name="慢拍权值保留率", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=1.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .readback=true, .persistent=true, .affects_signature=false, .min_f32=0.000000000e+00f, .max_f32=1.000000000e+00f},
    {.id="estimated_gain", .name="估计次级路径线性增益", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=5.000000000e-01f}, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .readback=true, .persistent=true, .affects_signature=false, .min_f32=-1.000000000e+01f, .max_f32=1.000000000e+01f},
    {.id="estimated_delay_samples", .name="估计总次级路径延迟", .type=ORPHEUS_VALUE_INT, .default_value={.type=ORPHEUS_VALUE_INT, .value.i32=36}, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .readback=true, .persistent=true, .affects_signature=false, .min_i32=0, .max_i32=192000},
    {.id="epsilon", .name="归一化正则项", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=1.000000000e-06f}, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .readback=true, .persistent=true, .affects_signature=false, .min_f32=1.000000000e-12f, .max_f32=1.000000000e+00f},
    {.id="weight_limit", .name="复权值模长上限", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=8.000000000e-01f}, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .readback=true, .persistent=true, .affects_signature=false, .min_f32=0.000000000e+00f, .max_f32=1.000000000e+02f},
    {.id="learning_enabled", .name="学习使能", .type=ORPHEUS_VALUE_BOOL, .default_value={.type=ORPHEUS_VALUE_BOOL, .value.b=true}, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .readback=true, .persistent=true, .affects_signature=false},
    {.id="weight_re", .name="W实部", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=0.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .readback=true, .persistent=false, .affects_signature=false},
    {.id="weight_im", .name="W虚部", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=0.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .readback=true, .persistent=false, .affects_signature=false},
    {.id="weight_norm", .name="权值模长", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=0.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .readback=true, .persistent=false, .affects_signature=false},
    {.id="gradient_re", .name="归一化梯度实部", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=0.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .readback=true, .persistent=false, .affects_signature=false},
    {.id="gradient_im", .name="归一化梯度虚部", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=0.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .readback=true, .persistent=false, .affects_signature=false},
    {.id="path_re", .name="估计频响实部", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=0.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .readback=true, .persistent=false, .affects_signature=false},
    {.id="path_im", .name="估计频响虚部", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=0.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .readback=true, .persistent=false, .affects_signature=false},
    {.id="effective_mu", .name="本次有效步长", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=0.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .readback=true, .persistent=false, .affects_signature=false},
    {.id="updates", .name="权值更新次数", .type=ORPHEUS_VALUE_INT, .default_value={.type=ORPHEUS_VALUE_INT, .value.i32=0}, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .readback=true, .persistent=false, .affects_signature=false},
    {.id="learning_ticks", .name="慢拍调用次数", .type=ORPHEUS_VALUE_INT, .default_value={.type=ORPHEUS_VALUE_INT, .value.i32=0}, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .readback=true, .persistent=false, .affects_signature=false},
    {.id="limit_hits", .name="权值限幅次数", .type=ORPHEUS_VALUE_INT, .default_value={.type=ORPHEUS_VALUE_INT, .value.i32=0}, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .readback=true, .persistent=false, .affects_signature=false},
};

static const OrpheusComponentDescriptor descriptor = {
    .id="orpheus.builtin.harmonic_weight_lms", .version="1.0.0", .abi_version=7,
    .ports=ports, .port_count=5,
    .params=params, .param_count=18,
    .state_size=sizeof(orpheus_builtin_harmonic_weight_lms_State), .alignment=_Alignof(orpheus_builtin_harmonic_weight_lms_State),
    .scratch_size=0, .latency_samples=0,
    .realtime_safe=true, .supports_inplace=false
};
static const OrpheusComponentDescriptor* get_descriptor(void) { return &descriptor; }

typedef struct orpheus_builtin_harmonic_weight_lms_Parameters {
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
} orpheus_builtin_harmonic_weight_lms_Parameters;
static void snapshot_parameters(const orpheus_builtin_harmonic_weight_lms_State* s, orpheus_builtin_harmonic_weight_lms_Parameters* p) {
    (void)s; memset(p, 0, sizeof(*p));
    p->step_size=s->step_size;
    p->retention=s->retention;
    p->estimated_gain=s->estimated_gain;
    p->estimated_delay_samples=s->estimated_delay_samples;
    p->epsilon=s->epsilon;
    p->weight_limit=s->weight_limit;
    p->learning_enabled=s->learning_enabled;
    p->weight_re=s->weight_re;
    p->weight_im=s->weight_im;
    p->weight_norm=s->weight_norm;
    p->gradient_re=s->gradient_re;
    p->gradient_im=s->gradient_im;
    p->path_re=s->path_re;
    p->path_im=s->path_im;
    p->effective_mu=s->effective_mu;
    p->updates=s->updates;
    p->learning_ticks=s->learning_ticks;
    p->limit_hits=s->limit_hits;
}
static void commit_parameters(orpheus_builtin_harmonic_weight_lms_State* s, const orpheus_builtin_harmonic_weight_lms_Parameters* p) {
    (void)s; (void)p;
    s->step_size=p->step_size;
    s->retention=p->retention;
    s->estimated_gain=p->estimated_gain;
    s->estimated_delay_samples=p->estimated_delay_samples;
    s->epsilon=p->epsilon;
    s->weight_limit=p->weight_limit;
    s->learning_enabled=p->learning_enabled;
    s->weight_re=p->weight_re;
    s->weight_im=p->weight_im;
    s->weight_norm=p->weight_norm;
    s->gradient_re=p->gradient_re;
    s->gradient_im=p->gradient_im;
    s->path_re=p->path_re;
    s->path_im=p->path_im;
    s->effective_mu=p->effective_mu;
    s->updates=p->updates;
    s->learning_ticks=p->learning_ticks;
    s->limit_hits=p->limit_hits;
}
static void default_parameters(orpheus_builtin_harmonic_weight_lms_Parameters* p) {
    memset(p, 0, sizeof(*p));
    p->step_size=1.800000000e-02f;
    p->retention=1.000000000e+00f;
    p->estimated_gain=5.000000000e-01f;
    p->estimated_delay_samples=36;
    p->epsilon=1.000000000e-06f;
    p->weight_limit=8.000000000e-01f;
    p->learning_enabled=true;
    p->weight_re=0.000000000e+00f;
    p->weight_im=0.000000000e+00f;
    p->weight_norm=0.000000000e+00f;
    p->gradient_re=0.000000000e+00f;
    p->gradient_im=0.000000000e+00f;
    p->path_re=0.000000000e+00f;
    p->path_im=0.000000000e+00f;
    p->effective_mu=0.000000000e+00f;
    p->updates=0;
    p->learning_ticks=0;
    p->limit_hits=0;
}
static int update_parameter(orpheus_builtin_harmonic_weight_lms_Parameters* p, const char* key, const OrpheusValue* value) {
    if (!p || !key || !value) return ORPHEUS_ERR_INVALID_ARG;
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
    if (strcmp(key, "estimated_gain") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.f32<-1.000000000e+01f || value->value.f32>1.000000000e+01f) return ORPHEUS_ERR_INVALID_ARG;
        p->estimated_gain=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "estimated_delay_samples") == 0) {
        if (value->type!=ORPHEUS_VALUE_INT) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.i32<0 || value->value.i32>192000) return ORPHEUS_ERR_INVALID_ARG;
        p->estimated_delay_samples=value->value.i32;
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
    if (strcmp(key, "weight_re") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        p->weight_re=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "weight_im") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        p->weight_im=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "weight_norm") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        p->weight_norm=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "gradient_re") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        p->gradient_re=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "gradient_im") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        p->gradient_im=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "path_re") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        p->path_re=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "path_im") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        p->path_im=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "effective_mu") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        p->effective_mu=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "updates") == 0) {
        if (value->type!=ORPHEUS_VALUE_INT) return ORPHEUS_ERR_INVALID_ARG;
        p->updates=value->value.i32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "learning_ticks") == 0) {
        if (value->type!=ORPHEUS_VALUE_INT) return ORPHEUS_ERR_INVALID_ARG;
        p->learning_ticks=value->value.i32;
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
    orpheus_builtin_harmonic_weight_lms_State* s=(orpheus_builtin_harmonic_weight_lms_State*)state;
    if (!s || !s->_orpheus_alive || !key || !value) return ORPHEUS_ERR_INVALID_ARG;
    if (strcmp(key, "weight_re")==0) return ORPHEUS_ERR_UNSUPPORTED;
    if (strcmp(key, "weight_im")==0) return ORPHEUS_ERR_UNSUPPORTED;
    if (strcmp(key, "weight_norm")==0) return ORPHEUS_ERR_UNSUPPORTED;
    if (strcmp(key, "gradient_re")==0) return ORPHEUS_ERR_UNSUPPORTED;
    if (strcmp(key, "gradient_im")==0) return ORPHEUS_ERR_UNSUPPORTED;
    if (strcmp(key, "path_re")==0) return ORPHEUS_ERR_UNSUPPORTED;
    if (strcmp(key, "path_im")==0) return ORPHEUS_ERR_UNSUPPORTED;
    if (strcmp(key, "effective_mu")==0) return ORPHEUS_ERR_UNSUPPORTED;
    if (strcmp(key, "updates")==0) return ORPHEUS_ERR_UNSUPPORTED;
    if (strcmp(key, "learning_ticks")==0) return ORPHEUS_ERR_UNSUPPORTED;
    if (strcmp(key, "limit_hits")==0) return ORPHEUS_ERR_UNSUPPORTED;
    orpheus_builtin_harmonic_weight_lms_Parameters before, candidate; snapshot_parameters(s, &before); candidate=before;
    int result=update_parameter(&candidate, key, value);
    if (result!=ORPHEUS_OK) return result;
    commit_parameters(s, &candidate); return ORPHEUS_OK;
}
static int get_parameter(void* state, const char* key, OrpheusValue* value) {
    orpheus_builtin_harmonic_weight_lms_State* s=(orpheus_builtin_harmonic_weight_lms_State*)state;
    if (!s || !s->_orpheus_alive || !key || !value) return ORPHEUS_ERR_INVALID_ARG;
    if (strcmp(key, "step_size")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->step_size; return ORPHEUS_OK;
    }
    if (strcmp(key, "retention")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->retention; return ORPHEUS_OK;
    }
    if (strcmp(key, "estimated_gain")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->estimated_gain; return ORPHEUS_OK;
    }
    if (strcmp(key, "estimated_delay_samples")==0) {
        value->type=ORPHEUS_VALUE_INT; value->value.i32=s->estimated_delay_samples; return ORPHEUS_OK;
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
    if (strcmp(key, "weight_re")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->weight_re; return ORPHEUS_OK;
    }
    if (strcmp(key, "weight_im")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->weight_im; return ORPHEUS_OK;
    }
    if (strcmp(key, "weight_norm")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->weight_norm; return ORPHEUS_OK;
    }
    if (strcmp(key, "gradient_re")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->gradient_re; return ORPHEUS_OK;
    }
    if (strcmp(key, "gradient_im")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->gradient_im; return ORPHEUS_OK;
    }
    if (strcmp(key, "path_re")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->path_re; return ORPHEUS_OK;
    }
    if (strcmp(key, "path_im")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->path_im; return ORPHEUS_OK;
    }
    if (strcmp(key, "effective_mu")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->effective_mu; return ORPHEUS_OK;
    }
    if (strcmp(key, "updates")==0) {
        value->type=ORPHEUS_VALUE_INT; value->value.i32=s->updates; return ORPHEUS_OK;
    }
    if (strcmp(key, "learning_ticks")==0) {
        value->type=ORPHEUS_VALUE_INT; value->value.i32=s->learning_ticks; return ORPHEUS_OK;
    }
    if (strcmp(key, "limit_hits")==0) {
        value->type=ORPHEUS_VALUE_INT; value->value.i32=s->limit_hits; return ORPHEUS_OK;
    }
    return ORPHEUS_ERR_NOT_FOUND;
}
static int configure_parameters(orpheus_builtin_harmonic_weight_lms_Parameters* p, const OrpheusConfig* config) {
    if (!config || (config->param_count && (!config->param_ids || !config->param_values)))
        return ORPHEUS_ERR_INVALID_ARG;
    default_parameters(p);
    for (uint32_t i=0; i<config->param_count; ++i) {
        int result=update_parameter(p, config->param_ids[i], &config->param_values[i]);
        if (result!=ORPHEUS_OK) return result;
    }
    return ORPHEUS_OK;
}
static int cleanup(orpheus_builtin_harmonic_weight_lms_State* s) {
    int result=ORPHEUS_OK;
    if (s->_orpheus_cleanup_pending) {
        s->_orpheus_cleanup_pending=false;
        memset(&s->algorithm, 0, sizeof(s->algorithm));
    }
    return result;
}
static int prepare(void* state, const OrpheusConfig* config) {
    orpheus_builtin_harmonic_weight_lms_State* s=(orpheus_builtin_harmonic_weight_lms_State*)state;
    if (!s || !s->_orpheus_alive) return ORPHEUS_ERR_INVALID_ARG;
    orpheus_builtin_harmonic_weight_lms_Parameters candidate; int result=configure_parameters(&candidate, config);
    if (result!=ORPHEUS_OK) return result;
    result=cleanup(s); if (result!=ORPHEUS_OK) return result;
    commit_parameters(s, &candidate);
    s->_orpheus_cleanup_pending=true;
    result=orpheus_builtin_harmonic_weight_lms_prepare(s, config);
    if (result!=ORPHEUS_OK) { (void)cleanup(s); return result; }
    return ORPHEUS_OK;
}
static int create(void** state, const OrpheusConfig* config) {
    if (!state) return ORPHEUS_ERR_INVALID_ARG;
    *state=NULL;
    if (!config || !config->state_block) return ORPHEUS_ERR_INVALID_ARG;
    if ((uintptr_t)config->state_block % descriptor.alignment) return ORPHEUS_ERR_INVALID_ARG;
    orpheus_builtin_harmonic_weight_lms_Parameters candidate; int result=configure_parameters(&candidate, config);
    if (result!=ORPHEUS_OK) return result;
    orpheus_builtin_harmonic_weight_lms_State* s=(orpheus_builtin_harmonic_weight_lms_State*)config->state_block;
    memset(s, 0, sizeof(*s)); commit_parameters(s, &candidate);
    s->_orpheus_alive=true; *state=s; return ORPHEUS_OK;
}
static int destroy(void* state) {
    orpheus_builtin_harmonic_weight_lms_State* s=(orpheus_builtin_harmonic_weight_lms_State*)state;
    if (!s) return ORPHEUS_ERR_INVALID_ARG;
    if (!s->_orpheus_alive) return ORPHEUS_OK;
    int result=cleanup(s); s->_orpheus_alive=false; return result;
}
static int reset(void* state) {
    orpheus_builtin_harmonic_weight_lms_State* s=(orpheus_builtin_harmonic_weight_lms_State*)state;
    if (!s || !s->_orpheus_alive) return ORPHEUS_ERR_INVALID_ARG;
    return orpheus_builtin_harmonic_weight_lms_reset(s);
}
static int register_slots(void* state, const OrpheusRegistry* reg) {
    orpheus_builtin_harmonic_weight_lms_State* s=(orpheus_builtin_harmonic_weight_lms_State*)state;
    if (!s || !s->_orpheus_alive || !reg || !reg->add) return ORPHEUS_ERR_INVALID_ARG;
    if (ORPHEUS_REG_SLOT(reg, s, step_size, ORPHEUS_SLOT_SETTING, "step_size", "归一化学习率", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .min_f32=0.000000000e+00f, .max_f32=2.000000000e+00f)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, retention, ORPHEUS_SLOT_SETTING, "retention", "慢拍权值保留率", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .min_f32=0.000000000e+00f, .max_f32=1.000000000e+00f)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, estimated_gain, ORPHEUS_SLOT_SETTING, "estimated_gain", "估计次级路径线性增益", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .min_f32=-1.000000000e+01f, .max_f32=1.000000000e+01f)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, estimated_delay_samples, ORPHEUS_SLOT_SETTING, "estimated_delay_samples", "估计总次级路径延迟", ORPHEUS_VALUE_INT, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .min_i32=0, .max_i32=192000)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, epsilon, ORPHEUS_SLOT_SETTING, "epsilon", "归一化正则项", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .min_f32=1.000000000e-12f, .max_f32=1.000000000e+00f)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, weight_limit, ORPHEUS_SLOT_SETTING, "weight_limit", "复权值模长上限", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .min_f32=0.000000000e+00f, .max_f32=1.000000000e+02f)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, learning_enabled, ORPHEUS_SLOT_SETTING, "learning_enabled", "学习使能", ORPHEUS_VALUE_BOOL, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, weight_re, ORPHEUS_SLOT_PROBE, "weight_re", "W实部", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .flags=ORPHEUS_SLOT_READBACK)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, weight_im, ORPHEUS_SLOT_PROBE, "weight_im", "W虚部", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .flags=ORPHEUS_SLOT_READBACK)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, weight_norm, ORPHEUS_SLOT_PROBE, "weight_norm", "权值模长", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .flags=ORPHEUS_SLOT_READBACK)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, gradient_re, ORPHEUS_SLOT_PROBE, "gradient_re", "归一化梯度实部", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .flags=ORPHEUS_SLOT_READBACK)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, gradient_im, ORPHEUS_SLOT_PROBE, "gradient_im", "归一化梯度虚部", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .flags=ORPHEUS_SLOT_READBACK)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, path_re, ORPHEUS_SLOT_PROBE, "path_re", "估计频响实部", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .flags=ORPHEUS_SLOT_READBACK)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, path_im, ORPHEUS_SLOT_PROBE, "path_im", "估计频响虚部", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .flags=ORPHEUS_SLOT_READBACK)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, effective_mu, ORPHEUS_SLOT_PROBE, "effective_mu", "本次有效步长", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .flags=ORPHEUS_SLOT_READBACK)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, updates, ORPHEUS_SLOT_PROBE, "updates", "权值更新次数", ORPHEUS_VALUE_INT, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .flags=ORPHEUS_SLOT_READBACK)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, learning_ticks, ORPHEUS_SLOT_PROBE, "learning_ticks", "慢拍调用次数", ORPHEUS_VALUE_INT, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .flags=ORPHEUS_SLOT_READBACK)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, limit_hits, ORPHEUS_SLOT_PROBE, "limit_hits", "权值限幅次数", ORPHEUS_VALUE_INT, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="", .flags=ORPHEUS_SLOT_READBACK)==ORPHEUS_SLOT_ID_INVALID)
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
    orpheus_builtin_harmonic_weight_lms_State* s=(orpheus_builtin_harmonic_weight_lms_State*)state;
    orpheus_builtin_harmonic_weight_lms_IO io={0};
    if (!s || !s->_orpheus_alive || !ctx) return ORPHEUS_ERR_INVALID_ARG;
    io.read.input_index=0;
    if (ctx->inputs && ctx->input_count>(0) && ctx->inputs[0])
        return ORPHEUS_ERR_INVALID_ARG;
    io.read.delivery=ctx->trigger_input==(0) ? ctx->delivery : NULL;
    if (io.read.delivery && io.read.delivery->buffer) return ORPHEUS_ERR_INVALID_ARG;
    double _orpheus_payload_baseband=(double)(2);
    if (!isfinite(_orpheus_payload_baseband) || _orpheus_payload_baseband < 1
            || _orpheus_payload_baseband > UINT32_MAX || _orpheus_payload_baseband != (uint32_t)_orpheus_payload_baseband)
        return ORPHEUS_ERR_INVALID_ARG;
    io.baseband.input_index=1;
    io.baseband.buffer=(ctx->inputs && ctx->input_count > (1)) ? ctx->inputs[1] : NULL;
    if (!valid_buffer(io.baseband.buffer, (uint32_t)(1),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.baseband.samples=io.baseband.buffer ? (const float*)io.baseband.buffer->data : NULL;
    if (io.baseband.buffer && io.baseband.buffer->frame_count != (uint32_t)_orpheus_payload_baseband)
        return ORPHEUS_ERR_INVALID_ARG;
    double _orpheus_payload_frequency=(double)(1);
    if (!isfinite(_orpheus_payload_frequency) || _orpheus_payload_frequency < 1
            || _orpheus_payload_frequency > UINT32_MAX || _orpheus_payload_frequency != (uint32_t)_orpheus_payload_frequency)
        return ORPHEUS_ERR_INVALID_ARG;
    io.frequency.input_index=2;
    io.frequency.buffer=(ctx->inputs && ctx->input_count > (2)) ? ctx->inputs[2] : NULL;
    if (!valid_buffer(io.frequency.buffer, (uint32_t)(1),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.frequency.samples=io.frequency.buffer ? (const float*)io.frequency.buffer->data : NULL;
    if (io.frequency.buffer && io.frequency.buffer->frame_count != (uint32_t)_orpheus_payload_frequency)
        return ORPHEUS_ERR_INVALID_ARG;
    io.learn.input_index=3;
    if (ctx->inputs && ctx->input_count>(3) && ctx->inputs[3])
        return ORPHEUS_ERR_INVALID_ARG;
    io.learn.delivery=ctx->trigger_input==(3) ? ctx->delivery : NULL;
    if (io.learn.delivery && io.learn.delivery->buffer) return ORPHEUS_ERR_INVALID_ARG;
    double _orpheus_payload_out=(double)(2);
    if (!isfinite(_orpheus_payload_out) || _orpheus_payload_out < 1
            || _orpheus_payload_out > UINT32_MAX || _orpheus_payload_out != (uint32_t)_orpheus_payload_out)
        return ORPHEUS_ERR_INVALID_ARG;
    io.out.active=true;
    io.out.drive_port_no=1u;
    io.out.buffer=(ctx->outputs && ctx->output_count > (0)) ? ctx->outputs[0] : NULL;
    if (!valid_buffer(io.out.buffer, (uint32_t)(1),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.out.samples=io.out.buffer ? (float*)io.out.buffer->data : NULL;
    if (io.out.buffer) {
        if ((uint32_t)_orpheus_payload_out > io.out.buffer->frame_capacity) return ORPHEUS_ERR_INVALID_ARG;
        io.out.buffer->frame_count=(uint32_t)_orpheus_payload_out;
    }
    io.out.delivery=(OrpheusDelivery){.buffer=io.out.buffer, .frame_index=ctx->frame_index,
        .epoch=ctx->epoch, .timeline_flags=ctx->timeline_flags};
    return orpheus_builtin_harmonic_weight_lms_algorithm(s, &io, ctx);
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
