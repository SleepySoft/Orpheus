#include "orpheus_runtime/runtime.h"
#include <cstring>
#include <cstdlib>
#include <iostream>
#include <limits>
using namespace orpheus;
static void check(bool cond,const char* what){if(!cond){std::cerr<<what<<"\n";std::exit(1);}}
static HotMemoryWrite op(RuntimeHotBulk& b){return {&b,RuntimeHotBulk::backup,RuntimeHotBulk::write,
    RuntimeHotBulk::verify_target,RuntimeHotBulk::restore,RuntimeHotBulk::verify_backup};}
struct Scalar{uint32_t bits;bool fail;unsigned writes;};
static bool read_scalar(void* p,uint32_t* out)noexcept{*out=static_cast<Scalar*>(p)->bits;return true;}
static bool write_scalar(void* p,uint32_t v)noexcept{auto& s=*static_cast<Scalar*>(p);++s.writes;s.bits=v;return !s.fail||v==7;}
static bool corrupt_write(void* p,const uint8_t* src,size_t n)noexcept{
    if(!RuntimeHotBulk::write(p,src,n))return false;
    static_cast<uint8_t*>(static_cast<RuntimeHotBulk*>(p)->shadow)[0]^=0xffu;return true;
}
int main(){
    float active[]={1.25f,-2.f},shadow[]={3.25f,4.f},single[]={9.f,10.f},target[]={.5f,2.f},old_a[2],old_b[2],old_s[2];
    std::memcpy(old_a,active,sizeof active);std::memcpy(old_b,shadow,sizeof shadow);std::memcpy(old_s,single,sizeof single);
    bool pending=false;
    RuntimeHotBulk a;a.active=active;a.shadow=shadow;a.pending=&pending;a.bytes=sizeof active;a.width=4;a.type=ORPHEUS_VALUE_FLOAT;
    RuntimeHotBulk b;b.active=single;b.bytes=sizeof single;b.width=4;b.type=ORPHEUS_VALUE_FLOAT;
    check(a.backup_bytes()==17&&b.backup_bytes()==8,"bank storage footprint");
    check(a.valid(reinterpret_cast<const uint8_t*>(target),sizeof target),"valid numeric floats");
    float bad[]={std::numeric_limits<float>::infinity(),1.f};
    check(!a.valid(reinterpret_cast<const uint8_t*>(bad),sizeof bad),"reject nonfinite");
    a.min_f32=-4;a.max_f32=4;bad[0]=5;
    check(!a.valid(reinterpret_cast<const uint8_t*>(bad),sizeof bad),"reject declared f32 range");
    Scalar scalar{7,true,0};
    HotTuningTransaction tx;
    check(tx.add(op(a),target,sizeof target,a.backup_bytes())&&tx.add(op(b),target,sizeof target,b.backup_bytes())&&
          tx.add({&scalar,read_scalar,write_scalar,13}),"mixed add");
    pending=true;auto r=HotTuningTransaction::commit(&tx);
    check(r.status==HotSwitchStatus::rejected&&r.written==0&&scalar.writes==0&&pending,"pending excludes ALL writes");
    pending=false;r=HotTuningTransaction::commit(&tx);
    check(r.status==HotSwitchStatus::rolled_back&&r.written==2&&scalar.bits==7&&!pending&&
          !std::memcmp(old_a,active,sizeof active)&&!std::memcmp(old_b,shadow,sizeof shadow)&&
          !std::memcmp(old_s,single,sizeof single),"real active/shadow/single bank rollback");
    scalar.fail=false;r=HotTuningTransaction::commit(&tx);
    check(r.status==HotSwitchStatus::applied&&r.written==3&&r.verified==3&&scalar.bits==13&&!pending&&
          !std::memcmp(target,active,sizeof active)&&!std::memcmp(target,shadow,sizeof shadow)&&
          !std::memcmp(target,single,sizeof single),"mixed commit and real bank readback");
    auto badop=op(a);badop.write=corrupt_write;
    HotTuningTransaction verify;
    check(verify.add(badop,old_a,sizeof old_a,a.backup_bytes()),"inject shadow mismatch");
    r=HotTuningTransaction::commit(&verify);
    check(r.status==HotSwitchStatus::rolled_back&&r.written==1&&r.verified==0&&!pending&&
          !std::memcmp(target,active,sizeof active)&&!std::memcmp(target,shadow,sizeof shadow),"verify shadow not only active");
    std::cout<<"tuning_bulk_runtime_smoke PASS\n";return 0;
}
