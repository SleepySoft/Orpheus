#include "orpheus_runtime/runtime_tuning.h"
#include "orpheus_runtime/runtime.h"
#include "orpheus_runtime/tuning_bundle.h"
#include "json.hpp"
#include <algorithm>
#include <cstdio>
#include <cmath>
#include <cstring>
#include <fstream>
#include <limits>
#include <map>
#include <set>
#include <sstream>
#include <stdexcept>
#include <utility>
#ifdef _WIN32
#include <windows.h>
#endif

namespace orpheus {
namespace {
using namespace orpheus_runtime::tuning;
using json=nlohmann::json;
using Bytes=std::vector<std::uint8_t>;
const std::size_t kMax=64u*1024u*1024u;
void ensure(bool ok,const std::string& message){if(!ok)throw std::runtime_error(message);}
std::uint32_t crc(const std::uint8_t* data,std::size_t n){
    std::uint32_t c=0xffffffffu;
    for(std::size_t i=0;i<n;++i){c^=data[i];for(unsigned j=0;j<8;++j)c=(c>>1)^(0xedb88320u&(0u-(c&1u)));}
    return c^0xffffffffu;
}
void append(Bytes& b,std::uint64_t v,unsigned n){while(n--){b.push_back(static_cast<std::uint8_t>(v));v>>=8;}}
void str(Bytes& b,const std::string& s){ensure(s.size()<=1024u*1024u,"dump string exceeds limit");append(b,s.size(),4);b.insert(b.end(),s.begin(),s.end());}
struct Reader {
    const std::uint8_t* data;std::size_t size,pos;
    std::uint64_t le(unsigned n){ensure(n<=size-pos,"truncated dump");std::uint64_t v=0;for(unsigned i=0;i<n;++i)v|=std::uint64_t(data[pos++])<<(8*i);return v;}
    std::string string(){auto n=le(4);ensure(n<=1024u*1024u&&n<=size-pos,"invalid dump string");std::string s(reinterpret_cast<const char*>(data+pos),static_cast<std::size_t>(n));pos+=static_cast<std::size_t>(n);return s;}
    Fingerprint fp(){Fingerprint f;ensure(f.size()<=size-pos,"truncated dump fingerprint");std::copy(data+pos,data+pos+f.size(),f.begin());pos+=f.size();return f;}
};
Bytes read_file(const std::string& path,std::size_t limit){
    std::ifstream in(path,std::ios::binary|std::ios::ate);ensure(bool(in),"cannot open "+path);
    auto n=in.tellg();ensure(n>=0&&static_cast<std::uint64_t>(n)<=limit,"file exceeds size budget: "+path);
    Bytes b(static_cast<std::size_t>(n));in.seekg(0);
    if(!b.empty())in.read(reinterpret_cast<char*>(b.data()),static_cast<std::streamsize>(b.size()));
    ensure(bool(in),"cannot read "+path);return b;
}
void write_file(const std::string& path,const Bytes& b){
    // Refuse a pre-existing output and stage in the same directory. The caller must
    // provide an exclusive output path (POSIX rename can replace a concurrent creator).
    {std::ifstream old(path,std::ios::binary);ensure(!old,"dump output already exists: "+path);}
    const std::string temp=path+".tmp";
    {std::ifstream old(temp,std::ios::binary);ensure(!old,"dump staging file already exists: "+temp);}
    try{
        std::ofstream out(temp,std::ios::binary|std::ios::trunc);ensure(bool(out),"cannot create "+temp);
        if(!b.empty())out.write(reinterpret_cast<const char*>(b.data()),static_cast<std::streamsize>(b.size()));
        out.close();ensure(bool(out),"cannot write "+temp);
        ensure(std::rename(temp.c_str(),path.c_str())==0,"cannot publish "+path);
    }catch(...){std::remove(temp.c_str());throw;}
}
Fingerprint fp(const json& value){
    auto s=value.get<std::string>();ensure(s.size()==64,"invalid trusted fingerprint");
    auto nib=[](char c)->unsigned {if(c>='0'&&c<='9')return c-'0';if(c>='a'&&c<='f')return c-'a'+10;throw std::runtime_error("invalid fingerprint hex");};
    Fingerprint f;for(std::size_t i=0;i<f.size();++i)f[i]=static_cast<std::uint8_t>((nib(s[2*i])<<4)|nib(s[2*i+1]));return f;
}
std::size_t width(DType d){
    if(d==DType::F32||d==DType::I32)return 4;
    if(d==DType::Bool)return 1;
    throw std::runtime_error("unsupported runtime numeric type");
}
bool dtype(const std::string& s,DType& d){
    if(s=="f32")d=DType::F32;else if(s=="i32")d=DType::I32;else if(s=="bool")d=DType::Bool;else return false;return true;
}
bool matching(DType d,std::uint32_t t){
    return (d==DType::F32&&t==ORPHEUS_VALUE_FLOAT)||(d==DType::I32&&t==ORPHEUS_VALUE_INT)||(d==DType::Bool&&t==ORPHEUS_VALUE_BOOL);
}
struct RuntimeSlot {std::uint32_t id;std::string category,node,key,policy;bool requires_conditional=false;TargetSpec spec;};
struct Inventory {Bundle identity;std::vector<RuntimeSlot> slots;std::vector<TargetSpec> specs;std::map<std::uint32_t,std::size_t> by_id;std::size_t unavailable=0,nonreplayable=0;};
Inventory inventory(Runtime& runtime,const Bytes& bytes){
    auto plan=json::parse(bytes.begin(),bytes.end());
    const auto& binding=plan.at("tuning_binding");const auto& c=binding.at("compatibility");
    Inventory result;result.identity.graph=fp(c.at("graph_sha256"));
    result.identity.plan=fp(c.at("plan_sha256"));result.identity.has_plan=true;
    result.identity.id_map=fp(c.at("id_map_sha256"));result.identity.has_id_map=true;
    const auto& rows=binding.at("slots");ensure(rows.is_array()&&rows.size()<=65536,"invalid binding inventory");
    std::set<std::pair<std::vector<std::string>,std::string>> keys;
    for(const auto& row:rows){
        RuntimeSlot slot;slot.category=row.at("category").get<std::string>();
        if(slot.category!="tuning"&&slot.category!="runtime")continue;
        if(!row.value("host_candidate",false)){++result.nonreplayable;continue;}
        auto id=row.at("data_id").get<std::uint64_t>();ensure(id<=UINT32_MAX,"invalid Data ID");slot.id=static_cast<std::uint32_t>(id);
        slot.node=row.at("node").get<std::string>();slot.key=row.at("slot").get<std::string>();
        slot.policy=row.value("policy",std::string());slot.requires_conditional=row.contains("replay_when");
        slot.spec.path=row.at("instance_path").get<std::vector<std::string>>();slot.spec.slot=slot.key;
        const auto shape=row.at("shape").get<std::vector<std::size_t>>();
        if(!dtype(row.at("dtype").get<std::string>(),slot.spec.dtype)||shape.size()>1){++result.unavailable;continue;}
        slot.spec.vector=!shape.empty();slot.spec.count=shape.empty()?1:shape[0];
        ensure(slot.spec.count>=1&&slot.spec.count<=1048576,"invalid binding shape");
        if(row.contains("range")&&row.at("range").is_array()){
            const auto& limits=row.at("range");
            ensure(limits.size()==2,"invalid trusted range");
            slot.spec.limited=true;slot.spec.lo=limits.at(0).get<double>();slot.spec.hi=limits.at(1).get<double>();
            ensure(std::isfinite(slot.spec.lo)&&std::isfinite(slot.spec.hi)&&slot.spec.lo<=slot.spec.hi,"invalid trusted range");
        }
        OrpheusResolvedData d{};
        if(runtime.resolve(slot.id,&d)!=ORPHEUS_OK){++result.unavailable;continue;}
        ensure(d.node&&d.key&&slot.node==d.node&&slot.key==d.key,"registered Data ID disagrees with plan binding: "+slot.node+"/"+slot.key);
        ensure((slot.category=="tuning"&&d.kind==ORPHEUS_ID_TUNE)||(slot.category=="runtime"&&d.kind==ORPHEUS_ID_RTC),"registered Data ID category changed");
        ensure(d.form==(slot.spec.vector?ORPHEUS_FORM_BULK:ORPHEUS_FORM_SCALAR)&&d.count==slot.spec.count&&matching(slot.spec.dtype,d.type),"registered Data ID shape/type changed: "+slot.node+"/"+slot.key);
        ensure(slot.spec.vector?d.byte_size==slot.spec.count*width(slot.spec.dtype):d.byte_size>=width(slot.spec.dtype),"registered slot element width changed");
        const int replay=runtime.tuning_replay_id(slot.id,row.contains("replay_when"));
        if(replay==ORPHEUS_ERR_UNSUPPORTED){++result.nonreplayable;continue;}
        ensure(replay==ORPHEUS_OK,"invalid registered replay slot: "+slot.node+"/"+slot.key);
        ensure(keys.insert({slot.spec.path,slot.spec.slot}).second&&result.by_id.emplace(slot.id,result.slots.size()).second,"ambiguous Data ID binding");
        result.specs.push_back(slot.spec);result.slots.push_back(std::move(slot));
    }
    return result;
}
bool native_le(){const std::uint16_t one=1;return *reinterpret_cast<const unsigned char*>(&one)==1;}
std::uint32_t word(const std::uint8_t* p){return std::uint32_t(p[0])|(std::uint32_t(p[1])<<8)|(std::uint32_t(p[2])<<16)|(std::uint32_t(p[3])<<24);}
Bytes read_slot(Runtime& rt,const RuntimeSlot& s,std::size_t& target_reads){
    Bytes out;
    if(s.spec.vector){
        if(s.spec.dtype==DType::Bool||native_le()){out.resize(s.spec.count*width(s.spec.dtype));ensure(rt.get_bulk_id(s.id,out.data(),s.spec.count)==ORPHEUS_OK,"bulk read failed: "+s.node+"/"+s.key);}
        else {std::vector<std::uint32_t> words(s.spec.count);ensure(rt.get_bulk_id(s.id,words.data(),words.size())==ORPHEUS_OK,"bulk read failed: "+s.node+"/"+s.key);out.reserve(words.size()*4);for(auto w:words)append(out,w,4);}
    }else{
        OrpheusValue value{};
        int rc=rt.read_persistent_id_quiescent(s.id,&value);
        if(rc==ORPHEUS_OK)++target_reads;
        else if(rc==ORPHEUS_ERR_UNSUPPORTED)rc=rt.read_id(s.id,&value);
        ensure(rc==ORPHEUS_OK&&matching(s.spec.dtype,value.type),"scalar read failed: "+s.node+"/"+s.key+" rc="+std::to_string(rc));
        if(s.spec.dtype==DType::Bool)out.push_back(value.value.b?1:0);
        else {std::uint32_t bits=0;if(s.spec.dtype==DType::F32)std::memcpy(&bits,&value.value.f32,4);else std::memcpy(&bits,&value.value.i32,4);append(out,bits,4);}
    }
    return out;
}
int write_slot(Runtime& rt,const RuntimeSlot& s,const std::uint8_t* bytes){
    if(s.spec.vector){
        if(s.spec.dtype==DType::Bool||native_le())return rt.write_bulk_id(s.id,bytes,s.spec.count);
        // One existing bulk write per declared contiguous array; no adjacent-slot assumptions.
        std::vector<std::uint32_t> words(s.spec.count);
        for(std::size_t i=0;i<words.size();++i)words[i]=word(bytes+i*4);
        return rt.write_bulk_id(s.id,words.data(),words.size());
    }
    OrpheusValue value{};
    if(s.spec.dtype==DType::Bool){value.type=ORPHEUS_VALUE_BOOL;value.value.b=bytes[0]!=0;}
    else {auto bits=word(bytes);if(s.spec.dtype==DType::F32){value.type=ORPHEUS_VALUE_FLOAT;std::memcpy(&value.value.f32,&bits,4);}else {value.type=ORPHEUS_VALUE_INT;std::memcpy(&value.value.i32,&bits,4);}}
    return rt.write_id(s.id,value);
}
struct ColdSink:DispatchSink{
    Runtime& rt;const Inventory& inv;const PreparedPack& pack;
    std::vector<PackedEntry> staged;
    std::size_t scalar_writes=0,bulk_writes=0,readbacks=0,target_readbacks=0;
    std::string reason;
    ColdSink(Runtime& r,const Inventory& i,const PreparedPack& p):rt(r),inv(i),pack(p){}
    bool begin(std::size_t n,std::size_t)override{staged.clear();staged.reserve(n);return true;}
    bool stage(const PackedEntry& p,const std::uint8_t* data)override{if(data!=pack.arena.data()+p.offset)return false;staged.push_back(p);return true;}
    bool commit()override{
        // Runtime is not published to any processing thread. A failure is fatal to startup.
        // It is NOT an atomic hot-load rollback: caller destroys the private instance.
        try{
            for(const auto& item:staged){const auto& s=inv.slots.at(item.target_index);int rc=write_slot(rt,s,pack.arena.data()+item.offset);ensure(rc==ORPHEUS_OK,"write failed "+s.node+"/"+s.key+" rc="+std::to_string(rc));if(s.spec.vector)++bulk_writes;else ++scalar_writes;}
            ensure(rt.commit_startup_bulk(),"cold bulk commit refused");
            for(const auto& item:staged){const auto& s=inv.slots.at(item.target_index);const auto data=read_slot(rt,s,target_readbacks);ensure(data.size()==item.byte_size&&std::equal(data.begin(),data.end(),pack.arena.data()+item.offset),"readback differs: "+s.node+"/"+s.key);++readbacks;}
            return true;
        }catch(const std::exception& e){reason=e.what();return false;}
    }
    void abort()noexcept override{staged.clear();}
};
// Dump V1: graph/plan/map, id/name/metadata strings, record count, arena length,
// fixed 20-byte DataID/type/rank/reserved/count/offset/length records, canonical arena.
Bundle load_dump(const Bytes& b,const Inventory& inv){
    ensure(b.size()>=20&&std::memcmp(b.data(),"ORPHDUMP",8)==0,"invalid dump magic");Reader h{b.data(),b.size(),8};
    ensure(h.le(2)==1&&h.le(2)==0,"unsupported dump version/flags");auto size=h.le(4),checksum=h.le(4);
    ensure(size<=kMax&&size==b.size()-20&&checksum==crc(b.data()+20,static_cast<std::size_t>(size)),"invalid dump size/checksum");
    Reader p{b.data()+20,static_cast<std::size_t>(size),0};Bundle result;result.graph=p.fp();result.plan=p.fp();result.id_map=p.fp();result.has_plan=result.has_id_map=true;
    ensure(result.graph==inv.identity.graph&&result.plan==inv.identity.plan&&result.id_map==inv.identity.id_map,"dump layout fingerprint mismatch");
    Group g;g.id=p.string();g.name=p.string();g.metadata_json=p.string();
    ensure(g.id=="runtime-dump"&&g.name=="Runtime numeric snapshot","invalid dump group identity");
    auto metadata=json::parse(g.metadata_json);ensure(metadata.is_object(),"invalid dump metadata");
    auto n=p.le(4),arena_size=p.le(4);ensure(n>=1&&n<=65536&&n<=(p.size-p.pos)/20&&arena_size<=kMax,"invalid dump index count");
    struct Record{std::size_t index,offset,length;};std::vector<Record> records;std::set<std::uint32_t> ids;
    for(std::size_t i=0;i<n;++i){
        auto id=static_cast<std::uint32_t>(p.le(4));auto found=inv.by_id.find(id);ensure(found!=inv.by_id.end()&&ids.insert(id).second,"unknown or duplicate dump Data ID");
        const auto& s=inv.slots[found->second];auto d=static_cast<DType>(p.le(1));auto rank=p.le(1);ensure(p.le(2)==0,"invalid dump index flags");
        auto count=p.le(4),offset=p.le(4),length=p.le(4);
        ensure(d==s.spec.dtype&&rank==(s.spec.vector?1u:0u)&&count==s.spec.count&&length==count*width(d),"dump index shape/type mismatch");
        records.push_back({found->second,static_cast<std::size_t>(offset),static_cast<std::size_t>(length)});
    }
    ensure(arena_size==p.size-p.pos,"invalid dump arena length");const auto* arena=p.data+p.pos;std::size_t end=0;
    for(const auto& r:records){
        const auto& s=inv.slots[r.index];auto bytes=width(s.spec.dtype);auto padding=(bytes-end%bytes)%bytes;
        ensure(padding<=arena_size-end&&r.offset==end+padding&&r.length<=arena_size-r.offset,"invalid dump record ranges");
        for(std::size_t i=end;i<r.offset;++i)ensure(arena[i]==0,"nonzero dump padding");
        Entry e;e.path=s.spec.path;e.slot=s.key;e.dtype=s.spec.dtype;e.vector=s.spec.vector;e.count=s.spec.count;e.packed.assign(arena+r.offset,arena+r.offset+r.length);g.entries.push_back(std::move(e));end=r.offset+r.length;
    }
    ensure(end==arena_size,"trailing dump arena data");result.groups.push_back(std::move(g));return result;
}
Bytes dump(Runtime& rt,const Inventory& inv,const std::string& category,std::size_t& scalar_reads,std::size_t& bulk_reads,std::size_t& target_reads){
    ensure(category=="tuning"||category=="runtime"||category=="all","invalid dump category");
    Bundle current=inv.identity;Group g;g.id="runtime-dump";g.name="Runtime numeric snapshot";
    for(const auto& slot:inv.slots){
        if(category!="all"&&slot.category!=category)continue;
        Entry e;e.path=slot.spec.path;e.slot=slot.key;e.dtype=slot.spec.dtype;e.vector=slot.spec.vector;e.count=slot.spec.count;e.packed=read_slot(rt,slot,target_reads);
        if(e.vector)++bulk_reads;else ++scalar_reads;g.entries.push_back(std::move(e));
    }
    g.metadata_json=json{{"category",category},{"scalar_semantics","target_when_persistent"},
                         {"target_reads",target_reads},{"effective_reads",scalar_reads-target_reads},
                         {"nonreplayable",inv.nonreplayable},{"unavailable",inv.unavailable}}.dump();
    ensure(!g.entries.empty(),"no registered numeric slots in requested dump category");
    current.groups.push_back(std::move(g));PreparedPack pack;std::string error;
    if(!prepare_pack(current,inv.identity,{"runtime-dump"},inv.specs,kMax,pack,error))throw std::runtime_error(error);
    Bytes payload;payload.insert(payload.end(),current.graph.begin(),current.graph.end());payload.insert(payload.end(),current.plan.begin(),current.plan.end());payload.insert(payload.end(),current.id_map.begin(),current.id_map.end());
    str(payload,current.groups[0].id);str(payload,current.groups[0].name);str(payload,current.groups[0].metadata_json);
    append(payload,pack.entries.size(),4);append(payload,pack.arena.size(),4);
    for(const auto& e:pack.entries){auto id=inv.slots.at(e.target_index).id;append(payload,id,4);append(payload,static_cast<std::uint8_t>(e.dtype),1);append(payload,e.vector?1:0,1);append(payload,0,2);append(payload,e.count,4);append(payload,e.offset,4);append(payload,e.byte_size,4);}
    ensure(pack.arena.size()<=kMax-payload.size(),"dump exceeds size budget");payload.insert(payload.end(),pack.arena.begin(),pack.arena.end());
    Bytes result={'O','R','P','H','D','U','M','P'};append(result,1,2);append(result,0,2);append(result,payload.size(),4);append(result,crc(payload.data(),payload.size()),4);result.insert(result.end(),payload.begin(),payload.end());return result;
}
} // namespace
bool capture_hot_tuning_plan(Runtime& runtime,const Plan& plan,const std::string& path,
                             std::vector<uint8_t>& launch_bytes,std::string& error){
    try{
        auto bytes=read_file(path,kMax);auto d=json::parse(bytes.begin(),bytes.end());
        const auto& id=d.at("bridge_identity");
        ensure(id.at("graph_hash").get<uint64_t>()==plan.bridge_graph_hash&&
               id.at("plan_hash").get<uint64_t>()==plan.bridge_plan_hash&&
               id.at("id_map_hash").get<uint64_t>()==plan.bridge_id_map_hash&&
               d.at("sample_rate").get<uint32_t>()==plan.sample_rate&&d.at("block_size").get<uint32_t>()==plan.block_size,
               "launch plan identities or audio configuration changed");
        (void)inventory(runtime,bytes);
        launch_bytes.swap(bytes);error.clear();return true;
    }catch(const std::exception& e){error=e.what();return false;}
}
static Bytes read_hot_file(const std::string& path){
    // A bounded numeric group has no reason to carry tens of megabytes of payload
    // or metadata. Restrict control-thread decode time and memory as well.
    constexpr size_t max_hot_file=1024u*1024u;
#ifdef _WIN32
    ensure(path.size()<4096,"hot path exceeds budget");
    const int chars=MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,path.c_str(),-1,nullptr,0);
    ensure(chars>0,"invalid UTF8 hot package path");
    std::vector<wchar_t> wide(static_cast<size_t>(chars));
    ensure(MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,path.c_str(),-1,wide.data(),chars)==chars,"invalid UTF8 path conversion");
    std::unique_ptr<FILE,decltype(&std::fclose)> in(_wfopen(wide.data(),L"rb"),std::fclose);
    ensure(bool(in),"cannot open hot package");
    ensure(std::fseek(in.get(),0,SEEK_END)==0,"cannot seek hot package");
    const long n=std::ftell(in.get());
    ensure(n>=0&&static_cast<size_t>(n)<=max_hot_file,"hot package exceeds 1 MiB budget");
    ensure(std::fseek(in.get(),0,SEEK_SET)==0,"cannot rewind hot package");
    Bytes b(static_cast<size_t>(n));
    ensure(b.empty()||std::fread(b.data(),1,b.size(),in.get())==b.size(),"cannot read hot package");
    return b;
#else
    return read_file(path,max_hot_file);
#endif
}
bool prepare_hot_tuning(Runtime& runtime,const std::vector<uint8_t>& launch_bytes,const std::string& load_path,
                        uint32_t sample_rate,PreparedHotTuning& out,std::string& error){
    try{
        ensure(out.transaction.size()==0,"hot tuning preparation requires fresh storage");
        ensure(sample_rate>0&&sample_rate<=384000,"invalid sample rate");
        auto inv=inventory(runtime,launch_bytes);
        auto bytes=read_hot_file(load_path);Bundle bundle;
        if(!decode(bytes.data(),bytes.size(),bundle,error))throw std::runtime_error(error);
        ensure(bundle.groups.size()==1,"hot tuning request must contain exactly one selected group");
        ensure(bundle.has_plan&&bundle.has_id_map&&bundle.graph==inv.identity.graph&&
               bundle.plan==inv.identity.plan&&bundle.id_map==inv.identity.id_map,"hot tuning fingerprint mismatch");
        PreparedPack pack;
        const auto cap=HotTuningTransaction::capacity;
        ensure(bundle.groups[0].entries.size()<=cap,"hot tuning slot budget exceeded");
        if(!prepare_pack(bundle,inv.identity,{bundle.groups[0].id},inv.specs,HotTuningTransaction::target_capacity,pack,error))
            throw std::runtime_error(error);
        ensure(!pack.entries.empty()&&pack.entries.size()<=cap,"empty or oversized hot tuning group");
        std::size_t scalar_count=0,bulk_count=0;
        for(const auto& e:pack.entries)if(e.vector)++bulk_count;else ++scalar_count;
        ensure(scalar_count<=HotTuningTransaction::scalar_capacity,"hot scalar setter budget exceeded");
        // Reserve actual counts before taking addresses. No callback resizing.
        out.scalar_bindings.reserve(scalar_count);out.bulk_bindings.reserve(bulk_count);
        struct Region {std::uintptr_t address;std::size_t bytes;};
        std::vector<Region> regions;regions.reserve(pack.entries.size()*3u);
        auto pin=[&](void* address,std::size_t bytes){
            ensure(address&&bytes,"invalid hot target memory extent");
            const auto a=reinterpret_cast<std::uintptr_t>(address);
            for(const auto& old:regions){
                const bool overlap=a>=old.address?a-old.address<old.bytes:old.address-a<bytes;
                ensure(!overlap,"hot targets alias active/shadow/pending storage");
            }
            regions.push_back({a,bytes});
        };
        struct PendingOperation {
            bool scalar=false;
            HotScalarWrite scalar_op{};
            HotMemoryWrite memory_op{};
            const uint8_t* data=nullptr;
            size_t target_bytes=0,backup_bytes=0;
        };
        std::vector<PendingOperation> operations;operations.reserve(pack.entries.size());
        auto plan=json::parse(launch_bytes.begin(),launch_bytes.end());
        // Minimum 100 ms, extending to 5x known smoothing/ramp time constants
        // (roughly .7% residual for exponential smoothing). No universal DSP
        // steady-state guarantee. Reject intervals beyond five seconds.
        double settle_ms=100.0;
        auto node_configs=plan.find("node_configs");
        for(const auto& e:pack.entries){
            const auto& slot=inv.slots.at(e.target_index);
            ensure(e.count&&e.byte_size==e.count*width(e.dtype),"invalid hot numeric extent");
            ensure(slot.policy=="immediate"||slot.policy=="block_boundary"||slot.policy=="smoothed"||
                   (e.vector&&slot.policy=="transactional"),"hot tuning policy unsupported: "+slot.node+"/"+slot.key);
            auto* data=pack.arena.data()+e.offset;
            PendingOperation op;
            if(e.vector){
                // Convert canonical package LE to native bytes before publication
                // (memcpy inside scheduler uses platform-native contiguous storage).
                if(!native_le()&&width(e.dtype)==4)
                    for(std::size_t i=0;i<e.count;++i){auto value=word(data+i*4);std::memcpy(data+i*4,&value,4);}
                out.bulk_bindings.emplace_back();auto& binding=out.bulk_bindings.back();
                ensure(runtime.prepare_hot_bulk(slot.id,data,e.byte_size,slot.requires_conditional,binding),
                       "hot BULK failed live registration/admission: "+slot.node+"/"+slot.key);
                pin(binding.active,binding.bytes);
                if(binding.shadow){pin(binding.shadow,binding.bytes);pin(binding.pending,sizeof(bool));}
                op.memory_op={&binding,RuntimeHotBulk::backup,RuntimeHotBulk::write,
                    RuntimeHotBulk::verify_target,RuntimeHotBulk::restore,RuntimeHotBulk::verify_backup};
                op.data=data;op.target_bytes=binding.bytes;op.backup_bytes=binding.backup_bytes();
            }else{
                ensure(e.count==1,"invalid hot scalar extent");
                const uint32_t bits=e.dtype==DType::Bool?data[0]:word(data);
                out.scalar_bindings.emplace_back();auto& binding=out.scalar_bindings.back();
                ensure(runtime.prepare_hot_scalar(slot.id,bits,slot.requires_conditional,binding),
                       "hot scalar failed live registration/admission: "+slot.node+"/"+slot.key);
                pin(binding.storage,binding.width);
                op.scalar=true;op.scalar_op={&binding,RuntimeHotScalar::read,RuntimeHotScalar::write,bits};
                op.target_bytes=op.backup_bytes=sizeof(uint32_t);
            }
            operations.push_back(op);
            if(slot.policy=="smoothed"&&node_configs!=plan.end()&&node_configs->is_object()){
                auto node=node_configs->find(slot.node);
                if(node!=node_configs->end()&&node->contains("params")){
                    const auto& params=node->at("params");
                    for(const char* key:{"ramp_ms","smoothing_ms","transition_ms"}){
                        auto v=params.find(key);if(v==params.end())continue;
                        const double ms=v->is_number()?v->get<double>():std::stod(v->get<std::string>());
                        ensure(std::isfinite(ms)&&ms>=0&&ms<=1000,"hot smoothing settle exceeds 5 second budget");
                        settle_ms=std::max(settle_ms,5.0*ms);
                    }
                }
            }
        }
        size_t targets=0,backups=0;
        for(const auto& op:operations){
            targets=HotTuningTransaction::aligned_size(targets)+op.target_bytes;
            backups=HotTuningTransaction::aligned_size(backups)+op.backup_bytes;
            ensure(targets<=HotTuningTransaction::target_capacity&&backups<=HotTuningTransaction::arena_capacity-targets,
                   "hot contiguous arena budget exceeded");
        }
        ensure(out.transaction.reserve(operations.size(),targets,backups),"hot arena allocation refused");
        for(const auto& op:operations){
            const bool ok=op.scalar?out.transaction.add(op.scalar_op):
                out.transaction.add(op.memory_op,op.data,op.target_bytes,op.backup_bytes);
            ensure(ok,"hot prepared descriptor rejected");
        }
        ensure(out.transaction.target_bytes()==targets&&out.transaction.backup_bytes()==backups,
               "hot packed arena extent mismatch");
        out.settle_frames=static_cast<uint32_t>(std::ceil(settle_ms*sample_rate/1000.));
        error.clear();return true;
    }catch(const std::exception& e){error=e.what();return false;}
}
bool startup_tuning(Runtime& runtime,const std::string& plan_path,const std::string& load_path,
                    const std::vector<std::string>& selected_ids,const std::string& dump_path,
                    const std::string& dump_category,std::string& report,std::string& error){
    try{
        ensure(load_path.empty()?runtime.tuning_snapshot_ready():runtime.tuning_startup_ready(),
               "tuning requires an exclusive cold Runtime; dump-only may use an already quiesced Runtime");
        auto inv=inventory(runtime,read_file(plan_path,kMax));std::ostringstream status;
        status<<"TUNING inventory="<<inv.slots.size()<<" unavailable="<<inv.unavailable<<" nonreplayable="<<inv.nonreplayable;
        if(!load_path.empty()){
            auto bytes=read_file(load_path,kMax+20);Bundle bundle;
            const bool layout_dump=bytes.size()>=8&&std::memcmp(bytes.data(),"ORPHDUMP",8)==0;
            if(layout_dump)bundle=load_dump(bytes,inv);
            else if(!decode(bytes.data(),bytes.size(),bundle,error))throw std::runtime_error(error);
            auto groups=selected_ids;if(groups.empty())for(const auto& g:bundle.groups)groups.push_back(g.id);
            PreparedPack pack;CompatibilityMatch match;
            if(layout_dump){
                if(!prepare_pack(bundle,inv.identity,groups,inv.specs,kMax,pack,error))throw std::runtime_error(error);
            }else{
                if(!prepare_portable_pack(bundle,inv.identity,groups,inv.specs,kMax,pack,match,error))throw std::runtime_error(error);
            }
            ColdSink sink(runtime,inv,pack);bool ok=dispatch_prepared(pack,inv.specs,sink,error);
            ensure(ok,sink.reason.empty()?error:sink.reason);
            status<<" LOAD groups="<<groups.size()<<" scalar_writes="<<sink.scalar_writes<<" bulk_writes="<<sink.bulk_writes<<" bytes="<<pack.arena.size()<<" readbacks="<<sink.readbacks<<" target_readbacks="<<sink.target_readbacks;
            if(!layout_dump)status<<" matched="<<match.matched<<" file_only_or_unavailable="<<match.file_only
                <<" model_only="<<match.model_only<<" incompatible="<<match.incompatible
                <<" fingerprint_matches="<<match.fingerprint_matches;
        }
        if(!dump_path.empty()){
            std::size_t scalar=0,bulk=0,targets=0;auto b=dump(runtime,inv,dump_category,scalar,bulk,targets);write_file(dump_path,b);
            status<<" DUMP category="<<dump_category<<" scalar_reads="<<scalar<<" bulk_reads="<<bulk<<" target_reads="<<targets<<" bytes="<<b.size();
        }
        report=status.str();error.clear();return true;
    }catch(const std::exception& e){error=e.what();return false;}
}
}
