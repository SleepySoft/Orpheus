#include "component_state.h"
#include <string.h>
#include <math.h>

static const OrpheusPort ports[] = {
    {.id="tick", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_TRIGGER, .sample_format=ORPHEUS_FORMAT_F32, .channels=0, .sample_rate=0, .block_size=0, .is_variable=false, .channels_param=NULL},
    {.id="in", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_BULK, .sample_format=ORPHEUS_FORMAT_F32, .channels=1, .sample_rate=0, .block_size=1, .is_variable=false, .channels_param=NULL},
    {.id="out", .direction=ORPHEUS_PORT_OUTPUT, .type=ORPHEUS_PORT_TRIGGER, .sample_format=ORPHEUS_FORMAT_F32, .channels=0, .sample_rate=0, .block_size=0, .is_variable=false, .channels_param=NULL},
    {.id="level", .direction=ORPHEUS_PORT_OUTPUT, .type=ORPHEUS_PORT_BULK, .sample_format=ORPHEUS_FORMAT_I32, .channels=1, .sample_rate=0, .block_size=1, .is_variable=false, .channels_param=NULL},
};

static const OrpheusParameter params[] = {
    {.id="threshold", .name="阈值", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=5.000000000e-01f}, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .readback=true, .persistent=true, .affects_signature=false},
    {.id="hysteresis", .name="滞回", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=0.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .readback=true, .persistent=true, .affects_signature=false},
    {.id="mode", .name="边沿模式", .type=ORPHEUS_VALUE_INT, .default_value={.type=ORPHEUS_VALUE_INT, .value.i32=2}, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .readback=true, .persistent=true, .affects_signature=false, .min_i32=0, .max_i32=2},
};

static const OrpheusComponentDescriptor descriptor = {
    .id="orpheus.builtin.threshold_cross", .version="1.0.0", .abi_version=7,
    .ports=ports, .port_count=4,
    .params=params, .param_count=3,
    .state_size=sizeof(orpheus_builtin_threshold_cross_State), .alignment=_Alignof(orpheus_builtin_threshold_cross_State),
    .scratch_size=0, .latency_samples=0,
    .realtime_safe=true, .supports_inplace=false
};
static const OrpheusComponentDescriptor* get_descriptor(void) { return &descriptor; }

static void snapshot_parameters(const orpheus_builtin_threshold_cross_State* s, orpheus_builtin_threshold_cross_Parameters* p) {
    (void)s; memset(p, 0, sizeof(*p));
    p->threshold=*s->tune.threshold;
    p->hysteresis=*s->tune.hysteresis;
    p->mode=s->mode;
}
static void commit_parameters(orpheus_builtin_threshold_cross_State* s, const orpheus_builtin_threshold_cross_Parameters* p) {
    (void)s; (void)p;
    *s->tune.threshold=p->threshold;
    *s->tune.hysteresis=p->hysteresis;
    s->mode=p->mode;
}
static void default_parameters(orpheus_builtin_threshold_cross_Parameters* p) {
    memset(p, 0, sizeof(*p));
    p->threshold=5.000000000e-01f;
    p->hysteresis=0.000000000e+00f;
    p->mode=2;
}
static int update_parameter(orpheus_builtin_threshold_cross_Parameters* p, const char* key, const OrpheusValue* value) {
    if (!p || !key || !value) return ORPHEUS_ERR_INVALID_ARG;
    if (strcmp(key, "threshold") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        p->threshold=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "hysteresis") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        p->hysteresis=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "mode") == 0) {
        if (value->type!=ORPHEUS_VALUE_INT) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.i32<0 || value->value.i32>2) return ORPHEUS_ERR_INVALID_ARG;
        p->mode=value->value.i32;
        return ORPHEUS_OK;
    }
    return ORPHEUS_ERR_NOT_FOUND;
}
static int set_parameter(void* state, const char* key, const OrpheusValue* value) {
    orpheus_builtin_threshold_cross_State* s=(orpheus_builtin_threshold_cross_State*)state;
    if (!s || !s->_orpheus_alive || !key || !value) return ORPHEUS_ERR_INVALID_ARG;
    orpheus_builtin_threshold_cross_Parameters before, candidate; snapshot_parameters(s, &before); candidate=before;
    int result=update_parameter(&candidate, key, value);
    if (result!=ORPHEUS_OK) return result;
    result=orpheus_builtin_threshold_cross_validate(&candidate); if (result!=ORPHEUS_OK) return result;
    commit_parameters(s, &candidate); return ORPHEUS_OK;
}
static int get_parameter(void* state, const char* key, OrpheusValue* value) {
    orpheus_builtin_threshold_cross_State* s=(orpheus_builtin_threshold_cross_State*)state;
    if (!s || !s->_orpheus_alive || !key || !value) return ORPHEUS_ERR_INVALID_ARG;
    if (strcmp(key, "threshold")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=*s->tune.threshold; return ORPHEUS_OK;
    }
    if (strcmp(key, "hysteresis")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=*s->tune.hysteresis; return ORPHEUS_OK;
    }
    if (strcmp(key, "mode")==0) {
        value->type=ORPHEUS_VALUE_INT; value->value.i32=s->mode; return ORPHEUS_OK;
    }
    return ORPHEUS_ERR_NOT_FOUND;
}
static int configure_parameters(orpheus_builtin_threshold_cross_Parameters* p, const OrpheusConfig* config) {
    if (!config || (config->param_count && (!config->param_ids || !config->param_values)))
        return ORPHEUS_ERR_INVALID_ARG;
    default_parameters(p);
    for (uint32_t i=0; i<config->param_count; ++i) {
        int result=update_parameter(p, config->param_ids[i], &config->param_values[i]);
        if (result!=ORPHEUS_OK) return result;
    }
    return orpheus_builtin_threshold_cross_validate(p);
}
static int cleanup(orpheus_builtin_threshold_cross_State* s) {
    int result=ORPHEUS_OK;
    if (s->_orpheus_cleanup_pending) {
        s->_orpheus_cleanup_pending=false;
        memset(&s->algorithm, 0, sizeof(s->algorithm));
    }
    return result;
}
static int prepare(void* state, const OrpheusConfig* config) {
    orpheus_builtin_threshold_cross_State* s=(orpheus_builtin_threshold_cross_State*)state;
    if (!s || !s->_orpheus_alive) return ORPHEUS_ERR_INVALID_ARG;
    orpheus_builtin_threshold_cross_Parameters candidate; int result=configure_parameters(&candidate, config);
    if (result!=ORPHEUS_OK) return result;
    result=cleanup(s); if (result!=ORPHEUS_OK) return result;
    commit_parameters(s, &candidate);
    s->_orpheus_cleanup_pending=true;
    return ORPHEUS_OK;
}
static int create(void** state, const OrpheusConfig* config) {
    if (!state) return ORPHEUS_ERR_INVALID_ARG;
    *state=NULL;
    if (!config || !config->state_block) return ORPHEUS_ERR_INVALID_ARG;
    if ((uintptr_t)config->state_block % descriptor.alignment) return ORPHEUS_ERR_INVALID_ARG;
    orpheus_builtin_threshold_cross_Parameters candidate; int result=configure_parameters(&candidate, config);
    if (result!=ORPHEUS_OK) return result;
    orpheus_builtin_threshold_cross_State* s=(orpheus_builtin_threshold_cross_State*)config->state_block;
    memset(s, 0, sizeof(*s));
    orpheus_builtin_threshold_cross_bind_threshold(s, &s->threshold);
    orpheus_builtin_threshold_cross_bind_hysteresis(s, &s->hysteresis);
    commit_parameters(s, &candidate);
    s->_orpheus_alive=true; *state=s; return ORPHEUS_OK;
}
static int destroy(void* state) {
    orpheus_builtin_threshold_cross_State* s=(orpheus_builtin_threshold_cross_State*)state;
    if (!s) return ORPHEUS_ERR_INVALID_ARG;
    if (!s->_orpheus_alive) return ORPHEUS_OK;
    int result=cleanup(s); s->_orpheus_alive=false; return result;
}
static int reset(void* state) {
    orpheus_builtin_threshold_cross_State* s=(orpheus_builtin_threshold_cross_State*)state;
    if (!s || !s->_orpheus_alive) return ORPHEUS_ERR_INVALID_ARG;
    return orpheus_builtin_threshold_cross_reset(s);
}
static int register_slots(void* state, const OrpheusRegistry* reg) {
    orpheus_builtin_threshold_cross_State* s=(orpheus_builtin_threshold_cross_State*)state;
    if (!s || !s->_orpheus_alive || !reg || !reg->add) return ORPHEUS_ERR_INVALID_ARG;
    if (ORPHEUS_REG_SLOT(reg, s, threshold, ORPHEUS_SLOT_SETTING, "threshold", "阈值", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .flags=ORPHEUS_SLOT_TUNE | ORPHEUS_SLOT_DIRECT_WRITE | ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .bind_tune=orpheus_builtin_threshold_cross_bind_threshold)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, hysteresis, ORPHEUS_SLOT_SETTING, "hysteresis", "滞回", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_BLOCK_BOUNDARY, .unit="", .flags=ORPHEUS_SLOT_TUNE | ORPHEUS_SLOT_DIRECT_WRITE | ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .bind_tune=orpheus_builtin_threshold_cross_bind_hysteresis)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, mode, ORPHEUS_SLOT_SETTING, "mode", "边沿模式", ORPHEUS_VALUE_INT, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .min_i32=0, .max_i32=2)==ORPHEUS_SLOT_ID_INVALID)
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
    orpheus_builtin_threshold_cross_State* s=(orpheus_builtin_threshold_cross_State*)state;
    orpheus_builtin_threshold_cross_IO io={0};
    if (!s || !s->_orpheus_alive || !ctx) return ORPHEUS_ERR_INVALID_ARG;
    io.tick.input_index=0;
    if (ctx->inputs && ctx->input_count>(0) && ctx->inputs[0])
        return ORPHEUS_ERR_INVALID_ARG;
    io.tick.delivery=ctx->trigger_input==(0) ? ctx->delivery : NULL;
    if (io.tick.delivery && io.tick.delivery->buffer) return ORPHEUS_ERR_INVALID_ARG;
    double _orpheus_payload_in=(double)(1);
    if (!isfinite(_orpheus_payload_in) || _orpheus_payload_in < 1
            || _orpheus_payload_in > UINT32_MAX || _orpheus_payload_in != (uint32_t)_orpheus_payload_in)
        return ORPHEUS_ERR_INVALID_ARG;
    io.in.input_index=1;
    io.in.buffer=(ctx->inputs && ctx->input_count > (1)) ? ctx->inputs[1] : NULL;
    if (!valid_buffer(io.in.buffer, (uint32_t)(1),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.in.samples=io.in.buffer ? (const float*)io.in.buffer->data : NULL;
    if (io.in.buffer && io.in.buffer->frame_count != (uint32_t)_orpheus_payload_in)
        return ORPHEUS_ERR_INVALID_ARG;
    io.out.active=true;
    io.out.drive_port_no=1u;
    if (ctx->outputs && ctx->output_count>(0) && ctx->outputs[0])
        return ORPHEUS_ERR_INVALID_ARG;
    io.out.delivery=(OrpheusDelivery){.buffer=NULL,.frame_index=ctx->frame_index,
        .epoch=ctx->epoch,.timeline_flags=ctx->timeline_flags};
    double _orpheus_payload_level=(double)(1);
    if (!isfinite(_orpheus_payload_level) || _orpheus_payload_level < 1
            || _orpheus_payload_level > UINT32_MAX || _orpheus_payload_level != (uint32_t)_orpheus_payload_level)
        return ORPHEUS_ERR_INVALID_ARG;
    io.level.active=true;
    io.level.drive_port_no=2u;
    io.level.buffer=(ctx->outputs && ctx->output_count > (1)) ? ctx->outputs[1] : NULL;
    if (!valid_buffer(io.level.buffer, (uint32_t)(1),
        ORPHEUS_FORMAT_I32, sizeof(int32_t), _Alignof(int32_t)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.level.samples=io.level.buffer ? (int32_t*)io.level.buffer->data : NULL;
    if (io.level.buffer) {
        if ((uint32_t)_orpheus_payload_level > io.level.buffer->frame_capacity) return ORPHEUS_ERR_INVALID_ARG;
        io.level.buffer->frame_count=(uint32_t)_orpheus_payload_level;
    }
    io.level.delivery=(OrpheusDelivery){.buffer=io.level.buffer, .frame_index=ctx->frame_index,
        .epoch=ctx->epoch, .timeline_flags=ctx->timeline_flags};
    return orpheus_builtin_threshold_cross_algorithm(s, &io, ctx);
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
