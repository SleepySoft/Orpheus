#pragma once
#include "model.h"
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include "miniaudio.h"
#include <array>
#include <atomic>
#include <chrono>
#include <optional>
#include <string>
#include <vector>
namespace app {
struct Device { std::wstring id; std::string name; ma_device_id native; };
struct AudioStatus { unsigned level, capacity, underruns, overruns; bool primed, fault; };
// Single-control-thread audio lifetime seam for toolkit-independent controller.
class AudioSession {
public:
    virtual ~AudioSession()=default;
    virtual bool enumerate(bool,bool,std::vector<Device>&,std::string&)=0;
    virtual bool start(const Device&,const Device&,bool,const Bundle*,const std::string&,bool,std::string&)=0;
    virtual void stop()=0;
    virtual bool retune(const Bundle&,const std::string&,std::string&)=0;
    virtual std::optional<orpheus::HotCommitResult> poll_tuning()=0;
    virtual AudioStatus status() const=0;
};
class AudioHost final : public AudioSession {
    ma_context ctx_{}; ma_device capture_{}, playback_{}; ma_pcm_rb rb_{};
    bool context_=false, cap_=false, play_=false, ring_=false;
    Model model_;
    orpheus::TuningSwitchController switch_;
    // Only control owner may replace or free pending_. Callback uses the
    // immutable transaction through the controller, never this pointer.
    std::unique_ptr<StagedHotTuning> pending_;
    std::chrono::steady_clock::time_point deadline_{};
    std::atomic<unsigned> level_{0}, under_{0}, over_{0};
    std::atomic<bool> primed_{false}, fault_{false};
    std::array<float,256> in_{}, out_{};
    unsigned cursor_=128, fade_=0;
    static void capture_callback(ma_device*,void*,const void*,ma_uint32);
    static void playback_callback(ma_device*,void*,const void*,ma_uint32);
    static void notification(const ma_device_notification*);
public:
    AudioHost()=default;
    ~AudioHost() override {stop();if(context_)ma_context_uninit(&ctx_);}
    AudioHost(const AudioHost&)=delete; AudioHost& operator=(const AudioHost&)=delete;
    bool enumerate(bool input, bool loopback, std::vector<Device>& devices,std::string& error) override;
    bool start(const Device& in,const Device& out,bool loopback,const Bundle* tuning,const std::string& group,bool bypass,std::string& error) override;
    void stop() override;
    bool retune(const Bundle& bundle,const std::string& group,std::string& error) override;
    std::optional<orpheus::HotCommitResult> poll_tuning() override;
    AudioStatus status() const override {return {level_.load(),4800,under_.load(),over_.load(),primed_.load(),fault_.load()};}
};
}
