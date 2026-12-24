#ifndef ORPHEUS_DEBUG_HOST_REPLAY_H
#define ORPHEUS_DEBUG_HOST_REPLAY_H

#include "orpheus_runtime/debug_capture.h"
#include "orpheus_runtime/runtime.h"

namespace orpheus {
namespace debug {

// PCM 统一按源帧交错保存；提交时才按同一个帧区间拆成各自交错的宿主端口。
struct ReplayPort {
    std::string node;
    uint32_t offset, channels;
};

struct HostReplay {
    std::string task;
    std::vector<ReplayPort> inputs, outputs;

    void configure(const Plan& plan, Format& format);
    void generate(Handoff& io) const;
    int submit(Runtime& graph, const std::vector<float>& block, std::vector<float>& scratch) const;
    int collect(Runtime& graph, std::vector<float>& scratch, uint32_t& hash) const;

    static constexpr uint32_t frames = 32;
    static constexpr uint32_t rate = 48000;
};

} // namespace debug
} // namespace orpheus
#endif
