// 独立调试进程：只有 start 且 source=device 才打开声卡。stdout 仅输出一行一答 JSON。
#include "orpheus_runtime/debug_capture.h"
#include "debug_host_replay.h"
#include "orpheus_runtime/debug_execution.h"
#include "orpheus_runtime/runtime.h"
#include "orpheus_audio_output.h"
#include "json.hpp"

#define MINIAUDIO_IMPLEMENTATION
#include "miniaudio.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <iostream>
#include <memory>
#include <set>
#include <stdexcept>
#include <thread>

namespace {
using namespace orpheus;
using namespace orpheus::debug;
using json = nlohmann::json;
using Clock = std::chrono::steady_clock;

void require(bool condition, const char* error) {
    if (!condition) throw std::invalid_argument(error);
}

uint64_t number(const json& request, const char* key, uint64_t fallback = 0) {
    if (!request.contains(key)) return fallback;
    const auto& n = request.at(key);
    require(n.is_number_unsigned(), "invalid integer");
    return n.get<uint64_t>();
}

std::string setting(const NodeConfig& n, const std::string& key, std::string fallback = "") {
    auto it = n.params.find(key);
    return it == n.params.end() ? fallback : it->second;
}

void verify_mp3_debug_budget(const NodeConfig& cfg, uint32_t rate, uint32_t quantum) {
    // Decode through the same engine and rate as mp3_in, but with small scratch.
    // This caps memory before the ordinary component allocates its decoded file.
    const uint32_t channels = cfg.output_port_channels.at("out");
    require(channels && channels <= 32, "invalid MP3 debug channel count");
    const auto path = setting(cfg, "file_path");
    ma_decoder decoder{};
    const auto settings = ma_decoder_config_init(ma_format_f32, channels, rate);
#ifdef _WIN32
    const int length = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, path.c_str(), -1, nullptr, 0);
    require(length > 0, "invalid MP3 debug source path");
    std::wstring wide(static_cast<size_t>(length), L'\0');
    require(MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, path.c_str(), -1, &wide[0], length) == length,
            "invalid MP3 debug source path");
    const ma_result opened = ma_decoder_init_file_w(wide.c_str(), &settings, &decoder);
#else
    const ma_result opened = ma_decoder_init_file(path.c_str(), &settings, &decoder);
#endif
    require(opened == MA_SUCCESS, "cannot decode MP3 debug source");
    constexpr uint32_t chunk = 1024;
    const uint64_t limit = (64u * 1024 * 1024) / (sizeof(float) * channels);
    std::vector<float> scratch(size_t(chunk) * channels);
    uint64_t total = 0;
    ma_result result = MA_SUCCESS;
    do {
        ma_uint64 got = 0;
        result = ma_decoder_read_pcm_frames(&decoder, scratch.data(), chunk, &got);
        total += got;
        if (!got) break;
    } while (result == MA_SUCCESS && total <= limit);
    ma_decoder_uninit(&decoder);
    require(result == MA_AT_END || result == MA_SUCCESS, "cannot decode MP3 debug PCM");
    require(total <= limit, "MP3 debug decoded input exceeds 64 MiB");
    require(total >= quantum, "MP3 debug requires at least one complete decoded PCM block");
}

void validate_workspace_graph(const Plan& plan, const Format& f, uint64_t duration) {
    // Python authorizes native workspace implementations before launching this
    // mode. These checks limit the Runtime IO surface, not the native DLL code.
    const auto& task = plan.tasks.front();
    const auto& root = plan.entry_nodes.front();
    const auto it = plan.node_configs.find(root);
    require(!task.id.empty() && task.entry_nodes == plan.entry_nodes &&
            task.sample_rate == f.rate && task.schedule_tick == f.quantum &&
            plan.block_size && plan.block_size % f.quantum == 0 &&
            task.block_size == plan.block_size && it != plan.node_configs.end(),
            "workspace-graph requires a consistent single-task schedule");
    const std::string prefix = "orpheus.builtin.";
    static const std::set<std::string> roots = {
        "wav_in", "mp3_in", "task_source", "sweep_gen", "constant_source", "buffer_source"
    };
    const auto source = it->second.component;
    const bool file = source == prefix + "wav_in" || source == prefix + "mp3_in";
    require(source.rfind(prefix, 0) == 0 && roots.count(source.substr(prefix.size())) &&
            (!file || (plan.duration_frames && !setting(it->second, "file_path").empty())) &&
            duration && duration <= uint64_t(f.rate) * 10 && duration % f.quantum == 0,
            "workspace-graph requires an offline entry and full quanta (at most ten seconds)");

    static const std::set<std::string> excluded = {
        "device_in", "device_out", "embed_in", "embed_out", "sport_tdm_in", "sport_tdm_out",
        "access_bridge", "async_bridge", "uart_link", "platform_hook", "sweep_record"
    };
    for (const auto& entry : plan.node_configs) {
        const auto& node = entry.second;
        const auto& id = node.component;
        require(!id.empty() && id.find_first_not_of(
                "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-") == std::string::npos &&
                node.library_path.empty() && node.task == task.id,
                "invalid workspace-graph component, task or library override");
        const std::string builtin = id.compare(0, prefix.size(), prefix) == 0 ? id.substr(prefix.size()) : "";
        require(!excluded.count(builtin) &&
                (!roots.count(builtin) || entry.first == root),
                "workspace-graph disallows external components and extra sources");
        if (builtin == "wav_out")
            require(setting(node, "file_path").empty(), "workspace-graph wav_out must not write a file");
        if (builtin == "host_audio")
            require(setting(node, "mode") == "1", "workspace-graph disallows external host audio input");
        if (builtin == "buffer_source") {
            require(node.host_ports.size() == 1 && setting(node, "ready") == "false",
                    "workspace-graph buffer_source requires one fresh f32 input");
            const auto& port = node.host_ports.front();
            require(!port.connected && port.port == "out" && port.slot == "samples" &&
                    port.status == "ready" && port.access == "write" &&
                    port.sample_format == "f32" && port.frames == f.quantum && port.channels &&
                    uint64_t(port.frames) * port.channels <= 8192,
                    "unsupported workspace-graph buffer_source shape");
        } else if (builtin == "host_tone" || builtin == "host_audio") {
            // The tone uses its internal oscillator; host_audio nodes are sinks.
            // The workspace Session never submits or exports external audio.
            const bool tone = builtin == "host_tone";
            require(node.host_ports.size() <= 1, "unsupported workspace-graph host audio binding");
            for (const auto& port : node.host_ports)
                require(!port.connected && port.port == (tone ? "in" : "out") &&
                        port.slot == "samples" && port.status == (tone ? "ready" : "valid") &&
                        port.access == (tone ? "write" : "read"),
                        "unsupported workspace-graph host audio binding");
        } else {
            require(node.host_ports.empty(), "workspace-graph disallows external host bindings");
        }
    }
    for (const auto& entry : plan.buffers)
        require(!entry.second.task_bridge, "workspace-graph disallows cross-task bridges");
}

struct Config {
    Format format{};
    std::string input, output, injected_buffer, mp3_root;
    const bool waveforms_only, graph_source;
    const uint64_t graph_frames;

    HostReplay replay;

    Config(const Plan& plan, uint32_t seconds, const std::string& mode, bool only)
        : waveforms_only(only), graph_source(mode == "graph" || mode == "workspace-graph"),
          graph_frames(plan.duration_frames ? plan.duration_frames : uint64_t(plan.sample_rate) * 10) {
        const bool host_replay = mode == "host-replay";
        // 只允许已知无外部作用的内置组件。没有挂接任意 DLL、设备名、环回或跨时钟补偿。
        static const std::set<std::string> allowed = {
            "device_in", "device_out", "null_sink", "gain", "mute", "delay", "delay_line",
            "square", "biquad", "biquad_bank", "iir", "iir_bank", "fir", "fir_bank",
            "probe_peak", "probe_rms", "probe_waveform", "limiter", "channel_router",
            "channel_selector", "linear_gain", "soft_clipper", "slot_gain", "audio_sample"
        };
        auto& f = format;
        f.rate = plan.sample_rate;
        f.quantum = plan.schedule_tick;
        const bool workspace = mode == "workspace-graph";
        require(plan.tasks.size() == 1 && plan.entry_nodes.size() == 1 &&
                f.rate >= 8000 && f.rate <= 192000 && f.quantum && f.quantum <= 4096 &&
                (workspace || f.quantum == plan.block_size), "single fixed-rate task required");
        if (workspace) {
            validate_workspace_graph(plan, f, graph_frames);
            const auto& root = plan.entry_nodes.front();
            const auto& cfg = plan.node_configs.at(root);
            if (cfg.component == "orpheus.builtin.buffer_source") {
                injected_buffer = root;
                f.inputs = cfg.host_ports.front().channels;
            }
            if (cfg.component == "orpheus.builtin.mp3_in") {
                verify_mp3_debug_budget(cfg, f.rate, f.quantum);
                mp3_root = root;
            }
            return;
        }
        for (const auto& kv : plan.node_configs) {
            const NodeConfig& n = kv.second;
            const std::string prefix = "orpheus.builtin.";
            const bool host_audio = host_replay &&
                (n.component == prefix + "host_audio" || n.component == prefix + "host_tone");
            const bool clock = host_replay && n.component == prefix + "task_source";
            const bool fifo = host_replay && n.component == prefix + "audio_reblock_fifo";
            const bool sine = graph_source && n.component == prefix + "signal_gen" && kv.first == plan.entry_nodes.front();
            const bool values = graph_source && n.component == prefix + "parameter_source";
            require(n.component.compare(0, prefix.size(), prefix) == 0 && n.library_path.empty() &&
                    (host_audio || (n.host_ports.empty() && (clock || fifo || sine || values || allowed.count(n.component.substr(prefix.size()))))),
                    "unsupported debug component or external binding");
            if (host_replay) {
                require(n.component != prefix + "device_in" && n.component != prefix + "device_out",
                        "宿主回放不能使用设备组件");
                continue;
            }
            require((n.sample_rate == 0 || n.sample_rate == f.rate) &&
                    (!n.frames || n.frames == f.quantum) && n.period <= 1 && n.divisor <= 1,
                    "unsupported component timing");
            if (graph_source) {
                require(n.component != prefix + "device_in" && n.component != prefix + "device_out",
                        "原图正弦调试不使用声卡组件");
                continue;
            }
            const bool source = n.component == prefix + "device_in";
            if (!source && n.component != prefix + "device_out") continue;
            require(setting(n, "device").empty() && setting(n, "source", "microphone") == "microphone",
                    "only default non-loopback device supported");
            std::string& id = source ? input : output;
            require(id.empty(), "multiple inputs or outputs");
            id = kv.first;
            const int channels = std::stoi(setting(n, "channels", "2"));
            require(channels >= 1 && channels <= 32, "invalid channel count");
            (source ? f.inputs : f.outputs) = uint32_t(channels);
        }
        if (graph_source) {
            require(plan.node_configs.at(plan.entry_nodes.front()).component == "orpheus.builtin.signal_gen" &&
                    graph_frames % f.quantum == 0, "原图调试需要正弦源和完整音频块");
            return;
        }
        f.capacity = uint64_t(seconds) * f.rate;
        if (host_replay) {
            replay.configure(plan, f);
            return;
        }
        require(!input.empty() && input == plan.entry_nodes.front(), "device_in must drive task");
        const uint32_t blocks = (f.rate / 100 + f.quantum - 1) / f.quantum;
        f.period = blocks * f.quantum;
        f.depth = 12 * blocks;
        require(f.capacity >= 2u * f.period &&
                f.capacity * f.inputs * sizeof(float) <= 128u * 1024u * 1024u &&
                uint64_t(f.depth) * f.quantum * (f.inputs + f.outputs) * sizeof(float) <= 32u * 1024u * 1024u,
                "capture or queue budget exceeded");
    }
};

const char* encoding(ma_format format) {
    switch (format) {
    case ma_format_u8: return "u8";
    case ma_format_s16: return "s16";
    case ma_format_s24: return "s24";
    case ma_format_s32: return "s32";
    case ma_format_f32: return "f32";
    default: return "unknown";
    }
}

void audio_callback(ma_device* device, void* out, const void* in, ma_uint32 frames) {
    static_cast<Handoff*>(device->pUserData)->callback(
        static_cast<const float*>(in), static_cast<float*>(out), frames);
}

// 每个代次都有独立的设备、队列、录波、时间轴和图。工作线程退出前不能销毁它们。
class Run {
public:
    std::unique_ptr<Handoff> handoff;
    DebugExecution debug;
    std::atomic<uint64_t> next{0}, ticks{0}, last_duration_ns{0}, max_duration_ns{0};
    std::atomic<int> result{0};
    std::atomic<bool> faulted{false}, terminal{false};
    // 高 31 位是完整读回拍数，下一位标记已接纳但尚未读回的拍，低 32 位是已完成摘要。
    std::atomic<uint64_t> replay_summary{2166136261u};
    uint64_t graph_window_frames() const { return graph_frames_; }
    uint64_t mp3_total_frames() const { return mp3_total_frames_; }
    bool started = false;
    const char* capture_format = "not_opened";
    const char* playback_format = "not_opened";

    Run(const Plan& plan, const Config& config, const std::string& components)
        : handoff(config.graph_source ? nullptr : new Handoff(config.format)),
          debug(config.waveforms_only), replay_(config.replay), format_(config.format), graph_frames_(config.graph_frames),
          injected_buffer_(config.injected_buffer),
          staging_(size_t(config.format.quantum) * config.format.inputs),
          out_(size_t(config.format.quantum) * config.format.outputs) {
        require(graph_.load_plan(plan, components) == ORPHEUS_OK, "debug graph load failed");
        if (!config.mp3_root.empty()) {
            OrpheusValue frames{};
            require(graph_.get_parameter(config.mp3_root, "total_frames", &frames) == ORPHEUS_OK &&
                    frames.type == ORPHEUS_VALUE_INT && frames.value.i32 >= 0 &&
                    uint64_t(frames.value.i32) >= format_.quantum,
                    "MP3 debug requires at least one complete decoded PCM block");
            mp3_total_frames_ = uint64_t(frames.value.i32);
            graph_frames_ = std::min(graph_frames_,
                mp3_total_frames_ / format_.quantum * format_.quantum);
        }
        if (!replay_.task.empty()) {
            replay_.generate(*handoff);
            out_.resize(size_t(32) * format_.quantum);
        } else if (handoff) {
            input_ = graph_.get_output_buffer(config.input, "out");
            require(input_ && input_->data && input_->channels == format_.inputs &&
                    input_->frame_capacity >= format_.quantum, "invalid device input buffer");
        }
        if (!config.output.empty()) {
            output_ = graph_.device_output_buffer(config.output);
            output_status_ = graph_.output_status(config.output);
            require(output_ && output_->data && output_status_ && output_->channels == format_.outputs &&
                    output_->frame_capacity >= format_.quantum, "invalid device output buffer");
        }
        if (handoff) debug.set_pause_callback(on_pause, this);
        graph_.set_inspector(&debug);
    }

    ~Run() { stop(); }

    bool set_graph_parameter(const GraphParameterConfig& slot, double value) {
        return graph_.set_graph_parameter(slot.node, slot.port, value);
    }

    const Runtime::GraphParameterValue* graph_parameter(const GraphParameterConfig& slot) const {
        return graph_.graph_parameter(slot.node, slot.port);
    }

    void start(bool synthetic, bool break_on_entry = false) {
        require(!started, "already started");
        if (!handoff || !replay_.task.empty()) {
            // 无预设断点时仅首拍停一次，避免离线全速运行直接越过整个片段。
            if (break_on_entry) require(debug.command("Pause"), "不能设置离线调试起点");
            started = true;
            worker_ = std::thread(&Run::process, this);
            return;
        }
        Handoff& io = *handoff;
        const Format& f = io.format;
        if (!synthetic) {
            ma_device_config cfg = ma_device_config_init(f.outputs ? ma_device_type_duplex : ma_device_type_capture);
            cfg.capture.format = ma_format_f32;
            cfg.capture.channels = f.inputs;
            if (f.outputs) {
                cfg.playback.format = ma_format_f32;
                cfg.playback.channels = f.outputs;
            }
            cfg.sampleRate = f.rate;
            cfg.periodSizeInFrames = f.period;
            cfg.dataCallback = audio_callback;
            cfg.pUserData = &io;
            require(ma_device_init(nullptr, &cfg, &device_) == MA_SUCCESS, "cannot open audio device");
            initialized_ = true;
            // 只允许已报告的样本编码转换，不把驱动的采样率或声道适配隐藏在调试入口。
            capture_format = encoding(device_.capture.internalFormat);
            playback_format = f.outputs ? encoding(device_.playback.internalFormat) : "none";
            require(device_.capture.internalSampleRate == f.rate &&
                    device_.capture.internalChannels == f.inputs &&
                    device_.capture.internalFormat != ma_format_unknown,
                    "capture requires matching native sample rate and channels");
            if (f.outputs)
                require(device_.playback.internalSampleRate == f.rate &&
                        device_.playback.internalChannels == f.outputs &&
                        device_.playback.internalFormat != ma_format_unknown,
                        "playback requires matching native sample rate and channels");
        }
        started = true;
        worker_ = std::thread(&Run::process, this);
        if (synthetic) {
            capture_format = "f32";
            playback_format = f.outputs ? "f32" : "none";
            device_.pUserData = &io;
            source_ = std::thread(&Run::simulate, this);
        } else {
            require(ma_device_start(&device_) == MA_SUCCESS, "cannot start audio device");
        }
    }

    void stop() {
        if (quit_.exchange(true)) return;
        if (handoff) handoff->silence();
        debug.drain(); // 先唤醒协作停点，不能先等图线程退栈。
        if (initialized_) {
            ma_device_uninit(&device_);
            initialized_ = false;
        }
        if (source_.joinable()) source_.join();
        if (worker_.joinable()) worker_.join();
        if (handoff) handoff->recorder->finish();
    }

private:
    Runtime graph_;
    const HostReplay& replay_;
    const Format format_;
    uint64_t graph_frames_, mp3_total_frames_ = 0;
    const std::string injected_buffer_;
    ma_device device_{};
    bool initialized_ = false;
    std::thread source_, worker_;
    std::atomic<bool> quit_{false};
    OrpheusBuffer *input_ = nullptr, *output_ = nullptr;
    const OrpheusChainNode* output_status_ = nullptr;
    std::vector<float> staging_, out_;
    uint64_t current_ = 0;

    static void on_pause(void* ctx) {
        Run& run = *static_cast<Run*>(ctx);
        run.handoff->pause(run.current_);
    }

    void simulate() {
        // 和实际设备复用同一回调；绝不调用 ma_device_init/start。
        const Format& f = format_;
        std::vector<float> input(size_t(f.period) * f.inputs), output(size_t(f.period) * f.outputs);
        uint64_t frame = 0;
        while (!quit_.load()) {
            for (uint32_t i = 0; i < f.period; ++i)
                for (uint32_t c = 0; c < f.inputs; ++c)
                    input[size_t(i) * f.inputs + c] = float(int((frame + i + 17 * c) % 1024) - 512) / 1024.0f;
            audio_callback(&device_, output.empty() ? nullptr : output.data(), input.data(), f.period);
            frame += f.period;
            const auto until = Clock::now() + std::chrono::microseconds(1000000ULL * f.period / f.rate);
            while (!quit_.load() && Clock::now() < until) std::this_thread::sleep_for(std::chrono::milliseconds(1));
        }
    }

    void end_source(const char* why, int rc = ORPHEUS_OK) {
        result.store(rc);
        terminal.store(true);
        debug.hold_input(why); // 只允许停止、读状态和浏览；不尝试重交已有半拍。
    }

    void process_replay() {
        Handoff& io = *handoff;
        const auto& f = io.format;
        uint32_t hash = 2166136261u;
        for (uint64_t completed = 0; !quit_.load(); ++completed) {
            const uint64_t first = completed * f.quantum;
            const auto rd = io.recorder->copy(first, f.quantum, staging_.data());
            if (rd != Read::Ready) return end_source(reason(rd));
            if (quit_.load()) return;
            const int submitted = replay_.submit(graph_, staging_, out_);
            if (submitted != ORPHEUS_OK) return end_source("HOST_SUBMIT_FAILED", submitted);
            // 先接纳同一拍的两份完整载荷，再进入原 Task。任何拍内停点都不会重入此处。
            current_ = first;
            replay_summary.store((completed << 33) | (uint64_t(1) << 32) | hash);
            const int rc = graph_.process_task(replay_.task, f.quantum);
            if (rc != ORPHEUS_OK) return end_source("TASK_FAILED", rc);
            const int read = replay_.collect(graph_, out_, hash);
            if (read != ORPHEUS_OK) return end_source("HOST_READ_FAILED", read);
            replay_summary.store(((completed + 1) << 33) | hash);
        }
    }

    void process_graph_source() {
        const auto quantum = format_.quantum;
        for (uint64_t first = 0; first < graph_frames_ && !quit_.load(); first += quantum) {
            if (!injected_buffer_.empty()) {
                for (uint32_t i = 0; i < quantum; ++i)
                    for (uint32_t c = 0; c < format_.inputs; ++c)
                        staging_[size_t(i) * format_.inputs + c] =
                            float(int((first + i + 17 * c) % 1024) - 512) / 1024.0f;
                const int submitted = graph_.submit_audio(injected_buffer_, "out", staging_.data(), staging_.size());
                if (submitted != ORPHEUS_OK) return end_source("HOST_SUBMIT_FAILED", submitted);
            }
            next.store(first + quantum);
            ticks.fetch_add(1);
            const int rc = graph_.process_block(quantum);
            if (rc != ORPHEUS_OK) return end_source("TASK_FAILED", rc);
        }
        if (!quit_.load()) end_source("END");
    }

    void process() {
        try {
            if (!handoff) return process_graph_source();
            if (!replay_.task.empty()) return process_replay();
            Handoff& io = *handoff;
            const Format& f = io.format;
            while (!quit_.load()) {
                const uint64_t first = next.load();
                // 队列满只影响执行段，不破坏可独立浏览的录波。不得自动切换到录波继续跨缺口执行。
                if (io.queue_overrun.load() || io.incompatible.load()) {
                    if (!debug.hold_input(io.queue_overrun.load() ? "QUEUE_OVERRUN" : "INCOMPATIBLE")) return;
                    continue;
                }
                if (io.paused.load()) {
                    const Read r = io.recorder->copy(first, f.quantum, staging_.data());
                    if (r != Read::Ready) {
                        if (!debug.hold_input(reason(r))) return;
                        continue;
                    }
                } else {
                    uint64_t actual = 0;
                    if (io.failed.load()) {
                        if (!debug.hold_input("GAP")) return;
                        continue;
                    }
                    if (!io.input_queue.take(actual, staging_.data())) {
                        std::this_thread::sleep_for(std::chrono::microseconds(200));
                        continue;
                    }
                    if (actual != first) {
                        if (!debug.hold_input("GAP")) return;
                        continue;
                    }
                }
                if (quit_.load()) return;
                // 一个完整块接纳且只接纳一次。图内原地写不可能污染录波或队列。
                current_ = first;
                std::memcpy(input_->data, staging_.data(), staging_.size() * sizeof(float));
                input_->frame_count = f.quantum;
                next.store(first + f.quantum);
                ticks.fetch_add(1);
                const auto before = Clock::now();
                result.store(graph_.process_block(f.quantum));
                if (quit_.load() || io.paused.load()) continue;
                const uint64_t ns = std::chrono::duration_cast<std::chrono::nanoseconds>(Clock::now() - before).count();
                last_duration_ns.store(ns);
                if (ns > max_duration_ns.load()) max_duration_ns.store(ns);
                if (output_) {
                    const bool valid = graph_.output_current(output_status_);
                    orpheus_copy_audio_output(out_.data(), f.quantum, f.outputs, valid ? output_ : nullptr);
                    if (!io.output_queue.put(first + 3u * f.period, out_.data()))
                        io.output_dropped.fetch_add(f.quantum);
                }
            }
        } catch (...) {
            if (handoff) handoff->silence();
            faulted.store(true);
        }
    }
};

class Session {
public:
    Session(const Plan& plan, std::string components, const std::string& source, uint32_t seconds, bool waveforms_only)
        : plan_(plan), config_(plan, seconds, source, waveforms_only),
          components_(std::move(components)), source_(source),
          run_(new Run(plan_, config_, components_)) {}

    bool stopped = false;

    json handle(const json& q) {
        const auto op = q.at("op").get<std::string>();
        if (q.contains("run_id") && op != "stop") require(number(q, "run_id") == generation_, "stale run");
        const auto limit = number(q, "limit", 64);
        require(limit <= 128, "event limit exceeded");
        json history;
        auto& r = *run_;
        if (r.faulted.load()) {
            r.stop();
            stopped = true;
            require(op == "status" || op == "stop", "worker stopped");
        } else if (op == "stop") {
            r.stop();
            stopped = true;
        } else if (op == "start") {
            require(!r.started, "not ready");
            try { r.start(source_ == "synthetic", bp_kind_.empty() && bp_phases_.empty()); }
            catch (...) { r.stop(); stopped = true; throw; }
        } else if (op == "breakpoint" || op == "watch") {
            const auto node = q.value("node", std::string());
            const auto port = q.value("port", std::string());
            check_node(node, port, op == "breakpoint");
            if (op == "breakpoint") {
                const auto kind = q.value("kind", std::string());
                const auto phases = q.value("phases", std::vector<std::string>{});
                require(!q.contains("phases") || !phases.empty(), "请选择至少一个断点阶段");
                require(r.debug.set_breakpoint(node, kind, port, phases), "unsupported breakpoint");
                bp_node_ = node; bp_kind_ = kind; bp_port_ = port; bp_phases_ = phases;
            } else {
                require(r.debug.set_watch(node, port), "unsupported watch");
                watch_node_ = node; watch_port_ = port;
            }
        } else if (op == "pause") {
            require(r.started && r.debug.command("Pause"), "not running");
        } else if (op == "record_add") {
            const auto node = q.at("node").get<std::string>();
            const auto port = q.at("port").get<std::string>();
            const auto cfg = plan_.node_configs.find(node);
            require(cfg != plan_.node_configs.end()
                && cfg->second.output_drive_ports.count(port)
                && std::find(cfg->second.audio_output_ports.begin(), cfg->second.audio_output_ports.end(), port)
                    != cfg->second.audio_output_ports.end(), "只能录制显式发布的音频输出");
            require(!r.started || (r.debug.status(0, 0).paused && !r.terminal.load()), "请在启动前或有效暂停时添加轨道");
            require(r.debug.add_recording_track(node, port), "轨道重复、超过数量上限或录制已结束");
        } else if (op == "record_clear") {
            r.debug.clear_recording();
        } else if (op == "record_finish") {
            r.debug.finish_recording();
        } else if (op == "record_read") {
            auto page = json::parse(r.debug.recording_page_json(number(q, "recording_id"), number(q, "offset")));
            auto reply = snapshot(0, 0);
            reply["recording_page"] = std::move(page);
            return reply;
        } else if (op == "snapshot") {
            const uint64_t id = number(q, "snapshot_id");
            require(number(q, "run_id") == generation_ && id, "快照不属于本次调试");
            json detail = json::parse(r.debug.snapshot_json(id));
            detail["run_id"] = generation_;
            json reply = snapshot(0, 0);
            reply["snapshot"] = std::move(detail);
            return reply;
        } else if (op == "history") {
            require(r.handoff != nullptr, "原图正弦调试不接收外部录波");
            const auto start = number(q, "start_frame");
            const auto count = number(q, "count");
            require(count && count <= 1024, "invalid history length");
            const auto& f = r.handoff->format;
            std::vector<float> samples(size_t(count) * f.inputs);
            const uint64_t owner = number(q, "capture_run_id", generation_);
            const Recorder* recording = owner == generation_ ? r.handoff->recorder.get()
                : owner == generation_ - 1 ? previous_.get() : nullptr;
            require(recording, "expired capture");
            const Read rd = recording->copy(start, uint32_t(count), samples.data());
            require(rd == Read::Ready, reason(rd));
            history = {{"run_id",owner},{"start_frame",start},{"count",count},{"channels",f.inputs},{"samples",samples}};
        } else if (op != "status") {
            const auto pause = number(q, "pause_id");
            const DebugStatus status = r.debug.status(0, 0);
            require(number(q, "run_id") == generation_ && pause && status.paused && pause == status.pause_id,
                    "stale run or pause");
            require(!r.terminal.load(), "输入段已结束，请停止后重新打开");
            if (op == "set_graph_parameter") {
                const auto node = q.at("node").get<std::string>();
                const auto port = q.at("port").get<std::string>();
                const auto it = std::find_if(plan_.graph_parameter_slots.begin(), plan_.graph_parameter_slots.end(),
                    [&](const GraphParameterConfig& slot) { return slot.node == node && slot.port == port; });
                require(it != plan_.graph_parameter_slots.end(), "无可写的图参数槽");
                const auto& data = q.at("value");
                require(it->kind == "bool" ? data.is_boolean() :
                    it->kind == "int" ? data.is_number_integer() : data.is_number(), "图参数值类型不匹配");
                const double value = it->kind == "bool" ? double(data.get<bool>()) : data.get<double>();
                require(r.set_graph_parameter(*it, value), "图参数值越界");
            } else if (op == "return_live") {
                require(r.handoff && source_ != "host-replay", "此模式没有现场设备");
                // 先停止旧设备、封存旧段、退栈，之后才可开新代。绝不复用旧队列或控制状态。
                r.stop();
                try {
                    previous_.reset(); // 加上新代最多两份 PCM，不保留旧图、旧设备或旧执行栈
                    std::unique_ptr<Run> fresh(new Run(plan_, config_, components_));
                    require(fresh->debug.set_breakpoint(bp_node_, bp_kind_, bp_port_, bp_phases_) &&
                            fresh->debug.set_watch(watch_node_, watch_port_), "cannot restore observers");
                    fresh->start(source_ == "synthetic");
                    previous_ = std::move(r.handoff->recorder);
                    run_.swap(fresh);
                    ++generation_;
                } catch (...) { stopped = true; throw; }
            } else {
                static const std::map<std::string, std::string> actions = {
                    {"next_call", "NextCall"}, {"next_audio", "NextAudio"},
                    {"step_into", "StepInto"}, {"step_over", "StepOver"}, {"step_out", "StepOut"},
                    {"step_delivery", "StepDelivery"}, {"step_tick", "StepTick"}, {"continue", "Continue"}
                };
                const auto it = actions.find(op);
                require(it != actions.end(), "unknown operation");
                const auto phases = q.value("phases", std::vector<std::string>{});
                require(!q.contains("phases") || !phases.empty(), "请选择至少一个单步阶段");
                require(r.debug.command(it->second, pause, phases), "invalid command for current pause");
            }
        }
        json j = snapshot(number(q, "since"), size_t(limit));
        if (!history.is_null()) j["history"] = std::move(history);
        return j;
    }

    json snapshot(uint64_t since = 0, size_t limit = 0) const {
        const auto& r = *run_;
        const Format& f = config_.format;
        json j = json::parse(r.debug.status_json(since, limit));
        j["inspection_limits"]["recording"] = true;
        j["recording"] = json::parse(r.debug.recording_status_json());
        j["ok"] = true;
        j["state"] = stopped ? "STOPPED" : !r.started ? "READY_PAUSED" :
            r.faulted.load() ? "STOPPING" : j.at("paused").get<bool>() ? "PAUSED" : "RUNNING";
        j["run_id"] = generation_;
        j["next_source_frame"] = r.next.load();
        j["sample_rate"] = f.rate;
        j["block_size"] = f.quantum;
        j["source"] = source_ == "workspace-graph" ? "graph" : source_;
        if (j.at("paused").get<bool>() && !plan_.graph_parameter_slots.empty()) {
            j["graph_parameters"] = json::array();
            for (const auto& slot : plan_.graph_parameter_slots) {
                const auto* state = r.graph_parameter(slot);
                if (!state) continue;
                const auto typed = [&](double value) { return slot.kind == "bool" ? json(value != 0) : json(value); };
                auto item = json{{"node", slot.node}, {"port", slot.port}, {"kind", slot.kind},
                                 {"version", state->version}};
                if (state->version) item["value"] = typed(state->committed);
                else if (slot.dormant) item["initial"] = typed(slot.value);
                if (!slot.source_node.empty()) item["source"] = slot.source_node + ":" + slot.source_port;
                if (state->bound_version) {
                    item["bound_value"] = typed(state->bound);
                    item["bound_version"] = state->bound_version;
                }
                j["graph_parameters"].push_back(std::move(item));
            }
        }
        if (!r.handoff) {
            j["feed"] = "graph";
            j["source_window_frames"] = r.graph_window_frames();
            if (r.mp3_total_frames()) {
                j["decoded_source_frames"] = r.mp3_total_frames();
                j["decoded_short_tail_frames"] = r.mp3_total_frames() % f.quantum;
            }
            j["terminal"] = r.terminal.load() && (stopped || j.at("paused").get<bool>());
            if (r.faulted.load()) j["reason"] = "WORKER_FAILED";
            return j;
        }
        const auto& io = *r.handoff;
        const Window w = io.recorder->window();
        j["feed"] = io.paused.load() ? "retained" : "live";
        j["muted"] = io.muted.load() || stopped;
        j["mute_confirmed"] = source_ == "host-replay" || io.mute_frame.load() != UINT64_MAX || stopped;
        if (io.mute_frame.load() != UINT64_MAX) j["mute_frame"] = io.mute_frame.load();
        j["capture"] = {
            {"start_frame",w.begin}, {"end_frame",w.end}, {"channels",f.inputs},
            {"capacity_frames",f.capacity}, {"frozen",w.frozen}, {"sealed",w.sealed},
            {"dropped_frames",w.dropped}, {"received_frames",io.received.load()}
        };
        if (w.gap != UINT64_MAX) j["capture"]["gap_frame"] = w.gap;
        if (previous_) {
            const Window prev = previous_->window();
            j["previous_capture"] = {
                {"run_id",generation_-1},{"start_frame",prev.begin},{"end_frame",prev.end},
                {"channels",f.inputs},{"capacity_frames",f.capacity},{"frozen",prev.frozen},
                {"sealed",prev.sealed},{"dropped_frames",prev.dropped}
            };
        }
        j["device"] = {
            {"capture_encoding",r.capture_format}, {"playback_encoding",r.playback_format},
            {"graph_encoding","f32"}, {"input_channels",f.inputs}, {"output_channels",f.outputs},
            {"requested_period",f.period}, {"queue_blocks",f.depth},
            {"play_delay_frames",3u * f.period}, {"callbacks",io.callbacks.load()},
            {"capture_lost_frames",io.capture_lost.load()}, {"incompatible_frames",io.incompatible.load()},
            {"queue_overrun_frames",io.queue_overrun.load()}, {"paused_input_frames",io.input_ignored.load()},
            {"input_dropped_frames",io.input_dropped.load()}, {"output_dropped_frames",io.output_dropped.load()},
            {"late_frames",io.late.load()}, {"silence_frames",io.output_silent.load()},
            {"failed",io.failed.load()}, {"ticks",r.ticks.load()}, {"last_rc",r.result.load()},
            {"last_live_tick_ns",r.last_duration_ns.load()}, {"max_live_tick_ns",r.max_duration_ns.load()}
        };
        if (source_ == "host-replay") {
            const auto& replay = config_.replay;
            json ins = json::array(), outs = json::array();
            for (const auto& p : replay.inputs)
                ins.push_back({{"node",p.node},{"port","in"},{"channel_offset",p.offset},
                               {"channels",p.channels},{"samples_per_tick",p.channels * f.quantum}});
            for (const auto& p : replay.outputs)
                outs.push_back({{"node",p.node},{"port","out"},{"channels",p.channels},
                                {"samples_per_tick",p.channels * f.quantum}});
            const uint64_t summary = r.replay_summary.load();
            const uint64_t completed = summary >> 33;
            const uint64_t accepted = completed + ((summary >> 32) & 1);
            j["device"]["ticks"] = accepted;
            j["next_source_frame"] = accepted * f.quantum;
            j["host_replay"] = {
                {"task_id",replay.task},{"synthetic",true},{"inputs",ins},{"outputs",outs},
                {"completed_ticks",completed},{"terminal",r.terminal.load() && (stopped || j.at("paused").get<bool>())},
                {"output_fnv1a32",uint32_t(summary)}
            };
            // 兼容公共状态结构，不将离线量子或占位队列解释为真实声卡配置。
            for (const char* field : {"requested_period","queue_blocks","play_delay_frames","input_channels"})
                j["device"][field] = 0;
        }
        if (r.faulted.load()) j["reason"] = "WORKER_FAILED";
        return j;
    }

private:
    const Plan& plan_;
    const Config config_;
    const std::string components_;
    const std::string source_;
    uint64_t generation_ = 1;
    std::unique_ptr<Run> run_;
    std::unique_ptr<Recorder> previous_;
    std::string bp_node_, bp_kind_, bp_port_, watch_node_, watch_port_;
    std::vector<std::string> bp_phases_;

    void check_node(const std::string& node, const std::string& port, bool output_only) const {
        if (node.empty() && port.empty()) return;
        const auto it = plan_.node_configs.find(node);
        require(it != plan_.node_configs.end(), "unknown node");
        const auto& cfg = it->second;
        if (port.empty()) return;
        const auto& ins = cfg.input_ports;
        const auto& outs = cfg.output_ports;
        require(std::find(outs.begin(), outs.end(), port) != outs.end() ||
               (!output_only && std::find(ins.begin(), ins.end(), port) != ins.end()), "unknown port");
    }
};

void send(const std::string& line) {
    std::fwrite(line.data(), 1, line.size(), stdout);
    std::fputc('\n', stdout);
    std::fflush(stdout);
}

int serve(Session& session) {
    uint64_t last_id = 0;
    std::string line, last_request, last_reply;
    while (!session.stopped && std::getline(std::cin, line)) {
        uint64_t id = 0;
        json reply;
        try {
            require(line.size() <= 16384, "request too large");
            const auto q = json::parse(line);
            id = number(q, "id");
            if (last_id && id == last_id && line == last_request) {
                send(last_reply);
                continue;
            }
            require(id > last_id, "stale command id");

            reply = session.handle(q);
        } catch (const std::invalid_argument& error) {
            reply = session.snapshot();
            reply["ok"] = false;
            reply["error"] = error.what();
        } catch (const std::exception&) {
            reply = session.snapshot();
            reply["ok"] = false;
            reply["error"] = "invalid debug command or host failure";
        }
        reply["id"] = id;
        const std::string encoded = reply.dump();
        if (id > last_id) {
            last_id = id;
            last_request = line;
            last_reply = encoded;
        }
        send(encoded);
    }
    return 0;
}
} // namespace

int main(int argc, char** argv) {
    std::cout.rdbuf(std::cerr.rdbuf());
    try {
        require(argc >= 5 && (argc - 3) % 2 == 0, "missing required source");
        std::string source;
        unsigned seconds = 10;
        bool waveforms_only = false;
        for (int i = 3; i < argc; i += 2) {
            const std::string option(argv[i]), value(argv[i + 1]);
            if (option == "--source") {
                require(source.empty(), "duplicate source");
                source = value;
            } else if (option == "--capture-seconds") {
                require(!value.empty() && value.size() <= 2 && value.find_first_not_of("0123456789") == std::string::npos,
                        "invalid capture seconds");
                seconds = unsigned(std::stoi(value));
            } else if (option == "--waveforms-only") {
                require(!waveforms_only && value == "1", "invalid waveform mode");
                waveforms_only = true;
            } else throw std::invalid_argument("unknown option");
        }
        require((source == "synthetic" || source == "device" || source == "host-replay" || source == "graph" || source == "workspace-graph")
                && seconds && seconds <= 10,
                "expected --source synthetic|device|host-replay|graph|workspace-graph --capture-seconds 1..10");
#ifndef _WIN32
        require(source != "device", "device debug requires Windows");
#endif
        const Plan plan = (source == "host-replay" || source == "workspace-graph")
            ? Plan::load_local_replay(argv[1]) : Plan::load_from_file(argv[1]);
        Session session(plan, argv[2], source, seconds, waveforms_only);
        return serve(session);
    } catch (const std::invalid_argument& error) {
        send(json{{"id",0},{"ok",false},{"error",error.what()}}.dump());
    } catch (const std::exception&) {
        send(json{{"id",0},{"ok",false},{"error","debug host initialization failed"}}.dump());
    }
    return 1;
}
