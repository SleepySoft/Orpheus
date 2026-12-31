#include "component_state.h"
#include "component_api.h"
#include <math.h>
#include <stdio.h>
#include <string.h>

#define CHECK(c) do { if (!(c)) { fprintf(stderr, "line %d: %s\n", __LINE__, #c); return 1; } } while (0)
static int near(float a, float b) { return fabsf(a - b) < 1e-6f; }

int main(void) {
    static orpheus_builtin_projected_nlms_weights_State s;
    s.references=2; s.speakers=2; s.length=2; s.weight_columns=4;
    s.step_size=0.5f; s.retention=1; s.epsilon=1; s.weight_limit=100; s.learning_enabled=true;
    OrpheusConfig cfg={0}; cfg.block_size=1; cfg.sample_rate=2000;
    CHECK(orpheus_builtin_projected_nlms_weights_prepare(&s,&cfg)==ORPHEUS_OK);
    cfg.block_size=2;
    CHECK(orpheus_builtin_projected_nlms_weights_prepare(&s,&cfg)==ORPHEUS_ERR_INVALID_ARG);
    float xg[4]={1,2,3,4}, q[2]={2,-1}, w[8]={0};
    OrpheusBuffer xbuf={0}, qbuf={0}, wbuf={0};
    xbuf.data=xg; xbuf.channels=2; xbuf.frame_capacity=xbuf.frame_count=2;
    qbuf.data=q; qbuf.channels=2; qbuf.frame_capacity=qbuf.frame_count=1;
    wbuf.data=w; wbuf.channels=2; wbuf.frame_capacity=wbuf.frame_count=4;
    orpheus_builtin_projected_nlms_weights_IO io={0};
    io.read.input_index=ORPHEUS_BUILTIN_PROJECTED_NLMS_WEIGHTS_INPUT_READ;
    io.learn.input_index=ORPHEUS_BUILTIN_PROJECTED_NLMS_WEIGHTS_INPUT_LEARN;
    io.history.buffer=&xbuf; io.history.samples=xg; io.error.buffer=&qbuf; io.error.samples=q;
    io.out.buffer=&wbuf; io.out.samples=w; io.out.delivery.buffer=&wbuf; io.out.drive_port_no=1; io.out.active=true;
    OrpheusProcessContext ctx={0}; OrpheusDelivery input={0}; ctx.delivery=&input; ctx.frame_count=1; ctx.epoch=1;
    ctx.trigger_input=io.learn.input_index;
    CHECK(orpheus_builtin_projected_nlms_weights_algorithm(&s,&io,&ctx)==ORPHEUS_ERR_PROCESSING);
    ctx.trigger_input=io.read.input_index;
    CHECK(orpheus_builtin_projected_nlms_weights_algorithm(&s,&io,&ctx)==ORPHEUS_OK);
    CHECK(orpheus_builtin_projected_nlms_weights_algorithm(&s,&io,&ctx)==ORPHEUS_ERR_PROCESSING);
    ctx.trigger_input=io.learn.input_index;
    CHECK(orpheus_builtin_projected_nlms_weights_algorithm(&s,&io,&ctx)==ORPHEUS_OK);
    CHECK(orpheus_builtin_projected_nlms_weights_algorithm(&s,&io,&ctx)==ORPHEUS_ERR_PROCESSING);
    CHECK(near(s.reference_energy,30) && near(s.effective_mu,.5f/31) && s.updates==1 && s.learning_ticks==1);
    for (int k=0;k<4;++k) {
        CHECK(near(w[2*k],0) && near(w[2*k+1],0));
        CHECK(near(s.algorithm.weights[2*k], -xg[k]/31) && near(s.algorithm.weights[2*k+1], .5f*xg[k]/31));
    }
    ++ctx.frame_index; ctx.trigger_input=io.read.input_index;
    CHECK(orpheus_builtin_projected_nlms_weights_algorithm(&s,&io,&ctx)==ORPHEUS_OK);
    s.learning_enabled=false; s.retention=0; s.weight_limit=0;
    ctx.trigger_input=io.learn.input_index;
    CHECK(orpheus_builtin_projected_nlms_weights_algorithm(&s,&io,&ctx)==ORPHEUS_OK);
    CHECK(!memcmp(w,s.algorithm.weights,sizeof(w)) && s.effective_mu==0 && s.updates==1);
    ++ctx.frame_index; ctx.trigger_input=io.read.input_index;
    CHECK(orpheus_builtin_projected_nlms_weights_algorithm(&s,&io,&ctx)==ORPHEUS_OK);
    s.learning_enabled=true;
    ctx.trigger_input=io.learn.input_index;
    CHECK(orpheus_builtin_projected_nlms_weights_algorithm(&s,&io,&ctx)==ORPHEUS_OK);
    CHECK(s.limit_hits==2 && s.weight_norm==0 && s.updates==2);
    ++ctx.frame_index; ctx.trigger_input=io.read.input_index;
    CHECK(orpheus_builtin_projected_nlms_weights_algorithm(&s,&io,&ctx)==ORPHEUS_OK);
    q[0]=NAN; ctx.trigger_input=io.learn.input_index;
    CHECK(orpheus_builtin_projected_nlms_weights_algorithm(&s,&io,&ctx)==ORPHEUS_ERR_INVALID_ARG);
    CHECK(s.updates==2 && s.learning_ticks==3);
    puts("MIMO projected NLMS exact gradient, ordering, freeze, limit, finite validation passed.");
    return 0;
}
