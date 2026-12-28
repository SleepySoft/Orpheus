#include "component_state.h"
#include "component_api.h"
#include <math.h>

#define LN_FLOOR_DB (-120.0f)
#define LN_EPSILON (1.0e-12f)
static float energy_to_db(float energy) {
    return energy<=LN_EPSILON ? LN_FLOOR_DB : 10.0f*log10f(energy);
}
static float block_coeff(float ms,uint32_t frames,double sample_rate) {
    if(ms<=0 || !frames || sample_rate==0) return 1.0f;
    return 1.0f-expf(-(float)frames/(ms*0.001f*(float)sample_rate));
}
int orpheus_builtin_loudness_normalizer_reset(orpheus_builtin_loudness_normalizer_State* s) {
    s->algorithm.detector_energy=0;
    s->gain_db=0;
    s->input_db=LN_FLOOR_DB;
    s->output_db=LN_FLOOR_DB;
    return ORPHEUS_OK;
}
int orpheus_builtin_loudness_normalizer_prepare(orpheus_builtin_loudness_normalizer_State* s,
    const OrpheusConfig* config) {
    (void)config;
    return orpheus_builtin_loudness_normalizer_reset(s);
}
static bool overlap(const void* a,size_t na,const void* b,size_t nb) {
    uintptr_t x=(uintptr_t)a,y=(uintptr_t)b;
    return na && nb && (x>=y ? x-y<nb : y-x<na);
}
int orpheus_builtin_loudness_normalizer_algorithm(orpheus_builtin_loudness_normalizer_State* s,
    orpheus_builtin_loudness_normalizer_IO* io,const OrpheusProcessContext* ctx) {
    if(!io->in.buffer || !io->out.buffer || io->in.buffer->frame_count<ctx->frame_count)
        return ORPHEUS_ERR_INVALID_ARG;
    size_t count=(size_t)ctx->frame_count*s->channels,bytes=count*sizeof(float);
    if(overlap(io->in.samples,bytes,s,sizeof(*s)) || overlap(io->out.samples,bytes,s,sizeof(*s)) ||
       (io->in.samples!=io->out.samples && overlap(io->in.samples,bytes,io->out.samples,bytes)))
        return ORPHEUS_ERR_INVALID_ARG;
    if(!count) {
        io->out.buffer->frame_count=0;
        return orpheus_builtin_loudness_normalizer_emit_out(ctx,&io->out);
    }
    /* 图槽：已连接时用槽值替代 target_db / min_gain_db / max_gain_db / gate_db /
       detector_attack_ms / detector_release_ms / gain_attack_ms / gain_release_ms。 */
    float target_db=(*s->tune.target_db),min_gain_db=(*s->tune.min_gain_db),max_gain_db=(*s->tune.max_gain_db),
        gate_db=(*s->tune.gate_db),detector_attack_ms=(*s->tune.detector_attack_ms),detector_release_ms=(*s->tune.detector_release_ms),
        gain_attack_ms=(*s->tune.gain_attack_ms),gain_release_ms=(*s->tune.gain_release_ms);
    if(io->target_db_slot.buffer) {
        if(!io->target_db_slot.samples || io->target_db_slot.buffer->frame_count!=1) return ORPHEUS_ERR_INVALID_ARG;
        target_db=io->target_db_slot.samples[0];
        if(!isfinite(target_db)) return ORPHEUS_ERR_INVALID_ARG;
    }
    if(io->min_gain_db_slot.buffer) {
        if(!io->min_gain_db_slot.samples || io->min_gain_db_slot.buffer->frame_count!=1) return ORPHEUS_ERR_INVALID_ARG;
        min_gain_db=io->min_gain_db_slot.samples[0];
        if(!isfinite(min_gain_db)) return ORPHEUS_ERR_INVALID_ARG;
    }
    if(io->max_gain_db_slot.buffer) {
        if(!io->max_gain_db_slot.samples || io->max_gain_db_slot.buffer->frame_count!=1) return ORPHEUS_ERR_INVALID_ARG;
        max_gain_db=io->max_gain_db_slot.samples[0];
        if(!isfinite(max_gain_db)) return ORPHEUS_ERR_INVALID_ARG;
    }
    if(io->gate_db_slot.buffer) {
        if(!io->gate_db_slot.samples || io->gate_db_slot.buffer->frame_count!=1) return ORPHEUS_ERR_INVALID_ARG;
        gate_db=io->gate_db_slot.samples[0];
        if(!isfinite(gate_db)) return ORPHEUS_ERR_INVALID_ARG;
    }
    if(io->detector_attack_ms_slot.buffer) {
        if(!io->detector_attack_ms_slot.samples || io->detector_attack_ms_slot.buffer->frame_count!=1) return ORPHEUS_ERR_INVALID_ARG;
        detector_attack_ms=io->detector_attack_ms_slot.samples[0];
        if(!isfinite(detector_attack_ms) || detector_attack_ms<0.0f) return ORPHEUS_ERR_INVALID_ARG;
    }
    if(io->detector_release_ms_slot.buffer) {
        if(!io->detector_release_ms_slot.samples || io->detector_release_ms_slot.buffer->frame_count!=1) return ORPHEUS_ERR_INVALID_ARG;
        detector_release_ms=io->detector_release_ms_slot.samples[0];
        if(!isfinite(detector_release_ms) || detector_release_ms<0.0f) return ORPHEUS_ERR_INVALID_ARG;
    }
    if(io->gain_attack_ms_slot.buffer) {
        if(!io->gain_attack_ms_slot.samples || io->gain_attack_ms_slot.buffer->frame_count!=1) return ORPHEUS_ERR_INVALID_ARG;
        gain_attack_ms=io->gain_attack_ms_slot.samples[0];
        if(!isfinite(gain_attack_ms) || gain_attack_ms<0.0f) return ORPHEUS_ERR_INVALID_ARG;
    }
    if(io->gain_release_ms_slot.buffer) {
        if(!io->gain_release_ms_slot.samples || io->gain_release_ms_slot.buffer->frame_count!=1) return ORPHEUS_ERR_INVALID_ARG;
        gain_release_ms=io->gain_release_ms_slot.samples[0];
        if(!isfinite(gain_release_ms) || gain_release_ms<0.0f) return ORPHEUS_ERR_INVALID_ARG;
    }
    float energy=0;
    for(size_t n=0;n<count;n++) energy+=io->in.samples[n]*io->in.samples[n];
    energy/=(float)count;
    float block_db=energy_to_db(energy);
    if(s->algorithm.detector_energy<=LN_EPSILON && energy>LN_EPSILON) {
        s->algorithm.detector_energy=energy;
    } else {
        float ms=energy>s->algorithm.detector_energy ? detector_attack_ms : detector_release_ms;
        float coefficient=block_coeff(ms,ctx->frame_count,ctx->sample_rate);
        s->algorithm.detector_energy+=coefficient*(energy-s->algorithm.detector_energy);
    }
    s->input_db=energy_to_db(s->algorithm.detector_energy);
    float desired=s->gain_db;
    if(block_db>=gate_db) {
        float lower=min_gain_db<max_gain_db ? min_gain_db : max_gain_db;
        float upper=min_gain_db<max_gain_db ? max_gain_db : min_gain_db;
        desired=target_db-s->input_db;
        if(desired<lower) desired=lower;
        else if(desired>upper) desired=upper;
    }
    float old_db=s->gain_db;
    float ms=desired<old_db ? gain_attack_ms : gain_release_ms;
    float coefficient=block_coeff(ms,ctx->frame_count,ctx->sample_rate);
    s->gain_db+=coefficient*(desired-s->gain_db);
    s->output_db=s->input_db>LN_FLOOR_DB ? s->input_db+s->gain_db : LN_FLOOR_DB;
    float old_linear=powf(10.0f,old_db/20.0f),new_linear=powf(10.0f,s->gain_db/20.0f);
    float step=(new_linear-old_linear)/(float)ctx->frame_count,gain=old_linear;
    for(uint32_t n=0;n<ctx->frame_count;n++) {
        gain+=step;
        for(int32_t c=0;c<s->channels;c++) {
            size_t index=(size_t)n*s->channels+c;
            io->out.samples[index]=io->in.samples[index]*gain;
        }
    }
    io->out.buffer->frame_count=ctx->frame_count;
    return orpheus_builtin_loudness_normalizer_emit_out(ctx,&io->out);
}
