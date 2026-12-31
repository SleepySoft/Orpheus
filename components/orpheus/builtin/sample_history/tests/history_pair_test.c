#include "sample_history/generated/component_state.h"
#include "history_matrix_dot/generated/component_state.h"
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
static int emission(void* u,uint32_t port,const OrpheusDelivery* d){
    uint32_t* counter=u;
    assert(port==++*counter); assert(d);
    return ORPHEUS_OK;
}
int main(void) {
    orpheus_builtin_sample_history_State h={.channels=2,.length=3,.delay_samples=1};
    orpheus_builtin_history_matrix_dot_State s={.references=2,.length=3,.speakers=2,.weight_columns=6};
    OrpheusConfig config={.block_size=1,.sample_rate=2000};
    assert(orpheus_builtin_sample_history_prepare(&h,&config)==ORPHEUS_OK);
    assert(orpheus_builtin_history_matrix_dot_prepare(&s,&config)==ORPHEUS_OK);
    float in[2],x[6],xg[6],weights[12]={1,4,2,5,3,6,4,7,5,8,6,9},y[2];
    OrpheusBuffer bi={.data=in,.format=ORPHEUS_FORMAT_F32,.channels=2,.frame_count=1,.frame_capacity=1,.interleaved=true},
        bx={.data=x,.format=ORPHEUS_FORMAT_F32,.channels=2,.frame_count=3,.frame_capacity=3,.interleaved=true},
        bg={.data=xg,.format=ORPHEUS_FORMAT_F32,.channels=2,.frame_count=3,.frame_capacity=3,.interleaved=true},
        bw={.data=weights,.format=ORPHEUS_FORMAT_F32,.channels=2,.frame_count=6,.frame_capacity=6,.interleaved=true},
        by={.data=y,.format=ORPHEUS_FORMAT_F32,.channels=2,.frame_count=1,.frame_capacity=1,.interleaved=true};
    orpheus_builtin_sample_history_IO io={.in={.buffer=&bi,.samples=in},.run={.input_index=1},
        .current={.buffer=&bx,.samples=x,.active=true,.drive_port_no=1,.delivery={.buffer=&bx}},
        .delayed={.buffer=&bg,.samples=xg,.active=true,.drive_port_no=2,.delivery={.buffer=&bg}},
        .tick={.active=true,.drive_port_no=3}};
    uint32_t counter=0; OrpheusContinuation continuation={.user=&counter,.emit=emission};
    OrpheusProcessContext ctx={.frame_count=1,.sample_rate=2000,.epoch=1,.trigger_input=1,.continuation=&continuation};
    for(unsigned n=0;n<16;++n) {
        in[0]=(float)(n+1);in[1]=10*in[0];ctx.frame_index=n;counter=0;
        assert(orpheus_builtin_sample_history_algorithm(&h,&io,&ctx)==ORPHEUS_OK);
        assert(counter==3);
        for(int l=0;l<3;++l)for(int c=0;c<2;++c) {
            float mul=c?10:1;
            float expect=n+1>(unsigned)l?mul*(n+1-l):0;
            float delay=n>(unsigned)l?mul*(n-l):0;
            assert(x[2*l+c]==expect); assert(xg[2*l+c]==delay);
        }
        counter=0;
        assert(orpheus_builtin_sample_history_algorithm(&h,&io,&ctx)==ORPHEUS_ERR_PROCESSING);
    }
    orpheus_builtin_history_matrix_dot_IO d={.history={.buffer=&bx,.samples=x},
        .weights={.buffer=&bw,.samples=weights},
        .out={.buffer=&by,.samples=y,.active=true,.drive_port_no=1,.delivery={.buffer=&by}}};
    counter=0;
    assert(orpheus_builtin_history_matrix_dot_algorithm(&s,&d,&ctx)==ORPHEUS_OK);
    assert(counter==1);
    for(unsigned j=0;j<2;++j){
        float expected=0;for(unsigned col=0;col<6;++col)expected+=weights[col*2+j]*x[col];
        assert(y[j]==expected);
    }
    weights[0]=NAN;
    assert(orpheus_builtin_history_matrix_dot_algorithm(&s,&d,&ctx)==ORPHEUS_ERR_INVALID_ARG);
    ctx.timeline_flags=ORPHEUS_TIMELINE_DISCONTINUITY;ctx.epoch=2;ctx.frame_index=0;counter=0;
    in[0]=1;in[1]=10;
    assert(orpheus_builtin_sample_history_algorithm(&h,&io,&ctx)==ORPHEUS_OK);
    assert(x[0]==1&&x[1]==10&&x[2]==0&&xg[0]==0&&h.filled_samples==1);
    assert(orpheus_builtin_sample_history_destroy(&h)==ORPHEUS_OK);
    puts("PASS: 16 ticks/wrap/zero history, publication order, repeated tick, 2x6 matrix dot, NaN, discontinuity");
    return 0;
}
