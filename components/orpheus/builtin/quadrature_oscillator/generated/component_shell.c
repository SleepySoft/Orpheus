#include "component_state.h"
#include <string.h>
#include <math.h>

static const OrpheusPort ports[] = {
    {.id="in", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_AUDIO, .sample_format=ORPHEUS_FORMAT_F32, .channels=1, .sample_rate=0, .block_size=0, .is_variable=false, .channels_param=NULL},
    {.id="rpm", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_BULK, .sample_format=ORPHEUS_FORMAT_F32, .channels=1, .sample_rate=0, .block_size=1, .is_variable=false, .channels_param=NULL},
    {.id="run", .direction=ORPHEUS_PORT_INPUT, .type=ORPHEUS_PORT_TRIGGER, .sample_format=ORPHEUS_FORMAT_F32, .channels=0, .sample_rate=0, .block_size=0, .is_variable=false, .channels_param=NULL},
    {.id="frequency", .direction=ORPHEUS_PORT_OUTPUT, .type=ORPHEUS_PORT_BULK, .sample_format=ORPHEUS_FORMAT_F32, .channels=1, .sample_rate=0, .block_size=1, .is_variable=false, .channels_param=NULL},
    {.id="out", .direction=ORPHEUS_PORT_OUTPUT, .type=ORPHEUS_PORT_AUDIO, .sample_format=ORPHEUS_FORMAT_F32, .channels=2, .sample_rate=0, .block_size=0, .is_variable=false, .channels_param=NULL},
    {.id="tick", .direction=ORPHEUS_PORT_OUTPUT, .type=ORPHEUS_PORT_TRIGGER, .sample_format=ORPHEUS_FORMAT_F32, .channels=0, .sample_rate=0, .block_size=0, .is_variable=false, .channels_param=NULL},
};

static const OrpheusParameter params[] = {
    {.id="frequency_scale", .name="输入单位到Hz的比例", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=1.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .readback=true, .persistent=true, .affects_signature=false, .min_f32=0.000000000e+00f, .max_f32=1.000000000e+03f},
    {.id="harmonic_order", .name="阶次倍率", .type=ORPHEUS_VALUE_INT, .default_value={.type=ORPHEUS_VALUE_INT, .value.i32=1}, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .readback=true, .persistent=true, .affects_signature=false, .min_i32=1, .max_i32=64},
    {.id="initial_phase_deg", .name="初始相位", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=0.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="deg", .readback=true, .persistent=true, .affects_signature=false, .min_f32=-3.600000000e+02f, .max_f32=3.600000000e+02f},
    {.id="frequency_hz", .name="当前末样本频率", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=0.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="Hz", .readback=true, .persistent=false, .affects_signature=false},
    {.id="phase_rad", .name="下一样本相位", .type=ORPHEUS_VALUE_FLOAT, .default_value={.type=ORPHEUS_VALUE_FLOAT, .value.f32=0.000000000e+00f}, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="rad", .readback=true, .persistent=false, .affects_signature=false},
};

static const OrpheusComponentDescriptor descriptor = {
    .id="orpheus.builtin.quadrature_oscillator", .version="1.0.0", .abi_version=7,
    .ports=ports, .port_count=6,
    .params=params, .param_count=5,
    .state_size=sizeof(orpheus_builtin_quadrature_oscillator_State), .alignment=_Alignof(orpheus_builtin_quadrature_oscillator_State),
    .scratch_size=0, .latency_samples=0,
    .realtime_safe=true, .supports_inplace=false
};
static const OrpheusComponentDescriptor* get_descriptor(void) { return &descriptor; }

typedef struct orpheus_builtin_quadrature_oscillator_Parameters {
    float frequency_scale;
    int32_t harmonic_order;
    float initial_phase_deg;
    float frequency_hz;
    float phase_rad;
} orpheus_builtin_quadrature_oscillator_Parameters;
static void snapshot_parameters(const orpheus_builtin_quadrature_oscillator_State* s, orpheus_builtin_quadrature_oscillator_Parameters* p) {
    (void)s; memset(p, 0, sizeof(*p));
    p->frequency_scale=s->frequency_scale;
    p->harmonic_order=s->harmonic_order;
    p->initial_phase_deg=s->initial_phase_deg;
    p->frequency_hz=s->frequency_hz;
    p->phase_rad=s->phase_rad;
}
static void commit_parameters(orpheus_builtin_quadrature_oscillator_State* s, const orpheus_builtin_quadrature_oscillator_Parameters* p) {
    (void)s; (void)p;
    s->frequency_scale=p->frequency_scale;
    s->harmonic_order=p->harmonic_order;
    s->initial_phase_deg=p->initial_phase_deg;
    s->frequency_hz=p->frequency_hz;
    s->phase_rad=p->phase_rad;
}
static void default_parameters(orpheus_builtin_quadrature_oscillator_Parameters* p) {
    memset(p, 0, sizeof(*p));
    p->frequency_scale=1.000000000e+00f;
    p->harmonic_order=1;
    p->initial_phase_deg=0.000000000e+00f;
    p->frequency_hz=0.000000000e+00f;
    p->phase_rad=0.000000000e+00f;
}
static int update_parameter(orpheus_builtin_quadrature_oscillator_Parameters* p, const char* key, const OrpheusValue* value) {
    if (!p || !key || !value) return ORPHEUS_ERR_INVALID_ARG;
    if (strcmp(key, "frequency_scale") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.f32<0.000000000e+00f || value->value.f32>1.000000000e+03f) return ORPHEUS_ERR_INVALID_ARG;
        p->frequency_scale=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "harmonic_order") == 0) {
        if (value->type!=ORPHEUS_VALUE_INT) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.i32<1 || value->value.i32>64) return ORPHEUS_ERR_INVALID_ARG;
        p->harmonic_order=value->value.i32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "initial_phase_deg") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        if (value->value.f32<-3.600000000e+02f || value->value.f32>3.600000000e+02f) return ORPHEUS_ERR_INVALID_ARG;
        p->initial_phase_deg=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "frequency_hz") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        p->frequency_hz=value->value.f32;
        return ORPHEUS_OK;
    }
    if (strcmp(key, "phase_rad") == 0) {
        if (value->type!=ORPHEUS_VALUE_FLOAT) return ORPHEUS_ERR_INVALID_ARG;
        if (!isfinite(value->value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        p->phase_rad=value->value.f32;
        return ORPHEUS_OK;
    }
    return ORPHEUS_ERR_NOT_FOUND;
}
static int set_parameter(void* state, const char* key, const OrpheusValue* value) {
    orpheus_builtin_quadrature_oscillator_State* s=(orpheus_builtin_quadrature_oscillator_State*)state;
    if (!s || !s->_orpheus_alive || !key || !value) return ORPHEUS_ERR_INVALID_ARG;
    if (strcmp(key, "frequency_hz")==0) return ORPHEUS_ERR_UNSUPPORTED;
    if (strcmp(key, "phase_rad")==0) return ORPHEUS_ERR_UNSUPPORTED;
    orpheus_builtin_quadrature_oscillator_Parameters before, candidate; snapshot_parameters(s, &before); candidate=before;
    int result=update_parameter(&candidate, key, value);
    if (result!=ORPHEUS_OK) return result;
    commit_parameters(s, &candidate); return ORPHEUS_OK;
}
static int get_parameter(void* state, const char* key, OrpheusValue* value) {
    orpheus_builtin_quadrature_oscillator_State* s=(orpheus_builtin_quadrature_oscillator_State*)state;
    if (!s || !s->_orpheus_alive || !key || !value) return ORPHEUS_ERR_INVALID_ARG;
    if (strcmp(key, "frequency_scale")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->frequency_scale; return ORPHEUS_OK;
    }
    if (strcmp(key, "harmonic_order")==0) {
        value->type=ORPHEUS_VALUE_INT; value->value.i32=s->harmonic_order; return ORPHEUS_OK;
    }
    if (strcmp(key, "initial_phase_deg")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->initial_phase_deg; return ORPHEUS_OK;
    }
    if (strcmp(key, "frequency_hz")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->frequency_hz; return ORPHEUS_OK;
    }
    if (strcmp(key, "phase_rad")==0) {
        value->type=ORPHEUS_VALUE_FLOAT; value->value.f32=s->phase_rad; return ORPHEUS_OK;
    }
    return ORPHEUS_ERR_NOT_FOUND;
}
static int configure_parameters(orpheus_builtin_quadrature_oscillator_Parameters* p, const OrpheusConfig* config) {
    if (!config || (config->param_count && (!config->param_ids || !config->param_values)))
        return ORPHEUS_ERR_INVALID_ARG;
    default_parameters(p);
    for (uint32_t i=0; i<config->param_count; ++i) {
        int result=update_parameter(p, config->param_ids[i], &config->param_values[i]);
        if (result!=ORPHEUS_OK) return result;
    }
    return ORPHEUS_OK;
}
static int cleanup(orpheus_builtin_quadrature_oscillator_State* s) {
    int result=ORPHEUS_OK;
    if (s->_orpheus_cleanup_pending) {
        s->_orpheus_cleanup_pending=false;
        memset(&s->algorithm, 0, sizeof(s->algorithm));
    }
    return result;
}
static int prepare(void* state, const OrpheusConfig* config) {
    orpheus_builtin_quadrature_oscillator_State* s=(orpheus_builtin_quadrature_oscillator_State*)state;
    if (!s || !s->_orpheus_alive) return ORPHEUS_ERR_INVALID_ARG;
    orpheus_builtin_quadrature_oscillator_Parameters candidate; int result=configure_parameters(&candidate, config);
    if (result!=ORPHEUS_OK) return result;
    result=cleanup(s); if (result!=ORPHEUS_OK) return result;
    commit_parameters(s, &candidate);
    s->_orpheus_cleanup_pending=true;
    result=orpheus_builtin_quadrature_oscillator_prepare(s, config);
    if (result!=ORPHEUS_OK) { (void)cleanup(s); return result; }
    return ORPHEUS_OK;
}
static int create(void** state, const OrpheusConfig* config) {
    if (!state) return ORPHEUS_ERR_INVALID_ARG;
    *state=NULL;
    if (!config || !config->state_block) return ORPHEUS_ERR_INVALID_ARG;
    if ((uintptr_t)config->state_block % descriptor.alignment) return ORPHEUS_ERR_INVALID_ARG;
    orpheus_builtin_quadrature_oscillator_Parameters candidate; int result=configure_parameters(&candidate, config);
    if (result!=ORPHEUS_OK) return result;
    orpheus_builtin_quadrature_oscillator_State* s=(orpheus_builtin_quadrature_oscillator_State*)config->state_block;
    memset(s, 0, sizeof(*s)); commit_parameters(s, &candidate);
    s->_orpheus_alive=true; *state=s; return ORPHEUS_OK;
}
static int destroy(void* state) {
    orpheus_builtin_quadrature_oscillator_State* s=(orpheus_builtin_quadrature_oscillator_State*)state;
    if (!s) return ORPHEUS_ERR_INVALID_ARG;
    if (!s->_orpheus_alive) return ORPHEUS_OK;
    int result=cleanup(s); s->_orpheus_alive=false; return result;
}
static int reset(void* state) {
    orpheus_builtin_quadrature_oscillator_State* s=(orpheus_builtin_quadrature_oscillator_State*)state;
    if (!s || !s->_orpheus_alive) return ORPHEUS_ERR_INVALID_ARG;
    return orpheus_builtin_quadrature_oscillator_reset(s);
}
static int register_slots(void* state, const OrpheusRegistry* reg) {
    orpheus_builtin_quadrature_oscillator_State* s=(orpheus_builtin_quadrature_oscillator_State*)state;
    if (!s || !s->_orpheus_alive || !reg || !reg->add) return ORPHEUS_ERR_INVALID_ARG;
    if (ORPHEUS_REG_SLOT(reg, s, frequency_scale, ORPHEUS_SLOT_SETTING, "frequency_scale", "输入单位到Hz的比例", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .min_f32=0.000000000e+00f, .max_f32=1.000000000e+03f)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, harmonic_order, ORPHEUS_SLOT_SETTING, "harmonic_order", "阶次倍率", ORPHEUS_VALUE_INT, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .min_i32=1, .max_i32=64)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, initial_phase_deg, ORPHEUS_SLOT_SETTING, "initial_phase_deg", "初始相位", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_RESTART_REQUIRED, .unit="deg", .flags=ORPHEUS_SLOT_READBACK | ORPHEUS_SLOT_PERSISTENT, .min_f32=-3.600000000e+02f, .max_f32=3.600000000e+02f)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, frequency_hz, ORPHEUS_SLOT_PROBE, "frequency_hz", "当前末样本频率", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="Hz", .flags=ORPHEUS_SLOT_READBACK)==ORPHEUS_SLOT_ID_INVALID)
        return ORPHEUS_ERR_PROCESSING;
    if (ORPHEUS_REG_SLOT(reg, s, phase_rad, ORPHEUS_SLOT_PROBE, "phase_rad", "下一样本相位", ORPHEUS_VALUE_FLOAT, .update_policy=ORPHEUS_UPDATE_IMMEDIATE, .unit="rad", .flags=ORPHEUS_SLOT_READBACK)==ORPHEUS_SLOT_ID_INVALID)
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
    orpheus_builtin_quadrature_oscillator_State* s=(orpheus_builtin_quadrature_oscillator_State*)state;
    orpheus_builtin_quadrature_oscillator_IO io={0};
    if (!s || !s->_orpheus_alive || !ctx) return ORPHEUS_ERR_INVALID_ARG;
    io.in.input_index=0;
    io.in.buffer=(ctx->inputs && ctx->input_count > (0)) ? ctx->inputs[0] : NULL;
    if (!valid_buffer(io.in.buffer, (uint32_t)(1),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.in.samples=io.in.buffer ? (const float*)io.in.buffer->data : NULL;
    double _orpheus_payload_rpm=(double)(1);
    if (!isfinite(_orpheus_payload_rpm) || _orpheus_payload_rpm < 1
            || _orpheus_payload_rpm > UINT32_MAX || _orpheus_payload_rpm != (uint32_t)_orpheus_payload_rpm)
        return ORPHEUS_ERR_INVALID_ARG;
    io.rpm.input_index=1;
    io.rpm.buffer=(ctx->inputs && ctx->input_count > (1)) ? ctx->inputs[1] : NULL;
    if (!valid_buffer(io.rpm.buffer, (uint32_t)(1),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.rpm.samples=io.rpm.buffer ? (const float*)io.rpm.buffer->data : NULL;
    if (io.rpm.buffer && io.rpm.buffer->frame_count != (uint32_t)_orpheus_payload_rpm)
        return ORPHEUS_ERR_INVALID_ARG;
    io.run.input_index=2;
    if (ctx->inputs && ctx->input_count>(2) && ctx->inputs[2])
        return ORPHEUS_ERR_INVALID_ARG;
    io.run.delivery=ctx->trigger_input==(2) ? ctx->delivery : NULL;
    if (io.run.delivery && io.run.delivery->buffer) return ORPHEUS_ERR_INVALID_ARG;
    double _orpheus_payload_frequency=(double)(1);
    if (!isfinite(_orpheus_payload_frequency) || _orpheus_payload_frequency < 1
            || _orpheus_payload_frequency > UINT32_MAX || _orpheus_payload_frequency != (uint32_t)_orpheus_payload_frequency)
        return ORPHEUS_ERR_INVALID_ARG;
    io.frequency.active=true;
    io.frequency.drive_port_no=1u;
    io.frequency.buffer=(ctx->outputs && ctx->output_count > (0)) ? ctx->outputs[0] : NULL;
    if (!valid_buffer(io.frequency.buffer, (uint32_t)(1),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.frequency.samples=io.frequency.buffer ? (float*)io.frequency.buffer->data : NULL;
    if (io.frequency.buffer) {
        if ((uint32_t)_orpheus_payload_frequency > io.frequency.buffer->frame_capacity) return ORPHEUS_ERR_INVALID_ARG;
        io.frequency.buffer->frame_count=(uint32_t)_orpheus_payload_frequency;
    }
    io.frequency.delivery=(OrpheusDelivery){.buffer=io.frequency.buffer, .frame_index=ctx->frame_index,
        .epoch=ctx->epoch, .timeline_flags=ctx->timeline_flags};
    io.out.active=true;
    io.out.drive_port_no=2u;
    io.out.buffer=(ctx->outputs && ctx->output_count > (1)) ? ctx->outputs[1] : NULL;
    if (!valid_buffer(io.out.buffer, (uint32_t)(2),
        ORPHEUS_FORMAT_F32, sizeof(float), _Alignof(float)))
        return ORPHEUS_ERR_INVALID_ARG;
    io.out.samples=io.out.buffer ? (float*)io.out.buffer->data : NULL;
    if (io.out.buffer) {
        if (ctx->frame_count > io.out.buffer->frame_capacity) return ORPHEUS_ERR_INVALID_ARG;
        io.out.buffer->frame_count=ctx->frame_count;
    }
    io.out.delivery=(OrpheusDelivery){.buffer=io.out.buffer, .frame_index=ctx->frame_index,
        .epoch=ctx->epoch, .timeline_flags=ctx->timeline_flags};
    io.tick.active=true;
    io.tick.drive_port_no=3u;
    if (ctx->outputs && ctx->output_count>(2) && ctx->outputs[2])
        return ORPHEUS_ERR_INVALID_ARG;
    io.tick.delivery=(OrpheusDelivery){.buffer=NULL,.frame_index=ctx->frame_index,
        .epoch=ctx->epoch,.timeline_flags=ctx->timeline_flags};
    return orpheus_builtin_quadrature_oscillator_algorithm(s, &io, ctx);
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
