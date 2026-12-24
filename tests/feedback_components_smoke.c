#include "orpheus/builtin/audio_block_latch/generated/component_state.h"
#include "orpheus/builtin/probe_bulk/generated/component_state.h"
#include <stdio.h>
#include <string.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"%d: %s\n",__LINE__,#x);return 1; } } while (0)
const OrpheusComponentInterface* test_audio_block_latch(void);
const OrpheusComponentInterface* test_probe_bulk(void);
static unsigned calls;
static int emit(void* user,uint32_t port,const OrpheusDelivery* delivery) {
    (void)user;
    if (port != 1 || !delivery || !delivery->buffer) return ORPHEUS_ERR_INVALID_ARG;
    calls++;return ORPHEUS_OK;
}
static OrpheusSlotInfo observed;
static OrpheusSlotId add(void* user,const OrpheusSlotInfo* info) {
    (void)user;
    if (!strcmp(info->key,"values")) observed=*info;
    return 1;
}
int main(void) {
    const OrpheusComponentInterface* api=test_audio_block_latch();
    orpheus_builtin_audio_block_latch_State state={0};
    const char* ids[]={"channels","frames"};
    OrpheusValue values[]={{.type=ORPHEUS_VALUE_INT,.value.i32=2},{.type=ORPHEUS_VALUE_INT,.value.i32=3}};
    OrpheusConfig cfg={.sample_rate=48000,.block_size=3,.state_block=&state,.param_count=2,.param_ids=ids,.param_values=values};
    void* handle=NULL;
    CHECK(api->create(&handle,&cfg)==0 && api->prepare(handle,&cfg)==0);
    float input[6]={1,2,3,4,5,6}, output[6]={0}, zero[6]={0}, previous[6];
    OrpheusBuffer in={.data=input,.channels=2,.frame_capacity=3,.frame_count=3,.format=ORPHEUS_FORMAT_F32,.interleaved=true};
    OrpheusBuffer out=in;out.data=output;
    const OrpheusBuffer* inputs[]={&in,NULL,NULL};OrpheusBuffer* outputs[]={&out};
    OrpheusDelivery trigger={0};trigger.epoch=9;
    OrpheusContinuation continuation={.emit=emit};
    OrpheusProcessContext ctx={.inputs=inputs,.outputs=outputs,.input_count=3,.output_count=1,.delivery=&trigger,
        .frame_count=3,.sample_rate=48000,.continuation=&continuation,.epoch=9};
    ctx.trigger_input=2;CHECK(api->process(handle,&ctx)!=0);
    ctx.trigger_input=1;CHECK(api->process(handle,&ctx)==0 && calls==1 && !memcmp(output,zero,sizeof(zero)));
    CHECK(api->process(handle,&ctx)!=0 && calls==1);
    ctx.trigger_input=2;CHECK(api->process(handle,&ctx)==0);
    CHECK(api->process(handle,&ctx)!=0);
    ctx.trigger_input=1;CHECK(api->process(handle,&ctx)!=0);
    memcpy(previous,input,sizeof(input));memset(input,0,sizeof(input));
    trigger.frame_index=ctx.frame_index=3;
    CHECK(api->process(handle,&ctx)==0 && calls==2 && !memcmp(output,previous,sizeof(previous)));
    ctx.trigger_input=2;CHECK(api->process(handle,&ctx)==0);
    trigger.frame_index=ctx.frame_index=6;
    ctx.trigger_input=1;CHECK(api->process(handle,&ctx)==0 && calls==3 && !memcmp(output,zero,sizeof(zero)));
    CHECK(api->reset(handle)==0);
    CHECK(api->destroy(handle)==0);

    api=test_probe_bulk();
    orpheus_builtin_probe_bulk_State probe={0};handle=NULL;
    const char* probe_ids[]={"channels","elements"};
    cfg=(OrpheusConfig){.sample_rate=48000,.block_size=3,.state_block=&probe,.param_count=2,.param_ids=probe_ids,.param_values=values};
    CHECK(api->create(&handle,&cfg)==0 && api->prepare(handle,&cfg)==0);
    OrpheusRegistry registry={.add=add};
    CHECK(api->register_slots(handle,&registry)==0 && observed.count==1024 &&
        (observed.flags & ORPHEUS_SLOT_READBACK) && !(observed.flags & ORPHEUS_SLOT_DIRECT_WRITE));
    memcpy(input,previous,sizeof(input));
    ctx=(OrpheusProcessContext){.inputs=inputs,.input_count=1,.trigger_input=0,.frame_count=3};
    CHECK(api->process(handle,&ctx)==0 && !memcmp(probe.values,input,sizeof(input)));
    for(unsigned i=6;i<1024;++i) CHECK(probe.values[i]==0);
    memset(input,0,sizeof(input));CHECK(!memcmp(probe.values,previous,sizeof(previous)));
    CHECK(api->reset(handle)==0 && !memcmp(probe.values,zero,sizeof(zero)));
    CHECK(api->destroy(handle)==0);
    return 0;
}
