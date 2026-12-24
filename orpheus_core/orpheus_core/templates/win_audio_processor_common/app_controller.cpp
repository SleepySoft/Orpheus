#include "app_controller.h"
#include "verify_model.h"
#include <fstream>
#include <stdexcept>
#include <utility>

namespace app {
AppController::AppController() : AppController(std::make_unique<AudioHost>()) {}
AppController::AppController(std::unique_ptr<AudioSession> host) : host_(std::move(host)) {
    if(!host_) throw std::invalid_argument("Audio session is required");
}
void AppController::show(std::string message,bool hold) {
    status_=std::move(message);
    if(hold) notice_=status_;
}
void AppController::stopped(std::string message) {
    running_=false;switching_=false;active_.clear();pending_active_.clear();
    active_input_.clear();active_output_.clear();active_bypass_=true;notice_.clear();
    show(std::move(message));
}
bool AppController::enumerate(bool input,bool loopback,std::vector<Device>& devices,std::string& error) {
    if(!host_->enumerate(input,loopback,devices,error)){
        show(error,running_);return false;
    }
    return true;
}
bool AppController::replace_bundle(Bundle&& bundle,const std::string& label) {
    try{
        std::vector<ProfileChoice> choices{{"", "Direct (bypass)"}, {"", "Model defaults"}};
        for(const auto& group:bundle.groups){
            CompatibilityMatch match;std::string error;
            if(!preview_profile(bundle,group.id,match,error)){show(error,running_);return false;}
            const auto label=group.name+" [matched "+std::to_string(match.matched)+
                ", file-only/unavailable "+std::to_string(match.file_only)+", model-only "+std::to_string(match.model_only)+
                ", incompatible "+std::to_string(match.incompatible)+"]";
            choices.push_back({group.id,label,match.empty_groups.empty()});
        }
        auto name=label;
        bundle_=std::move(bundle);profiles_=std::move(choices);file_label_=std::move(name);
        has_bundle_=true;return true;
    }catch(const std::exception& e){show(e.what(),running_);return false;}
}
bool AppController::load_file(const std::filesystem::path& path) {
    try{
        Bundle b;std::string e;
        if(!read_bundle(path,b,e)){show(e,running_);return false;}
        return replace_bundle(std::move(b),path.filename().u8string());
    }catch(const std::exception& e){show(e.what(),running_);return false;}
}
bool AppController::load_bytes(const uint8_t* bytes,size_t length,const std::string& label) {
    try{
        Bundle b;std::string e;
        if(!bytes||!length||length>64u*1024u*1024u+20u){
            show("Cannot read or oversized tuning package",running_);return false;
        }
        if(!decode(bytes,length,b,e)){show(e,running_);return false;}
        return replace_bundle(std::move(b),label);
    }catch(const std::exception& e){show(e.what(),running_);return false;}
}
bool AppController::apply(const Device& in,const Device& out,bool loopback,size_t index) {
    if(in.id.empty()||out.id.empty()){show("Select both endpoints.",running_);return false;}
    if(switching_){show("A profile switch is already in progress.");return false;}
    if(loopback&&in.id==out.id){show("Loopback input and output must be different endpoints.",running_);return false;}
    if(index>=profiles_.size() || (index>=2&&!has_bundle_)){
        show("Select a valid tuning group.",running_);return false;
    }
    const bool bypass=index==0;const auto& choice=profiles_[index];
    if(!choice.applicable){show("No compatible tuning entries; current audio unchanged.",running_);return false;}
    const auto requested=in.name+" / "+choice.name+" / "+out.name;
    std::string error;notice_.clear();
    // An explicit new profile on the same selected device path may retune the
    // existing graph. Never replace a failed hot transition by a cold restart.
    if(running_&&!active_bypass_&&!bypass&&has_bundle_&&index>=2&&
       active_input_==in.id&&active_output_==out.id&&active_loopback_==loopback){
        if(!host_->retune(bundle_,choice.id,error)){
            show("Current profile unchanged: "+error+" (Stop then Apply for cold loading.)",true);return false;
        }
        switching_=true;pending_active_=requested;
        show("Switching profile with mute transition: "+pending_active_);return true;
    }
    // Changing endpoint/source, direct bypass, or selecting defaults follows
    // the existing explicitly cold-start behavior.
    if(!host_->start(in,out,loopback,index>=2?&bundle_:nullptr,choice.id,bypass,error)){
        stopped("Stopped: "+error);return false;
    }
    running_=true;active_=requested;active_bypass_=bypass;
    active_input_=in.id;active_output_=out.id;active_loopback_=loopback;
    show("Starting: "+active_);return true;
}
void AppController::stop(){host_->stop();stopped("Stopped");}
AudioStatus AppController::poll() {
    auto s=host_->status();
    if(running_&&s.fault){
        host_->stop();stopped("Stopped: device or graph fault");
    }else if(switching_){
        auto r=host_->poll_tuning();
        if(!r)return s;
        switching_=false;
        switch(r->status){
        case orpheus::HotSwitchStatus::applied:
            active_=pending_active_;
            show("Active: "+active_+" (hot switched, "+std::to_string(r->verified)+" verified IDs)",true);break;
        case orpheus::HotSwitchStatus::rejected:
            show("Hot switch rejected; current profile unchanged.",true);break;
        case orpheus::HotSwitchStatus::rolled_back:
            show("Hot switch failed; previous profile restored.",true);break;
        case orpheus::HotSwitchStatus::fault_muted:
            // Real host already stops on fault/timeout; enforce the controller
            // contract even when a different platform adapter is provided.
            host_->stop();stopped("Stopped: switch timed out or rollback could not be verified.");break;
        }
        pending_active_.clear();
    }else if(running_){
        show(notice_.empty()?(s.primed?"Active: ":"Starting: ")+active_:notice_);
    }
    return s;
}
int AppController::verify(const std::filesystem::path& report_file) const {
    if(!has_bundle_||running_||switching_)return 2;
    std::ofstream out(report_file,std::ios::binary|std::ios::trunc);
    if(!out)return 3;
    int rc=verify_model(bundle_,out);
    out.flush();
    if(!out)return 3;
    return rc;
}
}
