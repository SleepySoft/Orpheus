#include "component_state.h"
#include "component_api.h"
#include <math.h>
#include <stdint.h>
static bool overlap(const void* a,size_t an,const void* b,size_t bn){
    uintptr_t x=(uintptr_t)a,y=(uintptr_t)b;return x>=y ? x-y<bn : y-x<an;
}
int orpheus_builtin_iq_synthesizer_algorithm(orpheus_builtin_iq_synthesizer_State* s,
    orpheus_builtin_iq_synthesizer_IO* io,const OrpheusProcessContext* ctx){
    uint32_t n=ctx->frame_count;
    if(!n)return ORPHEUS_OK;
    if(!io->weight.samples||!io->weight.buffer||io->weight.buffer->channels!=1||io->weight.buffer->frame_count!=2||
        !io->reference.samples||!io->reference.buffer||io->reference.buffer->channels!=2||io->reference.buffer->frame_count!=n||
        !io->out.samples||!io->out.buffer||io->out.buffer->channels!=1||io->out.buffer->frame_capacity<n)return ORPHEUS_ERR_INVALID_ARG;
    size_t bytes=(size_t)n*sizeof(float);
    if(overlap(io->out.samples,bytes,io->reference.samples,2*bytes)||overlap(io->out.samples,bytes,io->weight.samples,2*sizeof(float))||
        overlap(io->out.samples,bytes,s,sizeof(*s)))return ORPHEUS_ERR_INVALID_ARG;
    double wr=io->weight.samples[0],wi=io->weight.samples[1];
    if(!isfinite(wr)||!isfinite(wi))return ORPHEUS_ERR_INVALID_ARG;
    for(uint32_t i=0;i<n;++i){double y=wr*io->reference.samples[2*i]-wi*io->reference.samples[2*i+1];
        if(!isfinite(y)||fabs(y)>3.402823466e38)return ORPHEUS_ERR_INVALID_ARG;}
    s->applied_re=(float)wr;s->applied_im=(float)wi;
    for(uint32_t i=0;i<n;++i)io->out.samples[i]=(float)(wr*io->reference.samples[2*i]-wi*io->reference.samples[2*i+1]);
    io->out.buffer->frame_count=n;
    return orpheus_builtin_iq_synthesizer_emit_out(ctx,&io->out);
}
