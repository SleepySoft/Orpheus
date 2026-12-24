#ifndef ORPHEUS_RUNTIME_DEBUG_EXECUTION_H
#define ORPHEUS_RUNTIME_DEBUG_EXECUTION_H

#include "orpheus_abi.h"
#include <cstdint>
#include <map>
#include <memory>
#include <string>
#include <vector>

namespace orpheus {

struct Instance;
struct NodeConfig;

// 仅在控制线程物化这些自有副本；事件里不含图或组件的地址。
struct DebugPort {
    std::string port, source, status, format, snapshot_status, signal_kind;
    uint64_t snapshot_id = 0;
    uint32_t channels = 0, valid_frames = 0, non_finite = 0;
    bool truncated = false, timed = false;
    std::vector<double> samples;
};

struct DebugInspection {
    bool watched = false;
    std::string driver_kind, driver_port, state_reason;
    uint64_t published_count = 0;
    std::vector<DebugPort> inputs, outputs;
    std::map<std::string, double> state, settings;
};

struct DebugEvent {
    uint64_t seq = 0, tick = 0, call_id = 0, parent_call_id = 0;
    uint64_t emit_id = 0, parent_emit_id = 0, frame_index = 0, epoch = 0;
    uint64_t watch_generation = 0, parent_publish_seq = 0, parent_snapshot_id = 0;
    std::string node, kind, port, format;
    uint32_t frames = 0, channels = 0, valid_frames = 0, trigger_input = UINT32_MAX;
    uint32_t depth = 0, timeline_flags = 0, non_finite = 0, fault_generation = 0;
    double sample_rate = 0;
    int rc = 0, raw_rc = 0;
    bool truncated = false;
    std::vector<double> samples;
    std::map<std::string, double> values;
    DebugInspection inspection;
};

struct DebugStatus {
    bool paused = false, draining = false;
    uint64_t pause_id = 0, seq = 0, dropped = 0, watch_generation = 0;
    std::string reason;
    DebugEvent current;
    std::vector<DebugEvent> events;
};

// 只给独立调试工作线程使用，绝不在设备回调上挂接本对象。
// 宿主独占一份 Runtime，先 drain、退出工作线程，再释放或 reset。
class DebugExecution {
public:
    explicit DebugExecution(bool waveforms_only = false);
    ~DebugExecution();
    DebugExecution(const DebugExecution&) = delete;
    DebugExecution& operator=(const DebugExecution&) = delete;

    // 回调只允许通知设备入口关闭交接及锚定录波；不可重入或阻塞。
    void set_pause_callback(void (*callback)(void*), void* user);
    bool set_breakpoint(const std::string& node, const std::string& kind,
                        const std::string& port = "", const std::vector<std::string>& phases = {});
    bool set_watch(const std::string& node, const std::string& port = "");
    bool command(const std::string& action, uint64_t expected_pause_id = 0,
                 const std::vector<std::string>& phases = {});
    DebugStatus status(uint64_t since = 0, size_t limit = 64) const;
    std::string status_json(uint64_t since = 0, size_t limit = 64) const;

    // 进程内短历史：只在暂停时读整份不可变拷贝；不用图内指针，也不推进图。
    std::string snapshot_json(uint64_t id) const;
    bool add_recording_track(const std::string& node, const std::string& port);
    void finish_recording();
    void clear_recording();
    std::string recording_status_json() const;
    std::string recording_page_json(uint64_t id, size_t offset) const;

    // 仅图线程在拍间调用，不消费输入；返回 false 表示已请求退出。
    bool hold_input(const std::string& reason);
    void drain();
    void reset();

private:
    friend class Runtime;
    friend struct DebugChainHooks;
    struct Impl;
    std::unique_ptr<Impl> impl_;
    void tick_begin(uint64_t tick, uint64_t index, uint64_t epoch, uint32_t flags,
                    uint32_t frames, double rate);
    void tick_end(int rc);
    void begin_call();
    void enter(const Instance&, const NodeConfig&, const OrpheusProcessContext&, bool before_bind = false);
    void publish(const Instance&, const NodeConfig&, uint32_t port, const OrpheusDelivery*);
    void resume(const Instance&, const NodeConfig&, int rc);
    void finish(const Instance&, const NodeConfig&, int raw, int rc);
};

} // namespace orpheus

#endif
