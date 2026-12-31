#include "component_state.h"
#include "component_api.h"
#include <math.h>
#include <float.h>
#include <stdint.h>

static bool overlap(const void* a,size_t an,const void* b,size_t bn) {
    uintptr_t x=(uintptr_t)a,y=(uintptr_t)b;
    return a&&b&&(x>=y ? x-y<bn : y-x<an);
}
int orpheus_builtin_history_matrix_dot_validate(const orpheus_builtin_history_matrix_dot_Parameters* p) {
    return p->references>=1&&p->references<=8&&p->length>=1&&p->length<=128&&
        p->speakers>=1&&p->speakers<=8&&p->weight_columns==p->references*p->length ? ORPHEUS_OK:ORPHEUS_ERR_INVALID_ARG;
}
int orpheus_builtin_history_matrix_dot_prepare(orpheus_builtin_history_matrix_dot_State* s,const OrpheusConfig* c) {
    (void)s;
    return c&&c->block_size==1 ? ORPHEUS_OK:ORPHEUS_ERR_INVALID_ARG;
}
int orpheus_builtin_history_matrix_dot_algorithm(orpheus_builtin_history_matrix_dot_State* s,
    orpheus_builtin_history_matrix_dot_IO* io,const OrpheusProcessContext* ctx) {
    if(!ctx->frame_count)return ORPHEUS_OK;
    uint32_t cols=(uint32_t)s->weight_columns,spk=(uint32_t)s->speakers;
    if(ctx->frame_count!=1||!io->history.samples||!io->history.buffer||
       io->history.buffer->channels!=(uint32_t)s->references||io->history.buffer->frame_count!=(uint32_t)s->length||
       !io->weights.samples||!io->weights.buffer||io->weights.buffer->channels!=spk||io->weights.buffer->frame_count!=cols||
       !io->out.samples||!io->out.buffer||io->out.buffer->channels!=spk||io->out.buffer->frame_capacity<1)
        return ORPHEUS_ERR_INVALID_ARG;
    size_t output_bytes=spk*sizeof(float);
    if(overlap(io->out.samples,output_bytes,io->history.samples,cols*sizeof(float))||
       overlap(io->out.samples,output_bytes,io->weights.samples,(size_t)cols*spk*sizeof(float))||
       overlap(io->out.samples,output_bytes,s,sizeof(*s)))return ORPHEUS_ERR_INVALID_ARG;
    double result[8]={0};
    for(uint32_t c=0;c<cols;++c) {
        double x=io->history.samples[c];
        if(!isfinite(x))return ORPHEUS_ERR_INVALID_ARG;
        for(uint32_t j=0;j<spk;++j) {
            double w=io->weights.samples[(size_t)c*spk+j];
            if(!isfinite(w))return ORPHEUS_ERR_INVALID_ARG;
            result[j]+=w*x;
        }
    }
    double energy=0;
    for(uint32_t j=0;j<spk;++j) {
        if(!isfinite(result[j])||fabs(result[j])>FLT_MAX)return ORPHEUS_ERR_INVALID_ARG;
        energy+=result[j]*result[j];
    }
    s->output_energy=energy>FLT_MAX?FLT_MAX:(float)energy;
    for(uint32_t j=0;j<spk;++j)io->out.samples[j]=(float)result[j];
    io->out.buffer->frame_count=1;
    return orpheus_builtin_history_matrix_dot_emit_out(ctx,&io->out);
}
