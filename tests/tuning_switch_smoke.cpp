#include "orpheus_runtime/tuning_switch.h"
#include <cmath>
#include <cstdlib>
#include <iostream>
#include <limits>

using namespace orpheus;
static void check(bool cond,const char* what){if(!cond){std::cerr<<what<<"\n";std::exit(1);}}
struct Target {uint32_t value;uint32_t fail_on;uint32_t writes;bool bad_read;bool fail_rollback;};
static bool read_value(void* context,uint32_t* v) noexcept {
    auto& t=*static_cast<Target*>(context);
    *v=t.value;return !t.bad_read;
}
static bool write_value(void* context,uint32_t v)noexcept{
    auto& t=*static_cast<Target*>(context);++t.writes;t.value=v;
    return v!=t.fail_on&&!t.fail_rollback;
}
static HotScalarWrite op(Target& t,uint32_t v){return {&t,read_value,write_value,v};}
static void transaction_test(){
    Target a{10,999,0,false,false},b{20,88,0,false,false};
    HotScalarTransaction tx;check(tx.add(op(a,77)),"valid target");
    check(!tx.add(op(a,7)),"duplicate rejected");
    check(tx.add(op(b,88)),"valid target");
    auto r=HotScalarTransaction::commit(&tx);
    check(r.status==HotSwitchStatus::rolled_back&&a.value==10&&b.value==20&&r.written==1&&r.verified==0,
          "failed setter after mutation rolls back all");
    b.fail_rollback=true;r=HotScalarTransaction::commit(&tx);
    check(r.status==HotSwitchStatus::fault_muted,"rollback refusal fails closed");
    a.writes=b.writes=0;a.bad_read=true;r=HotScalarTransaction::commit(&tx);
    check(r.status==HotSwitchStatus::rejected&&!a.writes&&!b.writes,"readback prerequisite no writes");
    HotScalarTransaction max;Target targets[HotTuningTransaction::scalar_capacity+1]{};
    for(size_t i=0;i<HotTuningTransaction::scalar_capacity;++i)check(max.add(op(targets[i],uint32_t(i))),"bounded admission");
    check(!max.add(op(targets[HotTuningTransaction::scalar_capacity],1)),"reject capacity overflow");
}
struct Mock {unsigned calls=0;HotSwitchStatus status=HotSwitchStatus::applied;};
static HotCommitResult commit(void* p)noexcept{
    auto& m=*static_cast<Mock*>(p);++m.calls;return {m.status,1,1};
}
struct MemoryProbe {
    uint8_t active[8],shadow[8];
    bool pending;
    bool fail_after_write=false,fail_verify_backup=false;
};
static bool backup_mem(void* context,uint8_t* dst,size_t n)noexcept{
    auto& m=*static_cast<MemoryProbe*>(context);
    if(n!=17||m.pending)return false;
    std::memcpy(dst,m.active,8);std::memcpy(dst+8,m.shadow,8);dst[16]=m.pending;return true;
}
static bool write_mem(void* context,const uint8_t* data,size_t n)noexcept{
    auto& m=*static_cast<MemoryProbe*>(context);
    if(n!=8||m.pending)return false;
    std::memcpy(m.active,data,8);std::memcpy(m.shadow,data,8);m.pending=false;
    return !m.fail_after_write;
}
static bool verify_mem(void* context,const uint8_t* data,size_t n)noexcept{
    auto& m=*static_cast<MemoryProbe*>(context);
    return n==8&&!m.pending&&std::memcmp(m.active,data,8)==0&&std::memcmp(m.shadow,data,8)==0;
}
static bool restore_mem(void* context,const uint8_t* data,size_t n)noexcept{
    auto& m=*static_cast<MemoryProbe*>(context);
    if(n!=17)return false;
    std::memcpy(m.active,data,8);std::memcpy(m.shadow,data+8,8);m.pending=data[16]!=0;return true;
}
static bool verify_backup_mem(void* context,const uint8_t* data,size_t n)noexcept{
    auto& m=*static_cast<MemoryProbe*>(context);
    return n==17&&!m.fail_verify_backup&&m.pending==(data[16]!=0)&&
        std::memcmp(m.active,data,8)==0&&std::memcmp(m.shadow,data+8,8)==0;
}
static HotMemoryWrite memop(MemoryProbe& t){return {&t,backup_mem,write_mem,verify_mem,restore_mem,verify_backup_mem};}
static void mixed_transaction_test(){
    Target s{10,99,0,false,false};
    MemoryProbe b{{1,2,3,4,5,6,7,8},{9,10,11,12,13,14,15,16},false};
    uint8_t next[8]={42,43,44,45,46,47,48,49},old[17];
    check(backup_mem(&b,old,sizeof(old)),"initial snapshot");
    {
        HotTuningTransaction tx;check(tx.add(memop(b),next,8,17),"add memory");
        check(!tx.add(memop(b),next,8,17),"reject duplicate memory target context");
        check(tx.add(op(s,99)),"add scalar");
        auto r=HotTuningTransaction::commit(&tx);
        check(r.status==HotSwitchStatus::rolled_back&&r.written==1&&r.verified==0&&s.value==10&&
              verify_backup_mem(&b,old,sizeof(old)),"memory->scalar failure restores distinct active/shadow");
    }
    {
        HotTuningTransaction tx;check(tx.add(op(s,20)),"add scalar");
        b.fail_after_write=true;check(tx.add(memop(b),next,8,17),"add memory");
        auto r=HotTuningTransaction::commit(&tx);
        check(r.status==HotSwitchStatus::rolled_back&&r.written==1&&s.value==10&&
              verify_backup_mem(&b,old,sizeof(old)),"scalar->memory mutate/failure restores both");
        b.fail_verify_backup=true;r=HotTuningTransaction::commit(&tx);
        check(r.status==HotSwitchStatus::fault_muted,"unverified memory rollback fault");
        b.fail_after_write=b.fail_verify_backup=false;
    }
    {
        HotTuningTransaction tx;check(tx.add(op(s,20))&&tx.add(memop(b),next,8,17),"mixed admission");
        b.pending=true;s.writes=0;
        auto r=HotTuningTransaction::commit(&tx);
        check(r.status==HotSwitchStatus::rejected&&!s.writes&&b.pending&&s.value==10,
              "pending bank snapshot blocks ALL writes");
        b.pending=false;r=HotTuningTransaction::commit(&tx);
        check(r.status==HotSwitchStatus::applied&&r.written==2&&r.verified==2&&s.value==20&&
              verify_mem(&b,next,8),"commit both numeric types exactly");
    }
    // Slot count and byte budget are independent; not limited to 128 arrays.
    {
        HotTuningTransaction tx;
        const size_t n=HotTuningTransaction::capacity;
        check(tx.reserve(n,n*8,(n-1)*24+17),"exact one-pass reservation");
        std::vector<MemoryProbe> slots(HotTuningTransaction::capacity+1);
        for(size_t i=0;i<HotTuningTransaction::capacity;++i)
            check(tx.add(memop(slots[i]),next,8,17),"many bounded memory slots");
        check(!tx.add(memop(slots.back()),next,8,17),"max slot count");
        auto r=HotTuningTransaction::commit(&tx);
        check(r.status==HotSwitchStatus::applied&&r.verified==HotTuningTransaction::capacity,"1024-slot receipt");
    }
    {
        HotTuningTransaction tx;
        std::vector<uint8_t> target(HotTuningTransaction::target_capacity,0);
        check(tx.add(memop(b),target.data(),target.size(),target.size()*2+1),"max payload accepted");
        MemoryProbe extra{};check(!tx.add(memop(extra),next,8,17),"byte budget prevents overflow");
        check(tx.target_bytes()==HotTuningTransaction::target_capacity&&
              tx.backup_bytes()==2u*target.size()+1,"exact retained arena budget");
    }
}
static void pcm_tests(){
    for(uint32_t ramp:{1u,7u,31u,128u,511u})for(uint32_t chunk:{1u,3u,16u,128u,513u}){
        TuningSwitchController c;Mock m;check(c.begin(commit,&m,ramp,25),"begin");
        check(!c.begin(commit,&m,ramp,25),"repeat begin refused");
        float pcm[2*513];bool previous_zero=false;unsigned zero_hold=0;
        auto last_calls=m.calls;
        for(unsigned step=0;step<10000&&c.state()!=HotSwitchState::complete;++step){
            c.before_block();
            if(m.calls!=last_calls){check(previous_zero&&m.calls==1,"commit only after PCM zero");last_calls=m.calls;}
            for(uint32_t i=0;i<chunk;++i){pcm[i*2]=1.f;pcm[i*2+1]=2.f;}
            c.after_block(pcm,chunk,2);
            previous_zero=pcm[2*chunk-2]==0.f;
            if(m.calls&&c.state()==HotSwitchState::settling)
                for(uint32_t i=0;i<chunk;++i){check(pcm[2*i]==0.f&&pcm[2*i+1]==0.f,"mute during hold");++zero_hold;}
            for(uint32_t i=0;i<chunk;++i)
                check(pcm[2*i]>=0.f&&pcm[2*i]<=1.f&&pcm[2*i+1]==2.f*pcm[2*i],"same gain for both channels");
        }
        check(c.state()==HotSwitchState::complete&&c.result().status==HotSwitchStatus::applied&&m.calls==1&&zero_hold>=25,"finish after settle");
        // A second hot request may reuse a successfully finished controller.
        check(c.begin(commit,&m,ramp,25),"second begin");
        c.request_fault();c.before_block();pcm[0]=pcm[1]=1.f;c.after_block(pcm,1,2);
        check(c.state()==HotSwitchState::fault_muted&&!pcm[0]&&!pcm[1]&&m.calls==1,"timeout before commit");
        check(!c.begin(commit,&m,ramp,25),"fault cannot release itself");
    }
    OutputMuteController gate;gate.force_mute();
    float invalid[2]={std::numeric_limits<float>::quiet_NaN(),std::numeric_limits<float>::infinity()};
    gate.apply(invalid,1,2);check(invalid[0]==0&&invalid[1]==0,"mute sanitizes PCM exactly");
    TuningSwitchController c;Mock m;
    check(c.begin(commit,&m,1,0),"null PCM setup");
    c.before_block();c.after_block(nullptr,1,2);
    check(c.state()==HotSwitchState::fault_muted&&m.calls==0,"null PCM faults");
    c.reset_quiescent();check(c.begin(commit,&m,1,0),"reset after stop");
    // No callback -> no mutation; a late callback must not resume the operation.
    c.request_fault();check(m.calls==0&&!c.begin(commit,&m,1,0),"pending request retained");
    c.before_block();check(c.state()==HotSwitchState::fault_muted&&m.calls==0,"late callback fault");
    c.reset_quiescent();check(c.begin(commit,&m,1,0),"explicit reset");
    float pcm=1.f;
    for(unsigned k=0;k<20&&c.state()!=HotSwitchState::complete;++k){c.before_block();pcm=1.f;c.after_block(&pcm,1,1);}
    check(c.state()==HotSwitchState::complete&&m.calls==1,"finish");
    c.request_fault();check(!c.begin(commit,&m,1,0)&&c.result().status==HotSwitchStatus::fault_muted,"deadline latch blocks reuse");
    c.before_block();pcm=1.f;c.after_block(&pcm,1,1);
    check(c.state()==HotSwitchState::fault_muted&&pcm==0.f,"late fault mutes next output");
    c.reset_quiescent();m.status=HotSwitchStatus::fault_muted;
    check(c.begin(commit,&m,1,0),"failure setup");
    for(unsigned k=0;k<10&&c.state()!=HotSwitchState::fault_muted;++k){c.before_block();pcm=1.f;c.after_block(&pcm,1,1);}
    check(c.state()==HotSwitchState::fault_muted&&pcm==0.f,"rollback failure stays muted");
}
struct Hardware {bool requested=false;bool acknowledged=false;unsigned request_count=0;};
static bool request(void* p,bool mute)noexcept{
    auto& h=*static_cast<Hardware*>(p);h.requested=mute;++h.request_count;return true;
}
static bool ack(void* p,bool mute)noexcept{
    auto& h=*static_cast<Hardware*>(p);return h.acknowledged==mute;
}
static void adapter_test(bool pcm_gate){
    TuningSwitchController c;Mock m;Hardware h;float pcm[8];
    check(c.begin(commit,&m,8,8,ExternalMuteAdapter(&h,request,ack,pcm_gate)),"hardware begin");
    auto step=[&](){
        c.before_block();
        for(auto& x:pcm)x=1.f;
        c.after_block(pcm_gate?pcm:nullptr,4,pcm_gate?2:0);
    };
    step();check(!h.request_count&&!m.calls,"queue starts fade only");
    if(pcm_gate){
        check(pcm[6]>0.f,"still fading");
        step();check(pcm[6]==0&&!h.request_count,"hardware request after fade");
    }
    step();check(h.requested&&h.request_count==1&&!m.calls,"hardware request once; wait mute ack");
    for(unsigned k=0;k<5;++k){step();check(!m.calls,"no early commit waiting ack");}
    h.acknowledged=true;step();check(m.calls==1&&h.requested,"commit after genuine mute ack");
    for(unsigned k=0;k<8&&h.requested;++k)step();
    check(!h.requested&&h.request_count==2,"unmute requested after hold");
    for(unsigned k=0;k<5;++k){step();check(c.state()!=HotSwitchState::complete,"wait unmute ack");if(pcm_gate)check(pcm[6]==0.f,"hold gate until ack");}
    h.acknowledged=false;for(unsigned k=0;k<8&&c.state()!=HotSwitchState::complete;++k)step();
    check(c.state()==HotSwitchState::complete&&m.calls==1,"hardware ack completes");
}
int main(){
    transaction_test();mixed_transaction_test();pcm_tests();adapter_test(true);adapter_test(false);
    std::cout<<"tuning_switch_smoke PASS\n";return 0;
}
