#include "verify_model.h"
#include "graph_shim.h"
#include <array>
#include <algorithm>
#include <cmath>
#include <cstring>
#include <iomanip>
#include <ostream>
#include <vector>
int app::verify_model(const app::Bundle& b, std::ostream& report){
    std::string error;
    app::Model m;
    std::array<float,256> in{},out{};
    if(!m.activate(nullptr,"",true,error))return 1;
    for(size_t i=0;i<in.size();++i)in[i]=float(i)/512;
    if(!m.tick(in.data(),out.data())||out!=in){report<<"bypass mismatch\n";return 1;}
    m.close();
    std::vector<std::vector<float>> rendered;
    for(auto& g:b.groups){
        if(!m.activate(&b,g.id,false,error)){report<<g.id<<": "<<error<<"\n";return 1;}
        report<<g.id<<": "<<m.applied().size()<<" verified Data IDs";
        for(auto& a:m.applied())report<<" "<<a.id;
        report<<"\n";
        std::vector<float> signal;
        double rms=0;
        for(int block=0;block<500;++block){
            for(int n=0;n<128;++n){auto t=(block*128+n)/48000.;in[2*n]=in[2*n+1]=float(.03*sin(2*3.141592653589793*2300*t));}
            if(!m.tick(in.data(),out.data())){report<<"graph process failed\n";return 1;}
            for(float v:out){if(!std::isfinite(v))return 1;rms+=v*v;signal.push_back(v);}
        }
        uint64_t hash=UINT64_C(14695981039346656037);
        for(float sample:signal){uint32_t bits;std::memcpy(&bits,&sample,4);for(int i=0;i<4;++i){hash^=(bits>>(i*8))&255u;hash*=UINT64_C(1099511628211);}}
        report<<"RMS "<<sqrt(rms/signal.size())<<"\n";
        double steady=0;
        for(size_t i=signal.size()-100*256;i<signal.size();++i)steady+=signal[i]*signal[i];
        report<<"STEADY RMS "<<sqrt(steady/(100*256))<<"\n";
        report<<"PCM hash "<<std::hex<<hash<<std::dec<<"\n";
        rendered.push_back(std::move(signal));m.close();
    }
    if(rendered.size()<2 || rendered[0]==rendered[1]){report<<"need two audibly distinct profiles\n";return 1;}
    if(m.activate(&b,"nonexistent",false,error)){report<<"unknown group unexpectedly accepted\n";return 1;}
    // A rejected package cannot leave a previously active graph producing audio.
    if(m.tick(in.data(),out.data()))return 1;
    auto wrong=b;wrong.graph[0]^=1;
    if(!m.activate(&wrong,b.groups[0].id,false,error)||m.applied().empty())return 1;
    m.close();
    for(auto& e:wrong.groups[0].entries)e.path={"__unknown__"};
    if(m.activate(&wrong,b.groups[0].id,false,error))return 1;
    if(!m.activate(&b,b.groups[0].id,false,error))return 1;
    for(int block=0;block<500;++block){
        for(int n=0;n<128;++n){auto t=(block*128+n)/48000.;in[2*n]=in[2*n+1]=float(.03*sin(2*3.141592653589793*2300*t));}
        if(!m.tick(in.data(),out.data()))return 1;
        for(int i=0;i<256;++i)if(out[i]!=rendered[0][block*256+i]){report<<"profile reset mismatch\n";return 1;}
    }
    // Exercise the same generated graph, shared transaction, shared output
    // gate and block-boundary ordering used by the Windows playback callback.
    // The model stays live throughout; no device enumeration/open or reinit.
    std::unique_ptr<StagedHotTuning> staged;
    auto invalid=b;invalid.graph[0]^=1;
    for(auto& e:invalid.groups[1].entries)e.path.insert(e.path.begin(),"__unknown__");
    if(m.stage_hot(invalid,b.groups[1].id,staged,error)){
        report<<"unknown hot targets accepted\n";return 1;
    }
    if(m.stage_hot(b,b.groups[1].id,staged,error)){
        const uint32_t duplicated[]={staged->ids[0],staged->ids[0]};
        if(!app_graph_validate_hot_set(duplicated,2)||app_graph_validate_hot_set(staged->ids.data(),staged->count)){
            report<<"live target extent admission failed\n";return 1;
        }
        if(staged->count>1){
            // A portable input may contain removed entries. Remove a MATCHED
            // target (not an already skipped item) to test target-set change.
            bool exercised=false;
            for(std::size_t i=0;i<b.groups[1].entries.size();++i){
                auto partial=b;
                partial.groups[1].entries.erase(partial.groups[1].entries.begin()+i);
                CompatibilityMatch preview;
                if(!preview_profile(partial,partial.groups[1].id,preview,error)||preview.matched+1!=staged->count)continue;
                std::unique_ptr<StagedHotTuning> rejected;
                if(m.stage_hot(partial,partial.groups[1].id,rejected,error)){
                    report<<"partial profile hot switch accepted\n";return 1;
                }
                exercised=true;break;
            }
            if(!exercised){report<<"partial profile test did not remove a matched target\n";return 1;}
        }
        size_t single_banks=0,double_banks=0;
        HotTarget* first_bulk=nullptr;
        for(size_t i=0;i<staged->count;++i){
            auto& t=staged->targets[i];
            if(t.bulk){first_bulk=first_bulk?first_bulk:&t;if(t.memory.shadow)++double_banks;else ++single_banks;}
        }
        if(first_bulk){
            // Offline test only: intentionally create an in-flight pending
            // write and prove rejection before ANY target changes.
            auto snapshot=[&](std::vector<uint8_t>& bytes){
                bytes.clear();
                const auto append=[&](const uint8_t* p,size_t n){bytes.insert(bytes.end(),p,p+n);};
                for(size_t i=0;i<staged->count;++i){
                    const auto& t=staged->targets[i];
                    if(t.bulk){
                        append(t.memory.active,t.bytes);
                        if(t.memory.shadow)append(t.memory.shadow,t.bytes);
                        append(reinterpret_cast<const uint8_t*>(t.memory.pending),sizeof(uint32_t));
                    }else{
                        uint32_t bits=0;
                        if(app_graph_read(t.id,int(t.dtype),1,0,&bits))return false;
                        append(reinterpret_cast<const uint8_t*>(&bits),t.bytes);
                    }
                }
                return true;
            };
            auto& memory=first_bulk->memory;
            if(*memory.pending!=0)return 1;
            std::vector<uint8_t> saved_shadow;
            if(memory.shadow){saved_shadow.assign(memory.shadow,memory.shadow+memory.bytes);memory.shadow[0]^=0x01u;}
            *memory.pending=1u;
            std::vector<uint8_t> before,after;
            if(!snapshot(before))return 1;
            auto rejected=Model::commit_hot(staged.get()); // graph fully quiescent, no device
            if(rejected.status!=orpheus::HotSwitchStatus::rejected||rejected.written||!snapshot(after)||before!=after){
                report<<"pending Bulk rejection changed state\n";return 1;
            }
            *memory.pending=0u;
            // Inject a final setter failure AFTER actual generated targets
            // were written, including both banks. Verify exact rollback
            // of all target bytes, shadow and pending, not only active PCM.
            struct Failure {
                uint32_t value=17;
                static bool read(void* p,uint32_t* v) noexcept {*v=static_cast<Failure*>(p)->value;return true;}
                static bool write(void* p,uint32_t v) noexcept {static_cast<Failure*>(p)->value=v;return v!=23u;}
            } failure;
            if(!snapshot(before))return 1;
            if(staged->transaction.add({&failure,Failure::read,Failure::write,23u})){
                auto rolled=Model::commit_hot(staged.get());
                if(rolled.status!=orpheus::HotSwitchStatus::rolled_back||rolled.written!=staged->count||
                   failure.value!=17u||!snapshot(after)||before!=after){
                    report<<"Bulk transaction rollback did not restore exact banks\n";return 1;
                }
                report<<"HOT BULK ROLLBACK PASS: exact active/shadow/pending and scalar restoration\n";
            }
            if(memory.shadow)std::memcpy(memory.shadow,saved_shadow.data(),memory.bytes);
            // Rebuild the transaction without test-only failure injection.
            staged.reset();
            if(!m.stage_hot(b,b.groups[1].id,staged,error)){report<<error<<"\n";return 1;}
            report<<"HOT BANKS single="<<single_banks<<" double="<<double_banks<<"\n";
            report<<"HOT PENDING REJECTION PASS\n";
        }
        struct RecordingCommit {
            StagedHotTuning* staged;
            bool prior_pcm_silent=false, called=false;
            static orpheus::HotCommitResult apply(void* context) noexcept {
                auto& c=*static_cast<RecordingCommit*>(context);
                if(c.called||!c.prior_pcm_silent)return {orpheus::HotSwitchStatus::fault_muted};
                c.called=true;
                return Model::commit_hot(c.staged);
            }
        } context{staged.get()};
        orpheus::TuningSwitchController switching;
        if(!switching.begin(RecordingCommit::apply,&context,960,staged->settle_frames))return 1;
        size_t silent_frames=0;
        double rms=0;size_t samples=0;
        // Enough blocks even for a long declared smoother, followed by
        // 500 blocks for measurement; still no real-time pacing or device.
        const int end=1000+int(staged->settle_frames/128);
        for(int block=500;block<end;++block){
            for(int n=0;n<128;++n){
                auto t=(block*128+n)/48000.;in[2*n]=in[2*n+1]=float(.03*sin(2*3.141592653589793*2300*t));
            }
            switching.before_block();
            if(!m.tick(in.data(),out.data()))return 1;
            // Use irregular output fragment boundaries, as in device periods.
            switching.after_block(out.data(),37,2);
            switching.after_block(out.data()+74,91,2);
            context.prior_pcm_silent=out[254]==0.f&&out[255]==0.f;
            auto state=switching.state();
            if(state==orpheus::HotSwitchState::settling){
                for(float v:out)if(v!=0.f){report<<"nonzero PCM while settling\n";return 1;}
                silent_frames+=128;
            }
            if(state==orpheus::HotSwitchState::fault_muted){report<<"unexpected hot fault\n";return 1;}
            if(block>=end-100){for(float v:out){rms+=v*v;++samples;}}
        }
        auto result=switching.result();
        if(switching.state()!=orpheus::HotSwitchState::complete||
           result.status!=orpheus::HotSwitchStatus::applied||!context.called||silent_frames<staged->settle_frames||
           result.written!=staged->count||result.verified!=staged->count){
            report<<"incomplete hot acknowledgement\n";return 1;
        }
        if(!m.accept_hot(*staged)){report<<"hot receipt unavailable\n";return 1;}
        report<<"HOT PASS: "<<result.verified<<" live Data IDs; prior PCM zero; clock continued; actual output fragments muted\n";
        report<<"HOT HOLD FRAMES "<<silent_frames<<"\n";
        report<<"HOT RMS "<<sqrt(rms/samples)<<"\n";
    }else{
        report<<"Hot switch skipped: "<<error<<"\n";
    }
    report<<"PASS: exact bypass, real IDs/readback, distinct DSP output, unknown target/group rejection, deterministic reset\n";
    return 0;
}
