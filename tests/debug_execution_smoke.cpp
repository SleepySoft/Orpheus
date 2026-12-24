#include "orpheus_runtime/debug_execution.h"
#include "orpheus_runtime/runtime.h"
#include "json.hpp"

#include <chrono>
#include <cstdio>
#include <thread>

using namespace orpheus;

// Release 下同样执行所有检查。失败时先唤醒工作线程，再销毁图。
#define CHECK(expr) do { if (!(expr)) { std::fprintf(stderr, "%d: %s\n", __LINE__, #expr); return 1; } } while (false)

static Plan fixture() {
    Plan plan;
    plan.sample_rate = 48000;
    plan.schedule_tick = plan.block_size = 32;
    plan.task_id = "main";
    plan.nodes = plan.execution_order = {"signal_gen", "linear_gain", "null_sink"};
    plan.entry_nodes = {"signal_gen"};
    ModuleConfig root;
    for (size_t i = 0; i < plan.nodes.size(); ++i) {
        const std::string& name = plan.nodes[i];
        auto& node = plan.node_configs[name];
        node.id = name;
        node.component = "orpheus.builtin." + name;
        node.task = plan.task_id;
        node.frames = node.block_size = 32;
        node.sample_rate = 48000;
        node.params["channels"] = "1";
        if (i) {
            node.input_ports = {"in"};
            node.input_is_audio = {true};
            node.input_is_audio_payload = {false};
            node.timeline_from_delivery = true;
            const std::string& prev = plan.nodes[i - 1];
            auto& buffer = plan.buffers[name];
            buffer.id = name;
            buffer.channels = 1;
            buffer.frame_count = 32;
            buffer.sample_format = "f32";
            plan.connections.push_back({prev + ":out", name + ":in", name});
            CallConfig edge;
            edge.node = name;
            edge.output_port = 1;
            plan.call_graph[prev].push_back(edge);
        }
        if (i + 1 < plan.nodes.size()) {
            node.output_ports = {"out"};
            node.output_drive_ports["out"] = 1;
        }
        root.leaves.push_back({name, 0});
    }
    plan.node_configs["linear_gain"].params["gain"] = "2.0";
    plan.modules.push_back(root);
    TaskConfig task;
    task.id = plan.task_id;
    task.nodes = task.execution_order = plan.nodes;
    task.entry_nodes = plan.entry_nodes;
    task.schedule_tick = task.block_size = 32;
    plan.tasks.push_back(task);
    return plan;
}

static DebugStatus paused(DebugExecution& d) {
    for (int n = 0; n < 1500; ++n) {
        DebugStatus s = d.status(0, 0);
        if (s.paused) return s;
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }
    return {};
}

struct Join {
    DebugExecution& debug;
    std::thread& thread;
    ~Join() { debug.drain(); if (thread.joinable()) thread.join(); }
};

static int exercise(const char* dir, bool task) {
    const Plan plan = fixture();
    Runtime runtime, baseline;
    DebugExecution d;
    CHECK(runtime.load_plan(plan, dir) == 0);
    CHECK(baseline.load_plan(plan, dir) == 0);
    CHECK(runtime.set_inspector(&d));
    CHECK(d.set_breakpoint("", "TICK_BEGIN"));
    CHECK(!d.set_breakpoint("", "UNKNOWN"));
    const auto process = [task](Runtime& rt) {
        return task ? rt.process_task("main", 32) : rt.process_block(32);
    };
    int rc = 0;
    std::vector<float> expected, actual;
    const auto save = [](Runtime& rt, std::vector<float>& dest) {
        auto* buf = rt.get_output_buffer("linear_gain", "out");
        auto* v = static_cast<const float*>(buf->data);
        dest.insert(dest.end(), v, v + buf->frame_count);
    };
    for (int i = 0; i < 3; ++i) {
        CHECK(process(baseline) == 0);
        save(baseline, expected);
    }
    std::thread worker([&] {
        for (int i = 0; i < 3; ++i) {
            if (i == 2 && !d.hold_input("WAIT_INPUT")) return;
            if ((rc = process(runtime)) != 0) return;
            save(runtime, actual);
        }
    });
    Join guard{d, worker};
    auto s = paused(d);
    CHECK(s.paused && s.current.kind == "TICK_BEGIN" && s.current.tick == 0);
    CHECK(!runtime.set_inspector(nullptr));
    CHECK(d.set_breakpoint("", ""));
    CHECK(!d.command("Continue", s.pause_id + 1));
    CHECK(d.command("StepInto", s.pause_id));
    s = paused(d);
    CHECK(s.current.kind == "ENTER" && s.current.node == "signal_gen");
    CHECK(s.current.inspection.driver_kind == "root" && s.current.inspection.inputs.empty());
    const auto parent = s.current.call_id;
    CHECK(!d.command("StepOut"));
    CHECK(d.command("StepDelivery", s.pause_id));
    s = paused(d);
    CHECK(s.current.kind == "PUBLISH" && s.current.port == "out");
    CHECK(s.current.samples.size() == 32 && s.current.samples[1] > 0);
    const auto emission = s.current.emit_id;
    const auto original = s.current.samples;
    CHECK(s.current.inspection.outputs.size() == 1 && s.current.inspection.published_count == 1);
    CHECK(s.current.inspection.outputs[0].samples == original);
    CHECK(s.current.inspection.outputs[0].status == "captured");
    CHECK(d.command("StepInto", s.pause_id));
    s = paused(d);
    CHECK(s.current.node == "linear_gain" && s.current.kind == "ENTER");
    CHECK(s.current.parent_call_id == parent && s.current.parent_emit_id == emission);
    CHECK(s.current.samples == original && s.current.values.at("gain") == 2);
    const auto& view = s.current.inspection;
    CHECK(view.inputs.size() == 1 && view.inputs[0].samples == original && view.inputs[0].timed);
    CHECK(view.driver_kind == "delivery" && view.driver_port == "in" && view.outputs.empty());
    CHECK(view.state.empty() && view.state_reason == "no_readable_state" && view.settings.at("gain") == 2);
    const auto child = s.current.call_id;
    CHECK(d.command("StepOver", s.pause_id));
    s = paused(d);
    CHECK(s.current.node == "linear_gain" && s.current.kind == "RETURN");
    CHECK(s.current.call_id == child && s.current.inspection.published_count == 1);
    CHECK(s.current.inspection.outputs.empty() && s.current.inspection.driver_port == "in");
    bool sink_returned = false;
    for (const auto& e : d.status().events) {
        if (e.node == "null_sink" && e.kind == "RETURN") {
            CHECK(!e.inspection.published_count && e.inspection.outputs.empty());
            sink_returned = true;
        }
    }
    CHECK(sink_returned);
    CHECK(d.command("StepOut", s.pause_id));
    s = paused(d);
    CHECK(s.current.kind == "RESUME" && s.current.call_id == parent && s.current.emit_id == emission);
    CHECK(d.set_watch("linear_gain", "out"));
    CHECK(d.command("StepTick", s.pause_id));
    s = paused(d);
    CHECK(s.current.kind == "TICK_END" && s.current.tick == 0);
    CHECK(!d.command("StepInto") && !d.command("StepDelivery"));
    CHECK(d.command("StepTick", s.pause_id));
    s = paused(d);
    CHECK(s.current.tick == 1 && s.current.kind == "TICK_END");
    CHECK(s.watch_generation == 1);
    size_t counted = 0;
    for (const auto& e : d.status().events) {
        if (e.tick != 1) continue;
        if (e.node == "linear_gain" && e.kind == "ENTER") {
            CHECK(e.inspection.inputs.size() == 1 && e.inspection.inputs[0].status == "not_watched");
            CHECK(e.inspection.inputs[0].samples.empty() && e.inspection.state_reason == "not_watched");
        }
        if (e.samples.empty()) continue;
        CHECK(e.kind == "PUBLISH" && e.node == "linear_gain" && e.port == "out");
        CHECK(e.frame_index == 32 && e.epoch == 1 && e.samples[0] == expected[32]);
        ++counted;
    }
    CHECK(counted == 1);
    CHECK(d.command("Continue", s.pause_id));
    s = paused(d);
    CHECK(s.reason == "WAIT_INPUT" && s.current.tick == 1);
    CHECK(!d.command("StepOver"));
    CHECK(d.command("StepTick", s.pause_id));
    s = paused(d);
    CHECK(s.current.kind == "TICK_END" && s.current.tick == 2);
    d.drain();
    worker.join();
    CHECK(!rc && expected.size() == 96 && expected == actual);
    CHECK(runtime.set_inspector(nullptr));
    return 0;
}

// 同一拍反复触发下游。额度耗尽只裁观察，不能影响原栈、下一拍或音频结果。
static int inspection_budget(const char* dir) {
    auto p = fixture();
    p.schedule_tick = p.block_size = 128;
    for (auto& item : p.node_configs) item.second.frames = item.second.block_size = 128;
    for (auto& b : p.buffers) b.second.frame_count = 128;
    auto& edges = p.call_graph["signal_gen"];
    const auto first = edges.front();
    edges.assign(12, first);
    p.node_configs["linear_gain"].resource_access["gain"] = "write";
    Runtime graph;
    DebugExecution d;
    CHECK(!graph.load_plan(p, dir) && graph.set_inspector(&d));
    CHECK(!graph.process_block(128) && !graph.process_block(128));
    size_t samples[] = {0, 0}, returns[] = {0, 0}, cropped[] = {0, 0};
    const auto events = d.status(0, 256);
    CHECK(!events.dropped);
    for (const auto& e : events.events) {
        CHECK(e.tick < 2);
        const auto& view = e.inspection;
        CHECK(!view.settings.count("gain") && !e.values.count("gain"));
        for (const auto* ports : {&view.inputs, &view.outputs}) {
            for (const auto& port : *ports) {
                samples[e.tick] += port.samples.size();
                if (port.status == "budget") {
                    CHECK(port.truncated && port.samples.empty() && port.valid_frames == 128);
                    ++cropped[e.tick];
                }
            }
        }
        if (e.kind == "RETURN" && e.node == "linear_gain") {
            CHECK(!e.rc && view.published_count == 1);
            ++returns[e.tick];
        }
    }
    for (int i = 0; i < 2; ++i)
        CHECK(samples[i] == 4096 && cropped[i] && returns[i] == 12);
    return 0;
}

// 有头空块不是触发事件；超过快照容量时仍保留原预览，不能把半块标成整块。
static int snapshot_shape(const char* dir, uint32_t frames, const char* expected) {
    auto p = fixture();
    p.node_configs.at("signal_gen").frames = frames;
    if (frames) for (auto& entry : p.buffers) entry.second.frame_count = frames;
    Runtime rt;
    DebugExecution d;
    CHECK(!rt.load_plan(p, dir) && rt.set_inspector(&d));
    CHECK(d.set_breakpoint("signal_gen", "PUBLISH"));
    int rc = 0;
    std::thread worker([&] { rc = rt.process_block(frames); });
    Join guard{d, worker};
    const auto s = paused(d);
    CHECK(s.paused && s.current.inspection.outputs.size() == 1);
    const auto& view = s.current.inspection.outputs.front();
    CHECK(view.snapshot_status == expected && view.valid_frames == frames);
    CHECK(view.source == "delivery" && view.channels == 1 && view.status == "captured");
    CHECK(view.samples.size() == (frames ? 128 : 0));
    if (frames == 32768) {
        CHECK(view.snapshot_id);
        auto saved = nlohmann::json::parse(d.snapshot_json(view.snapshot_id));
        CHECK(saved.at("samples").size() == frames && saved.at("non_finite") == 0);
    } else CHECK(!view.snapshot_id);
    d.drain();
    worker.join();
    CHECK(!rc);
    return 0;
}

// 故意将两个连接指向同一块：增益原地改写后，另一消费者实收的数据与源发布时不同。
// 即使嵌套分支填满短历史，活跃的父发布也必须可查，不能错把最近一次发布当成来源。
static int alias_and_fanout(const char* dir, size_t repeats) {
    auto p = fixture();
    p.connections[1].buffer = p.connections[0].buffer;
    p.nodes.push_back("peer");
    p.execution_order.push_back("peer");
    p.tasks[0].nodes.push_back("peer");
    p.tasks[0].execution_order.push_back("peer");
    p.modules[0].leaves.push_back({"peer", 0});
    p.node_configs["peer"] = p.node_configs.at("null_sink");
    p.node_configs["peer"].id = "peer";
    p.connections.push_back({"signal_gen:out", "peer:in", "linear_gain"});
    auto& branches = p.call_graph["signal_gen"];
    const auto first = branches.front();
    branches.assign(repeats, first);
    auto peer = first;
    peer.node = "peer";
    branches.push_back(peer);

    Runtime rt;
    DebugExecution d;
    CHECK(!rt.load_plan(p, dir) && rt.set_inspector(&d));
    CHECK(d.set_breakpoint("linear_gain", "ENTER"));
    int rc = -1;
    std::thread worker([&] { rc = rt.process_block(32); });
    Join guard{d, worker};
    auto s = paused(d);
    CHECK(s.paused && s.current.node == "linear_gain");
    const auto id = s.current.parent_snapshot_id;
    const auto delivered = s.current.inspection.inputs.at(0).snapshot_id;
    CHECK(id && delivered && id != delivered);
    const auto original = nlohmann::json::parse(d.snapshot_json(id));
    CHECK(original.at("status") == "ok" && original.at("node") == "signal_gen");
    CHECK(original.at("seq") == s.current.parent_publish_seq);
    const double first_sample = original.at("samples").at(1).get<double>();
    CHECK(first_sample > 0);
    CHECK(d.set_breakpoint("peer", "ENTER"));
    if (repeats == 1) {
        CHECK(d.command("NextCall", s.pause_id));
        s = paused(d);
        CHECK(s.current.node == "null_sink" && s.current.kind == "ENTER");
        CHECK(s.reason == "NextCall" && s.current.parent_snapshot_id != id);
        CHECK(d.set_breakpoint("", ""));
        CHECK(d.command("NextCall", s.pause_id));
    } else {
        CHECK(d.command("Continue", s.pause_id));
    }
    s = paused(d);
    CHECK(s.current.node == "peer" && s.current.kind == "ENTER");
    CHECK(s.current.parent_snapshot_id == id && s.current.parent_publish_seq == original.at("seq"));
    CHECK(nlohmann::json::parse(d.snapshot_json(id)) == original);
    const auto old_in = nlohmann::json::parse(d.snapshot_json(delivered));
    if (repeats == 1) {
        CHECK(old_in.at("samples") == original.at("samples"));
        CHECK(s.current.samples.at(1) == 2 * first_sample);
        const auto received = nlohmann::json::parse(d.snapshot_json(s.current.inspection.inputs.at(0).snapshot_id));
        CHECK(received.at("samples").at(1) == 2 * first_sample);
    } else {
        CHECK(old_in.at("status") == "expired" && !old_in.contains("samples"));
    }
    CHECK(d.command("NextCall", s.pause_id));
    s = paused(d);
    CHECK(s.current.kind == "TICK_END" && !d.command("NextCall"));
    d.drain();
    worker.join();
    CHECK(rc == 0);
    return 0;
}

// 直接构造原生测试计划。独立的 24→32 调用边界不放宽仅支持 32→32 的宿主回放准入。
static int fifo_state(const char* dir, bool early) {
    auto p = fixture();
    p.flow_mode = "task_sequence";
    p.schedule_tick = p.block_size = 24;
    p.node_configs["signal_gen"].frames = p.node_configs["signal_gen"].block_size = 24;
    p.buffers.at("linear_gain").frame_count = 24;
    auto& fifo = p.node_configs.at("linear_gain");
    fifo.component = "orpheus.builtin.audio_reblock_fifo";
    fifo.params = {{"channels", "1"}, {"input_frames", "24"}, {"output_frames", "32"},
                   {"capacity_frames", "64"}};
    fifo.input_ports = {"in", "tick"};
    fifo.input_is_audio = {true, false};
    fifo.input_is_audio_payload = {true, false};
    auto& clock = p.node_configs["read_clock"];
    clock.id = "read_clock";
    clock.component = "orpheus.builtin.task_source";
    clock.task = "main";
    clock.frames = clock.block_size = 24;
    clock.sample_rate = 48000;
    clock.params["frequency_hz"] = "2000";
    clock.output_ports = clock.trigger_output_ports = {"out"};
    clock.output_drive_ports["out"] = 1;
    clock.period = early ? 1 : 2;
    clock.phase = early ? 0 : 1;
    p.nodes.push_back(clock.id);
    p.execution_order.push_back(clock.id);
    p.entry_nodes.push_back(clock.id);
    p.modules.front().leaves.push_back({clock.id, 0});
    auto& task = p.tasks.front();
    task.nodes = p.nodes; task.entry_nodes = p.entry_nodes;
    task.execution_order = p.execution_order;
    task.block_size = task.schedule_tick = 24;
    task.periods[clock.id] = clock.period;
    task.phases[clock.id] = clock.phase;
    CallConfig tick;
    tick.node = fifo.id;
    tick.output_port = tick.input_port = 1;
    p.call_graph[clock.id] = {tick};
    Runtime rt;
    DebugExecution d;
    CHECK(!rt.load_plan(p, dir) && rt.set_inspector(&d));
    OrpheusValue v{};
    v.type = ORPHEUS_VALUE_INT;
    v.value.i32 = 55;
    CHECK(rt.set_parameter(fifo.id, "head", v) != ORPHEUS_OK);
    CHECK(rt.set_parameter(fifo.id, "level", v) != ORPHEUS_OK);
    CHECK(d.set_breakpoint(fifo.id, "ENTER"));
    int rc = 0;
    std::thread worker([&] {
        for (int i = 0; i < (early ? 1 : 2); ++i)
            if ((rc = rt.process_task("main", 24)) != ORPHEUS_OK) break;
    });
    Join guard{d, worker};
    auto s = paused(d);
    CHECK(s.current.node == fifo.id && s.current.port == "in");
    CHECK(s.current.inspection.state.at("level") == 0);
    CHECK(s.current.inspection.settings.at("capacity_frames") == 64);
    // ENTER 断点匹配组件；仅 PUBLISH 允许指定端口。继续到实际的 tick 入口。
    for (int attempts = 0; attempts < 2 && s.current.port != "tick"; ++attempts) {
        CHECK(d.command("Continue", s.pause_id));
        s = paused(d);
    }
    CHECK(s.current.node == fifo.id && s.current.port == "tick");
    CHECK(s.current.inspection.driver_kind == "trigger");
    CHECK(s.current.inspection.inputs.at(0).snapshot_status == "no_payload");
    CHECK(!s.current.inspection.inputs.at(1).snapshot_id);
    CHECK(s.current.inspection.state.at("level") == (early ? 24 : 48));
    CHECK(d.set_breakpoint("", ""));
    CHECK(d.command("NextCall", s.pause_id));
    s = paused(d);
    if (early) {
        CHECK(s.reason == "FAULT" && s.current.node == fifo.id && s.current.kind == "RETURN");
        CHECK(s.current.rc == ORPHEUS_ERR_PROCESSING && !s.current.inspection.published_count);
        CHECK(s.current.inspection.state.at("level") == 24 && s.current.inspection.state.at("head") == 0);
    } else {
        CHECK(s.current.node == "null_sink" && s.current.kind == "ENTER");
        CHECK(s.current.samples.size() == 32 && s.current.frame_index == 0);
        bool emitted = false;
        for (const auto& e : d.status().events) {
            if (e.node != fifo.id || e.kind != "PUBLISH") continue;
            CHECK(e.inspection.state.at("level") == 16 && e.inspection.state.at("head") == 32);
            CHECK(e.seq == s.current.parent_publish_seq && e.samples == s.current.samples);
            emitted = true;
        }
        CHECK(emitted);
    }
    d.drain();
    worker.join();
    CHECK(rc == (early ? ORPHEUS_ERR_PROCESSING : ORPHEUS_OK));
    return 0;
}

static int typed_bulk_inspection(const char* dir) {
    // Use the same 32 floats twice, with different declared port semantics.
    // The reduced waveform mode must skip audio ENTER, not the bulk ENTER.
    for (const bool audio : {false, true}) {
        auto plan = fixture();
        auto& producer = plan.node_configs.at("signal_gen");
        auto& consumer = plan.node_configs.at("linear_gain");
        producer.port_types["out"] = audio ? "audio" : "bulk";
        consumer.port_types["in"] = audio ? "audio" : "bulk";
        consumer.input_is_audio[0] = audio;
        Runtime rt;
        DebugExecution debug(true);
        CHECK(!rt.load_plan(plan, dir) && rt.set_inspector(&debug));
        CHECK(debug.set_breakpoint("linear_gain", "ENTER"));
        int rc = -1;
        std::thread worker([&] { rc = rt.process_block(32); });
        Join guard{debug, worker};
        const auto paused_status = paused(debug);
        CHECK(paused_status.paused);
        const auto& inputs = paused_status.current.inspection.inputs;
        if (audio) CHECK(inputs.empty());
        else {
            CHECK(inputs.size() == 1 && inputs[0].signal_kind == "data");
            CHECK(inputs[0].source == "delivery" && inputs[0].format == "f32");
            CHECK(inputs[0].samples.size() == 32 && inputs[0].snapshot_id);
            const auto snap = nlohmann::json::parse(debug.snapshot_json(inputs[0].snapshot_id));
            CHECK(snap.at("direction") == "input" && snap.at("signal_kind") == "data");
            CHECK(snap.at("samples").get<std::vector<double>>() == inputs[0].samples);
        }
        bool found = false;
        for (const auto& event : debug.status().events) {
            if (event.kind != "PUBLISH" || event.node != "signal_gen") continue;
            CHECK(event.inspection.outputs.at(0).signal_kind == (audio ? "audio" : "data"));
            found = true;
        }
        CHECK(found);
        debug.drain();
        worker.join();
        CHECK(!rc);
    }
    return 0;
}

int main(int argc, char** argv) {
    CHECK(argc == 2);
    CHECK(!typed_bulk_inspection(argv[1]));
    CHECK(!exercise(argv[1], false));
    CHECK(!exercise(argv[1], true));
    CHECK(!inspection_budget(argv[1]));
    CHECK(!snapshot_shape(argv[1], 0, "empty"));
    CHECK(!snapshot_shape(argv[1], 32768, "saved"));
    CHECK(!snapshot_shape(argv[1], 32769, "budget"));
    CHECK(!alias_and_fanout(argv[1], 1));
    CHECK(!alias_and_fanout(argv[1], 25));
    CHECK(!fifo_state(argv[1], true));
    CHECK(!fifo_state(argv[1], false));

    // 首个入口缺少强制交付时不得进入算法，也不能污染并列根的调用栈。
    auto plan = fixture();
    plan.entry_nodes = {"linear_gain", "signal_gen"};
    plan.execution_order = {"linear_gain", "signal_gen", "null_sink"};
    Runtime bad;
    DebugExecution d;
    CHECK(!bad.load_plan(plan, argv[1]));
    CHECK(bad.set_inspector(&d));
    {
        CHECK(d.set_breakpoint("", "TICK_BEGIN"));
        int rc = 0;
        std::thread worker([&] { rc = bad.process_block(32); });
        Join guard{d, worker};
        auto s = paused(d);
        CHECK(s.paused && d.command("NextCall", s.pause_id));
        s = paused(d);
        CHECK(s.reason == "ENTRY_REJECTED" && s.current.node == "linear_gain");
        CHECK(d.set_breakpoint("", "") && d.command("Continue", s.pause_id));
        worker.join();
        CHECK(rc != 0);
    }
    auto s = d.status();
    CHECK(s.events.size() >= 4 && s.events[1].kind == "ENTRY_REJECTED");
    CHECK(s.events[1].rc == ORPHEUS_ERR_INVALID_ARG);
    CHECK(s.events[2].node == "signal_gen" && s.events[2].parent_call_id == 0);

    // 不轮询也不会无限增长；只读历史的游标不参与调度。
    Runtime bounded;
    d.reset();
    CHECK(!bounded.load_plan(fixture(), argv[1]));
    CHECK(bounded.set_inspector(&d));
    for (int i = 0; i < 100; ++i) CHECK(!bounded.process_block(32));
    s = d.status(0, 4096);
    CHECK(s.events.size() == 256 && s.dropped + s.events.size() == s.seq);
    CHECK(d.status(s.seq - 1, 5).events.size() == 1);
    return 0;
}
