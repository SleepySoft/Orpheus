#include "app_controller.h"
#include <iostream>
#include <stdexcept>

namespace {
using namespace app;
using orpheus::HotCommitResult;
using orpheus::HotSwitchStatus;
struct Fake final : AudioSession {
    unsigned starts=0, stops=0, retunes=0;
    bool bypass=false, reject_hot=false, fail_start=false, fail_enum=false;
    std::string group;
    AudioStatus state{20,4800,0,0,true,false};
    std::optional<HotCommitResult> result;
    bool enumerate(bool,bool,std::vector<Device>& ds,std::string& error) override {
        if(fail_enum){error="enumeration failed";return false;}
        ds={{L"capture","Capture",{}},{L"other","Other",{}}};return true;
    }
    bool start(const Device&,const Device&,bool,const Bundle* b,const std::string& g,bool pass,std::string& error) override {
        ++starts;bypass=pass;group=g;
        if(fail_start){error="start failed";return false;}
        if(!g.empty()&&!b){error="missing bundle";return false;}
        state.fault=false;return true;
    }
    void stop() override {++stops;result.reset();}
    bool retune(const Bundle&,const std::string& g,std::string& error) override {
        ++retunes;
        if(reject_hot){error="not supported";return false;}
        group=g;return true;
    }
    std::optional<HotCommitResult> poll_tuning() override {auto r=result;result.reset();return r;}
    AudioStatus status() const override {return state;}
};
void check(bool v,const char* msg){if(!v)throw std::runtime_error(msg);}
bool has(const AppController& c,const char* value){return c.status().find(value)!=std::string::npos;}
}
int main(int argc,char** argv){
    try{
        if(argc!=2)throw std::runtime_error("usage: orpheus_app_controller_test profiles.ophtune");
        auto f=std::make_unique<Fake>();auto* host=f.get();AppController c(std::move(f));
        check(c.profiles().size()==2,"built-in profiles");
        check(c.load_file(std::filesystem::u8path(argv[1])),"valid profile bundle");
        const auto group=c.profiles().at(2);
        check(!group.id.empty(),"named group");
        auto old_label=c.file_label();unsigned count=static_cast<unsigned>(c.profiles().size());
        const uint8_t bad[]={1,2,3};
        check(!c.load_bytes(bad,sizeof bad,"bad"),"bad package rejected");
        check(c.profiles().size()==count&&c.file_label()==old_label,"bad package preserves choices");
        std::vector<Device> devices;std::string err;
        check(c.enumerate(true,false,devices,err)&&devices.size()==2,"enumeration");
        host->fail_enum=true;
        check(!c.enumerate(true,false,devices,err)&&devices.size()==2,"failed enumeration preserves inventory");
        Device input=devices[0],out=devices[1];
        check(!c.apply({},out,false,0),"empty endpoint rejected");
        check(c.apply(input,out,false,0)&&host->starts==1&&host->bypass,"cold direct");
        c.poll();check(c.running()&&has(c,"Active:"),"primed status");
        check(!c.apply(input,input,true,2)&&host->starts==1&&c.running(),"feedback rejection preserves route");
        check(c.apply(input,out,false,2)&&host->starts==2&&!host->bypass&&host->group==group.id,"cold named profile");
        check(c.verify("unused-report.json")==2,"verify while active rejected");
        check(c.apply(input,out,false,2)&&host->retunes==1&&c.switching(),"hot queue");
        check(!c.apply(input,out,false,2)&&host->retunes==1,"busy switch");
        c.poll();check(c.switching(),"pending not yet active");
        host->result=HotCommitResult(HotSwitchStatus::applied,7,7);
        c.poll();check(!c.switching()&&c.running()&&has(c,"7 verified IDs"),"hot receipt");
        host->reject_hot=true;
        check(!c.apply(input,out,false,2)&&host->starts==2&&c.running()&&has(c,"unchanged"),"rejected hot never cold restarts");
        host->reject_hot=false;
        check(c.apply(input,out,false,2),"rollback queue");
        host->result=HotCommitResult(HotSwitchStatus::rolled_back);
        c.poll();check(c.running()&&has(c,"restored"),"rollback stays active");
        check(c.apply(input,out,false,2),"rejected queue");
        host->result=HotCommitResult(HotSwitchStatus::rejected);
        c.poll();check(c.running()&&has(c,"unchanged"),"late rejected stays active");
        check(c.apply(input,out,false,2),"fault queue");
        host->result=HotCommitResult(HotSwitchStatus::fault_muted);
        c.poll();check(!c.running()&&host->stops==1&&has(c,"Stopped:"),"terminal fault");
        check(c.apply(input,out,false,1)&&host->starts==3&&host->group.empty(),"cold defaults");
        check(c.apply(input,out,true,2)&&host->starts==4,"source changes restart");
        check(c.apply(input,out,true,1)&&host->starts==5,"defaults restart");
        host->state.fault=true;
        c.poll();check(!c.running()&&host->stops==2,"device fault stops");
        host->fail_start=true;
        check(!c.apply(input,out,false,0)&&!c.running()&&has(c,"start failed"),"failed start");
        c.stop();check(!c.running()&&!c.switching()&&c.status()=="Stopped","explicit stop");
        std::cout<<"AppController deterministic state transitions passed\n";
        return 0;
    }catch(const std::exception& e){std::cerr<<e.what()<<'\n';return 1;}
}
