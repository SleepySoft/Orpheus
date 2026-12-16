#include "component_state.h"
#include <string.h>
#include <math.h>

static const OrpheusPort ports[] = {
    {.id="in", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_AUDIO, .sample_format=ORPHEUS_FORMAT_F32, .channels=0, .sample_rate=0, .block_size=0, .is_variable=true, .channels_param="channels"},
    {.id="out", .direction=ORPHEUS_PORT_OUTPUT, .type=ORPHEUS_PORT_AUDIO, .sample_format=ORPHEUS_FORMAT_F32, .channels=0, .sample_rate=0, .block_size=0, .is_variable=true, .channels_param="channels"},
    {.id="target_gain_slot", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_BULK, .sample_format=ORPHEUS_FORMAT_F32, .channels=1, .sample_rate=0, .block_size=1, .is_variable=false, .channels_param=NULL},
    {.id="ramp_coefficient_slot", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_BULK, .sample_format=ORPHEUS_FORMAT_F32, .channels=1, .sample_rate=0, .block_size=1, .is_variable=false, .channels_param=NULL},
    {.id="remaining_blocks_slot", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_BULK, .sample_format=ORPHEUS_FORMAT_F32, .channels=1, .sample_rate=0, .block_size=1, .is_variable=false, .channels_param=NULL},
};

static const OrpheusParameter params[] = {
    {.id="channels", .name="通道数", .type=ORPHEUS_VALUE_INT, .default_value={.type=ORPHEUS_VALUE_INT, .value.i32=2}, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .readback=true, .persistent=true, .affects_signature=true, .min_i32=1, .max_i32=64},
    {.id="target_gain", .name="目标增益", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=1.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .readback=true, .persistent=true, .affects_signature=false},
    {.id="ramp_coefficient", .name="每样本指数乘数", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=1.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .readback=true, .persistent=true, .affects_signature=false},
    {.id="remaining_blocks", .name="剩余调用块数", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=0.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .readback=true, .persistent=true, .affects_signature=false, .min_f32=0.000000000e+00f, .max_f32=1.677721600e+07f},
    {.id="initial_gain", .name="初始增益", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=1.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .readback=true, .persistent=true, .affects_signature=false},
    {.id="min_gain", .name="指数起点下限", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=4.731512600e-07f}, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .readback=true, .persistent=true, .affects_signature=false},
    {.id="snap_threshold", .name="目标吸附阈值", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=1.000000000e-09f}, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .readback=true, .persistent=true, .affects_signature=false},
    {.id="remaining", .name="剩余块数", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=0.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="块", .readback=true, .persistent=false, .affects_signature=false},
    {.id="current_gain", .name="当前增益", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=1.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .readback=true, .persistent=false, .affects_signature=false},
};

static const OrpheusComponentDescriptor descriptor = {
    .id="orpheus.builtin.exponential_gain", .version="1.0.0", .abi_version=7,
    .ports=ports, .port_count=5,
    .params=params, .param_count=9,
    .state_size=sizeof(orpheus_builtin_exponential_gain_State), .alignment=_Alignof(orpheus_builtin_exponential_gain_State),
    .scratch_size=0, .latency_samples=0,
    .realtime_safe=true, .supports_inplace=true
};
static const OrpheusComponentDescriptor* get_descriptor(void) { return &descriptor; }

typedef struct orpheus_builtin_exponential_gain_Parameters {
    int32_t channels;
    float target_gain;
    float ramp_coefficient;
    float remaining_blocks;
    float initial_gain;
    float min_gain;
    float snap_threshold;
    float remaining;
    float current_gain;
} orpheus_builtin_exponential_gain_Parameters;
static void snapshot_parameters(const orpheus_builtin_exponential_gain_State* s, orpheus_builtin_exponential_gain_Parameters* p) {
    (void)s; memset(p, 0, sizeof(*p));
    p->channels=s->channels;
    p->target_gain=s->target_gain;
    p->ramp_coefficient=s->ramp_coefficient;
    p->remaining_blocks=s->remaining_blocks;
    p->initial_gain=s->initial_gain;
    p->min_gain=s->min_gain;
    p->snap_threshold=s->snap_threshold;
    p->remaining=s->remaining;
    p->current_gain=s->current_gain;
}
static void commit_parameters(orpheus_builtin_exponential_gain_State* s, const orpheus_builtin_exponential_gain_Parameters* p) {
    (void)s; (void)p;
    s->channels=p->channels;
    s->target_gain=p->target_gain;
    s->ramp_coefficient=p->ramp_coefficient;
    s->remaining_blocks=p->remaining_blocks;
    s->initial_gain=p->initial_gain;
    s->min_gain=p->min_gain;
    s->snap_threshold=p->snap_threshold;
    s->remaining=p->remaining;
    s->current_gain=p->current_gain;
}
static void default_parameters(orpheus_builtin_exponential_gain_Parameters* p) {
    memset(p, 0, sizeof(*p));
    p->channels=2;
    p->target_gain=1.000000000e+00f;
    p->ramp_coefficient=1.000000000e+00f;
    p->remaining_blocks=0.000000000e+00f;
    p->initial_gain=1.000000000e+00f;
    p->min_gain=4.731512600e-07f;
    p->snap_threshold=1.000000000e-09f;
    p->remaining=0.000000000e+00f;
    p->current_gain=1.000000000e+00f;
}
static int update_parameter(orpheus_builtin_exponential_gain_Parameters* p, const char* key, const OrpheusValue* value) {
    if (!p || !key || !value) return ORPHEUS_ERR_INVALID_ARG;
    if (strcmp(key, "channels") == 0) {
        if (value->type!=ORPHEUS_VALUE_INT) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.i32<1 || value->value.i32>64) return ORPHEUS_ERR_INVALID_ARG;
        p->channels=value->value.i32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "target_gain") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        p->target_gain=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "ramp_coefficient") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        p->ramp_coefficient=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "remaining_blocks") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.f32<0.000000000e+00f || value->value.f32>1.677721600e+07f) return ORPHEUS_ERR_INVALID_ARG;
        p->remaining_blocks=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "initial_gain") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        p->initial_gain=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "min_gain") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        p->min_gain=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "snap_threshold") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        p->snap_threshold=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "remaining") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        p->remaining=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "current_gain") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        p->current_gain=value->value.f32;
        return ORPHEUS_OK;
    }
    return ORPHEUS_ERR_NOT_FOUND;
}
static int parameter_value(const orpheus_builtin_exponential_gain_Parameters* p, const char* key, OrpheusValue* value) {
    (void)p; (void)key; (void)value;
    if (strcmp(key, "channels")==0) {
        value->type=ORPHEUS_VALUE_INT; value->value.i32=p->channels; return ORPHEUS_OK;
    }
    if (strcmp(key, "target_gain")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=p->target_gain; return ORPHEUS_OK;
    }
    if (strcmp(key, "ramp_coefficient")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=p->ramp_coefficient; return ORPHEUS_OK;
    }
    if (strcmp(key, "remaining_blocks")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=p->remaining_blocks; return ORPHEUS_OK;
    }
    if (strcmp(key, "initial_gain")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=p->initial_gain; return ORPHEUS_OK;
    }
    if (strcmp(key, "min_gain")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=p->min_gain; return ORPHEUS_OK;
    }
    if (strcmp(key, "snap_threshold")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=p->snap_threshold; return ORPHEUS_OK;
    }
    if (strcmp(key, "remaining")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=p->remaining; return ORPHEUS_OK;
    }
    if (strcmp(key, "current_gain")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=p->current_gain; return ORPHEUS_OK;
    }
    return ORPHEUS_ERR_NOT_FOUND;
}
static int set_parameter(void* state, const char* key, const OrpheusValue* value) {
    orpheus_builtin_exponential_gain_State* s=(orpheus_builtin_exponential_gain_State*)state;
    if (!s || !s->_orpheus_alive || !key || !value) return ORPHEUS_ERR_INVALID_ARG;
    if (strcmp(key, "remaining")==0) return ORPHEUS_ERR_UNSUPPORTED;
    if (strcmp(key, "current_gain")==0) return ORPHEUS_ERR_UNSUPPORTED;
    orpheus_builtin_exponential_gain_Parameters before, candidate; snapshot_parameters(s, &before); candidate=before;
    int result=update_parameter(&candidate, key, value);
    if (result!=ORPHEUS_OK) return result;
    OrpheusValue checked; result=parameter_value(&candidate, key, &checked);
    if (result!=ORPHEUS_OK) return result;
    result=orpheus_builtin_exponential_gain_set_parameter(s, key, &checked);
    if (result!=ORPHEUS_OK) { commit_parameters(s, &before); return result; }
    orpheus_builtin_exponential_gain_Parameters after; snapshot_parameters(s, &after);
    result=update_parameter(&after, key, &checked);
    if (result!=ORPHEUS_OK) { commit_parameters(s, &before); return result; }
    candidate=after;
    s->_orpheus_cleanup_pending=true;
    commit_parameters(s, &candidate); return ORPHEUS_OK;
}
static int get_parameter(void* state, const char* key, OrpheusValue* value) {
    orpheus_builtin_exponential_gain_State* s=(orpheus_builtin_exponential_gain_State*)state;
    if (!s || !s->_orpheus_alive || !key || !value) return ORPHEUS_ERR_INVALID_ARG;
    if (strcmp(key, "channels")==0) {
        value->type=ORPHEUS_VALUE_INT; value->value.i32=s->channels; return ORPHEUS_OK;
    }
    if (strcmp(key, "target_gain")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->target_gain; return ORPHEUS_OK;
    }
    if (strcmp(key, "ramp_coefficient")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->ramp_coefficient; return ORPHEUS_OK;
    }
    if (strcmp(key, "remaining_blocks")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->remaining_blocks; return ORPHEUS_OK;
    }
    if (strcmp(key, "initial_gain")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->initial_gain; return ORPHEUS_OK;
    }
    if (strcmp(key, "min_gain")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->min_gain; return ORPHEUS_OK;
    }
    if (strcmp(key, "snap_threshold")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->snap_threshold; return ORPHEUS_OK;
    }
    if (strcmp(key, "remaining")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->remaining; return ORPHEUS_OK;
    }
    if (strcmp(key, "current_gain")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->current_gain; return ORPHEUS_OK;
    }
    return ORPHEUS_ERR_NOT_FOUND;
}
static int configure_parameters(orpheus_builtin_exponential_gain_Parameters* p, const OrpheusConfig* config) {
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
static int cleanup(orpheus_builtin_exponential_gain_State* s) {
    int result=ORPHEUS_OK;
    if (s->_orpheus_cleanup_pending) {
        s->_orpheus_cleanup_pending=false;
        memset(&s->algorithm, 0, sizeof(s->algorithm));
    }
    return result;
}
static int prepare(void* state, const OrpheusConfig* config) {
    orpheus_builtin_exponential_gain_State* s=(orpheus_builtin_exponential_gain_State*)state;
    if (!s || !s->_orpheus_alive) return ORPHEUS_ERR_INVALID_ARG;
    orpheus_builtin_exponential_gain_Parameters candidate; int result=configure_parameters(&candidate, config);
    if (result!=ORPHEUS_OK) return result;
    result=cleanup(s); if (result!=ORPHEUS_OK) return result;
    commit_parameters(s, &candidate);
    s->_orpheus_cleanup_pending=true;
    result=orpheus_builtin_exponential_gain_prepare(s, config);
    if (result!=ORPHEUS_OK) { (void)cleanup(s); return result; }
    return ORPHEUS_OK;
}
static int create(void** state, const OrpheusConfig* config) {
    if (!state) return ORPHEUS_ERR_INVALID_ARG;
    *state=NULL;
    if (!config || !config->state_block) return ORPHEUS_ERR_INVALID_ARG;
    if ((uintptr_t)config->state_block % descriptor.alignment) return ORPHEUS_ERR_INVALID_ARG;
    orpheus_builtin_exponential_gain_Parameters candidate; int result=configure_parameters(&candidate, config);
    if (result!=ORPHEUS_OK) return result;
    orpheus_builtin_exponential_gain_State* s=(orpheus_builtin_exponential_gain_State*)config->state_block;
    memset(s, 0, sizeof(*s)); commit_parameters(s, &candidate);
    s->_orpheus_alive=true; *state=s; return ORPHEUS_OK;
}
static int destroy(void* state) {
    orpheus_builtin_exponential_gain_State* s=(orpheus_builtin_exponential_gain_State*)state;
    if (!s) return ORPHEUS_ERR_INVALID_ARG;
    if (!s->_orpheus_alive) return ORPHEUS_OK;
    int result=cleanup(s); s->_orpheus_alive=false; return result;
}
static int reset(void* state) {
    orpheus_builtin_exponential_gain_State* s=(orpheus_builtin_exponential_gain_State*)state;
    if (!s || !s->_orpheus_alive) return ORPHEUS_ERR_INVALID_ARG;
    return orpheus_builtin_exponential_gain_reset(s);
}
static int register_slots(void* state, const OrpheusRegistry* reg) {
    orpheus_builtin_exponential_gain_State* s=(orpheus_builtin_exponential_gain_State*)state;
    if (!s || !s->_orpheus_alive || !reg || !reg->add) return ORPHEUS_ERR_INVALID_ARG;
    if (ORPHEUS_REG_SLOT(reg, s, channels, ORPHEUS_SLOT_SETTING, "channels", "通道数", ORPHEUS_VALUE_INT, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT | ORPHEUS_SLOT_AFFECTS_SIGNATURE, .min_i32=1, .max_i32=64)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, target_gain, ORPHEUS_SLOT_SETTING, "target_gain", "目标增益", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, ramp_coefficient, ORPHEUS_SLOT_SETTING, "ramp_coefficient", "每样本指数乘数", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, remaining_blocks, ORPHEUS_SLOT_SETTING, "remaining_blocks", "剩余调用块数", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .min_f32=0.000000000e+00f, .max_f32=1.677721600e+07f)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, initial_gain, ORPHEUS_SLOT_SETTING, "initial_gain", "初始增益", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, min_gain, ORPHEUS_SLOT_SETTING, "min_gain", "指数起点下限", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, snap_threshold, ORPHEUS_SLOT_SETTING, "snap_threshold", "目标吸附阈值", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, remaining, ORPHEUS_SLOT_PROBE, "remaining", "剩余块数", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="块", .flags=ORPHEUS_SLOT_READBACK)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, current_gain, ORPHEUS_SLOT_PROBE, "current_gain", "当前增益", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .flags=ORPHEUS_SLOT_READBACK)==ORPHEUS_SLOT_ID_INVALID)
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
    orpheus_builtin_exponential_gain_State* s=(orpheus_builtin_exponential_gain_State*)state;
    orpheus_builtin_exponential_gain_IO io={0};
    if (!s || !s->_orpheus_alive || !ctx) return ORPHEUS_ERR_INVALID_ARG;
    io.in.input_index=0;
    io.in.buffer=(ctx->inputs && ctx->input_count > (0)) ? ctx->inputs[0] : NULL;
    if (!valid_buffer(io.in.buffer, (uint32_t)(s->channels),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.in.samples=io.in.buffer ? (const float*)io.in.buffer->data : NULL;
    double _orpheus_payload_target_gain_slot=(double)(1);
    if (!isfinite(_orpheus_payload_target_gain_slot) || _orpheus_payload_target_gain_slot < 1
            || _orpheus_payload_target_gain_slot > UINT32_MAX || _orpheus_payload_target_gain_slot != (uint32_t)_orpheus_payload_target_gain_slot)
        return ORPHEUS_ERR_INVALID_ARG;
    io.target_gain_slot.input_index=1;
    io.target_gain_slot.buffer=(ctx->inputs && ctx->input_count > (1)) ? ctx->inputs[1] : NULL;
    if (!valid_buffer(io.target_gain_slot.buffer, (uint32_t)(1),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.target_gain_slot.samples=io.target_gain_slot.buffer ? (const float*)io.target_gain_slot.buffer->data : NULL;
    if (io.target_gain_slot.buffer && io.target_gain_slot.buffer->frame_count != (uint32_t)_orpheus_payload_target_gain_slot)
        return ORPHEUS_ERR_INVALID_ARG;
    double _orpheus_payload_ramp_coefficient_slot=(double)(1);
    if (!isfinite(_orpheus_payload_ramp_coefficient_slot) || _orpheus_payload_ramp_coefficient_slot < 1
            || _orpheus_payload_ramp_coefficient_slot > UINT32_MAX || _orpheus_payload_ramp_coefficient_slot != (uint32_t)_orpheus_payload_ramp_coefficient_slot)
        return ORPHEUS_ERR_INVALID_ARG;
    io.ramp_coefficient_slot.input_index=2;
    io.ramp_coefficient_slot.buffer=(ctx->inputs && ctx->input_count > (2)) ? ctx->inputs[2] : NULL;
    if (!valid_buffer(io.ramp_coefficient_slot.buffer, (uint32_t)(1),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.ramp_coefficient_slot.samples=io.ramp_coefficient_slot.buffer ? (const float*)io.ramp_coefficient_slot.buffer->data : NULL;
    if (io.ramp_coefficient_slot.buffer && io.ramp_coefficient_slot.buffer->frame_count != (uint32_t)_orpheus_payload_ramp_coefficient_slot)
        return ORPHEUS_ERR_INVALID_ARG;
    double _orpheus_payload_remaining_blocks_slot=(double)(1);
    if (!isfinite(_orpheus_payload_remaining_blocks_slot) || _orpheus_payload_remaining_blocks_slot < 1
            || _orpheus_payload_remaining_blocks_slot > UINT32_MAX || _orpheus_payload_remaining_blocks_slot != (uint32_t)_orpheus_payload_remaining_blocks_slot)
        return ORPHEUS_ERR_INVALID_ARG;
    io.remaining_blocks_slot.input_index=3;
    io.remaining_blocks_slot.buffer=(ctx->inputs && ctx->input_count > (3)) ? ctx->inputs[3] : NULL;
    if (!valid_buffer(io.remaining_blocks_slot.buffer, (uint32_t)(1),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.remaining_blocks_slot.samples=io.remaining_blocks_slot.buffer ? (const float*)io.remaining_blocks_slot.buffer->data : NULL;
    if (io.remaining_blocks_slot.buffer && io.remaining_blocks_slot.buffer->frame_count != (uint32_t)_orpheus_payload_remaining_blocks_slot)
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
    return orpheus_builtin_exponential_gain_algorithm(s, &io, ctx);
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
