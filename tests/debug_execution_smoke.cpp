#include "orpheus_runtime/debug_execution.h"
#include "orpheus_runtime/runtime.h"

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
    const auto parent = s.current.call_id;
    CHECK(!d.command("StepOut"));
    CHECK(d.command("StepDelivery", s.pause_id));
    s = paused(d);
    CHECK(s.current.kind == "PUBLISH" && s.current.port == "out");
    CHECK(s.current.samples.size() == 32 && s.current.samples[1] > 0);
    const auto emission = s.current.emit_id;
    const auto original = s.current.samples;
    CHECK(d.command("StepInto", s.pause_id));
    s = paused(d);
    CHECK(s.current.node == "linear_gain" && s.current.kind == "ENTER");
    CHECK(s.current.parent_call_id == parent && s.current.parent_emit_id == emission);
    CHECK(s.current.samples == original && s.current.values.at("gain") == 2);
    CHECK(d.command("StepOver", s.pause_id));
    s = paused(d);
    CHECK(s.current.node == "linear_gain" && s.current.kind == "RETURN");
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
        if (e.tick != 1 || e.samples.empty()) continue;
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

int main(int argc, char** argv) {
    CHECK(argc == 2);
    CHECK(!exercise(argv[1], false));
    CHECK(!exercise(argv[1], true));

    // 首个入口缺少强制交付时不得进入算法，也不能污染并列根的调用栈。
    auto plan = fixture();
    plan.entry_nodes = {"linear_gain", "signal_gen"};
    plan.execution_order = {"linear_gain", "signal_gen", "null_sink"};
    Runtime bad;
    DebugExecution d;
    CHECK(!bad.load_plan(plan, argv[1]));
    CHECK(bad.set_inspector(&d));
    CHECK(bad.process_block(32) != 0);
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
