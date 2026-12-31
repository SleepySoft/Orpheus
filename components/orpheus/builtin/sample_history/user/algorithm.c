#include "component_state.h"
#include "component_api.h"
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <float.h>
#include <stdint.h>

static uint32_t capacity(const orpheus_builtin_sample_history_State* s) {
    return (uint32_t)(s->length+s->delay_samples);
}
static bool overlap(const void* a, size_t an, const void* b, size_t bn) {
    uintptr_t x=(uintptr_t)a,y=(uintptr_t)b;
    return a&&b&&(x>=y ? x-y<bn : y-x<an);
}
int orpheus_builtin_sample_history_validate(const orpheus_builtin_sample_history_Parameters* p) {
    return p->channels>=1&&p->channels<=8&&p->length>=1&&p->length<=128&&
        p->delay_samples>=0&&p->delay_samples<=4096 ? ORPHEUS_OK : ORPHEUS_ERR_INVALID_ARG;
}
int orpheus_builtin_sample_history_reset(orpheus_builtin_sample_history_State* s) {
    if(s->algorithm.ring) memset(s->algorithm.ring,0,(size_t)capacity(s)*s->channels*sizeof(float));
    s->algorithm.cursor=0;
    s->algorithm.valid=false;
    s->algorithm.epoch=s->algorithm.last_frame=0;
    s->current_energy=s->delayed_energy=0;
    s->filled_samples=0;
    return ORPHEUS_OK;
}
int orpheus_builtin_sample_history_prepare(orpheus_builtin_sample_history_State* s,const OrpheusConfig* c) {
    if(!c||c->block_size!=1) return ORPHEUS_ERR_INVALID_ARG;
    float* buf=(float*)calloc((size_t)capacity(s)*s->channels,sizeof(float));
    if(!buf)return ORPHEUS_ERR_OUT_OF_MEMORY;
    free(s->algorithm.ring);
    s->algorithm.ring=buf;
    return orpheus_builtin_sample_history_reset(s);
}
int orpheus_builtin_sample_history_destroy(orpheus_builtin_sample_history_State* s) {
    free(s->algorithm.ring);
    s->algorithm.ring=NULL;
    return ORPHEUS_OK;
}
static bool output_ok(const orpheus_builtin_sample_history_OutputF32* port,uint32_t channels,uint32_t frames) {
    return !port->buffer||(port->samples&&port->buffer->channels==channels&&port->buffer->frame_count==frames);
}
static float publish_window(const orpheus_builtin_sample_history_State* s,float* out,uint32_t delay) {
    uint32_t cap=capacity(s),pos=(s->algorithm.cursor+cap-delay)%cap;
    uint32_t channels=(uint32_t)s->channels;
    double energy=0;
    for(uint32_t l=0;l<(uint32_t)s->length;++l) {
        const float* row=s->algorithm.ring+(size_t)pos*channels;
        for(uint32_t c=0;c<channels;++c) {
            float v=row[c];
            if(out)out[(size_t)l*channels+c]=v;
            energy+=(double)v*v;
        }
        pos=pos ? pos-1:cap-1;
    }
    return energy>FLT_MAX ? FLT_MAX:(float)energy;
}
int orpheus_builtin_sample_history_algorithm(orpheus_builtin_sample_history_State* s,
    orpheus_builtin_sample_history_IO* io,const OrpheusProcessContext* ctx) {
    if(!ctx->frame_count)return ORPHEUS_OK;
    if(ctx->frame_count!=1||ctx->trigger_input!=io->run.input_index||!s->algorithm.ring||!io->in.samples||!io->in.buffer||
       io->in.buffer->frame_count!=1||io->in.buffer->channels!=(uint32_t)s->channels||
       !output_ok(&io->current,s->channels,s->length)||!output_ok(&io->delayed,s->channels,s->length))
        return ORPHEUS_ERR_INVALID_ARG;
    uint32_t cap=capacity(s),channels=(uint32_t)s->channels;
    size_t in_bytes=channels*sizeof(float),out_bytes=(size_t)channels*s->length*sizeof(float),
           ring_bytes=(size_t)cap*channels*sizeof(float);
    if(overlap(io->current.samples,out_bytes,io->in.samples,in_bytes)||
       overlap(io->delayed.samples,out_bytes,io->in.samples,in_bytes)||
       overlap(io->current.samples,out_bytes,io->delayed.samples,out_bytes)||
       overlap(io->current.samples,out_bytes,s,sizeof(*s))||
       overlap(io->delayed.samples,out_bytes,s,sizeof(*s))||
       overlap(io->current.samples,out_bytes,s->algorithm.ring,ring_bytes)||
       overlap(io->delayed.samples,out_bytes,s->algorithm.ring,ring_bytes))
        return ORPHEUS_ERR_INVALID_ARG;
    for(uint32_t c=0;c<channels;++c)if(!isfinite(io->in.samples[c]))return ORPHEUS_ERR_INVALID_ARG;
    if(s->algorithm.valid&&s->algorithm.epoch==ctx->epoch&&ctx->frame_index<=s->algorithm.last_frame)
        return ORPHEUS_ERR_PROCESSING;
    if((ctx->timeline_flags&ORPHEUS_TIMELINE_DISCONTINUITY)||
       (s->algorithm.valid&&s->algorithm.epoch!=ctx->epoch)) {
        int rc=orpheus_builtin_sample_history_reset(s);
        if(rc)return rc;
    }
    memcpy(s->algorithm.ring+(size_t)s->algorithm.cursor*channels,io->in.samples,in_bytes);
    if((uint32_t)s->filled_samples<cap)++s->filled_samples;
    s->current_energy=publish_window(s,io->current.samples,0);
    s->delayed_energy=publish_window(s,io->delayed.samples,(uint32_t)s->delay_samples);
    s->algorithm.cursor=(s->algorithm.cursor+1)%cap;
    s->algorithm.epoch=ctx->epoch;
    s->algorithm.last_frame=ctx->frame_index;
    s->algorithm.valid=true;
    int rc=orpheus_builtin_sample_history_emit_current(ctx,&io->current);
    if(rc)return rc;
    rc=orpheus_builtin_sample_history_emit_delayed(ctx,&io->delayed);
    return rc?rc:orpheus_builtin_sample_history_emit_tick(ctx,&io->tick);
}
