#include "orpheus_runtime/tuning_bundle.h"
#include <cstdint>
#include <cstdlib>
#include <iostream>
#include <string>
#include <vector>
using namespace orpheus_runtime::tuning;
using Bytes=std::vector<std::uint8_t>;
static void check(bool v,const char* why){if(!v){std::cerr<<why<<"\n";std::exit(1);}}
static void le(Bytes& b, std::uint64_t v,unsigned n){while(n--){b.push_back(static_cast<std::uint8_t>(v));v>>=8;}}
static void str(Bytes& b,const std::string& s){le(b,s.size(),4);b.insert(b.end(),s.begin(),s.end());}
static std::uint32_t crc(const Bytes& b){
    std::uint32_t c=0xffffffffu;
    for(auto x:b){c^=x;for(unsigned j=0;j<8;++j)c=(c>>1)^(0xedb88320u&(0u-(c&1u)));}
    return c^0xffffffffu;
}
static Bytes wrap(const Bytes& payload){Bytes b={'O','R','P','H','T','U','N','E'};le(b,1,2);le(b,0,2);le(b,payload.size(),4);le(b,crc(payload),4);b.insert(b.end(),payload.begin(),payload.end());return b;}
static Bytes payload(unsigned groups=2, unsigned dtype=1, std::uint64_t v=0x3f800000u,const std::string& metadata="{\"purpose\":\"test\",\"notes\":[true,null,3.14]}",bool duplicate_id=false){
    Bytes b(32,0x42);le(b,3,1);b.insert(b.end(),32,0x1a);b.insert(b.end(),32,0x2b);le(b,groups,4);
    for(unsigned g=0;g<groups;++g){
        str(b,(g==0||duplicate_id)?"a":"b");str(b,"Test");str(b,metadata);le(b,1,4);le(b,2,4);str(b,"main");str(b,"volume");str(b,"gain");
        le(b,dtype,1);le(b,g?0:1,1);if(!g)le(b,2,4);
        const unsigned width=(dtype==4||dtype==5||dtype==6)?8:(dtype==7?1:4);
        le(b,v,width);if(!g)le(b,v,width);
    }
    return b;
}
// TargetSpec has default member initializers, so it is not a C++11 aggregate.
static TargetSpec make_spec(const std::vector<std::string>& path, const std::string& slot,
                            DType dtype, bool vector, std::size_t count,
                            bool limited=false, double lo=0, double hi=0) {
    TargetSpec spec;
    spec.path=path;spec.slot=slot;spec.dtype=dtype;spec.vector=vector;spec.count=count;
    spec.limited=limited;spec.lo=lo;spec.hi=hi;
    return spec;
}
struct MockSink:DispatchSink {
    Bytes active={0x42}, staged;
    unsigned begins=0, stages=0, commits=0, aborts=0;
    int fail_stage=-1;bool fail_commit=false;
    bool begin(std::size_t,std::size_t) override {++begins;staged.clear();return true;}
    bool stage(const PackedEntry& e,const std::uint8_t* bytes) override {
        ++stages;if(fail_stage==static_cast<int>(stages))return false;
        staged.insert(staged.end(),bytes,bytes+e.byte_size);return true;
    }
    bool commit() override {++commits;if(fail_commit)return false;active=staged;return true;}
    void abort() noexcept override {++aborts;staged.clear();}
};
int main(){
    Bundle out;std::string err;auto input=wrap(payload());
    check(decode(input.data(),input.size(),out,err),err.c_str());
    check(out.graph[0]==0x42&&out.plan[0]==0x1a&&out.id_map[0]==0x2b&&out.has_plan&&out.has_id_map,"identity");
    check(out.groups.size()==2&&out.groups[0].entries[0].vector&&out.groups[0].entries[0].element_bits(1)==0x3f800000u,"vector");
    check(!out.groups[1].entries[0].vector,"scalar");
    std::vector<const Entry*> entries;check(select(out,{"a"},entries,err)&&entries.size()==1,"selection");
    check(!select(out,{"a","b"},entries,err)&&entries.size()==1,"overlap");
    check(!select(out,{},entries,err)&&entries.size()==1,"empty selection rejected");
    check(!select(out,{"missing"},entries,err),"unknown ID");check(!select(out,{"a","a"},entries,err),"duplicate selection");
    std::vector<TargetSpec> specs={make_spec({"main","volume"},"gain",DType::F32,true,2)};
    std::vector<Binding> bindings;
    check(prepare(out,out,{"a"},specs,bindings,err)&&bindings.size()==1,"prepare");
    check(!prepare(out,out,{},specs,bindings,err)&&bindings.size()==1,"prepare empty selection rejected");
    auto trusted=out;trusted.graph[0]^=1;check(!prepare(out,trusted,{"a"},specs,bindings,err)&&bindings.size()==1,"identity mismatch");
    specs[0].count=1;check(!prepare(out,out,{"a"},specs,bindings,err),"shape mismatch");
    check(!prepare(out,out,{"a"},{},bindings,err),"missing trusted target");
    auto invalid=[&](const Bytes& b){check(!decode(b.data(),b.size(),out,err),"bad package accepted");check(out.groups.size()==2,"failed decode modified output");};
    auto damaged=input;damaged.back()^=1;invalid(damaged);damaged=input;damaged.pop_back();invalid(damaged);damaged=input;damaged[8]=2;invalid(damaged);
    invalid(wrap(payload(0))); invalid(wrap(payload(2,1,0,"{\"a\":1,\"a\":2}"))); invalid(wrap(payload(2,1,0,"{\"a\":1e309}")));
    auto p=payload();p.push_back(1);invalid(wrap(p));
    invalid(wrap(payload(2,1,0x7f800000u)));invalid(wrap(payload(2,4,UINT64_C(0x7ff8000000000000))));invalid(wrap(payload(2,7,2)));invalid(wrap(payload(2,8,0)));
    invalid(wrap(payload(2,1,0,"[]")));invalid(wrap(payload(2,1,0,"{}x")));invalid(wrap(payload(2,1,0,"{\"a\":}")));invalid(wrap(payload(2,1,0,"{}",true)));
    invalid(wrap(payload(2,1,0,"{\"x\":\""+std::string(1,static_cast<char>(0xc0))+"\"}")));
    for(std::size_t i=0;i<input.size();++i)invalid(Bytes(input.begin(),input.begin()+i));
    const Bytes golden={0x4f,0x52,0x50,0x48,0x54,0x55,0x4e,0x45,0x01,0x00,0x00,0x00,0x6b,0x00,0x00,0x00,0x3d,0x6a,0xed,0xf3,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0xab,0x00,0x01,0x00,0x00,0x00,0x01,0x00,0x00,0x00,0x41,0x01,0x00,0x00,0x00,0x61,0x02,0x00,0x00,0x00,0x7b,0x7d,0x02,0x00,0x00,0x00,0x01,0x00,0x00,0x00,0x01,0x00,0x00,0x00,0x6e,0x04,0x00,0x00,0x00,0x67,0x61,0x69,0x6e,0x01,0x00,0x00,0x00,0x00,0x3f,0x01,0x00,0x00,0x00,0x01,0x00,0x00,0x00,0x6e,0x05,0x00,0x00,0x00,0x66,0x6c,0x61,0x67,0x73,0x07,0x01,0x03,0x00,0x00,0x00,0x01,0x00,0x01};
    Bundle cross;check(decode(golden.data(),golden.size(),cross,err),err.c_str());
    check(cross.graph[0]==0xab&&!cross.has_plan&&!cross.has_id_map&&cross.groups.size()==1,"cross identity");
    const auto& g=cross.groups[0];check(g.id=="A"&&g.name=="a"&&g.metadata_json=="{}"&&g.entries.size()==2,"cross metadata");
    const auto& gain=g.entries[0];const auto& flags=g.entries[1];
    check(gain.path==std::vector<std::string>{"n"}&&gain.slot=="gain"&&gain.dtype==DType::F32&&!gain.vector&&gain.element_bits(0)==0x3f000000u,"cross gain");
    check(flags.slot=="flags"&&flags.dtype==DType::Bool&&flags.vector&&flags.count==3&&flags.element_bits(0)==1&&flags.element_bits(1)==0&&flags.element_bits(2)==1,"cross bool");
    // Ordered [bool[3], f32 scalar, f64 scalar] needs one zero alignment byte.
    Entry wide;wide.dtype=DType::F64;wide.vector=false;wide.count=1;
    le(wide.packed,UINT64_C(0x3ff8000000000000),8);
    std::vector<Binding> ordered={{&flags,2},{&gain,1},{&wide,0}};
    PreparedPack arena;
    check(pack_prepared(ordered,16,arena,err),err.c_str());
    check(arena.arena.size()==16&&arena.entries.size()==3,"pack size");
    check(arena.entries[0].offset==0&&arena.entries[0].byte_size==3&&arena.entries[0].target_index==2,"pack bool offset");
    check(arena.entries[1].offset==4&&arena.entries[1].byte_size==4&&arena.entries[1].target_index==1,"pack f32 offset");
    check(arena.entries[2].offset==8&&arena.entries[2].byte_size==8&&arena.entries[2].target_index==0,"pack f64 offset");
    const Bytes want={1,0,1,0,0,0,0,0x3f,0,0,0,0,0,0,0xf8,0x3f};
    check(arena.arena==want,"pack bytes and padding");
    check(!pack_prepared(ordered,15,arena,err)&&arena.arena==want,"pack budget all or none");
    check(!pack_prepared({{&flags,2},{&gain,2}},16,arena,err)&&arena.arena==want,"pack duplicate all or none");
    auto malformed=wide;malformed.count=2;
    check(!pack_prepared({{&malformed,3}},16,arena,err)&&arena.arena==want,"pack shape all or none");
    check(!pack_prepared({{nullptr,0}},16,arena,err)&&arena.arena==want,"pack null all or none");
    const std::vector<TargetSpec> cross_specs={make_spec({"n"},"gain",DType::F32,false,1),make_spec({"n"},"flags",DType::Bool,true,3)};
    PreparedPack dispatch;
    check(prepare_pack(cross,cross,{"A"},cross_specs,16,dispatch,err),err.c_str());
    check(!prepare_pack(cross,cross,{},cross_specs,16,dispatch,err)&&dispatch.arena.size()==7,"prepare pack empty selection rejected");
    check(dispatch.selected_group_ids==std::vector<std::string>{"A"},"selected group audit metadata");
    auto wrong_identity=cross;wrong_identity.graph[0]^=1;
    check(!prepare_pack(cross,wrong_identity,{"A"},cross_specs,16,dispatch,err)&&dispatch.arena.size()==7,"prepare pack fingerprint all or none");
    CompatibilityMatch match;
    PreparedPack portable;
    const std::vector<TargetSpec> changed_specs={
        make_spec({"n"},"gain",DType::F32,false,1,true,0.0,1.0),
        make_spec({"n"},"flags",DType::Bool,true,2),
        make_spec({"new"},"gain",DType::F32,false,1)};
    check(prepare_portable_pack(cross,wrong_identity,{"A"},changed_specs,16,portable,match,err),err.c_str());
    check(!match.fingerprint_matches&&match.matched==1&&match.incompatible==1&&match.model_only==1&&match.file_only==0,"portable type/shape intersection");
    check(portable.arena.size()==4&&portable.entries[0].target_index==0,"portable current binding");
    auto changed=changed_specs;changed[0].lo=0.75;
    check(!prepare_portable_pack(cross,wrong_identity,{"A"},changed,16,portable,match,err)&&
        match.matched==0&&match.incompatible==2&&portable.entries.size()==1,"range mismatch and zero admission");
    changed=changed_specs;changed.erase(changed.begin()+1);
    check(prepare_portable_pack(cross,wrong_identity,{"A"},changed,16,portable,match,err)&&
        match.matched==1&&match.file_only==1&&match.model_only==1,"portable missing slot");
    MockSink sink;
    auto malformed_pack=dispatch;malformed_pack.entries[1].offset=1;
    check(!dispatch_prepared(malformed_pack,cross_specs,sink,err)&&sink.begins==0,"invalid range before dispatch");
    malformed_pack=dispatch;malformed_pack.entries[1].target_index=99;
    check(!dispatch_prepared(malformed_pack,cross_specs,sink,err)&&sink.begins==0,"out of bound target before dispatch");
    malformed_pack=dispatch;malformed_pack.entries[1].target_index=0;
    check(!dispatch_prepared(malformed_pack,cross_specs,sink,err)&&sink.begins==0,"duplicate target before dispatch");
    check(!dispatch_prepared(PreparedPack{},cross_specs,sink,err)&&sink.begins==0,"empty before dispatch");
    malformed_pack=dispatch;malformed_pack.arena.back()=3;
    check(!dispatch_prepared(malformed_pack,cross_specs,sink,err)&&sink.begins==0,"invalid value before dispatch");
    sink.fail_stage=2;
    check(!dispatch_prepared(dispatch,cross_specs,sink,err)&&sink.active==Bytes{0x42}&&sink.aborts==1&&sink.commits==0,"stage failure aborts");
    sink.fail_stage=-1;sink.fail_commit=true;
    check(!dispatch_prepared(dispatch,cross_specs,sink,err)&&sink.active==Bytes{0x42}&&sink.aborts==2,"commit failure aborts");
    sink.fail_commit=false;
    check(dispatch_prepared(dispatch,cross_specs,sink,err)&&sink.active==dispatch.arena&&sink.aborts==2,"dispatch commits complete data");
    std::cout<<"tuning_bundle_smoke passed\n";
}
