#ifndef ORPHEUS_RUNTIME_DEBUG_CAPTURE_H
#define ORPHEUS_RUNTIME_DEBUG_CAPTURE_H

#include <atomic>
#include <cstdint>
#include <vector>
#include <memory>

namespace orpheus {
namespace debug {

// 一个运行代次、一条固定格式时间轴。回调是唯一的生产者；停止并回收全部读者后才销毁。
struct Format {
    uint32_t rate, quantum, inputs, outputs, period, depth;
    uint64_t capacity;
};

struct Window {
    uint64_t begin, end, dropped, gap;
    bool frozen, sealed;
};

enum class Read { Ready, Wait, End, Gap, Incompatible };
const char* reason(Read result);

class Recorder {
public:
    explicit Recorder(const Format& f);
    // 图线程仅发布请求，不读正在滚动的区；触发范围 [start, start + quantum)。
    void trigger(uint64_t start);
    // 以下两项只由采集线程调用。完成设备停写握手后才可由控制线程代为封存。
    void write(uint64_t start, const float* input, uint32_t frames);
    void finish();
    Window window() const;
    Read copy(uint64_t start, uint32_t frames, float* staging) const;
private:
    void anchor();
    const Format f_;
    std::vector<float> pcm_;
    uint64_t next_ = 0, limit_ = UINT64_MAX;
    std::atomic<uint64_t> request_{UINT64_MAX}, begin_{0}, end_{0}, dropped_{0}, gap_{UINT64_MAX};
    std::atomic<bool> frozen_{false}, sealed_{false};
};

// 槽在发布与消费之间只读。源帧范围与播放期限均按固定量子计；不拼帧、不补录。
class Blocks {
public:
    Blocks(uint32_t depth, uint32_t samples);
    bool put(uint64_t first, const float* data);
    bool take(uint64_t& first, float* dst);
    bool play(uint64_t deadline, float* dst, uint64_t& late);
private:
    const uint32_t depth_, samples_;
    std::vector<uint64_t> frames_;
    std::vector<float> pcm_;
    std::atomic<uint64_t> write_{0}, read_{0};
};

// 音频回调不持有 Runtime，也不向图线程发送阻塞唤醒。每次新运行新建整套资源。
class Handoff {
public:
    explicit Handoff(const Format& f);
    void callback(const float* input, float* output, uint32_t frames);
    void pause(uint64_t first);
    void silence();
    const Format format;
    std::unique_ptr<Recorder> recorder; // 停写且图线程退出后才可移交上一代录波
    Blocks input_queue, output_queue;
    std::atomic<bool> paused{false}, muted{true}, failed{false};
    std::atomic<uint64_t> received{0}, input_dropped{0}, input_ignored{0}, queue_overrun{0},
                          capture_lost{0}, incompatible{0}, output_silent{0}, late{0},
                          output_dropped{0}, mute_frame{UINT64_MAX}, callbacks{0};
private:
    uint64_t cursor_ = 0;
};

} // namespace debug
} // namespace orpheus
#endif
