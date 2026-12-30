#include "component_state.h"
#include "component_api.h"
#include <math.h>
#include <stdint.h>
#define TAU 6.283185307179586476925286766559
static bool overlap(const void* a,size_t an,const void* b,size_t bn) {
    uintptr_t x=(uintptr_t)a,y=(uintptr_t)b; return x>=y ? x-y<bn : y-x<an;
}
int orpheus_builtin_iq_demodulator_reset(orpheus_builtin_iq_demodulator_State* s) {
    s->algorithm.re=s->algorithm.im=0; s->baseband_re=s->baseband_im=s->alpha=0;
    return ORPHEUS_OK;
}
int orpheus_builtin_iq_demodulator_prepare(orpheus_builtin_iq_demodulator_State* s,const OrpheusConfig* c) {
    (void)c; return orpheus_builtin_iq_demodulator_reset(s);
}
int orpheus_builtin_iq_demodulator_algorithm(orpheus_builtin_iq_demodulator_State* s,
    orpheus_builtin_iq_demodulator_IO* io,const OrpheusProcessContext* ctx) {
    uint32_t n=ctx->frame_count;
    if(!n) return ORPHEUS_OK;
    if(!ctx->sample_rate || !(s->cutoff_hz>0 && s->cutoff_hz<0.5*ctx->sample_rate) ||
       !io->signal.samples || !io->reference.samples || io->signal.buffer->channels!=1 ||
       io->reference.buffer->channels!=2 || io->signal.buffer->frame_count!=n ||
       io->reference.buffer->frame_count!=n) return ORPHEUS_ERR_INVALID_ARG;
    if(io->out.buffer && (!io->out.samples || io->out.buffer->channels!=1 || io->out.buffer->frame_count!=2 ||
       overlap(io->out.samples,2*sizeof(float),io->signal.samples,n*sizeof(float)) ||
       overlap(io->out.samples,2*sizeof(float),io->reference.samples,2*n*sizeof(float)) ||
       overlap(io->out.samples,2*sizeof(float),s,sizeof(*s)))) return ORPHEUS_ERR_INVALID_ARG;
    for(uint32_t i=0;i<n;++i) if(!isfinite(io->signal.samples[i]) ||
       !isfinite(io->reference.samples[2*i]) || !isfinite(io->reference.samples[2*i+1])) return ORPHEUS_ERR_INVALID_ARG;
    double a=-expm1(-TAU*s->cutoff_hz/ctx->sample_rate), re=s->algorithm.re, im=s->algorithm.im;
    for(uint32_t i=0;i<n;++i) {
        double e=io->signal.samples[i];
        re+=a*(e*io->reference.samples[2*i]-re);
        im+=a*(-e*io->reference.samples[2*i+1]-im);
    }
    s->algorithm.re=re; s->algorithm.im=im;
    s->baseband_re=(float)re; s->baseband_im=(float)im; s->alpha=(float)a;
    if(io->out.buffer){io->out.samples[0]=s->baseband_re;io->out.samples[1]=s->baseband_im;}
    return orpheus_builtin_iq_demodulator_emit_out(ctx,&io->out);
}
