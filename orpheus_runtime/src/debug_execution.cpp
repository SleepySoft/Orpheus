#include "orpheus_runtime/debug_execution.h"
#include "orpheus_runtime/runtime.h"
#include "json.hpp"

#include <algorithm>
#include <cmath>
#include <condition_variable>
#include <cstring>
#include <mutex>

namespace orpheus {
namespace {

using Lock = std::unique_lock<std::mutex>;
constexpr size_t kHistory = 256, kSamples = 128, kValues = 16, kDepth = 256;

// 调试线程只写预留空间；字符串和 JSON 在控制线程物化，绝不持有现场地址。
template<size_t N> bool copy_name(char (&dst)[N], const std::string& src) {
    if (src.size() >= N || src.find('\0') != std::string::npos) {
        dst[0] = 0;
        return false;
    }
    std::memcpy(dst, src.c_str(), src.size() + 1);
    return true;
}

struct Selector {
    char node[256]{}, port[128]{}, kind[24]{};
    bool matches(const char* actual_node, const char* actual_port) const {
        return (!*node || !std::strcmp(node, actual_node))
            && (!*port || !std::strcmp(port, actual_port));
    }
};

struct Position {
    uint64_t call = 0, parent = 0, parent_emit = 0, emit = 0;
    uint64_t index = 0, epoch = 0;
    uint32_t frames = 0, valid = 0, flags = 0, trigger = UINT32_MAX;
    double rate = 0;
    bool entered = false;
};

struct Record {
    Position pos;
    Selector point;
    uint64_t seq = 0, tick = 0, generation = 0;
    uint32_t depth = 0, channels = 0, fault_generation = 0;
    int raw = 0, rc = 0;
    bool truncated = false;
    const char* format = "";
    size_t length = 0, count = 0;
    double data[kSamples]{};
    struct Value { char key[96]; double number; } values[kValues]{};

    void observe_buffer(const OrpheusBuffer* buffer) {
        if (!buffer) return;
        channels = buffer->channels;
        pos.valid = buffer->frame_count;
        if (!buffer->interleaved || !channels || buffer->frame_count > buffer->frame_capacity
            || (buffer->frame_count && !buffer->data)
            || (buffer->format != ORPHEUS_FORMAT_F32 && buffer->format != ORPHEUS_FORMAT_I32)) {
            format = "unsupported";
            truncated = true;
            return;
        }
        const bool fp = buffer->format == ORPHEUS_FORMAT_F32;
        format = fp ? "f32" : "i32";
        uint64_t n = static_cast<uint64_t>(channels) * buffer->frame_count;
        length = static_cast<size_t>(std::min<uint64_t>(n, kSamples));
        truncated = n != length;
        for (size_t i = 0; i < length; ++i) {
            const auto* p = static_cast<const unsigned char*>(buffer->data) + i * 4;
            if (fp) { float v; std::memcpy(&v, p, sizeof(v)); data[i] = v; }
            else { int32_t v; std::memcpy(&v, p, sizeof(v)); data[i] = v; }
        }
    }

    void observe_slots(const Instance& instance) {
        if (!instance.state) return;
        // 仅记录已注册可读的槽内标量，不调用 getter；设置槽不冒充平滑后的生效值。
        const size_t budget = std::min<size_t>(instance.slots.size(), 128);
        truncated |= budget != instance.slots.size();
        for (size_t i = 0; i < budget; ++i) {
            const SlotEntry& slot = instance.slots[i];
            if (slot.count != 1 || slot.offset > instance.state_size
                || slot.size > instance.state_size - slot.offset
                || !(slot.kind == ORPHEUS_SLOT_PROBE || slot.kind == ORPHEUS_SLOT_STATE
                    || (slot.kind == ORPHEUS_SLOT_SETTING && (slot.flags & (ORPHEUS_SLOT_DIRECT_WRITE | ORPHEUS_SLOT_READBACK)))))
                continue;
            const auto* p = static_cast<const unsigned char*>(instance.state) + slot.offset;
            double number;
            if (slot.type == ORPHEUS_VALUE_FLOAT && slot.size == sizeof(float)) {
                float v; std::memcpy(&v, p, sizeof(v)); number = v;
            } else if (slot.type == ORPHEUS_VALUE_INT && slot.size == sizeof(int32_t)) {
                int32_t v; std::memcpy(&v, p, sizeof(v)); number = v;
            } else if (slot.type == ORPHEUS_VALUE_BOOL && slot.size == 1) {
                number = *p != 0;
            } else continue;
            if (count == kValues) { truncated = true; break; }
            if (!copy_name(values[count].key, slot.key)) { truncated = true; continue; }
            values[count++].number = number;
        }
    }

    DebugEvent unpack() const {
        DebugEvent e;
        e.kind = point.kind; e.node = point.node; e.port = point.port;
        e.seq = seq; e.tick = tick; e.depth = depth; e.watch_generation = generation;
        e.call_id = pos.call; e.parent_call_id = pos.parent;
        e.emit_id = pos.emit; e.parent_emit_id = pos.parent_emit;
        e.frame_index = pos.index; e.epoch = pos.epoch; e.timeline_flags = pos.flags;
        e.frames = pos.frames; e.valid_frames = pos.valid; e.sample_rate = pos.rate;
        e.channels = channels; e.trigger_input = pos.trigger; e.format = format;
        e.raw_rc = raw; e.rc = rc; e.fault_generation = fault_generation;
        e.truncated = truncated;
        e.samples.assign(data, data + length);
        for (double x : e.samples) if (!std::isfinite(x)) ++e.non_finite;
        for (size_t i = 0; i < count; ++i) {
            e.values[values[i].key] = values[i].number;
            if (!std::isfinite(values[i].number)) ++e.non_finite;
        }
        return e;
    }
};

nlohmann::json encode(const DebugEvent& e) {
    return {
        {"kind",e.kind}, {"node",e.node}, {"port",e.port}, {"seq",e.seq}, {"tick",e.tick},
        {"call_id",e.call_id}, {"parent_call_id",e.parent_call_id}, {"emit_id",e.emit_id},
        {"parent_emit_id",e.parent_emit_id}, {"depth",e.depth}, {"trigger_input",e.trigger_input},
        {"frame_index",e.frame_index}, {"epoch",e.epoch}, {"timeline_flags",e.timeline_flags},
        {"frames",e.frames}, {"valid_frames",e.valid_frames}, {"channels",e.channels},
        {"format",e.format}, {"sample_rate",e.sample_rate}, {"values",e.values},
        {"value_source","registered_storage"},
        {"samples",e.samples}, {"truncated",e.truncated}, {"non_finite",e.non_finite},
        {"raw_rc",e.raw_rc}, {"rc",e.rc}, {"fault_generation",e.fault_generation},
        {"watch_generation",e.watch_generation}
    };
}

enum class Move { Run, Pause, Into, Over, Out, Delivery, Tick };
} // namespace

struct DebugExecution::Impl {
    // 运行中的同步只发生在专用图工作线程与本机控制线程之间。
    mutable std::mutex mutex;
    std::condition_variable wake;
    bool paused = false, draining = false;
    void (*notify)(void*) = nullptr;
    void* user = nullptr;
    uint64_t pause_id = 0, sequence = 0, generation = 0, pending_generation = 0;
    Selector breakpoint, watch, pending;
    char reason[64]{};
    Move move = Move::Run;
    Position origin;
    Record current, ring[kHistory];
    mutable std::mutex history;
    uint64_t stored = 0;
    // 以下栈仅由单个图线程使用。栈临时项不含借用指针。
    uint64_t tick = 0, calls = 0, emissions = 0;
    size_t depth = 0;
    Position root, stack[kDepth];
    bool overflow = false;

    Record& last() { return current; }

    void wait(Lock& lock, const char* why) {
        if (draining) return;
        if (notify) notify(user);
        std::strncpy(reason, why, sizeof(reason) - 1);
        reason[sizeof(reason) - 1] = 0;
        paused = true;
        ++pause_id;
        move = Move::Run;
        wake.wait(lock, [&] { return !paused || draining; });
    }

    const char* stop_reason(const Record& r) const {
        const auto is = [&](const char* kind) { return !std::strcmp(r.point.kind, kind); };
        if (overflow && is("TICK_END")) return "DEPTH_LIMIT";
        if (move == Move::Pause) return "Pause";
        if (*breakpoint.kind && breakpoint.matches(r.point.node, r.point.port)
                && (is(breakpoint.kind) || (!std::strcmp(breakpoint.kind,"FAULT")
                    && (is("RETURN") || is("ENTRY_REJECTED")) && r.rc)))
            return "Breakpoint";
        switch (move) {
        case Move::Into:
            if ((is("ENTER") && r.pos.parent == origin.call)
                || (is("RETURN") && r.pos.call == origin.call)) return "StepInto";
            break;
        case Move::Over:
            if (is("RETURN") && r.pos.call == origin.call) return "StepOver";
            break;
        case Move::Out:
            if (is("RESUME") && r.pos.call == origin.parent && r.pos.emit == origin.parent_emit)
                return "StepOut";
            break;
        case Move::Delivery:
            if (is("PUBLISH")) return "StepDelivery";
            break;
        case Move::Tick:
            if (is("TICK_END")) return "StepTick";
            break;
        default: return nullptr;
        }
        return is("TICK_END") ? "TICK_BOUNDARY" : nullptr;
    }

    void record(const char* kind, const Position& pos, const Instance* inst = nullptr,
                const std::string* port = nullptr, const OrpheusBuffer* buffer = nullptr,
                int raw = 0, int rc = 0) {
        Lock lock(mutex);
        if (draining) return;
        if (!std::strcmp(kind, "TICK_BEGIN")) {
            watch = pending;
            generation = pending_generation;
        }
        Record& r = current;
        r = Record{};
        r.seq = ++sequence; r.tick = tick; r.generation = generation;
        r.depth = static_cast<uint32_t>(depth); r.pos = pos;
        std::memcpy(r.point.kind, kind, std::strlen(kind) + 1);
        r.raw = raw; r.rc = rc;
        if (inst) {
            if (!copy_name(r.point.node, inst->node_id)) r.truncated = true;
            if (port && !copy_name(r.point.port, *port)) r.truncated = true;
            if (inst->fault) r.fault_generation = orpheus_fault_load(&inst->fault->words[5]);
            if (watch.matches(r.point.node, r.point.port)) {
                r.observe_buffer(buffer);
                r.observe_slots(*inst);
            }
        }
        // 正常推进时不等待历史读取者；丢记录不丢断点和当前停点。
        {
            Lock append(history, std::try_to_lock);
            if (append.owns_lock()) ring[stored++ % kHistory] = r;
        }
        if (const char* why = stop_reason(r)) wait(lock, why);
    }
};

DebugExecution::DebugExecution() : impl_(new Impl) {}
DebugExecution::~DebugExecution() = default;

void DebugExecution::set_pause_callback(void (*callback)(void*), void* user) {
    Lock lock(impl_->mutex);
    impl_->notify = callback;
    impl_->user = user;
}

bool DebugExecution::set_breakpoint(const std::string& node, const std::string& kind,
                                    const std::string& port) {
    if (!kind.empty() && kind != "ENTER" && kind != "PUBLISH" && kind != "RETURN"
        && kind != "RESUME" && kind != "TICK_BEGIN" && kind != "TICK_END" && kind != "FAULT")
        return false;
    Selector next;
    if (!copy_name(next.kind, kind) || !copy_name(next.node, node) || !copy_name(next.port, port))
        return false;
    Lock lock(impl_->mutex);
    impl_->breakpoint = next;
    return true;
}

bool DebugExecution::set_watch(const std::string& node, const std::string& port) {
    Selector next;
    if (!copy_name(next.node, node) || !copy_name(next.port, port)) return false;
    Lock lock(impl_->mutex);
    impl_->pending = next;
    ++impl_->pending_generation;
    return true;
}

bool DebugExecution::command(const std::string& action, uint64_t expected_pause_id) {
    auto& d = *impl_;
    Lock lock(d.mutex);
    if (d.draining || (expected_pause_id && expected_pause_id != d.pause_id)) return false;
    if (action == "Pause") {
        if (d.paused) return false;
        d.move = Move::Pause;
        return true;
    }
    if (!d.paused) return false;
    const Record& r = d.last();
    const auto is = [&](const char* kind) { return !std::strcmp(r.point.kind, kind); };
    const bool active = is("ENTER") || is("PUBLISH") || is("RESUME");
    if (action == "StepTick") d.move = Move::Tick;
    else if (action == "Continue") d.move = Move::Run;
    else if (action == "StepDelivery" && d.sequence && !is("TICK_END")) d.move = Move::Delivery;
    else if (action == "StepInto" && (active || is("TICK_BEGIN"))) d.move = Move::Into;
    else if (action == "StepOver" && active) d.move = Move::Over;
    else if (action == "StepOut" && r.pos.parent && r.pos.parent_emit) d.move = Move::Out;
    else return false;
    d.origin = r.pos;
    d.reason[0] = 0;
    d.paused = false;
    d.wake.notify_all();
    return true;
}

bool DebugExecution::hold_input(const std::string& reason) {
    auto& d = *impl_;
    Lock lock(d.mutex);
    d.wait(lock, reason.c_str());
    return !d.draining;
}

void DebugExecution::drain() {
    auto& d = *impl_;
    Lock lock(d.mutex);
    d.draining = true;
    d.paused = false;
    d.wake.notify_all();
}

void DebugExecution::reset() {
    auto& d = *impl_;
    Lock lock(d.mutex);
    d.paused = d.draining = d.overflow = false;
    d.sequence = d.tick = d.calls = d.emissions = d.depth = 0;
    d.reason[0] = 0;
    d.move = Move::Run;
    d.current = Record{};
    d.stored = 0;
}

DebugStatus DebugExecution::status(uint64_t since, size_t limit) const {
    auto& d = *impl_;
    DebugStatus status;
    limit = std::min(limit, kHistory);
    // 限定临界区只复制固定大小记录；格式化和任何传输均在锁外。
    std::vector<Record> records(limit + 1);
    size_t count = 0;
    uint64_t stored = 0;
    {
        Lock lock(d.mutex);
        status.paused = d.paused;
        status.draining = d.draining;
        status.pause_id = d.pause_id;
        status.seq = d.sequence;
        status.watch_generation = d.generation;
        status.reason = d.reason;
        stored = d.stored;
        status.dropped = d.sequence - std::min<uint64_t>(stored, kHistory);
        records[0] = d.last();
    }
    if (limit) {
        Lock read(d.history);
        const uint64_t retained = std::min<uint64_t>(stored, kHistory);
        uint64_t i = stored - (since ? retained : std::min<uint64_t>(limit, retained));
        for (; i < stored && count < limit; ++i) {
            const Record& r = d.ring[i % kHistory];
            if (r.seq > since && r.seq <= status.seq) records[++count] = r;
        }
    }
    status.current = records[0].unpack();
    status.events.reserve(count);
    for (size_t i = 1; i <= count; ++i) status.events.push_back(records[i].unpack());
    return status;
}

std::string DebugExecution::status_json(uint64_t since, size_t limit) const {
    DebugStatus s = status(since, limit);
    nlohmann::json events = nlohmann::json::array();
    for (const auto& e : s.events) events.push_back(encode(e));
    return nlohmann::json({
        {"paused",s.paused}, {"draining",s.draining}, {"reason",s.reason},
        {"seq",s.seq}, {"pause_id",s.pause_id}, {"dropped",s.dropped},
        {"watch_generation",s.watch_generation}, {"current",encode(s.current)},
        {"events",events}
    }).dump();
}

void DebugExecution::tick_begin(uint64_t tick, uint64_t index, uint64_t epoch,
                                 uint32_t flags, uint32_t frames, double rate) {
    auto& d = *impl_;
    d.root = Position{};
    d.root.index = index; d.root.epoch = epoch; d.root.flags = flags;
    d.root.frames = d.root.valid = frames; d.root.rate = rate;
    d.tick = tick; d.depth = 0; d.overflow = false;
    d.record("TICK_BEGIN", d.root);
}

void DebugExecution::tick_end(int rc) {
    auto& d = *impl_;
    d.record("TICK_END", d.root, nullptr, nullptr, nullptr, rc, rc);
}

void DebugExecution::begin_call() {
    auto& d = *impl_;
    const size_t depth = d.depth++;
    if (depth >= kDepth) { d.overflow = true; return; }
    auto& pending = d.stack[depth];
    pending = Position{};
    pending.call = ++d.calls;
    if (depth) {
        pending.parent = d.stack[depth - 1].call;
        pending.parent_emit = d.stack[depth - 1].emit;
    }
}

void DebugExecution::enter(const Instance& inst, const NodeConfig& cfg,
                           const OrpheusProcessContext& ctx) {
    auto& d = *impl_;
    if (!d.depth || d.depth > kDepth) return;
    auto& frame = d.stack[d.depth - 1];
    frame.entered = true;
    frame.index = ctx.frame_index; frame.epoch = ctx.epoch;
    frame.frames = ctx.frame_count; frame.valid = ctx.valid_frames;
    frame.flags = ctx.timeline_flags; frame.trigger = ctx.trigger_input;
    frame.rate = ctx.sample_rate;
    // 只报告这次真正交付的端口；旧式单输入可从绑定槽读取，绝不猜多输入触发源。
    const std::string* port = nullptr;
    const OrpheusBuffer* input = nullptr;
    if (ctx.delivery && ctx.trigger_input < cfg.input_ports.size()) {
        port = &cfg.input_ports[ctx.trigger_input];
        input = ctx.delivery->buffer;
    } else if (!ctx.delivery && ctx.input_count == 1 && cfg.input_ports.size() == 1) {
        port = &cfg.input_ports[0];
        input = ctx.inputs[0];
    }
    d.record("ENTER", frame, &inst, port, input);
}

void DebugExecution::publish(const Instance& inst, const NodeConfig& cfg,
                             uint32_t port, const OrpheusDelivery* delivery) {
    auto& d = *impl_;
    if (!d.depth || d.depth > kDepth) return;
    auto& frame = d.stack[d.depth - 1];
    frame.emit = ++d.emissions;
    Position pub = frame;
    const std::string* name = nullptr;
    if (delivery) {
        pub.index = delivery->frame_index; pub.epoch = delivery->epoch;
        pub.flags = delivery->timeline_flags;
        pub.valid = delivery->buffer ? delivery->buffer->frame_count : 0;
        for (const auto& entry : cfg.output_drive_ports)
            if (entry.second == port) { name = &entry.first; break; }
    }
    d.record("PUBLISH", pub, &inst, name, delivery ? delivery->buffer : nullptr);
}

void DebugExecution::resume(const Instance& inst, int rc) {
    auto& d = *impl_;
    if (!d.depth || d.depth > kDepth) return;
    auto& frame = d.stack[d.depth - 1];
    // 没有成功发布时 emit_id 为零，不把故障抑制误当新数据。
    d.record("RESUME", frame, &inst, nullptr, nullptr, rc, rc);
    frame.emit = 0;
}

void DebugExecution::finish(const Instance& inst, int raw, int rc) {
    auto& d = *impl_;
    if (!d.depth) return;
    if (d.depth <= kDepth) {
        const auto& frame = d.stack[d.depth - 1];
        d.record(frame.entered ? "RETURN" : "ENTRY_REJECTED",
                 frame, &inst, nullptr, nullptr, raw, rc);
    }
    --d.depth;
}

} // namespace orpheus
