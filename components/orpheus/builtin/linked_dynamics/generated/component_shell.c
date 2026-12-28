#include "component_state.h"
#include <string.h>
#include <math.h>

static const OrpheusPort ports[] = {
    {.id="in", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_AUDIO, .sample_format=ORPHEUS_FORMAT_F32, .channels=0, .sample_rate=0, .block_size=0, .is_variable=true, .channels_param="channels"},
    {.id="key", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_AUDIO, .sample_format=ORPHEUS_FORMAT_F32, .channels=0, .sample_rate=0, .block_size=0, .is_variable=true, .channels_param="key_channels"},
    {.id="out", .direction=ORPHEUS_PORT_OUTPUT, .type=ORPHEUS_PORT_AUDIO, .sample_format=ORPHEUS_FORMAT_F32, .channels=0, .sample_rate=0, .block_size=0, .is_variable=true, .channels_param="channels"},
    {.id="threshold_db_slot", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_BULK, .sample_format=ORPHEUS_FORMAT_F32, .channels=1, .sample_rate=0, .block_size=1, .is_variable=false, .channels_param=NULL},
    {.id="ratio_slot", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_BULK, .sample_format=ORPHEUS_FORMAT_F32, .channels=1, .sample_rate=0, .block_size=1, .is_variable=false, .channels_param=NULL},
    {.id="attack_ms_slot", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_BULK, .sample_format=ORPHEUS_FORMAT_F32, .channels=1, .sample_rate=0, .block_size=1, .is_variable=false, .channels_param=NULL},
    {.id="release_ms_slot", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_BULK, .sample_format=ORPHEUS_FORMAT_F32, .channels=1, .sample_rate=0, .block_size=1, .is_variable=false, .channels_param=NULL},
    {.id="peak_release_ms_slot", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_BULK, .sample_format=ORPHEUS_FORMAT_F32, .channels=1, .sample_rate=0, .block_size=1, .is_variable=false, .channels_param=NULL},
};

static const OrpheusParameter params[] = {
    {.id="channels", .name="主通道数", .type=ORPHEUS_VALUE_INT, .default_value={.type=ORPHEUS_VALUE_INT, .value.i32=2}, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .readback=true, .persistent=true, .affects_signature=true, .min_i32=1, .max_i32=32},
    {.id="external_key", .name="启用外部同步侧链", .type=ORPHEUS_VALUE_BOOL, .default_value={.type=ORPHEUS_VALUE_BOOL, .value.b=false}, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .readback=true, .persistent=true, .affects_signature=false},
    {.id="key_channels", .name="外部侧链通道数", .type=ORPHEUS_VALUE_INT, .default_value={.type=ORPHEUS_VALUE_INT, .value.i32=1}, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .readback=true, .persistent=true, .affects_signature=true, .min_i32=1, .max_i32=32},
    {.id="threshold_db", .name="压缩阈值", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=-1.800000000e+01f}, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="dBFS", .readback=true, .persistent=true, .affects_signature=false, .min_f32=-9.600000000e+01f, .max_f32=0.000000000e+00f},
    {.id="ratio", .name="压缩比（1 仅限幅）", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=4.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .readback=true, .persistent=true, .affects_signature=false, .min_f32=1.000000000e+00f, .max_f32=1.000000000e+02f},
    {.id="attack_ms", .name="压缩启动时间", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=5.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="ms", .readback=true, .persistent=true, .affects_signature=false, .min_f32=0.000000000e+00f, .max_f32=2.000000000e+03f},
    {.id="release_ms", .name="压缩释放时间", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=1.000000000e+02f}, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="ms", .readback=true, .persistent=true, .affects_signature=false, .min_f32=0.000000000e+00f, .max_f32=1.000000000e+04f},
    {.id="ceiling_db", .name="样本峰值上限", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=-1.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="dBFS", .readback=true, .persistent=true, .affects_signature=false, .min_f32=-4.800000000e+01f, .max_f32=0.000000000e+00f},
    {.id="peak_release_ms", .name="限幅释放时间", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=5.000000000e+01f}, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="ms", .readback=true, .persistent=true, .affects_signature=false, .min_f32=0.000000000e+00f, .max_f32=5.000000000e+03f},
    {.id="gain_reduction_db", .name="本块最大总衰减", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=0.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="dB", .readback=true, .persistent=false, .affects_signature=false},
    {.id="peak_reduction_db", .name="本块最大限幅衰减", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=0.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="dB", .readback=true, .persistent=false, .affects_signature=false},
};

static const OrpheusComponentDescriptor descriptor = {
    .id="orpheus.builtin.linked_dynamics", .version="1.0.0", .abi_version=7,
    .ports=ports, .port_count=8,
    .params=params, .param_count=11,
    .state_size=sizeof(orpheus_builtin_linked_dynamics_State), .alignment=_Alignof(orpheus_builtin_linked_dynamics_State),
    .scratch_size=0, .latency_samples=48,
    .realtime_safe=true, .supports_inplace=false
};
static const OrpheusComponentDescriptor* get_descriptor(void) { return &descriptor; }

typedef struct orpheus_builtin_linked_dynamics_Parameters {
    int32_t channels;
    bool external_key;
    int32_t key_channels;
    float threshold_db;
    float ratio;
    float attack_ms;
    float release_ms;
    float ceiling_db;
    float peak_release_ms;
    float gain_reduction_db;
    float peak_reduction_db;
} orpheus_builtin_linked_dynamics_Parameters;
static void snapshot_parameters(const orpheus_builtin_linked_dynamics_State* s, orpheus_builtin_linked_dynamics_Parameters* p) {
    (void)s; memset(p, 0, sizeof(*p));
    p->channels=s->channels;
    p->external_key=s->external_key;
    p->key_channels=s->key_channels;
    p->threshold_db=*s->tune.threshold_db;
    p->ratio=*s->tune.ratio;
    p->attack_ms=*s->tune.attack_ms;
    p->release_ms=*s->tune.release_ms;
    p->ceiling_db=s->ceiling_db;
    p->peak_release_ms=*s->tune.peak_release_ms;
    p->gain_reduction_db=s->gain_reduction_db;
    p->peak_reduction_db=s->peak_reduction_db;
}
static void commit_parameters(orpheus_builtin_linked_dynamics_State* s, const orpheus_builtin_linked_dynamics_Parameters* p) {
    (void)s; (void)p;
    s->channels=p->channels;
    s->external_key=p->external_key;
    s->key_channels=p->key_channels;
    *s->tune.threshold_db=p->threshold_db;
    *s->tune.ratio=p->ratio;
    *s->tune.attack_ms=p->attack_ms;
    *s->tune.release_ms=p->release_ms;
    s->ceiling_db=p->ceiling_db;
    *s->tune.peak_release_ms=p->peak_release_ms;
    s->gain_reduction_db=p->gain_reduction_db;
    s->peak_reduction_db=p->peak_reduction_db;
}
static void default_parameters(orpheus_builtin_linked_dynamics_Parameters* p) {
    memset(p, 0, sizeof(*p));
    p->channels=2;
    p->external_key=false;
    p->key_channels=1;
    p->threshold_db=-1.800000000e+01f;
    p->ratio=4.000000000e+00f;
    p->attack_ms=5.000000000e+00f;
    p->release_ms=1.000000000e+02f;
    p->ceiling_db=-1.000000000e+00f;
    p->peak_release_ms=5.000000000e+01f;
    p->gain_reduction_db=0.000000000e+00f;
    p->peak_reduction_db=0.000000000e+00f;
}
static int update_parameter(orpheus_builtin_linked_dynamics_Parameters* p, const char* key, const OrpheusValue* value) {
    if (!p || !key || !value) return ORPHEUS_ERR_INVALID_ARG;
    if (strcmp(key, "channels") == 0) {
        if (value->type!=ORPHEUS_VALUE_INT) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.i32<1 || value->value.i32>32) return ORPHEUS_ERR_INVALID_ARG;
        p->channels=value->value.i32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "external_key") == 0) {
        if (value->type!=ORPHEUS_VALUE_BOOL) return ORPHEUS_ERR_INVALID_ARG;
        p->external_key=value->value.b;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "key_channels") == 0) {
        if (value->type!=ORPHEUS_VALUE_INT) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.i32<1 || value->value.i32>32) return ORPHEUS_ERR_INVALID_ARG;
        p->key_channels=value->value.i32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "threshold_db") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.f32<-9.600000000e+01f || value->value.f32>0.000000000e+00f) return ORPHEUS_ERR_INVALID_ARG;
        p->threshold_db=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "ratio") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.f32<1.000000000e+00f || value->value.f32>1.000000000e+02f) return ORPHEUS_ERR_INVALID_ARG;
        p->ratio=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "attack_ms") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.f32<0.000000000e+00f || value->value.f32>2.000000000e+03f) return ORPHEUS_ERR_INVALID_ARG;
        p->attack_ms=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "release_ms") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.f32<0.000000000e+00f || value->value.f32>1.000000000e+04f) return ORPHEUS_ERR_INVALID_ARG;
        p->release_ms=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "ceiling_db") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.f32<-4.800000000e+01f || value->value.f32>0.000000000e+00f) return ORPHEUS_ERR_INVALID_ARG;
        p->ceiling_db=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "peak_release_ms") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.f32<0.000000000e+00f || value->value.f32>5.000000000e+03f) return ORPHEUS_ERR_INVALID_ARG;
        p->peak_release_ms=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "gain_reduction_db") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        p->gain_reduction_db=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "peak_reduction_db") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        p->peak_reduction_db=value->value.f32;
        return ORPHEUS_OK;
    }
    return ORPHEUS_ERR_NOT_FOUND;
}
static int set_parameter(void* state, const char* key, const OrpheusValue* value) {
    orpheus_builtin_linked_dynamics_State* s=(orpheus_builtin_linked_dynamics_State*)state;
    if (!s || !s->_orpheus_alive || !key || !value) return ORPHEUS_ERR_INVALID_ARG;
    if (strcmp(key, "gain_reduction_db")==0) return ORPHEUS_ERR_UNSUPPORTED;
    if (strcmp(key, "peak_reduction_db")==0) return ORPHEUS_ERR_UNSUPPORTED;
    orpheus_builtin_linked_dynamics_Parameters before, candidate; snapshot_parameters(s, &before); candidate=before;
    int result=update_parameter(&candidate, key, value);
    if (result!=ORPHEUS_OK) return result;
    commit_parameters(s, &candidate); return ORPHEUS_OK;
}
static int get_parameter(void* state, const char* key, OrpheusValue* value) {
    orpheus_builtin_linked_dynamics_State* s=(orpheus_builtin_linked_dynamics_State*)state;
    if (!s || !s->_orpheus_alive || !key || !value) return ORPHEUS_ERR_INVALID_ARG;
    if (strcmp(key, "channels")==0) {
        value->type=ORPHEUS_VALUE_INT; value->value.i32=s->channels; return ORPHEUS_OK;
    }
    if (strcmp(key, "external_key")==0) {
        value->type=ORPHEUS_VALUE_BOOL; value->value.b=s->external_key; return ORPHEUS_OK;
    }
    if (strcmp(key, "key_channels")==0) {
        value->type=ORPHEUS_VALUE_INT; value->value.i32=s->key_channels; return ORPHEUS_OK;
    }
    if (strcmp(key, "threshold_db")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=*s->tune.threshold_db; return ORPHEUS_OK;
    }
    if (strcmp(key, "ratio")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=*s->tune.ratio; return ORPHEUS_OK;
    }
    if (strcmp(key, "attack_ms")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=*s->tune.attack_ms; return ORPHEUS_OK;
    }
    if (strcmp(key, "release_ms")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=*s->tune.release_ms; return ORPHEUS_OK;
    }
    if (strcmp(key, "ceiling_db")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->ceiling_db; return ORPHEUS_OK;
    }
    if (strcmp(key, "peak_release_ms")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=*s->tune.peak_release_ms; return ORPHEUS_OK;
    }
    if (strcmp(key, "gain_reduction_db")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->gain_reduction_db; return ORPHEUS_OK;
    }
    if (strcmp(key, "peak_reduction_db")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->peak_reduction_db; return ORPHEUS_OK;
    }
    return ORPHEUS_ERR_NOT_FOUND;
}
static int configure_parameters(orpheus_builtin_linked_dynamics_Parameters* p, const OrpheusConfig* config) {
    if (!config || (config->param_count && (!config->param_ids || !config->param_values)))
        return ORPHEUS_ERR_INVALID_ARG;
    default_parameters(p);
    bool explicit_channels=false;
    for (uint32_t i=0; i<config->param_count; ++i)
        if (config->param_ids[i] && strcmp(config->param_ids[i], "channels")==0) explicit_channels=true;
    if (!explicit_channels && config->channels) {
        if (config->channels>INT32_MAX) return ORPHEUS_ERR_INVALID_ARG;
        OrpheusValue channels={.type=ORPHEUS_VALUE_INT,.value.i32=(int32_t)config->channels};
        int result=update_parameter(p, "channels", &channels);
        if (result!=ORPHEUS_OK) return result;
    }
    for (uint32_t i=0; i<config->param_count; ++i) {
        int result=update_parameter(p, config->param_ids[i], &config->param_values[i]);
        if (result!=ORPHEUS_OK) return result;
    }
    return ORPHEUS_OK;
}
static int cleanup(orpheus_builtin_linked_dynamics_State* s) {
    int result=ORPHEUS_OK;
    if (s->_orpheus_cleanup_pending) {
        s->_orpheus_cleanup_pending=false;
        memset(&s->algorithm, 0, sizeof(s->algorithm));
    }
    return result;
}
static int prepare(void* state, const OrpheusConfig* config) {
    orpheus_builtin_linked_dynamics_State* s=(orpheus_builtin_linked_dynamics_State*)state;
    if (!s || !s->_orpheus_alive) return ORPHEUS_ERR_INVALID_ARG;
    orpheus_builtin_linked_dynamics_Parameters candidate; int result=configure_parameters(&candidate, config);
    if (result!=ORPHEUS_OK) return result;
    result=cleanup(s); if (result!=ORPHEUS_OK) return result;
    commit_parameters(s, &candidate);
    s->_orpheus_cleanup_pending=true;
    result=orpheus_builtin_linked_dynamics_prepare(s, config);
    if (result!=ORPHEUS_OK) { (void)cleanup(s); return result; }
    return ORPHEUS_OK;
}
static int create(void** state, const OrpheusConfig* config) {
    if (!state) return ORPHEUS_ERR_INVALID_ARG;
    *state=NULL;
    if (!config || !config->state_block) return ORPHEUS_ERR_INVALID_ARG;
    if ((uintptr_t)config->state_block % descriptor.alignment) return ORPHEUS_ERR_INVALID_ARG;
    orpheus_builtin_linked_dynamics_Parameters candidate; int result=configure_parameters(&candidate, config);
    if (result!=ORPHEUS_OK) return result;
    orpheus_builtin_linked_dynamics_State* s=(orpheus_builtin_linked_dynamics_State*)config->state_block;
    memset(s, 0, sizeof(*s));
    orpheus_builtin_linked_dynamics_bind_threshold_db(s, &s->threshold_db);
    orpheus_builtin_linked_dynamics_bind_ratio(s, &s->ratio);
    orpheus_builtin_linked_dynamics_bind_attack_ms(s, &s->attack_ms);
    orpheus_builtin_linked_dynamics_bind_release_ms(s, &s->release_ms);
    orpheus_builtin_linked_dynamics_bind_peak_release_ms(s, &s->peak_release_ms);
    commit_parameters(s, &candidate);
    s->_orpheus_alive=true; *state=s; return ORPHEUS_OK;
}
static int destroy(void* state) {
    orpheus_builtin_linked_dynamics_State* s=(orpheus_builtin_linked_dynamics_State*)state;
    if (!s) return ORPHEUS_ERR_INVALID_ARG;
    if (!s->_orpheus_alive) return ORPHEUS_OK;
    int result=cleanup(s); s->_orpheus_alive=false; return result;
}
static int reset(void* state) {
    orpheus_builtin_linked_dynamics_State* s=(orpheus_builtin_linked_dynamics_State*)state;
    if (!s || !s->_orpheus_alive) return ORPHEUS_ERR_INVALID_ARG;
    return orpheus_builtin_linked_dynamics_reset(s);
}
static int register_slots(void* state, const OrpheusRegistry* reg) {
    orpheus_builtin_linked_dynamics_State* s=(orpheus_builtin_linked_dynamics_State*)state;
    if (!s || !s->_orpheus_alive || !reg || !reg->add) return ORPHEUS_ERR_INVALID_ARG;
    if (ORPHEUS_REG_SLOT(reg, s, channels, ORPHEUS_SLOT_SETTING, "channels", "主通道数", ORPHEUS_VALUE_INT, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT | ORPHEUS_SLOT_AFFECTS_SIGNATURE, .min_i32=1, .max_i32=32)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, external_key, ORPHEUS_SLOT_SETTING, "external_key", "启用外部同步侧链", ORPHEUS_VALUE_BOOL, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, key_channels, ORPHEUS_SLOT_SETTING, "key_channels", "外部侧链通道数", ORPHEUS_VALUE_INT, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT | ORPHEUS_SLOT_AFFECTS_SIGNATURE, .min_i32=1, .max_i32=32)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, threshold_db, ORPHEUS_SLOT_SETTING, "threshold_db", "压缩阈值", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="dBFS", .flags=ORPHEUS_SLOT_TUNE | ORPHEUS_SLOT_DIRECT_WRITE | ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .min_f32=-9.600000000e+01f, .max_f32=0.000000000e+00f, .bind_tune=orpheus_builtin_linked_dynamics_bind_threshold_db)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, ratio, ORPHEUS_SLOT_SETTING, "ratio", "压缩比（1 仅限幅）", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .flags=ORPHEUS_SLOT_TUNE | ORPHEUS_SLOT_DIRECT_WRITE | ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .min_f32=1.000000000e+00f, .max_f32=1.000000000e+02f, .bind_tune=orpheus_builtin_linked_dynamics_bind_ratio)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, attack_ms, ORPHEUS_SLOT_SETTING, "attack_ms", "压缩启动时间", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="ms", .flags=ORPHEUS_SLOT_TUNE | ORPHEUS_SLOT_DIRECT_WRITE | ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .min_f32=0.000000000e+00f, .max_f32=2.000000000e+03f, .bind_tune=orpheus_builtin_linked_dynamics_bind_attack_ms)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, release_ms, ORPHEUS_SLOT_SETTING, "release_ms", "压缩释放时间", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="ms", .flags=ORPHEUS_SLOT_TUNE | ORPHEUS_SLOT_DIRECT_WRITE | ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .min_f32=0.000000000e+00f, .max_f32=1.000000000e+04f, .bind_tune=orpheus_builtin_linked_dynamics_bind_release_ms)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, ceiling_db, ORPHEUS_SLOT_SETTING, "ceiling_db", "样本峰值上限", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="dBFS", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .min_f32=-4.800000000e+01f, .max_f32=0.000000000e+00f)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, peak_release_ms, ORPHEUS_SLOT_SETTING, "peak_release_ms", "限幅释放时间", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="ms", .flags=ORPHEUS_SLOT_TUNE | ORPHEUS_SLOT_DIRECT_WRITE | ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .min_f32=0.000000000e+00f, .max_f32=5.000000000e+03f, .bind_tune=orpheus_builtin_linked_dynamics_bind_peak_release_ms)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, gain_reduction_db, ORPHEUS_SLOT_PROBE, "gain_reduction_db", "本块最大总衰减", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="dB", .flags=ORPHEUS_SLOT_READBACK)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, peak_reduction_db, ORPHEUS_SLOT_PROBE, "peak_reduction_db", "本块最大限幅衰减", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="dB", .flags=ORPHEUS_SLOT_READBACK)==ORPHEUS_SLOT_ID_INVALID)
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
    orpheus_builtin_linked_dynamics_State* s=(orpheus_builtin_linked_dynamics_State*)state;
    orpheus_builtin_linked_dynamics_IO io={0};
    if (!s || !s->_orpheus_alive || !ctx) return ORPHEUS_ERR_INVALID_ARG;
    io.in.input_index=0;
    io.in.buffer=(ctx->inputs && ctx->input_count > (0)) ? ctx->inputs[0] : NULL;
    if (!valid_buffer(io.in.buffer, (uint32_t)(s->channels),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.in.samples=io.in.buffer ? (const float*)io.in.buffer->data : NULL;
    io.key.input_index=1;
    io.key.buffer=(ctx->inputs && ctx->input_count > (1)) ? ctx->inputs[1] : NULL;
    if (!valid_buffer(io.key.buffer, (uint32_t)(s->key_channels),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.key.samples=io.key.buffer ? (const float*)io.key.buffer->data : NULL;
    double _orpheus_payload_threshold_db_slot=(double)(1);
    if (!isfinite(_orpheus_payload_threshold_db_slot) || _orpheus_payload_threshold_db_slot < 1
            || _orpheus_payload_threshold_db_slot > UINT32_MAX || _orpheus_payload_threshold_db_slot != (uint32_t)_orpheus_payload_threshold_db_slot)
        return ORPHEUS_ERR_INVALID_ARG;
    io.threshold_db_slot.input_index=2;
    io.threshold_db_slot.buffer=(ctx->inputs && ctx->input_count > (2)) ? ctx->inputs[2] : NULL;
    if (!valid_buffer(io.threshold_db_slot.buffer, (uint32_t)(1),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.threshold_db_slot.samples=io.threshold_db_slot.buffer ? (const float*)io.threshold_db_slot.buffer->data : NULL;
    if (io.threshold_db_slot.buffer && io.threshold_db_slot.buffer->frame_count != (uint32_t)_orpheus_payload_threshold_db_slot)
        return ORPHEUS_ERR_INVALID_ARG;
    double _orpheus_payload_ratio_slot=(double)(1);
    if (!isfinite(_orpheus_payload_ratio_slot) || _orpheus_payload_ratio_slot < 1
            || _orpheus_payload_ratio_slot > UINT32_MAX || _orpheus_payload_ratio_slot != (uint32_t)_orpheus_payload_ratio_slot)
        return ORPHEUS_ERR_INVALID_ARG;
    io.ratio_slot.input_index=3;
    io.ratio_slot.buffer=(ctx->inputs && ctx->input_count > (3)) ? ctx->inputs[3] : NULL;
    if (!valid_buffer(io.ratio_slot.buffer, (uint32_t)(1),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.ratio_slot.samples=io.ratio_slot.buffer ? (const float*)io.ratio_slot.buffer->data : NULL;
    if (io.ratio_slot.buffer && io.ratio_slot.buffer->frame_count != (uint32_t)_orpheus_payload_ratio_slot)
        return ORPHEUS_ERR_INVALID_ARG;
    double _orpheus_payload_attack_ms_slot=(double)(1);
    if (!isfinite(_orpheus_payload_attack_ms_slot) || _orpheus_payload_attack_ms_slot < 1
            || _orpheus_payload_attack_ms_slot > UINT32_MAX || _orpheus_payload_attack_ms_slot != (uint32_t)_orpheus_payload_attack_ms_slot)
        return ORPHEUS_ERR_INVALID_ARG;
    io.attack_ms_slot.input_index=4;
    io.attack_ms_slot.buffer=(ctx->inputs && ctx->input_count > (4)) ? ctx->inputs[4] : NULL;
    if (!valid_buffer(io.attack_ms_slot.buffer, (uint32_t)(1),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.attack_ms_slot.samples=io.attack_ms_slot.buffer ? (const float*)io.attack_ms_slot.buffer->data : NULL;
    if (io.attack_ms_slot.buffer && io.attack_ms_slot.buffer->frame_count != (uint32_t)_orpheus_payload_attack_ms_slot)
        return ORPHEUS_ERR_INVALID_ARG;
    double _orpheus_payload_release_ms_slot=(double)(1);
    if (!isfinite(_orpheus_payload_release_ms_slot) || _orpheus_payload_release_ms_slot < 1
            || _orpheus_payload_release_ms_slot > UINT32_MAX || _orpheus_payload_release_ms_slot != (uint32_t)_orpheus_payload_release_ms_slot)
        return ORPHEUS_ERR_INVALID_ARG;
    io.release_ms_slot.input_index=5;
    io.release_ms_slot.buffer=(ctx->inputs && ctx->input_count > (5)) ? ctx->inputs[5] : NULL;
    if (!valid_buffer(io.release_ms_slot.buffer, (uint32_t)(1),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.release_ms_slot.samples=io.release_ms_slot.buffer ? (const float*)io.release_ms_slot.buffer->data : NULL;
    if (io.release_ms_slot.buffer && io.release_ms_slot.buffer->frame_count != (uint32_t)_orpheus_payload_release_ms_slot)
        return ORPHEUS_ERR_INVALID_ARG;
    double _orpheus_payload_peak_release_ms_slot=(double)(1);
    if (!isfinite(_orpheus_payload_peak_release_ms_slot) || _orpheus_payload_peak_release_ms_slot < 1
            || _orpheus_payload_peak_release_ms_slot > UINT32_MAX || _orpheus_payload_peak_release_ms_slot != (uint32_t)_orpheus_payload_peak_release_ms_slot)
        return ORPHEUS_ERR_INVALID_ARG;
    io.peak_release_ms_slot.input_index=6;
    io.peak_release_ms_slot.buffer=(ctx->inputs && ctx->input_count > (6)) ? ctx->inputs[6] : NULL;
    if (!valid_buffer(io.peak_release_ms_slot.buffer, (uint32_t)(1),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.peak_release_ms_slot.samples=io.peak_release_ms_slot.buffer ? (const float*)io.peak_release_ms_slot.buffer->data : NULL;
    if (io.peak_release_ms_slot.buffer && io.peak_release_ms_slot.buffer->frame_count != (uint32_t)_orpheus_payload_peak_release_ms_slot)
        return ORPHEUS_ERR_INVALID_ARG;
    io.out.active=true;
    io.out.drive_port_no=1u;
    io.out.buffer=(ctx->outputs && ctx->output_count > (0)) ? ctx->outputs[0] : NULL;
    if (!valid_buffer(io.out.buffer, (uint32_t)(s->channels),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.out.samples=io.out.buffer ? (float*)io.out.buffer->data : NULL;
    if (io.out.buffer) {
        if (ctx->frame_count > io.out.buffer->frame_capacity) return ORPHEUS_ERR_INVALID_ARG;
        io.out.buffer->frame_count=ctx->frame_count;
    }
    io.out.delivery=(OrpheusDelivery){.buffer=io.out.buffer, .frame_index=ctx->frame_index,
        .epoch=ctx->epoch, .timeline_flags=ctx->timeline_flags};
    return orpheus_builtin_linked_dynamics_algorithm(s, &io, ctx);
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
