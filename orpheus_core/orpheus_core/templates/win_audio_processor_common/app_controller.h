#pragma once
#include "audio_host.h"
#include <filesystem>
#include <memory>
#include <vector>
#include <string>

namespace app {
struct ProfileChoice { std::string id, name; bool applicable=true; };

// Toolkit-neutral, single control-thread owner. No UI or OS persistence here.
// Both Windows shells use the same controller for model/audio/profile lifetime.
class AppController {
    std::unique_ptr<AudioSession> host_;
    Bundle bundle_;
    std::vector<ProfileChoice> profiles_{{"", "Direct (bypass)"}, {"", "Model defaults"}};
    bool has_bundle_=false, running_=false, switching_=false;
    bool active_loopback_=false, active_bypass_=true;
    std::wstring active_input_, active_output_;
    std::string active_, pending_active_, notice_, status_="Stopped", file_label_;
    bool replace_bundle(Bundle&& bundle, const std::string& label);
    void show(std::string message, bool hold=false);
    void stopped(std::string message);
public:
    AppController();
    explicit AppController(std::unique_ptr<AudioSession> host);
    AppController(const AppController&)=delete;
    AppController& operator=(const AppController&)=delete;

    bool enumerate(bool input,bool loopback,std::vector<Device>& devices,std::string& error);
    bool load_file(const std::filesystem::path& path);
    bool load_bytes(const uint8_t* bytes,size_t length,const std::string& label);
    const std::vector<ProfileChoice>& profiles() const { return profiles_; }
    bool apply(const Device& in,const Device& out,bool loopback,size_t profile_index);
    void stop();
    AudioStatus poll();
    bool running() const { return running_; }
    bool switching() const { return switching_; }
    const std::string& status() const { return status_; }
    const std::string& file_label() const { return file_label_; }
    // Uses actual Model verification without opening an audio device. Only idle.
    int verify(const std::filesystem::path& report_file) const;
};
}
