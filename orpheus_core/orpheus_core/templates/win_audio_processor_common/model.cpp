#include "model.h"
#include "graph_shim.h"
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstring>
#include <fstream>
#include <limits>
namespace app {
struct Slot { std::vector<std::string> path; std::string name; DType dtype; bool vector; size_t count;
    uint32_t id; bool conditional, hot; uint32_t settle_frames; bool limited; double lo,hi; };
#include "binding.inc"
static std::atomic<bool> graph_owned{false};
const char* product(){return product_name;}
static Fingerprint fingerprint(const char* p) {
    Fingerprint f{}; auto digit=[](char c){return c<='9'?c-'0':c-'a'+10;};
    for(size_t i=0;i<f.size();++i)f[i]=uint8_t(digit(p[2*i])*16+digit(p[2*i+1]));
    return f;
}
static Bundle identity() {
    Bundle b; b.graph=fingerprint(graph_hashes[0]); b.plan=fingerprint(graph_hashes[1]);
    b.id_map=fingerprint(graph_hashes[2]); b.has_plan=b.has_id_map=true; return b;
}
static std::vector<TargetSpec> portable_specs(){
    std::vector<TargetSpec> allow;
    allow.reserve(slots.size());
    for(const auto& s:slots)allow.push_back({s.path,s.name,s.dtype,s.vector,s.count,s.limited,s.lo,s.hi});
    return allow;
}
bool preview_profile(const Bundle& b,const std::string& group,CompatibilityMatch& match,std::string& error){
    auto allow=portable_specs();std::vector<Binding> bindings;
    return match_portable(b,identity(),{group},allow,bindings,match,error);
}
bool read_bundle(const std::filesystem::path& path,Bundle& b,std::string& e) {
    std::ifstream f(path,std::ios::binary|std::ios::ate);
    auto n=f.tellg(); if(n<0 || n>64*1024*1024+20){e="cannot open or oversized tuning package";return false;}
    std::vector<uint8_t> bytes(static_cast<size_t>(n)); f.seekg(0);
    if(!f.read(reinterpret_cast<char*>(bytes.data()),n)){e="cannot read tuning package";return false;}
    return decode(bytes.data(),bytes.size(),b,e);
}
void Model::close() noexcept { if(open_ && !bypass_){app_graph_close();graph_owned.store(false);} open_=false; bypass_=true; applied_.clear(); }
bool Model::activate(const Bundle* b,const std::string& group,bool bypass,std::string& e) {
    close(); PreparedPack pack; auto allow=portable_specs();CompatibilityMatch match;
    if(!bypass && (!group.empty() || b) && (!b || !prepare_portable_pack(*b,identity(),{group},allow,64*1024*1024,pack,match,e))) {
        if(!b)e="no tuning package";return false;
    }
    if(bypass){open_=true;bypass_=true;return true;} // No graph execution in direct mode.
    if(graph_owned.exchange(true)){e="generated graph is already active";return false;}
    if(app_graph_open()){e="generated graph initialization failed";app_graph_close();graph_owned.store(false);return false;}
    open_=true; bypass_=false;
    auto fail=[&](const std::string& reason){e=reason;close();return false;};
    // Validate every actual slot and value BEFORE any writes. The candidate graph is private, no callbacks are running.
    for(auto& p:pack.entries){
        const auto& s=slots.at(p.target_index);
        if(app_graph_validate(s.id,int(s.dtype),s.count,s.vector,s.conditional))
            return fail("registered slot rejected Data ID "+std::to_string(s.id));
        auto raw=pack.arena.data()+p.offset;
        for(size_t j=0;j<s.count;++j){
            double v=0;
            if(s.dtype==DType::F32){float x;std::memcpy(&x,raw+4*j,4);v=x;}
            else if(s.dtype==DType::I32){int32_t x;std::memcpy(&x,raw+4*j,4);v=x;}
            else v=raw[j];
            if(!std::isfinite(v)||(s.limited&&(v<s.lo||v>s.hi)))return fail("out-of-range Data ID "+std::to_string(s.id));
        }
    }
    for(auto& p:pack.entries){
        const auto& s=slots[p.target_index];
        // Copy into aligned storage (the bundle representation is LE; Windows x86-64 is LE).
        std::vector<uint32_t> words((p.byte_size+3)/4);
        std::memcpy(words.data(),pack.arena.data()+p.offset,p.byte_size);
        if(app_graph_write(s.id,int(s.dtype),s.count,s.vector,words.data()))
            return fail("write failed Data ID "+std::to_string(s.id));
    }
    app_graph_commit();
    for(auto& p:pack.entries){
        const auto& s=slots[p.target_index]; std::vector<uint32_t> words((p.byte_size+3)/4);
        if(app_graph_read(s.id,int(s.dtype),s.count,s.vector,words.data()) ||
           std::memcmp(words.data(),pack.arena.data()+p.offset,p.byte_size))
            return fail("readback mismatch Data ID "+std::to_string(s.id));
        auto ptr=reinterpret_cast<const uint8_t*>(words.data());
        applied_.push_back({s.id,{ptr,ptr+p.byte_size}});
    }
    return true;
}
// Generated control reads the authoritative persistent slot, rather than
// effective smoother output. The shared transaction owns snapshot/rollback
// and all readback checks. No file I/O, allocation or graph lock on this path.
static bool read_hot(void* context,uint32_t* bits) noexcept {
    const auto& t=*static_cast<HotTarget*>(context);
    *bits=0;
    return !app_graph_validate(t.id,int(t.dtype),1,false,t.conditional) &&
           !app_graph_read(t.id,int(t.dtype),1,false,bits) &&
           !app_graph_validate_hot_values(t.id,bits,1);
}
static bool write_hot(void* context,uint32_t bits) noexcept {
    const auto& t=*static_cast<HotTarget*>(context);
    return !app_graph_validate_hot_values(t.id,&bits,1) &&
           !app_graph_write(t.id,int(t.dtype),1,false,&bits);
}
// Numeric Bulk is already registered contiguous storage. Snapshot each active,
// shadow and pending state before the common transaction writes ANY target;
// the scheduler is the sole owner at this boundary. No global bulk commit.
static size_t backup_size(const AppGraphHotBulkTarget& t) noexcept {
    return t.bytes*(t.shadow?2u:1u)+sizeof(uint32_t);
}
static bool bulk_backup(void* context,uint8_t* backup,size_t size) noexcept {
    const auto& t=static_cast<HotTarget*>(context)->memory;
    if(!backup||size!=backup_size(t)||!t.active||!t.pending||*t.pending)return false;
    std::memcpy(backup,t.active,t.bytes);
    if(t.shadow)std::memcpy(backup+t.bytes,t.shadow,t.bytes);
    std::memcpy(backup+size-sizeof(uint32_t),t.pending,sizeof(uint32_t));
    return true;
}
static bool bulk_write(void* context,const uint8_t* bytes,size_t size) noexcept {
    const auto& t=static_cast<HotTarget*>(context)->memory;
    if(!bytes||size!=t.bytes||!t.active||!t.pending||*t.pending)return false;
    // Publish both banks while the graph is quiescent; never commit unrelated
    // pending writes. No graph tick can observe the intermediate copies.
    std::memcpy(t.active,bytes,size);
    if(t.shadow)std::memcpy(t.shadow,bytes,size);
    return true;
}
static bool bulk_verify_target(void* context,const uint8_t* bytes,size_t size) noexcept {
    const auto& t=static_cast<HotTarget*>(context)->memory;
    return bytes&&size==t.bytes&&t.active&&t.pending&&!*t.pending&&
           !std::memcmp(t.active,bytes,size)&&(!t.shadow||!std::memcmp(t.shadow,bytes,size));
}
static bool bulk_restore(void* context,const uint8_t* backup,size_t size) noexcept {
    const auto& t=static_cast<HotTarget*>(context)->memory;
    if(!backup||size!=backup_size(t)||!t.active||!t.pending)return false;
    std::memcpy(t.active,backup,t.bytes);
    if(t.shadow)std::memcpy(t.shadow,backup+t.bytes,t.bytes);
    std::memcpy(t.pending,backup+size-sizeof(uint32_t),sizeof(uint32_t));
    return true;
}
static bool bulk_verify_backup(void* context,const uint8_t* backup,size_t size) noexcept {
    const auto& t=static_cast<HotTarget*>(context)->memory;
    return backup&&size==backup_size(t)&&t.active&&t.pending&&
           !std::memcmp(t.active,backup,t.bytes)&&(!t.shadow||!std::memcmp(t.shadow,backup+t.bytes,t.bytes))&&
           !std::memcmp(t.pending,backup+size-sizeof(uint32_t),sizeof(uint32_t));
}
bool Model::stage_hot(const Bundle& bundle,const std::string& group,
                      std::unique_ptr<StagedHotTuning>& staged,std::string& error) const {
    if(!open_||bypass_){error="No active model; stop and apply a model profile.";return false;}
    PreparedPack pack;auto allow=portable_specs();CompatibilityMatch match;
    // Match portable source path/slot against the generated model's trusted
    // current address map, then retain all actual live registration checks.
    const auto limit=orpheus::HotTuningTransaction::capacity;
    if(!prepare_portable_pack(bundle,identity(),{group},allow,orpheus::HotTuningTransaction::target_capacity,pack,match,error))return false;
    if(pack.entries.empty()||pack.entries.size()>limit){
        error="Hot tuning group exceeds slot budget or is empty.";return false;
    }
    auto next=std::make_unique<StagedHotTuning>();
    for(const auto& p:pack.entries){
        const auto& s=slots.at(p.target_index);
        const size_t width=s.dtype==DType::Bool?1u:4u;
        if(!s.hot||(!s.vector&&s.count!=1)||(s.vector&&s.dtype==DType::Bool)||
           !s.count||s.count>orpheus::HotTuningTransaction::target_capacity/width||p.byte_size!=s.count*width){
            error="Data ID "+std::to_string(s.id)+" requires a cold restart.";return false;
        }
        const auto* bytes=pack.arena.data()+p.offset;
        for(size_t j=0;j<s.count;++j){
            double v=0;
            if(s.dtype==DType::F32){float x;std::memcpy(&x,bytes+4*j,4);v=x;}
            else if(s.dtype==DType::I32){int32_t x;std::memcpy(&x,bytes+4*j,4);v=x;}
            else if(s.dtype==DType::Bool)v=bytes[j];
            else{error="Unsupported hot target type.";return false;}
            if(!std::isfinite(v)||(s.limited&&(v<s.lo||v>s.hi))){
                error="Out-of-range Data ID "+std::to_string(s.id);return false;
            }
        }
        // Check the actual numeric registration, including runtime limits.
        if(app_graph_validate(s.id,int(s.dtype),s.count,s.vector,s.conditional)||
           app_graph_validate_hot_values(s.id,bytes,s.count)){
            error="Live registration or range rejected Data ID "+std::to_string(s.id);return false;
        }
        next->settle_frames=std::max(next->settle_frames,s.settle_frames);
        next->ids[next->count]=s.id;
        auto& target=next->targets[next->count++];
        target.id=s.id;target.dtype=s.dtype;target.conditional=s.conditional;target.bulk=s.vector;
        target.offset=p.offset;target.bytes=p.byte_size;target.count=s.count;
        if(s.vector){
            if(app_graph_prepare_hot_bulk(s.id,int(s.dtype),s.count,&target.memory)){
                error="Live contiguous Bulk storage rejected Data ID "+std::to_string(s.id);return false;
            }
        }else{
            std::memcpy(&target.bits,bytes,p.byte_size);
        }
    }
    // Cold activation restores defaults for slots omitted by a new group.
    // Until there is an authoritative live default snapshot for that union,
    // avoid silently mixing incompatible partial groups.
    if(!applied_.empty()){
        if(applied_.size()!=next->count){error="Different profile targets; stop and apply for a cold restart.";return false;}
        for(const auto& old:applied_){
            if(std::none_of(next->targets.begin(),next->targets.begin()+next->count,
                            [&](const HotTarget& t){return t.id==old.id;})){
                error="Different profile targets; stop and apply for a cold restart.";return false;
            }
        }
    }
    // Generated slot metadata is fixed from graph init until teardown.
    // The control owner excludes init/teardown here. Reject unsupported
    // registrations or storage aliases before starting the mute transition;
    // read/write and authoritative snapshots still occur only at the boundary.
    if(app_graph_validate_hot_set(next->ids.data(),next->count)){
        error="Live target set is not eligible or aliases storage.";return false;
    }
    // Exact aligned arena footprint after actual binding/shadow discovery.
    // Reserve once on the control owner; appending cannot grow these arenas.
    using Transaction=orpheus::HotTuningTransaction;
    size_t target_bytes=0,backup_bytes=0,scalar_count=0;
    for(size_t i=0;i<next->count;++i){
        const auto& t=next->targets[i];
        if(!t.bulk&&++scalar_count>Transaction::scalar_capacity){
            error="Hot scalar setter budget exceeded.";return false;
        }
        target_bytes=Transaction::aligned_size(target_bytes)+(t.bulk?t.bytes:sizeof(uint32_t));
        backup_bytes=Transaction::aligned_size(backup_bytes)+(t.bulk?backup_size(t.memory):sizeof(uint32_t));
        if(target_bytes>Transaction::target_capacity||backup_bytes>Transaction::arena_capacity-target_bytes){
            error="Hot transaction arena budget exceeded.";return false;
        }
    }
    if(!next->transaction.reserve(next->count,target_bytes,backup_bytes)){
        error="Unable to reserve hot transaction arenas.";return false;
    }
    for(size_t i=0;i<next->count;++i){
        auto& t=next->targets[i];
        bool ok=t.bulk
            ? next->transaction.add({&t,bulk_backup,bulk_write,bulk_verify_target,bulk_restore,bulk_verify_backup},
                                    pack.arena.data()+t.offset,t.bytes,backup_size(t.memory))
            : next->transaction.add({&t,read_hot,write_hot,t.bits});
        if(!ok){error="Unable to stage prebound hot transaction.";return false;}
    }
    staged=std::move(next);return true;
}
orpheus::HotCommitResult Model::commit_hot(void* ptr) noexcept {
    if(!ptr)return {};
    auto& staged=*static_cast<StagedHotTuning*>(ptr);
    // Actual metadata/extent admission is fixed for this opened generated
    // graph, verified before scheduling. The boundary snapshots authoritative
    // active/shadow/pending state; pending writes reject before ANY mutation.
    return orpheus::HotTuningTransaction::commit(&staged.transaction);
}
bool Model::accept_hot(const StagedHotTuning& staged){
    // Control side only, after acknowledged actual writes+readbacks. Read the
    // committed target arena directly; do not retain a duplicate payload.
    try{
        std::vector<Applied> receipt;receipt.reserve(staged.count);
        for(size_t i=0;i<staged.count;++i){
            const auto& t=staged.targets[i];
            size_t n=0;const auto* bytes=staged.transaction.target_data(i,&n);
            if(!bytes||n!=(t.bulk?t.bytes:sizeof(uint32_t)))return false;
            receipt.push_back({t.id,{bytes,bytes+t.bytes}});
        }
        applied_=std::move(receipt);return true;
    }catch(...){return false;}
}
bool Model::tick(const float* in,float* out) noexcept {
    if(!open_){std::fill_n(out,256,0.f);return false;}
    if(bypass_)std::copy_n(in,256,out);
    else if(app_graph_tick(in,out)!=0){std::fill_n(out,256,0.f);return false;}
    for(size_t i=0;i<256;++i)if(!std::isfinite(out[i])){std::fill_n(out,256,0.f);return false;}
    return true;
}
}
