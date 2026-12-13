#include "orpheus_chain.h"
#include "orpheus_process_gate.h"
#include "orpheus_audio_output.h"
#include <cstdio>

#define CHECK(x) do { if(!(x)) { std::fprintf(stderr,"故障边界断言失败 %d: %s\n",__LINE__,#x);return 1; } } while(0)
static int mode, fresh_error;
static int invoke(OrpheusChainNode* node,const OrpheusChainRun* run) {
    node->fault_frame=run->counter*8;
    OrpheusChainCall call={node,run};
    if(mode>=2) orpheus_chain_report_fault(&call,run->counter?0:1,0,node->fault_frame,run->epoch);
    if(!run->counter) return -1;
    if(fresh_error) return -2;
    return mode%2?orpheus_chain_emit(&call,0,NULL):orpheus_chain_continue(&call,UINT32_MAX);
}
int main() {
    for(mode=0;mode<4;mode++) {
        OrpheusFaultSlot slot{};OrpheusChainNode node{};
        node.fault=&slot;node.invoke=invoke;fresh_error=0;
        OrpheusChainRun run{};run.epoch=1;
        for(unsigned i=0;i<10;i++) {
            run.counter=i;CHECK(orpheus_chain_enter(&node,&run)==-1);
            OrpheusFaultRecord r{};CHECK(!orpheus_fault_read(&slot,0,&r));
            CHECK(r.code==(uint32_t)-1 && r.count==1 && r.generation==(mode>=2?2u:1u) && r.frame_low==0);
        }
        CHECK(!orpheus_fault_request_clear(&slot,mode>=2?2:1,UINT32_MAX));
        run.counter=10;CHECK(!orpheus_chain_enter(&node,&run));CHECK(node.succeeded);
        fresh_error=1;run.counter=11;CHECK(orpheus_chain_enter(&node,&run)==-2);
        run.counter=12;CHECK(orpheus_chain_enter(&node,&run)==-2);
        OrpheusFaultRecord r{};CHECK(!orpheus_fault_read(&slot,0,&r));
        CHECK(r.code==(uint32_t)-2 && r.count==3 && r.frame_low==96);
    }
    OrpheusProcessGate gate{};
    CHECK(orpheus_process_enter(&gate));
    orpheus_process_quiesce(&gate);
    CHECK(!orpheus_process_quiesced(&gate));
    CHECK(!orpheus_process_enter(&gate));
    orpheus_process_leave(&gate);CHECK(orpheus_process_quiesced(&gate));
    float source[256],output[256];
    for(unsigned i=0;i<256;i++) { source[i]=.5f;output[i]=.25f; }
    OrpheusBuffer delivery{};delivery.data=source;delivery.channels=2;delivery.frame_count=64;
    orpheus_copy_audio_output(output,128,2,&delivery);
    for(unsigned i=0;i<256;i++) CHECK(output[i]==(i<128?.5f:0));
    delivery.frame_count=0;orpheus_copy_audio_output(output,128,2,&delivery);
    for(unsigned i=0;i<256;i++) CHECK(!output[i]);
    return 0;
}
