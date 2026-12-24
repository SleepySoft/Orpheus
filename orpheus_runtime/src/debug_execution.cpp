#include "orpheus_runtime/debug_execution.h"
#include "orpheus_runtime/runtime.h"
#include "json.hpp"

#include <algorithm>
#include <cmath>
#include <condition_variable>
#include <cstring>
#include <mutex>
#include <stdexcept>

namespace orpheus {
namespace {

using Lock = std::unique_lock<std::mutex>;
constexpr size_t kHistory = 256, kSamples = 128, kValues = 16, kDepth = 256, kPorts = 8;
constexpr size_t kTickSamples = 4096, kTickValues = 512;
constexpr size_t kViews = 64, kViewSamples = 32768, kSegmentSamples = 8 * kViewSamples;
constexpr size_t kRecordingTracks = 32, kRecordingSamples = 2 * 1024 * 1024, kRecordingBlocks = 32768;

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
    bool entered = false, published_audio = false;
    const char* driver = "unavailable";
    char driver_port[128]{};
    uint64_t published = 0;
    uint64_t publish_seq = 0, snapshot_id = 0;
    uint64_t parent_publish_seq = 0, parent_snapshot_id = 0;
};

bool audio_publication(const NodeConfig* config, const std::string* port, const OrpheusBuffer* buffer) {
    return config && port && buffer && buffer->frame_count &&
        std::find(config->audio_output_ports.begin(), config->audio_output_ports.end(), *port) !=
            config->audio_output_ports.end();
}

const char* signal_kind(const NodeConfig* cfg, const std::string* port, bool no_payload) {
    if (cfg && port) {
        const auto type = cfg->port_types.find(*port);
        if (type != cfg->port_types.end()) {
            if (type->second == "audio") return "audio";
            if (type->second == "bulk") return "data";
            if (type->second == "trigger") return "trigger";
        }
        if (std::find(cfg->audio_output_ports.begin(), cfg->audio_output_ports.end(), *port) !=
                cfg->audio_output_ports.end()) return "audio";
    }
    return no_payload ? "trigger" : "unknown";
}

bool audio_sink(const NodeConfig& config) {
    return std::find(config.input_is_audio.begin(), config.input_is_audio.end(), true) != config.input_is_audio.end()
        && (config.audio_output_ports.empty() ||
            std::any_of(config.host_ports.begin(), config.host_ports.end(),
                        [](const HostPortConfig& hp) { return hp.access == "read"; }));
}

// 保留的是一次调用在确定边界的自有前缀。未触发的绑定可能来自旧拍，不替它补时间戳。
struct Clip {
    char port[128]{};
    const char *source = "unbound", *status = "unbound", *format = "";
    uint32_t channels = 0, valid = 0;
    size_t start = 0, length = 0;
    uint64_t snapshot_id = 0;
    const char* snapshot_status = "not_recorded";
    const char* signal_kind = "unknown";
    bool truncated = false, timed = false;
};

// 仅独立调试线程写。原始字节与事件预览分开限额，到控制线程查询时才解包。
struct SavedBlock {
    Selector point;
    uint64_t id = 0, seq = 0;
    uint32_t channels = 0, frames = 0;
    bool floating = false, pinned = false;
    const char* signal_kind = "unknown";
    unsigned char bytes[kViewSamples * 4];
};

struct Archive {
    std::unique_ptr<SavedBlock[]> blocks{new SavedBlock[kViews]};
    uint64_t serial = 0;
    size_t cursor = 0, left = kSegmentSamples;

    void clear() {
        // 同一个调试器 reset 不能复用旧 ID；换宿主由外层再校验 run_id。
        for (size_t i = 0; i < kViews; ++i) {
            blocks[i].id = 0;
            blocks[i].pinned = false;
        }
        cursor = 0;
        left = kSegmentSamples;
    }

    SavedBlock* lookup(uint64_t id) const {
        if (id) for (size_t i = 0; i < kViews; ++i)
            if (blocks[i].id == id) return &blocks[i];
        return nullptr;
    }

    void save(Clip& clip, const Selector& point, uint64_t seq, const OrpheusBuffer& src, bool pin) {
        const uint64_t n = uint64_t(src.channels) * src.frame_count;
        clip.snapshot_status = "budget";
        if (n > kViewSamples || n > left) return;
        for (size_t attempt = 0; attempt < kViews; ++attempt) {
            SavedBlock& b = blocks[cursor++ % kViews];
            // 正在向下游发布的原始块保留至对应 emit 退栈，兄弟分支不会挤掉它。
            if (b.pinned) continue;
            b.point = point;
            std::memcpy(b.point.port, clip.port, sizeof(clip.port));
            b.pinned = pin;
            b.seq = seq;
            b.channels = src.channels;
            b.frames = src.frame_count;
            b.floating = src.format == ORPHEUS_FORMAT_F32;
            b.signal_kind = clip.signal_kind;
            if (n) std::memcpy(b.bytes, src.data, size_t(n) * 4);
            left -= size_t(n);
            clip.snapshot_id = b.id = ++serial;
            clip.snapshot_status = "saved";
            return;
        }
    }
};

struct RecordingBlock {
    uint64_t frame, epoch, seq, tick;
    uint32_t channels, frames, flags;
    double rate;
    size_t track, offset;
};

struct Recording {
    uint64_t id = 1;
    std::vector<Selector> tracks;
    std::vector<RecordingBlock> blocks;
    std::vector<float> samples;
    const char* ended = "";

    void capture(const Selector& point, const Position& pos, uint64_t seq, uint64_t tick,
                 const OrpheusBuffer& audio) {
        if (*ended || !audio.frame_count) return;
        const auto track = std::find_if(tracks.begin(), tracks.end(), [&](const Selector& target) {
            return target.matches(point.node, point.port);
        });
        if (track == tracks.end()) return;
        const uint64_t count = uint64_t(audio.channels) * audio.frame_count;
        if (audio.format != ORPHEUS_FORMAT_F32 || !audio.interleaved || !audio.data || !audio.channels
            || audio.frame_count > audio.frame_capacity || count > kViewSamples
            || !std::isfinite(pos.rate) || pos.rate <= 0) {
            ended = "发布块格式或时间无效，录制已结束";
            return;
        }
        if (count > kRecordingSamples - samples.size() || blocks.size() == kRecordingBlocks) {
            ended = "达到录制容量，已保留此前的完整块";
            return;
        }
        const size_t offset = samples.size();
        samples.resize(offset + size_t(count));
        std::memcpy(samples.data() + offset, audio.data, size_t(count) * sizeof(float));
        blocks.push_back({pos.index, pos.epoch, seq, tick, audio.channels, audio.frame_count, pos.flags, pos.rate,
                          size_t(track - tracks.begin()), offset});
    }
};

struct Budget {
    size_t samples = kTickSamples, values = kTickValues;
};

bool readable(const Instance& inst, const NodeConfig& cfg, const SlotEntry& slot) {
    if (!inst.state || !slot.count || !slot.size || !(slot.flags & ORPHEUS_SLOT_READBACK) ||
        slot.offset > inst.state_size || slot.count > (inst.state_size - slot.offset) / slot.size)
        return false;
    const auto access = cfg.resource_access.find(slot.key);
    return access == cfg.resource_access.end() || access->second != "write";
}

// 只读已提交到活动区且 ready 的已声明宿主载荷。不触碰影子区，不调用会消费 valid 的 read_audio。
bool host_buffer(const Instance& inst, const NodeConfig& cfg, const HostPortConfig& hp,
                 uint32_t frames, OrpheusBuffer& out) {
    if (hp.frames != frames || !hp.channels || hp.sample_format != "f32") return false;
    const auto ready = inst.slot_index.find(hp.status), samples = inst.slot_index.find(hp.slot);
    if (ready == inst.slot_index.end() || samples == inst.slot_index.end()) return false;
    const SlotEntry& flag = inst.slots[ready->second];
    const SlotEntry& payload = inst.slots[samples->second];
    if (!readable(inst, cfg, flag) || flag.kind != ORPHEUS_SLOT_SETTING ||
        flag.type != ORPHEUS_VALUE_BOOL || flag.count != 1 || flag.size != 1 ||
        !readable(inst, cfg, payload) || payload.kind != ORPHEUS_SLOT_BULK ||
        payload.type != ORPHEUS_VALUE_FLOAT || payload.size != sizeof(float) ||
        payload.count != uint64_t(frames) * hp.channels) return false;
    auto* base = static_cast<unsigned char*>(inst.state);
    if (!base[flag.offset]) return false;
    out.data = base + payload.offset;
    out.frame_capacity = out.frame_count = frames;
    out.channels = hp.channels;
    out.interleaved = true;
    out.format = ORPHEUS_FORMAT_F32;
    return true;
}

struct Record {
    Position pos;
    Selector point;
    uint64_t seq = 0, tick = 0, generation = 0;
    uint32_t depth = 0, fault_generation = 0;
    int raw = 0, rc = 0;
    bool truncated = false, watched = false, output = false, slot_limit = false;
    size_t used = 0, count = 0, ports = 0;
    double data[kSamples]{};
    Clip clips[kPorts];
    struct Value { char key[96]; double number; bool setting; } values[kValues]{};

    void capture(Clip& c, const OrpheusBuffer& buffer, Budget& budget, bool selected,
                 Archive* archive) {
        if (!selected) c.status = "not_watched";
        if (!selected && !archive) return;
        c.channels = buffer.channels;
        c.valid = buffer.frame_count;
        if (!buffer.interleaved || !c.channels || c.valid > buffer.frame_capacity ||
            (c.valid && !buffer.data) ||
            (buffer.format != ORPHEUS_FORMAT_F32 && buffer.format != ORPHEUS_FORMAT_I32)) {
            c.snapshot_status = c.status = c.format = "unsupported";
            c.truncated = truncated = true;
            return;
        }
        const bool fp = buffer.format == ORPHEUS_FORMAT_F32;
        c.format = fp ? "f32" : "i32";
        if (!c.valid) c.snapshot_status = "empty";
        else if (archive) archive->save(c, point, seq, buffer, output);
        if (!selected) return;
        const uint64_t n = uint64_t(c.channels) * c.valid;
        c.start = used;
        c.length = size_t(std::min<uint64_t>(n, std::min(kSamples - used, budget.samples)));
        c.status = n && !c.length ? "budget" : "captured";
        c.truncated = n != c.length;
        truncated |= c.truncated;
        budget.samples -= c.length;
        for (size_t i = 0; i < c.length; ++i) {
            const auto* p = static_cast<const unsigned char*>(buffer.data) + i * 4;
            if (fp) { float v; std::memcpy(&v, p, sizeof(v)); data[used++] = v; }
            else { int32_t v; std::memcpy(&v, p, sizeof(v)); data[used++] = v; }
        }
    }

    void inputs(const Instance& inst, const NodeConfig& cfg, const OrpheusProcessContext& ctx,
                const Selector& watch, Budget& budget, Archive* archive, bool skip_audio) {
        const size_t n = std::min<size_t>(cfg.input_ports.size(), ctx.input_count);
        const bool delivered = ctx.delivery && ctx.trigger_input < n;
        truncated |= n != cfg.input_ports.size();
        for (size_t i = 0; i < n; ++i) {
            // 真实触发口总是优先，即使它的声明序号大于快照端口上限。
            const size_t index = !delivered ? i : !i ? ctx.trigger_input : i <= ctx.trigger_input ? i - 1 : i;
            const bool driver = delivered && i == 0;
            const auto* buffer = driver ? ctx.delivery->buffer : ctx.inputs ? ctx.inputs[index] : nullptr;
            const auto* kind = signal_kind(&cfg, &cfg.input_ports[index], driver && !buffer);
            const bool audio = !std::strcmp(kind, "audio") ||
                (index < cfg.input_is_audio.size() && cfg.input_is_audio[index]);
            if (skip_audio && audio) continue;
            if (ports == kPorts) { truncated = true; break; }
            Clip& c = clips[ports++];
            c.signal_kind = audio ? "audio" : kind;
            if (!copy_name(c.port, cfg.input_ports[index])) {
                c.status = "unavailable"; c.truncated = truncated = true; continue;
            }
            const bool selected = watch.matches(point.node, c.port);
            watched |= selected;
            c.source = driver ? (buffer ? "delivery" : "trigger") : buffer ? "bound" : "unbound";
            c.timed = driver;
            OrpheusBuffer host{};
            if (!driver && !buffer &&
                (cfg.component == "orpheus.builtin.host_audio" || cfg.component == "orpheus.builtin.host_tone") &&
                cfg.host_ports.size() == 1) {
                const HostPortConfig& hp = cfg.host_ports.front();
                if (hp.port == c.port && !hp.connected && hp.access == "write") {
                    c.source = "host";
                    c.status = "unavailable";
                    if ((selected || archive) && host_buffer(inst, cfg, hp, ctx.frame_count, host)) {
                        buffer = &host;
                        c.timed = true;
                    }
                }
            }
            // 未触发的绑定可供当前预览，但不把旧块当成这次接收保存。
            // A bound bulk buffer has no independent delivery timestamp, but it
            // is still the actual value at component entry. Preserve it for an
            // explicitly watched component within the standard snapshot budget.
            const bool watched_data = selected && !std::strcmp(c.signal_kind, "data");
            if (buffer) capture(c, *buffer, budget, selected, c.timed || watched_data ? archive : nullptr);
            else {
                if (driver) c.snapshot_status = c.status = "no_payload";
                if (!selected) c.status = "not_watched";
            }
        }
    }

    void publish(const OrpheusBuffer* buffer, Budget& budget, Archive* archive, const char* kind) {
        output = true;
        Clip& c = clips[ports++];
        std::memcpy(c.port, point.port, sizeof(c.port));
        c.timed = true;
        c.signal_kind = kind;
        c.source = buffer ? "delivery" : "trigger";
        if (buffer) capture(c, *buffer, budget, watched, archive);
        else {
            c.snapshot_status = "no_payload";
            c.status = watched ? "no_payload" : "not_watched";
        }
    }

    void observe_slots(const Instance& inst, const NodeConfig& cfg, Budget& budget) {
        // 不调用组件 getter，不猜地址。设置槽读回不等于算法中经过平滑的当前值。
        const size_t scan = std::min<size_t>(inst.slots.size(), 128);
        slot_limit = scan != inst.slots.size();
        for (size_t i = 0; i < scan; ++i) {
            const SlotEntry& slot = inst.slots[i];
            if (slot.count != 1 || !readable(inst, cfg, slot) ||
                (slot.kind != ORPHEUS_SLOT_PROBE && slot.kind != ORPHEUS_SLOT_STATE &&
                 slot.kind != ORPHEUS_SLOT_SETTING)) continue;
            if (count == kValues || !budget.values) { slot_limit = true; break; }
            const auto* p = static_cast<const unsigned char*>(inst.state) + slot.offset;
            double number;
            if (slot.type == ORPHEUS_VALUE_FLOAT && slot.size == sizeof(float)) {
                float v; std::memcpy(&v, p, sizeof(v)); number = v;
            } else if (slot.type == ORPHEUS_VALUE_INT && slot.size == sizeof(int32_t)) {
                int32_t v; std::memcpy(&v, p, sizeof(v)); number = v;
            } else if (slot.type == ORPHEUS_VALUE_BOOL && slot.size == 1) {
                number = *p != 0;
            } else continue;
            if (!copy_name(values[count].key, slot.key)) { slot_limit = true; continue; }
            values[count].setting = slot.kind == ORPHEUS_SLOT_SETTING;
            values[count++].number = number;
            --budget.values;
        }
        truncated |= slot_limit;
    }

    DebugEvent unpack() const {
        DebugEvent e;
        e.kind = point.kind; e.node = point.node; e.port = point.port;
        e.seq = seq; e.tick = tick; e.depth = depth; e.watch_generation = generation;
        e.call_id = pos.call; e.parent_call_id = pos.parent;
        e.emit_id = pos.emit; e.parent_emit_id = pos.parent_emit;
        e.parent_publish_seq = pos.parent_publish_seq; e.parent_snapshot_id = pos.parent_snapshot_id;
        e.frame_index = pos.index; e.epoch = pos.epoch; e.timeline_flags = pos.flags;
        e.frames = pos.frames; e.valid_frames = pos.valid; e.sample_rate = pos.rate;
        e.trigger_input = pos.trigger;
        e.raw_rc = raw; e.rc = rc; e.fault_generation = fault_generation;
        e.truncated = truncated;
        auto& ins = e.inspection;
        ins.driver_kind = pos.driver;
        ins.driver_port = pos.driver_port;
        ins.published_count = pos.published;
        ins.watched = watched;
        for (size_t i = 0; i < ports; ++i) {
            const Clip& c = clips[i];
            DebugPort p;
            p.port = c.port; p.source = c.source; p.status = c.status; p.format = c.format; p.signal_kind = c.signal_kind;
            p.valid_frames = c.valid; p.channels = c.channels;
            p.timed = c.timed; p.truncated = c.truncated;
            p.snapshot_id = c.snapshot_id; p.snapshot_status = c.snapshot_status;
            p.samples.assign(data + c.start, data + c.start + c.length);
            for (double x : p.samples) if (!std::isfinite(x)) ++p.non_finite;
            // 旧字段仍只指本次交付的端口。不能把宿主的 PCM 冒充 tick 参数。
            if (!i && e.port == p.port && !e.port.empty() && !p.format.empty()) {
                e.channels = p.channels; e.format = p.format;
                e.valid_frames = p.valid_frames; e.samples = p.samples;
                e.non_finite = p.non_finite;
            }
            (output ? ins.outputs : ins.inputs).push_back(std::move(p));
        }
        for (size_t i = 0; i < count; ++i) {
            const Value& v = values[i];
            (v.setting ? ins.settings : ins.state)[v.key] = v.number;
            e.values[v.key] = v.number;
            if (!std::isfinite(v.number)) ++e.non_finite;
        }
        ins.state_reason = !pos.entered ? "not_applicable" : !watched ? "not_watched" :
            !ins.state.empty() ? "captured" : slot_limit ? "budget" : "no_readable_state";
        return e;
    }
};

nlohmann::json encode_ports(const DebugEvent& e, const std::vector<DebugPort>& ports) {
    using json = nlohmann::json;
    json result = json::array();
    for (const auto& p : ports)
        result.push_back({
            {"port",p.port},{"source",p.source},{"status",p.status},{"format",p.format},{"signal_kind",p.signal_kind},
            {"channels",p.channels},{"stride",p.channels},{"valid_frames",p.valid_frames},
            {"frame_index",p.timed ? json(e.frame_index) : json(nullptr)},
            {"epoch",p.timed ? json(e.epoch) : json(nullptr)},
            {"samples",p.samples},{"truncated",p.truncated},{"non_finite",p.non_finite},
            {"snapshot_id",p.snapshot_id},{"snapshot_status",p.snapshot_status}
        });
    return result;
}

nlohmann::json encode(const DebugEvent& e) {
    const auto& ins = e.inspection;
    return {
        {"inspection", {
            {"driver", {{"kind",ins.driver_kind},{"port",ins.driver_port}}},
            {"watched",ins.watched},{"published_count",ins.published_count},
            {"inputs",encode_ports(e, ins.inputs)},{"outputs",encode_ports(e, ins.outputs)},
            {"state",ins.state},{"settings",ins.settings},{"state_reason",ins.state_reason},
            {"truncated",e.truncated}
        }},
        {"kind",e.kind}, {"node",e.node}, {"port",e.port}, {"seq",e.seq}, {"tick",e.tick},
        {"call_id",e.call_id}, {"parent_call_id",e.parent_call_id}, {"emit_id",e.emit_id},
        {"parent_emit_id",e.parent_emit_id}, {"depth",e.depth}, {"trigger_input",e.trigger_input},
        {"parent_publish_seq",e.parent_publish_seq},{"parent_snapshot_id",e.parent_snapshot_id},
        {"frame_index",e.frame_index}, {"epoch",e.epoch}, {"timeline_flags",e.timeline_flags},
        {"frames",e.frames}, {"valid_frames",e.valid_frames}, {"channels",e.channels},
        {"format",e.format}, {"sample_rate",e.sample_rate}, {"values",e.values},
        {"value_source","registered_storage"},
        {"samples",e.samples}, {"truncated",e.truncated}, {"non_finite",e.non_finite},
        {"raw_rc",e.raw_rc}, {"rc",e.rc}, {"fault_generation",e.fault_generation},
        {"watch_generation",e.watch_generation}
    };
}

enum class Move { Run, Pause, Into, Over, Out, Delivery, Tick, NextCall, NextAudio };
bool has_phase(const std::vector<std::string>& phases, const char* kind) {
    return std::find(phases.begin(), phases.end(), kind) != phases.end();
}

bool valid_phases(const std::vector<std::string>& phases) {
    if (phases.size() > 4) return false;
    for (auto it = phases.begin(); it != phases.end(); ++it) {
        if (*it != "BEFORE_BIND" && *it != "ENTER" && *it != "PUBLISH" && *it != "RETURN") return false;
        if (std::find(phases.begin(), it, *it) != it) return false;
    }
    return true;
}
} // namespace

struct DebugExecution::Impl {
    explicit Impl(bool only) : waveforms_only(only) {}
    const bool waveforms_only;
    // 运行中的同步只发生在专用图工作线程与本机控制线程之间。
    mutable std::mutex mutex;
    std::condition_variable wake;
    bool paused = false, draining = false;
    void (*notify)(void*) = nullptr;
    void* user = nullptr;
    uint64_t pause_id = 0, sequence = 0, generation = 0, pending_generation = 0;
    Selector breakpoint, watch, pending;
    std::vector<std::string> breakpoint_phases, step_phases;
    char reason[64]{};
    Move move = Move::Run;
    Position origin;
    uint64_t origin_tick = 0;
    Record current, ring[kHistory];
    mutable std::mutex history;
    uint64_t stored = 0;
    // 以下栈仅由单个图线程使用。栈临时项不含借用指针。
    uint64_t tick = 0, calls = 0, emissions = 0;
    size_t depth = 0;
    Position root, stack[kDepth];
    bool overflow = false;
    Budget budget;
    Archive archive;
    Recording recording;
    bool holding = false;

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

    const char* stop_reason(const Record& r, const NodeConfig* config,
                            const std::string* port, const OrpheusBuffer* buffer) const {
        const auto is = [&](const char* kind) { return !std::strcmp(r.point.kind, kind); };
        if (overflow && is("TICK_END")) return "DEPTH_LIMIT";
        if (move == Move::Pause) return "Pause";
        if ((!breakpoint_phases.empty() || *breakpoint.kind)
                && breakpoint.matches(r.point.node, is("PUBLISH") ? r.point.port : breakpoint.port)
                && (has_phase(breakpoint_phases, r.point.kind) || is(breakpoint.kind) || (!std::strcmp(breakpoint.kind,"FAULT")
                    && (is("RETURN") || is("ENTRY_REJECTED")) && r.rc)))
            return "Breakpoint";
        switch (move) {
        case Move::NextCall:
            if (is("ENTER")) return "NextCall";
            if (is("ENTRY_REJECTED")) return "ENTRY_REJECTED";
            if ((is("RETURN") || is("RESUME")) && (r.rc || r.raw)) return "FAULT";
            break;
        case Move::NextAudio:
            if (is("ENTRY_REJECTED")) return "ENTRY_REJECTED";
            if ((is("RETURN") || is("RESUME")) && (r.rc || r.raw)) return "FAULT";
            if (is("TICK_END")) {
                if (r.rc || r.raw) return "FAULT";
                // 只允许跨过出发拍的拍末；下一拍即使没有音频结果也不能继续吞块。
                if (r.tick == origin_tick) return nullptr;
            }
            if (!config) break;
            if (!step_phases.empty()) {
                if (has_phase(step_phases, r.point.kind) && (!is("PUBLISH") || (buffer && buffer->frame_count > 0)))
                    return "StepPhase";
                break;
            }
            if (is("PUBLISH") && audio_publication(config, port, buffer)) return "NextAudio";
            if (is("RETURN") && !r.pos.published_audio && audio_sink(*config)) return "AudioSink";
            break;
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
                int raw = 0, int rc = 0, const NodeConfig* config = nullptr,
                const OrpheusProcessContext* entry = nullptr) {
        Lock lock(mutex);
        if (draining) return;
        if (!std::strcmp(kind, "BEFORE_BIND")
            && !(move == Move::NextAudio && has_phase(step_phases, kind))
            && !(inst && breakpoint.matches(inst->node_id.c_str(), breakpoint.port)
                 && (has_phase(breakpoint_phases, kind) || !std::strcmp(breakpoint.kind, kind)))) return;
        if (!std::strcmp(kind, "TICK_BEGIN")) {
            budget = Budget{};
            archive.left = kSegmentSamples;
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
            if (!recording.tracks.empty() && audio_publication(config, port, buffer) && *r.point.node && *r.point.port)
                recording.capture(r.point, pos, r.seq, r.tick, *buffer);
            if (inst->fault) r.fault_generation = orpheus_fault_load(&inst->fault->words[5]);
            r.watched = watch.matches(r.point.node, r.point.port);
            // 默认连续运行不复制全图。单步、已布断点或显式指定节点时才留短历史。
            const bool keep = move != Move::Run || *breakpoint.kind || !breakpoint_phases.empty() ||
                (*watch.node && !std::strcmp(watch.node, r.point.node));
            Archive* target = keep && *r.point.node ? &archive : nullptr;
            if (entry) {
                if (config) r.inputs(*inst, *config, *entry, watch, budget, target, waveforms_only);
            } else if (port) {
                r.publish(buffer, budget, *r.point.port ? target : nullptr, signal_kind(config, port, !buffer));
            }
            if (!waveforms_only && r.watched && pos.entered && config) r.observe_slots(*inst, *config, budget);
        }
        // 正常推进时不等待历史读取者；丢记录不丢断点和当前停点。
        {
            Lock append(history, std::try_to_lock);
            if (append.owns_lock()) ring[stored++ % kHistory] = r;
        }
        if (const char* why = stop_reason(r, config, port, buffer)) wait(lock, why);
    }
};

DebugExecution::DebugExecution(bool waveforms_only) : impl_(new Impl(waveforms_only)) {}
DebugExecution::~DebugExecution() = default;

void DebugExecution::set_pause_callback(void (*callback)(void*), void* user) {
    Lock lock(impl_->mutex);
    impl_->notify = callback;
    impl_->user = user;
}

bool DebugExecution::set_breakpoint(const std::string& node, const std::string& kind,
                                    const std::string& port, const std::vector<std::string>& phases) {
    if (!kind.empty() && kind != "ENTER" && kind != "PUBLISH" && kind != "RETURN"
        && kind != "RESUME" && kind != "TICK_BEGIN" && kind != "TICK_END" && kind != "FAULT" && kind != "BEFORE_BIND")
        return false;
    if (!valid_phases(phases) || (!phases.empty() && (!kind.empty() || node.empty()))
        || (!port.empty() && kind != "PUBLISH" && !has_phase(phases, "PUBLISH")))
        return false;
    Selector next;
    if (!copy_name(next.kind, kind) || !copy_name(next.node, node) || !copy_name(next.port, port))
        return false;
    Lock lock(impl_->mutex);
    impl_->breakpoint = next;
    impl_->breakpoint_phases = phases;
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

bool DebugExecution::command(const std::string& action, uint64_t expected_pause_id,
                             const std::vector<std::string>& phases) {
    auto& d = *impl_;
    Lock lock(d.mutex);
    if (d.draining || (expected_pause_id && expected_pause_id != d.pause_id)
        || (!phases.empty() && (action != "NextAudio" || !valid_phases(phases)))) return false;
    if (action == "Pause") {
        if (d.paused) return false;
        d.move = Move::Pause;
        return true;
    }
    if (!d.paused) return false;
    const Record& r = d.last();
    const auto is = [&](const char* kind) { return !std::strcmp(r.point.kind, kind); };
    const bool active = is("ENTER") || is("PUBLISH") || is("RESUME");
    if (action == "NextCall" && d.sequence && !d.holding && !is("TICK_END")) d.move = Move::NextCall;
    else if (action == "NextAudio" && d.sequence && (!d.holding || !std::strcmp(d.reason, "WAIT_INPUT")))
        d.move = Move::NextAudio;
    else if (action == "StepTick") d.move = Move::Tick;
    else if (action == "Continue") d.move = Move::Run;
    else if (action == "StepDelivery" && d.sequence && !is("TICK_END")) d.move = Move::Delivery;
    else if (action == "StepInto" && (active || is("TICK_BEGIN"))) d.move = Move::Into;
    else if (action == "StepOver" && active) d.move = Move::Over;
    else if (action == "StepOut" && r.pos.parent && r.pos.parent_emit) d.move = Move::Out;
    else return false;
    d.origin = r.pos;
    d.step_phases = phases;
    d.origin_tick = r.tick;
    d.archive.left = kSegmentSamples;
    d.reason[0] = 0;
    d.paused = false;
    d.wake.notify_all();
    return true;
}

bool DebugExecution::hold_input(const std::string& reason) {
    auto& d = *impl_;
    Lock lock(d.mutex);
    d.holding = true;
    d.wait(lock, reason.c_str());
    d.holding = false;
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
    d.archive.clear();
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
        {"inspection_limits", {{"ports",kPorts},{"samples",kSamples},{"scalars",kValues},
            {"samples_per_tick",kTickSamples},{"scalars_per_tick",kTickValues},{"events",kHistory},
            {"next_call",true},{"next_audio",true},{"next_audio_across_ticks",true},{"stop_phases",true},
            {"snapshot_samples",kViewSamples},{"snapshot_slots",kViews},
            {"snapshot_samples_per_segment",kSegmentSamples}}},
        {"paused",s.paused}, {"draining",s.draining}, {"reason",s.reason},
        {"seq",s.seq}, {"pause_id",s.pause_id}, {"dropped",s.dropped},
        {"watch_generation",s.watch_generation}, {"current",encode(s.current)},
        {"events",events}
    }).dump();
}

std::string DebugExecution::snapshot_json(uint64_t id) const {
    using json = nlohmann::json;
    auto& d = *impl_;
    std::unique_ptr<SavedBlock> copy(new SavedBlock);
    {
        Lock lock(d.mutex);
        if (!d.paused || d.draining) throw std::invalid_argument("请先暂停再查看历史快照");
        const auto* b = d.archive.lookup(id);
        if (b) {
            copy->point = b->point;
            copy->seq = b->seq;
            copy->id = b->id;
            copy->frames = b->frames;
            copy->channels = b->channels;
            copy->floating = b->floating;
            copy->signal_kind = b->signal_kind;
            std::memcpy(copy->bytes, b->bytes, size_t(b->frames) * b->channels * 4);
        }
    }
    if (!copy->id) return json({{"status","expired"},{"snapshot_id",id}}).dump();
    json samples = json::array();
    size_t non_finite = 0;
    for (size_t i = 0; i < size_t(copy->frames) * copy->channels; ++i) {
        if (copy->floating) {
            float v;
            std::memcpy(&v, copy->bytes + i * 4, sizeof(v));
            if (!std::isfinite(v)) { ++non_finite; samples.push_back(nullptr); }
            else samples.push_back(v);
        } else {
            int32_t v;
            std::memcpy(&v, copy->bytes + i * 4, sizeof(v));
            samples.push_back(v);
        }
    }
    const auto& p = copy->point;
    return json({{"status","ok"},{"snapshot_id",id},{"seq",copy->seq},{"node",p.node},
                 {"kind",p.kind},{"direction",!std::strcmp(p.kind,"PUBLISH") ? "output" : "input"},
                 {"port",p.port},{"format",copy->floating ? "f32" : "i32"},{"signal_kind",copy->signal_kind},
                 {"channels",copy->channels},{"stride",copy->channels},{"valid_frames",copy->frames},
                 {"non_finite",non_finite},{"samples",std::move(samples)}}).dump();
}

bool DebugExecution::add_recording_track(const std::string& node, const std::string& port) {
    auto& d = *impl_;
    Lock lock(d.mutex);
    auto& rec = d.recording;
    Selector track;
    if (*rec.ended || rec.tracks.size() == kRecordingTracks || node.empty() || port.empty()
        || !copy_name(track.node, node) || !copy_name(track.port, port)
        || std::any_of(rec.tracks.begin(), rec.tracks.end(), [&](const Selector& s) {
            return s.matches(track.node, track.port);
        })) return false;
    if (rec.tracks.empty()) {
        rec.blocks.reserve(kRecordingBlocks);
        rec.samples.reserve(kRecordingSamples);
    }
    rec.tracks.push_back(track);
    return true;
}

void DebugExecution::finish_recording() {
    auto& d = *impl_;
    Lock lock(d.mutex);
    if (!*d.recording.ended) d.recording.ended = "录制已结束";
}

void DebugExecution::clear_recording() {
    auto& d = *impl_;
    Lock lock(d.mutex);
    const auto id = d.recording.id + 1;
    d.recording = Recording{};
    d.recording.id = id;
}

std::string DebugExecution::recording_status_json() const {
    using json = nlohmann::json;
    auto& d = *impl_;
    Lock lock(d.mutex);
    const auto& rec = d.recording;
    json tracks = json::array();
    for (const auto& track : rec.tracks) tracks.push_back({{"node",track.node},{"port",track.port}});
    return json({{"id",rec.id},{"tracks",std::move(tracks)},{"count",rec.blocks.size()},{"ended",rec.ended}}).dump();
}

std::string DebugExecution::recording_page_json(uint64_t id, size_t offset) const {
    using json = nlohmann::json;
    std::vector<RecordingBlock> blocks;
    std::vector<float> samples;
    {
        auto& d = *impl_;
        Lock lock(d.mutex);
        const auto& rec = d.recording;
        if (id != rec.id || offset > rec.blocks.size()) throw std::invalid_argument("录制代次或页位置已变");
        for (size_t i = offset; i < rec.blocks.size() && blocks.size() < 128; ++i) {
            auto b = rec.blocks[i];
            const size_t size = size_t(b.channels) * b.frames;
            if (samples.size() + size > kViewSamples) break;
            const auto first = rec.samples.begin() + b.offset;
            b.offset = samples.size();
            samples.insert(samples.end(), first, first + size);
            blocks.push_back(b);
        }
    }
    json page = json::array();
    for (const auto& b : blocks) {
        json values = json::array();
        const auto end = b.offset + size_t(b.channels) * b.frames;
        for (size_t i = b.offset; i < end; ++i) {
            if (std::isfinite(samples[i])) values.push_back(samples[i]);
            else values.push_back(nullptr);
        }
        page.push_back({{"track",b.track},{"frame",b.frame},{"epoch",b.epoch},{"seq",b.seq},{"tick",b.tick},
            {"channels",b.channels},{"frames",b.frames},{"flags",b.flags},{"rate",b.rate},{"samples",std::move(values)}});
    }
    return json({{"id",id},{"offset",offset},{"blocks",std::move(page)}}).dump();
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
        pending.parent_publish_seq = d.stack[depth - 1].publish_seq;
        pending.parent_snapshot_id = d.stack[depth - 1].snapshot_id;
    }
}

void DebugExecution::enter(const Instance& inst, const NodeConfig& cfg,
                           const OrpheusProcessContext& ctx, bool before_bind) {
    auto& d = *impl_;
    if (!d.depth || d.depth > kDepth) return;
    auto& frame = d.stack[d.depth - 1];
    frame.entered = !before_bind;
    frame.index = ctx.frame_index; frame.epoch = ctx.epoch;
    frame.frames = ctx.frame_count; frame.valid = ctx.valid_frames;
    frame.flags = ctx.timeline_flags; frame.trigger = ctx.trigger_input;
    frame.rate = ctx.sample_rate;
    // 真正的激活口与调用时可见的输入槽分开记录。旧式多输入没有可靠的激活口。
    const std::string* port = nullptr;
    if (ctx.delivery && ctx.trigger_input < cfg.input_ports.size()) {
        port = &cfg.input_ports[ctx.trigger_input];
        frame.driver = ctx.delivery->buffer ? "delivery" : "trigger";
        copy_name(frame.driver_port, *port);
    } else if (!ctx.delivery) {
        frame.driver = frame.parent ? "legacy" : "root";
        if (ctx.input_count == 1 && cfg.input_ports.size() == 1) port = &cfg.input_ports[0];
    }
    d.record(before_bind ? "BEFORE_BIND" : "ENTER", frame, &inst, port, nullptr, 0, 0, &cfg, &ctx);
}

void DebugExecution::publish(const Instance& inst, const NodeConfig& cfg,
                             uint32_t port, const OrpheusDelivery* delivery) {
    auto& d = *impl_;
    if (!d.depth || d.depth > kDepth) return;
    auto& frame = d.stack[d.depth - 1];
    frame.emit = ++d.emissions;
    ++frame.published;
    Position pub = frame;
    const std::string* name = nullptr;
    if (delivery) {
        pub.index = delivery->frame_index; pub.epoch = delivery->epoch;
        pub.flags = delivery->timeline_flags;
        pub.valid = delivery->buffer ? delivery->buffer->frame_count : 0;
        for (const auto& entry : cfg.output_drive_ports)
            if (entry.second == port) { name = &entry.first; break; }
    }
    frame.published_audio |= audio_publication(&cfg, name, delivery ? delivery->buffer : nullptr);
    d.record("PUBLISH", pub, &inst, name, delivery ? delivery->buffer : nullptr, 0, 0, &cfg);
    frame.publish_seq = d.current.seq;
    frame.snapshot_id = name ? d.current.clips[0].snapshot_id : 0;
}

void DebugExecution::resume(const Instance& inst, const NodeConfig& cfg, int rc) {
    auto& d = *impl_;
    if (!d.depth || d.depth > kDepth) return;
    auto& frame = d.stack[d.depth - 1];
    // 没有成功发布时 emit_id 为零，不把故障抑制误当新数据。
    d.record("RESUME", frame, &inst, nullptr, nullptr, rc, rc, &cfg);
    if (auto* b = d.archive.lookup(frame.snapshot_id)) b->pinned = false;
    frame.emit = frame.publish_seq = frame.snapshot_id = 0;
}

void DebugExecution::finish(const Instance& inst, const NodeConfig& cfg, int raw, int rc) {
    auto& d = *impl_;
    if (!d.depth) return;
    if (d.depth <= kDepth) {
        const auto& frame = d.stack[d.depth - 1];
        d.record(frame.entered ? "RETURN" : "ENTRY_REJECTED",
                 frame, &inst, nullptr, nullptr, raw, rc, &cfg);
    }
    --d.depth;
}

} // namespace orpheus
