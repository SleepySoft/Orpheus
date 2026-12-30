#include "component_state.h"
#include "component_api.h"
#include <math.h>
#include <stdint.h>

#define TAU 6.283185307179586476925286766559

static bool overlap(const void* a, size_t an, const void* b, size_t bn) {
    uintptr_t x=(uintptr_t)a, y=(uintptr_t)b;
    return x>=y ? x-y<bn : y-x<an;
}

int orpheus_builtin_quadrature_oscillator_reset(orpheus_builtin_quadrature_oscillator_State* s) {
    s->algorithm.phase=fmod((double)s->initial_phase_deg*TAU/360.0+TAU,TAU);
    s->phase_rad=(float)s->algorithm.phase;
    s->frequency_hz=0;
    return ORPHEUS_OK;
}
int orpheus_builtin_quadrature_oscillator_prepare(orpheus_builtin_quadrature_oscillator_State* s, const OrpheusConfig* c) {
    (void)c;
    return orpheus_builtin_quadrature_oscillator_reset(s);
}
int orpheus_builtin_quadrature_oscillator_algorithm(orpheus_builtin_quadrature_oscillator_State* s,
    orpheus_builtin_quadrature_oscillator_IO* io, const OrpheusProcessContext* ctx) {
    const uint32_t n=ctx->frame_count;
    if(!n) return ORPHEUS_OK;
    if(!ctx->sample_rate || !io->in.samples || !io->out.samples ||
       io->in.buffer->channels!=1 || io->in.buffer->frame_count!=n ||
       io->out.buffer->channels!=2 || io->out.buffer->frame_capacity<n) return ORPHEUS_ERR_INVALID_ARG;
    size_t ib=(size_t)n*sizeof(float), ob=2*ib;
    if(overlap(io->in.samples,ib,io->out.samples,ob) ||
       overlap(io->out.samples,ob,s,sizeof(*s))) return ORPHEUS_ERR_INVALID_ARG;
    if(io->frequency.buffer && (!io->frequency.samples || io->frequency.buffer->channels!=1 ||
       io->frequency.buffer->frame_count!=1 || overlap(io->frequency.samples,sizeof(float),io->out.samples,ob) ||
       overlap(io->frequency.samples,sizeof(float),io->in.samples,ib) ||
       overlap(io->frequency.samples,sizeof(float),s,sizeof(*s)))) return ORPHEUS_ERR_INVALID_ARG;
    const double factor=(double)s->frequency_scale*s->harmonic_order;
    for(uint32_t i=0;i<n;++i) {
        double f=(double)io->in.samples[i]*factor;
        if(!isfinite(f)||fabs(f)>=0.5*ctx->sample_rate) return ORPHEUS_ERR_INVALID_ARG;
    }
    double phase=s->algorithm.phase;
    for(uint32_t i=0;i<n;++i) {
        double f=(double)io->in.samples[i]*factor;
        io->out.samples[2*i]=(float)cos(phase);
        io->out.samples[2*i+1]=(float)sin(phase);
        phase+=TAU*f/ctx->sample_rate;
        if(phase>=TAU) phase-=TAU;
        if(phase<0) phase+=TAU;
        s->frequency_hz=(float)f;
    }
    s->algorithm.phase=phase; s->phase_rad=(float)phase;
    io->out.buffer->frame_count=n;
    if(io->frequency.buffer) io->frequency.samples[0]=s->frequency_hz;
    int rc=orpheus_builtin_quadrature_oscillator_emit_frequency(ctx,&io->frequency);
    if(rc) return rc;
    rc=orpheus_builtin_quadrature_oscillator_emit_out(ctx,&io->out);
    return rc ? rc : orpheus_builtin_quadrature_oscillator_emit_tick(ctx,&io->tick);
}
