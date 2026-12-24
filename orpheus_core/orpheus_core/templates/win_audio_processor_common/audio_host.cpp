#define MINIAUDIO_IMPLEMENTATION
#include "audio_host.h"
#include <algorithm>
#include <cstring>
namespace app {
bool AudioHost::enumerate(bool input,bool loopback,std::vector<Device>& devices,std::string& error) {
    if(!context_){ma_backend backend=ma_backend_wasapi;
        if(ma_context_init(&backend,1,nullptr,&ctx_)!=MA_SUCCESS){error="WASAPI initialization failed";return false;}
        context_=true;
    }
    ma_device_info *play=nullptr,*cap=nullptr; ma_uint32 np=0,nc=0;
    if(ma_context_get_devices(&ctx_,&play,&np,&cap,&nc)!=MA_SUCCESS){error="device enumeration failed";return false;}
    auto info=input&&!loopback?cap:play; auto n=input&&!loopback?nc:np;
    std::vector<Device> result;
    for(ma_uint32 i=0;i<n;++i){
        result.push_back({std::wstring(info[i].id.wasapi),info[i].name,info[i].id});
    }
    devices=std::move(result);return true;
}
void AudioHost::notification(const ma_device_notification* n){
    if(n->type==ma_device_notification_type_stopped || n->type==ma_device_notification_type_rerouted || n->type==ma_device_notification_type_interruption_began){
        auto& h=*static_cast<AudioHost*>(n->pDevice->pUserData);
        h.switch_.request_fault();h.fault_.store(true);
    }
}
void AudioHost::capture_callback(ma_device* d,void*,const void* input,ma_uint32 frames){
    auto& h=*static_cast<AudioHost*>(d->pUserData);auto p=static_cast<const float*>(input);
    if(!p||h.fault_.load())return;
    while(frames){
        ma_uint32 n=frames;void* dst=nullptr;
        if(ma_pcm_rb_acquire_write(&h.rb_,&n,&dst)!=MA_SUCCESS||!n){h.over_.fetch_add(1);break;}
        memcpy(dst,p,size_t(n)*2*sizeof(float));
        if(ma_pcm_rb_commit_write(&h.rb_,n)!=MA_SUCCESS){h.switch_.request_fault();h.fault_.store(true);break;}
        p+=2*n;frames-=n;
    }
}
void AudioHost::playback_callback(ma_device* d,void* output,const void*,ma_uint32 frames){
    auto& h=*static_cast<AudioHost*>(d->pUserData);auto p=static_cast<float*>(output);
    if(!p)return;
    const auto total=frames;
    const auto fail=[&](){
        h.switch_.request_fault();h.fault_.store(true);
        std::fill_n(static_cast<float*>(output),size_t(total)*2,0.f);
    };
    std::fill_n(p,size_t(frames)*2,0.f);
    if(h.fault_.load())return;
    while(frames){
        if(h.fault_.load()){fail();return;}
        if(h.cursor_==128){
            unsigned available=ma_pcm_rb_available_read(&h.rb_);h.level_.store(available);
            if(!h.primed_.load()){
                if(available<1024)return;
                h.primed_.store(true);h.fade_=0;
            }
            if(available<128){h.under_.fetch_add(1);h.primed_.store(false);return;}
            unsigned done=0;
            while(done<128){
                ma_uint32 n=128-done;void* src=nullptr;
                if(ma_pcm_rb_acquire_read(&h.rb_,&n,&src)!=MA_SUCCESS||!n){fail();return;}
                memcpy(h.in_.data()+2*done,src,size_t(n)*2*sizeof(float));
                if(ma_pcm_rb_commit_read(&h.rb_,n)!=MA_SUCCESS){fail();return;}
                done+=n;
            }
            // Cursor has consumed the previous graph block, so the gate
            // has actually reached the final PCM boundary before any write.
            h.switch_.before_block();
            if(!h.model_.tick(h.in_.data(),h.out_.data())){fail();return;}
            h.cursor_=0;
        }
        unsigned n=std::min<unsigned>(frames,128-h.cursor_);
        for(unsigned i=0;i<n;++i){
            const float gain=std::min(1.f,float(h.fade_)/960.f);
            if(h.fade_<960)++h.fade_;
            p[2*i]=gain*h.out_[2*(h.cursor_+i)];
            p[2*i+1]=gain*h.out_[2*(h.cursor_+i)+1];
        }
        // Gate actual device output, not the capture ring or graph buffers.
        // A device period may contain several partial graph blocks.
        h.switch_.after_block(p,n,2);
        p+=2*n;frames-=n;h.cursor_+=n;
    }
    if(h.fault_.load())fail();
}
void AudioHost::stop(){
    // Cancel a pending transition before the scheduler is stopped; do not
    // let a late callback publish unmute while closing the device.
    switch_.request_fault();
    // Device uninit waits for callbacks; only then destroy ring and graph.
    if(play_){ma_device_uninit(&playback_);play_=false;}
    if(cap_){ma_device_uninit(&capture_);cap_=false;}
    if(ring_){ma_pcm_rb_uninit(&rb_);ring_=false;}
    switch_.reset_quiescent();pending_.reset();
    model_.close();primed_.store(false);level_.store(0);cursor_=128;
}
bool AudioHost::retune(const Bundle& bundle,const std::string& group,std::string& error){
    if(!play_||fault_.load()||pending_){error="No healthy idle tuning session.";return false;}
    std::unique_ptr<StagedHotTuning> candidate;
    if(!model_.stage_hot(bundle,group,candidate,error))return false;
    // Twenty milliseconds down/up; at least 100 ms settling, extended
    // to five declared host-visible ramp/smoothing intervals. The model
    // continues running every graph block even while final output is zero.
    if(!switch_.begin(Model::commit_hot,candidate.get(),960,candidate->settle_frames)){
        error="Switch controller not ready.";return false;
    }
    pending_=std::move(candidate);
    deadline_=std::chrono::steady_clock::now()+std::chrono::seconds(3)+std::chrono::milliseconds(pending_->settle_frames/48);
    return true;
}
std::optional<orpheus::HotCommitResult> AudioHost::poll_tuning(){
    if(!pending_)return {};
    auto s=switch_.state();
    if(s!=orpheus::HotSwitchState::complete&&s!=orpheus::HotSwitchState::fault_muted){
        if(std::chrono::steady_clock::now()<deadline_)return {};
        // Timeout is not a successful commit: stop the scheduler before
        // destroying staged storage. A new Apply must start a cold session.
        switch_.request_fault();stop();
        return orpheus::HotCommitResult{orpheus::HotSwitchStatus::fault_muted};
    }
    auto result=switch_.result();
    if(result.status==orpheus::HotSwitchStatus::fault_muted){stop();return result;}
    if(result.status==orpheus::HotSwitchStatus::applied&&!model_.accept_hot(*pending_)){
        // Cannot maintain the authoritative applied-profile receipt. Stop
        // before accepting another operation with stale target metadata.
        stop();result.status=orpheus::HotSwitchStatus::fault_muted;return result;
    }
    pending_.reset();return result;
}
bool AudioHost::start(const Device& in,const Device& out,bool loopback,const Bundle* bundle,const std::string& group,bool bypass,std::string& error){
    stop();fault_.store(false);under_.store(0);over_.store(0);fade_=0;
    // Resolve both selected stable endpoints against a fresh WASAPI inventory; never silently use defaults.
    std::vector<Device> ii,oo;
    if(!enumerate(true,loopback,ii,error)||!enumerate(false,false,oo,error))return false;
    auto a=std::find_if(ii.begin(),ii.end(),[&](const Device& x){return x.id==in.id;});
    auto b=std::find_if(oo.begin(),oo.end(),[&](const Device& x){return x.id==out.id;});
    if(a==ii.end()||b==oo.end()){error="selected endpoint is no longer available";return false;}
    if(loopback&&a->id==b->id){error="loopback input and output must be different endpoints";return false;}
    if(!model_.activate(bundle,group,bypass,error))return false;
    auto fail=[&](const char* msg){error=msg;stop();return false;};
    if(ma_pcm_rb_init(ma_format_f32,2,4800,nullptr,nullptr,&rb_)!=MA_SUCCESS)return fail("ring initialization failed");
    ring_=true;
    auto c=ma_device_config_init(loopback?ma_device_type_loopback:ma_device_type_capture);
    c.capture.pDeviceID=&a->native;c.capture.format=ma_format_f32;c.capture.channels=2;
    c.sampleRate=48000;c.periodSizeInFrames=480;c.dataCallback=capture_callback;c.notificationCallback=notification;c.pUserData=this;
    if(ma_device_init(&ctx_,&c,&capture_)!=MA_SUCCESS)return fail("capture initialization failed");
    cap_=true;
    auto p=ma_device_config_init(ma_device_type_playback);
    p.playback.pDeviceID=&b->native;p.playback.format=ma_format_f32;p.playback.channels=2;
    p.sampleRate=48000;p.periodSizeInFrames=480;p.dataCallback=playback_callback;p.notificationCallback=notification;p.pUserData=this;
    if(ma_device_init(&ctx_,&p,&playback_)!=MA_SUCCESS)return fail("playback initialization failed");
    play_=true;
    if(ma_device_start(&capture_)!=MA_SUCCESS||ma_device_start(&playback_)!=MA_SUCCESS)return fail("device start failed");
    return true;
}
}
