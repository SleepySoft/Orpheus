#include "component_state.h"
#include <string.h>
#include <math.h>

static const OrpheusPort ports[] = {
    {.id="in", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_AUDIO, .sample_format=ORPHEUS_FORMAT_F32, .channels=0, .sample_rate=0, .block_size=0, .is_variable=true, .channels_param="channels"},
    {.id="out", .direction=ORPHEUS_PORT_OUTPUT, .type=ORPHEUS_PORT_AUDIO, .sample_format=ORPHEUS_FORMAT_F32, .channels=0, .sample_rate=0, .block_size=0, .is_variable=true, .channels_param="channels"},
    {.id="width_slot", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_BULK, .sample_format=ORPHEUS_FORMAT_F32, .channels=1, .sample_rate=0, .block_size=1, .is_variable=false, .channels_param=NULL},
    {.id="air_slot", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_BULK, .sample_format=ORPHEUS_FORMAT_F32, .channels=1, .sample_rate=0, .block_size=1, .is_variable=false, .channels_param=NULL},
    {.id="mono_mix_slot", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_BULK, .sample_format=ORPHEUS_FORMAT_F32, .channels=1, .sample_rate=0, .block_size=1, .is_variable=false, .channels_param=NULL},
};

static const OrpheusParameter params[] = {
    {.id="width", .name="展宽度", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=1.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_SMOOTHED, .unit="", .readback=true, .persistent=true, .affects_signature=false, .min_f32=0.000000000e+00f, .max_f32=4.000000000e+00f},
    {.id="air", .name="清亮感", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=0.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_SMOOTHED, .unit="", .readback=true, .persistent=true, .affects_signature=false, .min_f32=0.000000000e+00f, .max_f32=1.000000000e+00f},
    {.id="mono_mix", .name="单声兼容", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=1.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_SMOOTHED, .unit="", .readback=true, .persistent=true, .affects_signature=false, .min_f32=0.000000000e+00f, .max_f32=1.000000000e+00f},
    {.id="air_fc", .name="清亮截止频率", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=6.000000000e+03f}, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="Hz", .readback=true, .persistent=true, .affects_signature=false, .min_f32=5.000000000e+02f, .max_f32=1.500000000e+04f},
    {.id="channels", .name="通道数", .type=ORPHEUS_VALUE_INT, .default_value={.type=ORPHEUS_VALUE_INT, .value.i32=2}, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .readback=true, .persistent=true, .affects_signature=true, .min_i32=2, .max_i32=2},
};

static const OrpheusComponentDescriptor descriptor = {
    .id="orpheus.builtin.spatial_enhancer", .version="1.1.0", .abi_version=7,
    .ports=ports, .port_count=5,
    .params=params, .param_count=5,
    .state_size=sizeof(orpheus_builtin_spatial_enhancer_State), .alignment=_Alignof(orpheus_builtin_spatial_enhancer_State),
    .scratch_size=0, .latency_samples=0,
    .realtime_safe=true, .supports_inplace=false
};
static const OrpheusComponentDescriptor* get_descriptor(void) { return &descriptor; }

typedef struct orpheus_builtin_spatial_enhancer_Parameters {
    float width;
    float air;
    float mono_mix;
    float air_fc;
    int32_t channels;
} orpheus_builtin_spatial_enhancer_Parameters;
static void snapshot_parameters(const orpheus_builtin_spatial_enhancer_State* s, orpheus_builtin_spatial_enhancer_Parameters* p) {
    (void)s; memset(p, 0, sizeof(*p));
    p->width=*s->tune.width;
    p->air=*s->tune.air;
    p->mono_mix=*s->tune.mono_mix;
    p->air_fc=s->air_fc;
    p->channels=s->channels;
}
static void commit_parameters(orpheus_builtin_spatial_enhancer_State* s, const orpheus_builtin_spatial_enhancer_Parameters* p) {
    (void)s; (void)p;
    *s->tune.width=p->width;
    *s->tune.air=p->air;
    *s->tune.mono_mix=p->mono_mix;
    s->air_fc=p->air_fc;
    s->channels=p->channels;
}
static void default_parameters(orpheus_builtin_spatial_enhancer_Parameters* p) {
    memset(p, 0, sizeof(*p));
    p->width=1.000000000e+00f;
    p->air=0.000000000e+00f;
    p->mono_mix=1.000000000e+00f;
    p->air_fc=6.000000000e+03f;
    p->channels=2;
}
static int update_parameter(orpheus_builtin_spatial_enhancer_Parameters* p, const char* key, const OrpheusValue* value) {
    if (!p || !key || !value) return ORPHEUS_ERR_INVALID_ARG;
    if (strcmp(key, "width") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.f32<0.000000000e+00f || value->value.f32>4.000000000e+00f) return ORPHEUS_ERR_INVALID_ARG;
        p->width=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "air") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.f32<0.000000000e+00f || value->value.f32>1.000000000e+00f) return ORPHEUS_ERR_INVALID_ARG;
        p->air=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "mono_mix") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.f32<0.000000000e+00f || value->value.f32>1.000000000e+00f) return ORPHEUS_ERR_INVALID_ARG;
        p->mono_mix=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "air_fc") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.f32<5.000000000e+02f || value->value.f32>1.500000000e+04f) return ORPHEUS_ERR_INVALID_ARG;
        p->air_fc=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "channels") == 0) {
        if (value->type!=ORPHEUS_VALUE_INT) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.i32<2 || value->value.i32>2) return ORPHEUS_ERR_INVALID_ARG;
        p->channels=value->value.i32;
        return ORPHEUS_OK;
    }
    return ORPHEUS_ERR_NOT_FOUND;
}
static int parameter_value(const orpheus_builtin_spatial_enhancer_Parameters* p, const char* key, OrpheusValue* value) {
    (void)p; (void)key; (void)value;
    if (strcmp(key, "width")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=p->width; return ORPHEUS_OK;
    }
    if (strcmp(key, "air")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=p->air; return ORPHEUS_OK;
    }
    if (strcmp(key, "mono_mix")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=p->mono_mix; return ORPHEUS_OK;
    }
    if (strcmp(key, "air_fc")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=p->air_fc; return ORPHEUS_OK;
    }
    if (strcmp(key, "channels")==0) {
        value->type=ORPHEUS_VALUE_INT; value->value.i32=p->channels; return ORPHEUS_OK;
    }
    return ORPHEUS_ERR_NOT_FOUND;
}
static int set_parameter(void* state, const char* key, const OrpheusValue* value) {
    orpheus_builtin_spatial_enhancer_State* s=(orpheus_builtin_spatial_enhancer_State*)state;
    if (!s || !s->_orpheus_alive || !key || !value) return ORPHEUS_ERR_INVALID_ARG;
    orpheus_builtin_spatial_enhancer_Parameters before, candidate; snapshot_parameters(s, &before); candidate=before;
    int result=update_parameter(&candidate, key, value);
    if (result!=ORPHEUS_OK) return result;
    OrpheusValue checked; result=parameter_value(&candidate, key, &checked);
    if (result!=ORPHEUS_OK) return result;
    result=orpheus_builtin_spatial_enhancer_set_parameter(s, key, &checked);
    if (result!=ORPHEUS_OK) { commit_parameters(s, &before); return result; }
    orpheus_builtin_spatial_enhancer_Parameters after; snapshot_parameters(s, &after);
    result=update_parameter(&after, key, &checked);
    if (result!=ORPHEUS_OK) { commit_parameters(s, &before); return result; }
    candidate=after;
    s->_orpheus_cleanup_pending=true;
    commit_parameters(s, &candidate); return ORPHEUS_OK;
}
static int get_parameter(void* state, const char* key, OrpheusValue* value) {
    orpheus_builtin_spatial_enhancer_State* s=(orpheus_builtin_spatial_enhancer_State*)state;
    if (!s || !s->_orpheus_alive || !key || !value) return ORPHEUS_ERR_INVALID_ARG;
    if (strcmp(key, "width")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=*s->tune.width; return ORPHEUS_OK;
    }
    if (strcmp(key, "air")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=*s->tune.air; return ORPHEUS_OK;
    }
    if (strcmp(key, "mono_mix")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=*s->tune.mono_mix; return ORPHEUS_OK;
    }
    if (strcmp(key, "air_fc")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->air_fc; return ORPHEUS_OK;
    }
    if (strcmp(key, "channels")==0) {
        value->type=ORPHEUS_VALUE_INT; value->value.i32=s->channels; return ORPHEUS_OK;
    }
    return ORPHEUS_ERR_NOT_FOUND;
}
static int configure_parameters(orpheus_builtin_spatial_enhancer_Parameters* p, const OrpheusConfig* config) {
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
static int cleanup(orpheus_builtin_spatial_enhancer_State* s) {
    int result=ORPHEUS_OK;
    if (s->_orpheus_cleanup_pending) {
        s->_orpheus_cleanup_pending=false;
        memset(&s->algorithm, 0, sizeof(s->algorithm));
    }
    return result;
}
static int prepare(void* state, const OrpheusConfig* config) {
    orpheus_builtin_spatial_enhancer_State* s=(orpheus_builtin_spatial_enhancer_State*)state;
    if (!s || !s->_orpheus_alive) return ORPHEUS_ERR_INVALID_ARG;
    orpheus_builtin_spatial_enhancer_Parameters candidate; int result=configure_parameters(&candidate, config);
    if (result!=ORPHEUS_OK) return result;
    result=cleanup(s); if (result!=ORPHEUS_OK) return result;
    commit_parameters(s, &candidate);
    s->_orpheus_cleanup_pending=true;
    result=orpheus_builtin_spatial_enhancer_prepare(s, config);
    if (result!=ORPHEUS_OK) { (void)cleanup(s); return result; }
    return ORPHEUS_OK;
}
static int create(void** state, const OrpheusConfig* config) {
    if (!state) return ORPHEUS_ERR_INVALID_ARG;
    *state=NULL;
    if (!config || !config->state_block) return ORPHEUS_ERR_INVALID_ARG;
    if ((uintptr_t)config->state_block % descriptor.alignment) return ORPHEUS_ERR_INVALID_ARG;
    orpheus_builtin_spatial_enhancer_Parameters candidate; int result=configure_parameters(&candidate, config);
    if (result!=ORPHEUS_OK) return result;
    orpheus_builtin_spatial_enhancer_State* s=(orpheus_builtin_spatial_enhancer_State*)config->state_block;
    memset(s, 0, sizeof(*s));
    orpheus_builtin_spatial_enhancer_bind_width(s, &s->width);
    orpheus_builtin_spatial_enhancer_bind_air(s, &s->air);
    orpheus_builtin_spatial_enhancer_bind_mono_mix(s, &s->mono_mix);
    commit_parameters(s, &candidate);
    s->_orpheus_alive=true; *state=s; return ORPHEUS_OK;
}
static int destroy(void* state) {
    orpheus_builtin_spatial_enhancer_State* s=(orpheus_builtin_spatial_enhancer_State*)state;
    if (!s) return ORPHEUS_ERR_INVALID_ARG;
    if (!s->_orpheus_alive) return ORPHEUS_OK;
    int result=cleanup(s); s->_orpheus_alive=false; return result;
}
static int reset(void* state) {
    orpheus_builtin_spatial_enhancer_State* s=(orpheus_builtin_spatial_enhancer_State*)state;
    if (!s || !s->_orpheus_alive) return ORPHEUS_ERR_INVALID_ARG;
    return orpheus_builtin_spatial_enhancer_reset(s);
}
static int register_slots(void* state, const OrpheusRegistry* reg) {
    orpheus_builtin_spatial_enhancer_State* s=(orpheus_builtin_spatial_enhancer_State*)state;
    if (!s || !s->_orpheus_alive || !reg || !reg->add) return ORPHEUS_ERR_INVALID_ARG;
    if (ORPHEUS_REG_SLOT(reg, s, width, ORPHEUS_SLOT_SETTING, "width", "展宽度", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_SMOOTHED, .unit="", .flags=ORPHEUS_SLOT_TUNE | ORPHEUS_SLOT_DIRECT_WRITE | ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .min_f32=0.000000000e+00f, .max_f32=4.000000000e+00f, .bind_tune=orpheus_builtin_spatial_enhancer_bind_width)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, air, ORPHEUS_SLOT_SETTING, "air", "清亮感", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_SMOOTHED, .unit="", .flags=ORPHEUS_SLOT_TUNE | ORPHEUS_SLOT_DIRECT_WRITE | ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .min_f32=0.000000000e+00f, .max_f32=1.000000000e+00f, .bind_tune=orpheus_builtin_spatial_enhancer_bind_air)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, mono_mix, ORPHEUS_SLOT_SETTING, "mono_mix", "单声兼容", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_SMOOTHED, .unit="", .flags=ORPHEUS_SLOT_TUNE | ORPHEUS_SLOT_DIRECT_WRITE | ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .min_f32=0.000000000e+00f, .max_f32=1.000000000e+00f, .bind_tune=orpheus_builtin_spatial_enhancer_bind_mono_mix)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, air_fc, ORPHEUS_SLOT_SETTING, "air_fc", "清亮截止频率", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="Hz", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .min_f32=5.000000000e+02f, .max_f32=1.500000000e+04f)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, channels, ORPHEUS_SLOT_SETTING, "channels", "通道数", ORPHEUS_VALUE_INT, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT | ORPHEUS_SLOT_AFFECTS_SIGNATURE, .min_i32=2, .max_i32=2)==ORPHEUS_SLOT_ID_INVALID)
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
    orpheus_builtin_spatial_enhancer_State* s=(orpheus_builtin_spatial_enhancer_State*)state;
    orpheus_builtin_spatial_enhancer_IO io={0};
    if (!s || !s->_orpheus_alive || !ctx) return ORPHEUS_ERR_INVALID_ARG;
    io.in.input_index=0;
    io.in.buffer=(ctx->inputs && ctx->input_count > (0)) ? ctx->inputs[0] : NULL;
    if (!valid_buffer(io.in.buffer, (uint32_t)(s->channels),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.in.samples=io.in.buffer ? (const float*)io.in.buffer->data : NULL;
    double _orpheus_payload_width_slot=(double)(1);
    if (!isfinite(_orpheus_payload_width_slot) || _orpheus_payload_width_slot < 1
            || _orpheus_payload_width_slot > UINT32_MAX || _orpheus_payload_width_slot != (uint32_t)_orpheus_payload_width_slot)
        return ORPHEUS_ERR_INVALID_ARG;
    io.width_slot.input_index=1;
    io.width_slot.buffer=(ctx->inputs && ctx->input_count > (1)) ? ctx->inputs[1] : NULL;
    if (!valid_buffer(io.width_slot.buffer, (uint32_t)(1),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.width_slot.samples=io.width_slot.buffer ? (const float*)io.width_slot.buffer->data : NULL;
    if (io.width_slot.buffer && io.width_slot.buffer->frame_count != (uint32_t)_orpheus_payload_width_slot)
        return ORPHEUS_ERR_INVALID_ARG;
    double _orpheus_payload_air_slot=(double)(1);
    if (!isfinite(_orpheus_payload_air_slot) || _orpheus_payload_air_slot < 1
            || _orpheus_payload_air_slot > UINT32_MAX || _orpheus_payload_air_slot != (uint32_t)_orpheus_payload_air_slot)
        return ORPHEUS_ERR_INVALID_ARG;
    io.air_slot.input_index=2;
    io.air_slot.buffer=(ctx->inputs && ctx->input_count > (2)) ? ctx->inputs[2] : NULL;
    if (!valid_buffer(io.air_slot.buffer, (uint32_t)(1),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.air_slot.samples=io.air_slot.buffer ? (const float*)io.air_slot.buffer->data : NULL;
    if (io.air_slot.buffer && io.air_slot.buffer->frame_count != (uint32_t)_orpheus_payload_air_slot)
        return ORPHEUS_ERR_INVALID_ARG;
    double _orpheus_payload_mono_mix_slot=(double)(1);
    if (!isfinite(_orpheus_payload_mono_mix_slot) || _orpheus_payload_mono_mix_slot < 1
            || _orpheus_payload_mono_mix_slot > UINT32_MAX || _orpheus_payload_mono_mix_slot != (uint32_t)_orpheus_payload_mono_mix_slot)
        return ORPHEUS_ERR_INVALID_ARG;
    io.mono_mix_slot.input_index=3;
    io.mono_mix_slot.buffer=(ctx->inputs && ctx->input_count > (3)) ? ctx->inputs[3] : NULL;
    if (!valid_buffer(io.mono_mix_slot.buffer, (uint32_t)(1),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.mono_mix_slot.samples=io.mono_mix_slot.buffer ? (const float*)io.mono_mix_slot.buffer->data : NULL;
    if (io.mono_mix_slot.buffer && io.mono_mix_slot.buffer->frame_count != (uint32_t)_orpheus_payload_mono_mix_slot)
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
    return orpheus_builtin_spatial_enhancer_algorithm(s, &io, ctx);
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
