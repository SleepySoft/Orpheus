#include "component_state.h"
#include "component_api.h"
#include <math.h>
#include <stdint.h>
#include <limits.h>
#define TAU 6.283185307179586476925286766559
static bool overlap(const void* a,size_t an,const void* b,size_t bn) {
    uintptr_t x=(uintptr_t)a,y=(uintptr_t)b; return x>=y ? x-y<bn : y-x<an;
}
static void count(int32_t* n) { if(*n<INT32_MAX) ++*n; }
int orpheus_builtin_harmonic_weight_lms_reset(orpheus_builtin_harmonic_weight_lms_State* s) {
    s->algorithm=(orpheus_builtin_harmonic_weight_lms_AlgorithmState){0};
    s->weight_re=s->weight_im=s->weight_norm=0;
    s->gradient_re=s->gradient_im=0;
    s->path_re=s->path_im=s->effective_mu=0;
    s->updates=s->learning_ticks=s->limit_hits=0;
    return ORPHEUS_OK;
}
int orpheus_builtin_harmonic_weight_lms_prepare(orpheus_builtin_harmonic_weight_lms_State* s,const OrpheusConfig* c) {
    (void)c; return orpheus_builtin_harmonic_weight_lms_reset(s);
}
int orpheus_builtin_harmonic_weight_lms_algorithm(orpheus_builtin_harmonic_weight_lms_State* s,
    orpheus_builtin_harmonic_weight_lms_IO* io,const OrpheusProcessContext* ctx) {
    if(!ctx->frame_count) return ORPHEUS_OK;
    if(!ctx->sample_rate) return ORPHEUS_ERR_INVALID_ARG;
    orpheus_builtin_harmonic_weight_lms_AlgorithmState* a=&s->algorithm;
    if(ctx->trigger_input==io->learn.input_index) {
        /* 慢拍只更新下次读取的W。必须在同拍read之后，不允许重复学习。 */
        if(!a->generated||a->learned||a->frame_index!=ctx->frame_index||a->epoch!=ctx->epoch ||
           !io->baseband.samples||!io->frequency.samples||io->baseband.buffer->channels!=1||
           io->baseband.buffer->frame_count!=2||io->frequency.buffer->channels!=1||io->frequency.buffer->frame_count!=1)
            return ORPHEUS_ERR_PROCESSING;
        double f=io->frequency.samples[0], br=io->baseband.samples[0], bi=io->baseband.samples[1];
        if(!isfinite(f)||fabs(f)>=0.5*ctx->sample_rate||!isfinite(br)||!isfinite(bi)) return ORPHEUS_ERR_INVALID_ARG;
        /* 典型实路径 S_hat(z)=g z^-D；D应包含环境的反馈块延迟。 */
        double phase=-TAU*f*s->estimated_delay_samples/ctx->sample_rate;
        double hr=s->estimated_gain*cos(phase), hi=s->estimated_gain*sin(phase);
        double norm=hr*hr+hi*hi+s->epsilon;
        double gr=2*(hr*br+hi*bi)/norm, gi=2*(hr*bi-hi*br)/norm;
        if(!isfinite(gr)||!isfinite(gi)) return ORPHEUS_ERR_INVALID_ARG;
        s->path_re=(float)hr; s->path_im=(float)hi; s->gradient_re=(float)gr; s->gradient_im=(float)gi;
        count(&s->learning_ticks); a->learned=true;
        /* 关闭学习或步长为0精确冻结；DC与零次级路径不学习。 */
        s->effective_mu=0;
        if(!s->learning_enabled||s->step_size==0||f==0||s->estimated_gain==0) return ORPHEUS_OK;
        double wr=s->retention*a->re-s->step_size*gr, wi=s->retention*a->im-s->step_size*gi;
        double mag=hypot(wr,wi);
        if(!isfinite(mag)) return ORPHEUS_ERR_PROCESSING;
        if(mag>s->weight_limit&&mag>0) {double scale=s->weight_limit/mag; wr*=scale;wi*=scale;count(&s->limit_hits);}
        a->re=wr;a->im=wi;
        s->weight_re=(float)wr;s->weight_im=(float)wi;s->weight_norm=(float)hypot(wr,wi);
        s->effective_mu=s->step_size;count(&s->updates);
        return ORPHEUS_OK;
    }
    if(ctx->trigger_input!=io->read.input_index || !io->out.samples ||
        io->out.buffer->channels!=1 || io->out.buffer->frame_count!=2) return ORPHEUS_ERR_INVALID_ARG;
    if(a->generated&&a->epoch==ctx->epoch&&ctx->frame_index<=a->frame_index) return ORPHEUS_ERR_PROCESSING;
    if(overlap(io->out.samples,2*sizeof(float),s,sizeof(*s))) return ORPHEUS_ERR_INVALID_ARG;
    /* 同拍显式发布旧W，首拍及复位后是0；读取不会修改学习状态。 */
    double wr=a->re,wi=a->im,mag=hypot(wr,wi);
    if(mag>s->weight_limit&&mag>0) {double scale=s->weight_limit/mag;wr*=scale;wi*=scale;}
    io->out.samples[0]=(float)wr;io->out.samples[1]=(float)wi;
    a->frame_index=ctx->frame_index;a->epoch=ctx->epoch;a->generated=true;a->learned=false;
    return orpheus_builtin_harmonic_weight_lms_emit_out(ctx,&io->out);
}
