#include "component_state.h"
#include <math.h>
#include <stdio.h>
#include <string.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr,"断言失败，行 %d：%s\n",__LINE__,#x); return 1; } } while(0)

int main(void) {
    const OrpheusComponentInterface* api=orpheus_get_interface();
    float mono[960],input[64*8],output[64*8];
    const unsigned widths[]={1,2,4,8},chunks[]={61,7,32,3,64};
    for (unsigned test=0;test<4;++test) {
        unsigned channels=widths[test],position=0,block=0;
        orpheus_builtin_gain_State state={0};
        const char* ids[]={"channels","gain_db","smoothing_ms"};
        OrpheusValue values[]={
            {.type=ORPHEUS_VALUE_INT,.value.i32=(int32_t)channels},
            {.type=ORPHEUS_VALUE_FLOAT,.value.f32=0.0f},
            {.type=ORPHEUS_VALUE_FLOAT,.value.f32=5.0f}};
        OrpheusConfig config={.sample_rate=48000,.block_size=64,.channels=channels,
            .state_block=&state,.param_count=3,.param_ids=ids,.param_values=values};
        void* created=NULL;
        CHECK(api->create(&created,&config)==ORPHEUS_OK && created==&state);
        CHECK(api->prepare(&state,&config)==ORPHEUS_OK);
        OrpheusValue target={.type=ORPHEUS_VALUE_FLOAT,.value.f32=-6.0f};
        CHECK(api->set_parameter(&state,"gain_db",&target)==ORPHEUS_OK);
        OrpheusBuffer in={.data=input,.channels=channels,.frame_capacity=64,.format=ORPHEUS_FORMAT_F32,.interleaved=true};
        OrpheusBuffer out={.data=output,.channels=channels,.frame_capacity=64,.format=ORPHEUS_FORMAT_F32,.interleaved=true};
        const OrpheusBuffer* inputs[]={&in};OrpheusBuffer* outputs[]={&out};
        OrpheusProcessContext ctx={.inputs=inputs,.outputs=outputs,.input_count=1,.output_count=1,.sample_rate=48000};
        for(unsigned i=0;i<64*channels;++i) input[i]=1.0f;
        while(position<960) {
            unsigned count=chunks[block++%5];
            if(count>960-position) count=960-position;
            ctx.frame_count=in.frame_count=count;ctx.frame_index=position;
            CHECK(api->process(&state,&ctx)==ORPHEUS_OK && out.frame_count==count);
            for(unsigned n=0;n<count;++n) {
                /* 独立解析阶跃曲线：时间常数始终是 240 个采样帧，不乘声道数。 */
                double end=pow(10.0,-6.0/20.0);
                double expected=end+(1.0-end)*exp(-(double)(position+n+1)/240.0);
                CHECK(fabs(output[n*channels]-expected)<3e-6);
                if(!test) mono[position+n]=output[n];
                for(unsigned c=0;c<channels;++c)
                    CHECK(output[n*channels+c]==mono[position+n]);
            }
            position+=count;
        }
        CHECK(api->destroy(&state)==ORPHEUS_OK);
    }
    return 0;
}
