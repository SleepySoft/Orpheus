#pragma once
#include <atomic>
#include <cstdint>
#include <cstddef>
#include <cstring>
#include <vector>
#include <memory>

namespace orpheus {

// Control-plane contract. This header has no dependency on platform, graph,
// Bridge or Runtime. All callbacks passed into it must be bounded, noexcept
// and thread-safe for the single scheduler owner. No callback allocation.
enum class HotSwitchStatus : uint32_t { applied=0, rejected=1, rolled_back=2, fault_muted=3 };
enum class HotSwitchState : uint32_t { idle, queued, fading_out, muted, settling, fading_in, complete, fault_muted };
struct HotCommitResult {
    HotSwitchStatus status;
    uint32_t written, verified;
    HotCommitResult(HotSwitchStatus s=HotSwitchStatus::rejected,uint32_t w=0,uint32_t v=0) noexcept :
        status(s),written(w),verified(v) {}
};
using HotCommitFn=HotCommitResult(*)(void*);
struct HotScalarWrite {
    void* context;
    bool (*read)(void*,uint32_t*);
    bool (*write)(void*,uint32_t);
    uint32_t target;
};

// Memory adapter is prepared outside the scheduler; all functions must be
// bounded and nonthrowing. Backup may be larger than target (e.g. active bank,
// shadow bank, and pending flag). All snapshots finish before ANY write.
// A failed backup is read-only; write failure may mutate. Verification must
// compare complete authoritative target state and complete rollback state.
struct HotMemoryWrite {
    void* context;
    bool (*backup)(void*,uint8_t*,size_t);
    bool (*write)(void*,const uint8_t*,size_t);
    bool (*verify_target)(void*,const uint8_t*,size_t);
    bool (*restore)(void*,const uint8_t*,size_t);
    bool (*verify_backup)(void*,const uint8_t*,size_t);
};

// Shared bounded, mixed numeric transaction: control thread packs contiguous
// target and backup arenas with aligned offsets; scheduler uses only pinned
// descriptor contexts and preallocated arena bytes. Budgets are named PC
// defaults, not a universal DSP timing guarantee. Scalar limit bounds setter
// execution overhead, while array cost is governed by actual byte footprint.
class HotTuningTransaction {
public:
    static constexpr size_t capacity=1024;
    static constexpr size_t scalar_capacity=128;
    static constexpr size_t target_capacity=64u*1024u;
    static constexpr size_t arena_capacity=256u*1024u;
    static constexpr size_t alignment=8;
    static size_t aligned_size(size_t n)noexcept{return (n+alignment-1u)&~(alignment-1u);}
    // Optional one-pass capacity preparation. Adapters with a complete prepared
    // descriptor list call this once on the non-real-time owner, then append
    // without any further allocations. Limits cover actual retained arena
    // allocations, not vector logical sizes with hidden geometric growth.
    bool reserve(size_t slots,size_t targets,size_t backups)noexcept{
        if(!entries_.empty()||!slots||slots>capacity||!targets||!backups||
           targets>target_capacity||backups>arena_capacity-targets)return false;
        try{
            std::unique_ptr<uint8_t[]> t(new uint8_t[targets]),b(new uint8_t[backups]);
            entries_.reserve(slots);
            target_=std::move(t);backup_=std::move(b);
            target_alloc_=targets;backup_alloc_=backups;return true;
        }catch(...){return false;}
    }
    bool add(const HotScalarWrite& op) noexcept {
        if(scalar_count_>=scalar_capacity||!op.context||!op.read||!op.write)return false;
        Entry e{};e.scalar=true;e.scalar_op=op;
        if(!append(e,&op.target,sizeof(op.target),sizeof(op.target)))return false;
        ++scalar_count_;return true;
    }
    bool add(const HotMemoryWrite& op,const void* target,size_t target_bytes,size_t backup_bytes)noexcept{
        if(!op.context||!op.backup||!op.write||!op.verify_target||!op.restore||!op.verify_backup)return false;
        Entry e{};e.memory_op=op;
        return append(e,target,target_bytes,backup_bytes);
    }
    size_t size()const noexcept{return entries_.size();}
    size_t scalar_size()const noexcept{return scalar_count_;}
    size_t target_bytes()const noexcept{return target_size_;}
    size_t backup_bytes()const noexcept{return backup_size_;}
    // Control-side view; immutable after preparation, valid until next add,
    // reserve or destruction. Scalars are native uint32_t bits, memory uses
    // caller-supplied native representation. No active state is exposed.
    const uint8_t* target_data(size_t entry_index,size_t* bytes=nullptr)const noexcept{
        if(entry_index>=entries_.size()){if(bytes)*bytes=0;return nullptr;}
        const auto& e=entries_[entry_index];if(bytes)*bytes=e.tn;return target_.get()+e.to;
    }
    static HotCommitResult commit(void* self) noexcept{
        return self?static_cast<HotTuningTransaction*>(self)->apply():HotCommitResult{};
    }
private:
    struct Entry {
        bool scalar=false;
        HotScalarWrite scalar_op{};
        HotMemoryWrite memory_op{};
        size_t to=0,tn=0,bo=0,bn=0;
        void* context()const noexcept{return scalar?scalar_op.context:memory_op.context;}
    };
    bool append(Entry& e,const void* target,size_t tn,size_t bn)noexcept{
        if(entries_.size()>=capacity||!target||!tn||!bn||tn>target_capacity||bn>arena_capacity)return false;
        for(const auto& old:entries_)if(old.context()==e.context())return false;
        const size_t old_t=target_size_,old_b=backup_size_;
        const size_t to=aligned_size(old_t),bo=aligned_size(old_b);
        if(to>target_capacity||tn>target_capacity-to||bo>arena_capacity||bn>arena_capacity-bo)return false;
        const size_t new_t=to+tn,new_b=bo+bn;
        if(new_b>arena_capacity-new_t)return false;
        e.to=to;e.tn=tn;e.bo=bo;e.bn=bn;
        // A pre-reserved transaction never allocates here. The source-
        // compatible incremental API may grow exact-sized storage on the
        // control thread; backward compatibility is not a second dispatcher.
        const size_t ta=new_t>target_alloc_?new_t:target_alloc_;
        const size_t ba=new_b>backup_alloc_?new_b:backup_alloc_;
        if(ba>arena_capacity-ta)return false;
        try{
            std::unique_ptr<uint8_t[]> staged,saved;
            if(ta>target_alloc_){
                staged.reset(new uint8_t[ta]);
                if(old_t)std::memcpy(staged.get(),target_.get(),old_t);
            }
            if(ba>backup_alloc_)saved.reset(new uint8_t[ba]);
            entries_.push_back(e);
            if(staged){target_=std::move(staged);target_alloc_=ta;}
            if(saved){backup_=std::move(saved);backup_alloc_=ba;}
            if(to>old_t)std::memset(target_.get()+old_t,0,to-old_t);
            std::memcpy(target_.get()+to,target,tn);
            target_size_=new_t;backup_size_=new_b;return true;
        }catch(...){return false;}
    }
    static uint32_t word(const uint8_t* p)noexcept{
        uint32_t value=0;std::memcpy(&value,p,sizeof(value));return value;
    }
    bool snapshot(const Entry& e)noexcept{
        uint8_t* dst=backup_.get()+e.bo;
        if(!e.scalar)return e.memory_op.backup(e.memory_op.context,dst,e.bn);
        uint32_t value=0;
        if(!e.scalar_op.read(e.scalar_op.context,&value))return false;
        std::memcpy(dst,&value,sizeof(value));return true;
    }
    bool write(const Entry& e,bool restore)noexcept{
        const uint8_t* p=restore?backup_.get()+e.bo:target_.get()+e.to;
        if(e.scalar)return e.scalar_op.write(e.scalar_op.context,word(p));
        return restore?e.memory_op.restore(e.memory_op.context,p,e.bn):
                       e.memory_op.write(e.memory_op.context,p,e.tn);
    }
    bool verify(const Entry& e,bool restore)noexcept{
        const uint8_t* p=restore?backup_.get()+e.bo:target_.get()+e.to;
        if(!e.scalar)return restore?e.memory_op.verify_backup(e.memory_op.context,p,e.bn):
                                    e.memory_op.verify_target(e.memory_op.context,p,e.tn);
        uint32_t value=0;return e.scalar_op.read(e.scalar_op.context,&value)&&value==word(p);
    }
    HotCommitResult apply()noexcept{
        if(entries_.empty())return {};
        uint32_t written=0,verified=0;
        for(const auto& e:entries_)if(!snapshot(e))return {};
        for(const auto& e:entries_){
            if(!write(e,false))return rollback(written,verified);
            ++written;
        }
        for(const auto& e:entries_){
            if(!verify(e,false))return rollback(written,verified);
            ++verified;
        }
        return {HotSwitchStatus::applied,written,verified};
    }
    HotCommitResult rollback(uint32_t written,uint32_t verified)noexcept{
        bool restored=true;
        for(auto it=entries_.rbegin();it!=entries_.rend();++it)
            if(!write(*it,true))restored=false;
        for(const auto& e:entries_)
            if(!verify(e,true))restored=false;
        return {restored?HotSwitchStatus::rolled_back:HotSwitchStatus::fault_muted,written,verified};
    }
    size_t scalar_count_=0;
    std::vector<Entry> entries_;
    size_t target_size_=0,backup_size_=0,target_alloc_=0,backup_alloc_=0;
    std::unique_ptr<uint8_t[]> target_,backup_;
};
using HotScalarTransaction=HotTuningTransaction; // source-compatible scalar callers, same dispatcher

// Standalone software output gate. One gain per sample frame, shared by all
// channels, zero exactly at the muted boundary (even for non-finite PCM).
class OutputMuteController {
public:
    void ramp_to(bool mute,uint32_t frames) noexcept {
        start_=gain_;target_=mute?0.f:1.f;length_=frames;position_=0;
        if(!length_)gain_=target_;
    }
    void force_mute() noexcept {start_=target_=gain_=0.f;length_=position_=0;}
    void apply(float* pcm,uint32_t frames,uint32_t channels) noexcept {
        if(!pcm)return;
        for(uint32_t f=0;f<frames;++f){
            if(position_<length_) {
                ++position_;
                gain_=position_==length_?target_:start_+(target_-start_)*(float(position_)/float(length_));
            }
            if(gain_==1.f)continue;
            for(uint32_t c=0;c<channels;++c){
                float& v=pcm[size_t(f)*channels+c];
                v=gain_==0.f?0.f:v*gain_;
            }
        }
    }
    bool muted()const noexcept{return gain_==0.f&&position_==length_;}
    bool audible()const noexcept{return gain_==1.f&&position_==length_;}
private:
    float start_=1.f,target_=1.f,gain_=1.f;
    uint32_t length_=0,position_=0;
};

// Optional platform adapter. request/ack are nonblocking callbacks executed
// only by the scheduler owner at block boundaries; adapters may enqueue a
// request for a separate hardware/controller thread, then return ack only
// after it truly confirms the physical mute/unmute. Internal PCM gating only
// attests silence at the PCM boundary, not D/A or downstream hardware.
struct ExternalMuteAdapter {
    void* context;
    bool (*request)(void*,bool muted);
    bool (*acknowledged)(void*,bool muted);
    bool software_gate;
    ExternalMuteAdapter() noexcept:context(nullptr),request(nullptr),acknowledged(nullptr),software_gate(true){}
    ExternalMuteAdapter(void* c,bool(*r)(void*,bool),bool(*a)(void*,bool),bool pcm_gate=true) noexcept:context(c),request(r),acknowledged(a),software_gate(pcm_gate){}
};

class TuningSwitchController {
public:
    // Exactly one non-real-time owner; context stays valid through completion,
    // or until the scheduler has been stopped if a timeout is unresolved.
    bool begin(HotCommitFn fn,void* context,uint32_t ramp_frames,uint32_t settle_frames,
               ExternalMuteAdapter adapter=ExternalMuteAdapter{}) noexcept {
        const auto s=state();
        if(!lock_free() || !fn || !context || (s!=HotSwitchState::idle && s!=HotSwitchState::complete) ||
           (!!adapter.request!=!!adapter.acknowledged) ||
           (!adapter.software_gate&&!adapter.request) ||
           fault_request_.load(std::memory_order_acquire))return false;
        fn_=fn;context_=context;ramp_frames_=ramp_frames?ramp_frames:1;
        settle_remaining_=settle_frames;adapter_=adapter;hardware_mute_requested_=false;
        store_result({});
        state_.store(HotSwitchState::queued,std::memory_order_release);return true;
    }
    bool lock_free()const noexcept{return state_.is_lock_free()&&fault_request_.is_lock_free()&&status_.is_lock_free()&&written_.is_lock_free()&&verified_.is_lock_free();}
    HotSwitchState state()const noexcept{return state_.load(std::memory_order_acquire);}
    HotCommitResult result()const noexcept {
        const auto s=state();
        if(s==HotSwitchState::complete||s==HotSwitchState::fault_muted)
            return {fault_request_.load(std::memory_order_acquire)?HotSwitchStatus::fault_muted:status_.load(std::memory_order_relaxed),written_.load(std::memory_order_relaxed),verified_.load(std::memory_order_relaxed)};
        return {};
    }
    void request_fault()noexcept{fault_request_.store(true,std::memory_order_release);}
    // Only after all callbacks and control writers stopped.
    void reset_quiescent()noexcept{
        output_=OutputMuteController{};adapter_={};fn_=nullptr;context_=nullptr;hardware_mute_requested_=false;store_result({});
        fault_request_.store(false,std::memory_order_relaxed);
        state_.store(HotSwitchState::idle,std::memory_order_release);
    }
    void before_block()noexcept{
        auto s=state();
        if(s==HotSwitchState::fault_muted)return;
        if(fault_request_.load(std::memory_order_acquire)){fail();return;}
        if(s==HotSwitchState::queued){
            if(adapter_.software_gate)output_.ramp_to(true,ramp_frames_);
            else output_.force_mute();
            publish(HotSwitchState::fading_out);
            return;
        }
        // Require both the software PCM fade and, if supplied, hardware ack.
        if(s==HotSwitchState::fading_out&&output_.muted()){
            if(adapter_.request&&!hardware_mute_requested_){
                if(!adapter_.request(adapter_.context,true)){fail();return;}
                hardware_mute_requested_=true;
            }
            if(!adapter_.acknowledged||adapter_.acknowledged(adapter_.context,true)){
                s=HotSwitchState::muted;publish(s);
            }
        }
        if(s==HotSwitchState::muted){
            if(fault_request_.load(std::memory_order_acquire)){fail();return;}
            const auto result=fn_(context_);
            store_result(result);
            if(result.status==HotSwitchStatus::fault_muted||fault_request_.load(std::memory_order_acquire)){fail();return;}
            publish(HotSwitchState::settling);
        }
        if(s==HotSwitchState::settling&&settle_remaining_==0){
            if(adapter_.request&&!adapter_.request(adapter_.context,false)){fail();return;}
            // Wait for a real unmute acknowledgement before starting PCM fade.
            publish(HotSwitchState::fading_in);return;
        }
        if(s==HotSwitchState::fading_in&&output_.muted() &&
           (!adapter_.acknowledged||adapter_.acknowledged(adapter_.context,false))){
            if(adapter_.software_gate)output_.ramp_to(false,ramp_frames_);
            else {if(fault_request_.load(std::memory_order_acquire))fail();else {output_=OutputMuteController{};publish(HotSwitchState::complete);}}
        }
    }
    void after_block(float* pcm,uint32_t frames,uint32_t channels,bool process_ok=true)noexcept{
        auto s=state();
        if(s==HotSwitchState::idle||s==HotSwitchState::complete){
            if(!fault_request_.load(std::memory_order_acquire))return;
            fail();s=HotSwitchState::fault_muted;
        }
        if(s!=HotSwitchState::fault_muted&&
           (!process_ok||fault_request_.load(std::memory_order_acquire)||(adapter_.software_gate&&(!pcm||!channels)))){
            fail();s=HotSwitchState::fault_muted;
        }
        if(adapter_.software_gate||s==HotSwitchState::fault_muted)output_.apply(pcm,frames,channels);
        if(s==HotSwitchState::settling){
            settle_remaining_=frames>=settle_remaining_?0:settle_remaining_-frames;
        }else if(s==HotSwitchState::fading_in&&output_.audible()){
            if(fault_request_.load(std::memory_order_acquire))fail();
            else publish(HotSwitchState::complete);
        }
    }
private:
    void store_result(HotCommitResult r)noexcept {
        written_.store(r.written,std::memory_order_relaxed);
        verified_.store(r.verified,std::memory_order_relaxed);
        status_.store(r.status,std::memory_order_relaxed);
    }
    void publish(HotSwitchState s)noexcept{state_.store(s,std::memory_order_release);}
    void fail()noexcept{
        output_.force_mute();
        if(adapter_.request)adapter_.request(adapter_.context,true);
        status_.store(HotSwitchStatus::fault_muted,std::memory_order_relaxed);publish(HotSwitchState::fault_muted);
    }
    std::atomic<HotSwitchState> state_{HotSwitchState::idle};
    std::atomic<bool> fault_request_{false};
    ExternalMuteAdapter adapter_{};
    OutputMuteController output_{};
    HotCommitFn fn_=nullptr;
    void* context_=nullptr;
    uint32_t ramp_frames_=1,settle_remaining_=0;
    bool hardware_mute_requested_=false;
    std::atomic<HotSwitchStatus> status_{HotSwitchStatus::rejected};
    std::atomic<uint32_t> written_{0},verified_{0};
};
}
