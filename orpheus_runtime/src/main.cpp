#include "orpheus_runtime/plan.h"
#include "orpheus_runtime/runtime.h"
#include "orpheus_runtime/runtime_tuning.h"
#include "orpheus_runtime/tuning_cli_io.h"
#include "orpheus_runtime/runtime_bridge.h"
#include "orpheus_runtime/wav_io.h"
#include "orpheus_runtime/offline_observation.h"
#include "orpheus_runtime/live_observation.h"

#include <atomic>
#include <algorithm>
#include <chrono>
#include <cerrno>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <string>
#include <thread>
#include <utility>
#include <vector>

void print_usage(const char* prog) {
    std::cerr << "Usage: " << prog << " <plan.json> <component_dir> [--pace] [--probe-interval ms]"
              << "\n       " << prog << " <plan.json> <component_dir> --map"
              << "\n       " << prog << " <plan.json> <component_dir> --load-tuning <file> [--tuning-group <id> ...] [--dump-tuning <new_file>] [--dump-category tuning|runtime|all]"
              << "\n       " << prog << " <plan.json> <component_dir> --resolve <id|0xhex>"
              << "\n       " << prog << " <plan.json> <component_dir> --rw <id> <value> | --rr <id>"
              << "\n       " << prog << " <plan.json> <component_dir> --rwb <id> <n> <v0>... [--run <blocks>] [--rgb <id>]"
              << "\n       " << prog << " <plan.json> <component_dir> --getbulk <node> <key>"
              << "\n       " << prog << " <plan.json> <component_dir> --task <id> <blocks> [--task ...]"
              << "\n       " << prog << " <plan.json> <component_dir> --benchmark-task <id> <blocks>"
              << "\n       " << prog << " <plan.json> <component_dir> [--echo-hook <id>] --msg <hex>"
              << "\n       " << prog << " <plan.json> <component_dir> --observe-config <file.json> --observe-output <new.jsonl> [--bridge-stdio]"
              << "\n       " << prog << " <plan.json> <component_dir> --bridge-stdio --pace --live-observe-config <file.json> --live-observe-output <new.olv>"
              << "\n       " << prog << " <plan.json> <component_dir> --bridge-stdio [--pace]" << std::endl;
}

static const char* id_kind_name(uint32_t kind) {
    switch (kind) {
        case ORPHEUS_ID_RTC: return "RTC";
        case ORPHEUS_ID_TUNE: return "TUNE";
        case ORPHEUS_ID_PROBE: return "PROBE";
        case ORPHEUS_ID_STATE: return "STATE";
        case ORPHEUS_ID_CUSTOM: return "CUSTOM";
        default: return "RESERVED";
    }
}

static const char* data_form_name(uint32_t form) {
    switch (form) {
        case ORPHEUS_FORM_SCALAR: return "SCALAR";
        case ORPHEUS_FORM_BULK: return "BULK";
        case ORPHEUS_FORM_MODULE: return "MODULE";
        default: return "?";
    }
}

/* 内存透明：ID → 类型/长度/基址/偏移（供控制/调试查询） */
static void print_resolved(const OrpheusResolvedData& d) {
    std::cout << "RESOLVED " << std::hex << "0x" << d.id << std::dec
              << " " << id_kind_name(d.kind)
              << " " << data_form_name(d.form)
              << " type=" << d.type
              << " count=" << d.count
              << " bytes=" << d.byte_size
              << " module=" << d.module_id
              << " slot=" << d.slot
              << " base=" << static_cast<const void*>(d.base)
              << " offset=" << d.offset
              << " node=" << (d.node ? d.node : "")
              << " key=" << (d.key ? d.key : "")
              << " name=" << (d.name ? d.name : "") << std::endl;
}

static std::string to_hex(const uint8_t* p, size_t n) {
    static const char* digits = "0123456789abcdef";
    std::string s;
    s.reserve(n * 2);
    for (size_t i = 0; i < n; ++i) {
        s.push_back(digits[p[i] >> 4]);
        s.push_back(digits[p[i] & 0xF]);
    }
    return s;
}

static bool from_hex(const std::string& hx, std::vector<uint8_t>* out) {
    if (hx.size() % 2 != 0) return false;
    out->clear();
    auto cv = [](char c) -> int {
        if (c >= '0' && c <= '9') return c - '0';
        if (c >= 'a' && c <= 'f') return c - 'a' + 10;
        if (c >= 'A' && c <= 'F') return c - 'A' + 10;
        return -1;
    };
    for (size_t i = 0; i < hx.size(); i += 2) {
        int hi = cv(hx[i]), lo = cv(hx[i + 1]);
        if (hi < 0 || lo < 0) return false;
        out->push_back(static_cast<uint8_t>((hi << 4) | lo));
    }
    return true;
}

/* 测试用 echo hook：把请求 payload 原样作为响应返回（CUSTOM/消息路径验证）。 */
static int echo_hook(void* ctx, uint32_t id, uint32_t event,
                     const OrpheusBlob* req, OrpheusBlob* resp) {
    (void)ctx; (void)id; (void)event;
    if (resp == nullptr) return ORPHEUS_HOOK_HANDLED;  /* notification：处理但不返回 */
    if (req != nullptr && req->len > 0) {
        std::memcpy(const_cast<void*>(resp->data), req->data, req->len);
        resp->len = req->len;
    } else {
        resp->len = 0;
    }
    return ORPHEUS_HOOK_HANDLED;
}

static std::string find_input_node(const orpheus::Plan& plan) {
    for (const auto& kv : plan.node_configs) {
        if (kv.second.component == "orpheus.builtin.wav_in" ||
            kv.second.component == "orpheus.builtin.mp3_in") {
            return kv.first;
        }
    }
    return "";
}

/* 上报全部 PROBE 槽（离线一次性 / 按真实时长播放时周期调用） */
static void dump_probes(orpheus::Runtime& runtime, const orpheus::Plan& plan) {
    for (const auto& node_id : plan.execution_order) {
        auto slots = runtime.probe_slots(node_id);
        for (const orpheus::SlotEntry* e : slots) {
            if (e->count > 1 && e->type == ORPHEUS_VALUE_FLOAT) {
                std::vector<float> values(e->count);
                if (runtime.get_bulk(node_id, e->key, values.data(), values.size()) != ORPHEUS_OK) continue;
                std::cout << "PROBE_JSON " << node_id << " " << e->key << " [";
                for (size_t i = 0; i < values.size(); ++i) {
                    if (i > 0) std::cout << ",";
                    std::cout << values[i];
                }
                std::cout << "]" << std::endl;
                continue;
            }
            OrpheusValue v;
            if (runtime.get_parameter(node_id, e->key, &v) != ORPHEUS_OK) continue;
            if (v.type == ORPHEUS_VALUE_FLOAT) {
                std::cout << "PROBE " << node_id << " " << e->key << " " << v.value.f32 << std::endl;
            } else if (v.type == ORPHEUS_VALUE_INT) {
                std::cout << "PROBE " << node_id << " " << e->key << " " << v.value.i32 << std::endl;
            } else if (v.type == ORPHEUS_VALUE_STRING) {
                std::cout << "PROBE_JSON " << node_id << " " << e->key << " " << v.value.str << std::endl;
            }
        }
    }
}

int main(int argc, char** argv) {
    if (argc < 3) {
        print_usage(argv[0]);
        return 1;
    }

    std::string plan_path = argv[1];
    std::string component_dir = argv[2];
    bool pace = false;
    bool bridge_stdio = false;
    uint32_t probe_interval_ms = 0;
    bool dump_map = false;
    bool have_resolve = false;
    uint32_t resolve_id = 0;
    bool have_rw = false, have_rr = false, have_rwb = false;
    uint32_t rw_id = 0, rr_id = 0, rwb_id = 0;
    std::string rw_value;
    std::vector<std::string> rwb_vals;
    uint32_t run_blocks = 0;
    bool have_gb = false, have_rgb = false;
    std::string gb_node, gb_key;
    uint32_t rgb_id = 0;
    bool have_echo = false, have_msg = false;
    uint32_t echo_id = 0;
    std::vector<std::pair<std::string, std::string>> actions;  // ("msg", hex) / ("run", n)，按命令行顺序执行
    std::vector<std::pair<std::string, uint32_t>> task_runs;
    std::string benchmark_task;
    uint32_t benchmark_blocks = 0;
    std::string load_tuning, dump_tuning, dump_category = "tuning";
    std::string snapshot_start, snapshot_end, tuning_receipt;
    std::string observe_config, observe_output, live_observe_config, live_observe_output;
    std::vector<std::string> tuning_groups;
    for (int i = 3; i < argc; ++i) {
        const std::string arg=argv[i];
        if(arg=="--live-observe-config" || arg=="--live-observe-output") {
            if (i+1 >= argc || !argv[i+1][0] || std::string(argv[i+1]).compare(0,2,"--")==0) return 1;
            auto& value = arg=="--live-observe-config" ? live_observe_config : live_observe_output;
            if (!value.empty()) return 1;
            value=argv[++i];
        } else if(arg=="--observe-config" || arg=="--observe-output") {
            if (i+1 >= argc || !argv[i+1][0] || std::string(argv[i+1]).compare(0,2,"--")==0) return 1;
            auto& value = arg=="--observe-config" ? observe_config : observe_output;
            if (!value.empty()) return 1;
            value=argv[++i];
        } else if(arg=="--load-tuning" || arg=="--dump-tuning" || arg=="--dump-category" || arg=="--tuning-group" || arg=="--snapshot-start" || arg=="--snapshot-end" || arg=="--tuning-receipt") {
            if(i+1>=argc || !argv[i+1][0] || std::string(argv[i+1]).compare(0,2,"--")==0) { std::cerr << "Missing tuning argument: " << arg << std::endl; return 1; }
            const std::string value=argv[++i];
            if(arg=="--load-tuning") { if(!load_tuning.empty()) return 1; load_tuning=value; }
            else if(arg=="--dump-tuning") { if(!dump_tuning.empty()) return 1; dump_tuning=value; }
            else if(arg=="--dump-category") dump_category=value;
            else if(arg=="--snapshot-start") snapshot_start=value;
            else if(arg=="--snapshot-end") snapshot_end=value;
            else if(arg=="--tuning-receipt") tuning_receipt=value;
            else tuning_groups.push_back(value);
        } else if (std::string(argv[i]) == "--pace") {
            pace = true;
        } else if (std::string(argv[i]) == "--bridge-stdio") {
            bridge_stdio = true;
        } else if (std::string(argv[i]) == "--probe-interval" && i + 1 < argc) {
            probe_interval_ms = (uint32_t)std::atoi(argv[++i]);
        } else if (std::string(argv[i]) == "--map") {
            dump_map = true;
        } else if (std::string(argv[i]) == "--resolve" && i + 1 < argc) {
            resolve_id = (uint32_t)std::strtoul(argv[++i], nullptr, 0);
            have_resolve = true;
        } else if (std::string(argv[i]) == "--rw" && i + 2 < argc) {
            rw_id = (uint32_t)std::strtoul(argv[++i], nullptr, 0);
            rw_value = argv[++i];
            have_rw = true;
        } else if (std::string(argv[i]) == "--rr" && i + 1 < argc) {
            rr_id = (uint32_t)std::strtoul(argv[++i], nullptr, 0);
            have_rr = true;
        } else if (std::string(argv[i]) == "--rwb") {
            if (i + 2 >= argc) {
                std::cerr << "ERR RWB 参数不足" << std::endl;
                return 1;
            }
            rwb_id = (uint32_t)std::strtoul(argv[++i], nullptr, 0);
            char* end = nullptr;
            errno = 0;
            const char* text = argv[++i];
            long long n = std::strtoll(text, &end, 10);
            if (errno || end == text || *end || n <= 0 || n > argc - i - 1) {
                std::cerr << "ERR RWB 无效的元素数量" << std::endl;
                return 1;
            }
            for (long long k = 0; k < n; ++k) {
                rwb_vals.push_back(argv[++i]);
            }
            have_rwb = true;
        } else if (std::string(argv[i]) == "--run" && i + 1 < argc) {
            run_blocks = (uint32_t)std::atoi(argv[++i]);
            actions.push_back({"run", std::to_string(run_blocks)});
        } else if (std::string(argv[i]) == "--task" && i + 2 < argc) {
            std::string task_id = argv[++i];
            uint32_t blocks = (uint32_t)std::atoi(argv[++i]);
            task_runs.push_back({task_id, blocks});
        } else if (std::string(argv[i]) == "--benchmark-task" && i + 2 < argc) {
            benchmark_task = argv[++i];
            benchmark_blocks = (uint32_t)std::atoi(argv[++i]);
        } else if (std::string(argv[i]) == "--getbulk" && i + 2 < argc) {
            gb_node = argv[++i];
            gb_key = argv[++i];
            have_gb = true;
        } else if (std::string(argv[i]) == "--rgb" && i + 1 < argc) {
            rgb_id = (uint32_t)std::strtoul(argv[++i], nullptr, 0);
            have_rgb = true;
        } else if (std::string(argv[i]) == "--echo-hook" && i + 1 < argc) {
            echo_id = (uint32_t)std::strtoul(argv[++i], nullptr, 0);
            have_echo = true;
        } else if (std::string(argv[i]) == "--msg" && i + 1 < argc) {
            actions.push_back({"msg", argv[++i]});
            have_msg = true;
        }
    }

    if (observe_config.empty() != observe_output.empty() || (!observe_config.empty() &&
        (pace || probe_interval_ms || dump_map || have_resolve || have_rw || have_rr || have_rwb ||
         have_gb || have_rgb || have_echo || have_msg || run_blocks || !task_runs.empty() ||
         !benchmark_task.empty() || !dump_tuning.empty() || observe_config == observe_output))) {
        std::cerr << "Observation requires both files and an unpaced offline run without other commands" << std::endl;
        return 1;
    }
    if (live_observe_config.empty() != live_observe_output.empty() || (!live_observe_config.empty() &&
        (!pace || !bridge_stdio || !observe_config.empty() || probe_interval_ms || dump_map ||
         have_resolve || have_rw || have_rr || have_rwb || have_gb || have_rgb || have_echo ||
         have_msg || run_blocks || !task_runs.empty() || !benchmark_task.empty() ||
         !dump_tuning.empty() || live_observe_config == live_observe_output))) {
        std::cerr << "Live observation requires both files and a paced bridge-stdio run without other commands" << std::endl;
        return 1;
    }
    if(!tuning_groups.empty() && load_tuning.empty()) { std::cerr << "--tuning-group requires --load-tuning" << std::endl; return 1; }
    if(dump_category!="tuning" && dump_tuning.empty() && snapshot_start.empty() && snapshot_end.empty()) { std::cerr << "--dump-category requires --dump-tuning" << std::endl; return 1; }
    if(!dump_tuning.empty() && dump_tuning==load_tuning) { std::cerr << "Dump must use a new output file" << std::endl; return 1; }
    try {
        orpheus::Plan plan = orpheus::Plan::load_from_file(plan_path);

        orpheus::Runtime runtime;
        int rc = runtime.load_plan(plan, component_dir);
        if (rc != 0) {
            std::cerr << "Failed to load plan: " << rc << std::endl;
            if(!load_tuning.empty()) orpheus::write_tuning_receipt(tuning_receipt,"failed","Failed to load plan: "+std::to_string(rc));
            if (bridge_stdio) {
                std::atomic<bool> diagnostic_running{true};
                orpheus::RuntimeBridgeEndpoint endpoint(runtime,plan,diagnostic_running);
                return endpoint.serve_stdio();
            }
            return 1;
        }

        if(!load_tuning.empty() || !dump_tuning.empty()) {
            std::string report,error;
            if(!orpheus::startup_tuning(runtime,plan_path,load_tuning,tuning_groups,dump_tuning,dump_category,report,error)) {
                std::cerr << "TUNING startup failed: " << error << std::endl;
                if(!load_tuning.empty()) orpheus::write_tuning_receipt(tuning_receipt,"failed",error);
                return 1;
            }
            std::cerr << report << std::endl;
            if(!load_tuning.empty() && !orpheus::write_tuning_receipt(tuning_receipt,"loaded",report)) return 1;
        }
        if(!snapshot_start.empty()) orpheus::try_tuning_snapshot(runtime,plan_path,snapshot_start,dump_category,"cold_start");
        std::unique_ptr<orpheus::OfflineRecording> observation;
        if (!observe_config.empty()) {
            observation.reset(new orpheus::OfflineRecording(runtime, plan, observe_config, observe_output));
            if (!runtime.set_offline_observer(observation.get())) return 1;
        }
        std::unique_ptr<orpheus::LiveRecording> live_observation;
        if (!live_observe_config.empty()) {
            live_observation.reset(new orpheus::LiveRecording(runtime,plan,live_observe_config,live_observe_output));
            if (!runtime.set_offline_observer(live_observation.get())) return 1;
        }
        if (!task_runs.empty()) {
            for (const auto& run : task_runs) {
                for (uint32_t i = 0; i < run.second; ++i) {
                    rc = runtime.process_task(run.first, 0);
                    if (rc != ORPHEUS_OK) {
                        std::cerr << "Task failed: " << run.first << " rc=" << rc << std::endl;
                        return 1;
                    }
                }
            }
            return 0;
        }
        if (!benchmark_task.empty() && benchmark_blocks > 0) {
            std::vector<double> samples;
            samples.reserve(benchmark_blocks);
            for (uint32_t i = 0; i < benchmark_blocks; ++i) {
                const auto started = std::chrono::steady_clock::now();
                rc = runtime.process_task(benchmark_task, 0);
                const auto finished = std::chrono::steady_clock::now();
                if (rc != ORPHEUS_OK) return 1;
                samples.push_back(std::chrono::duration<double, std::micro>(finished - started).count());
            }
            std::sort(samples.begin(), samples.end());
            auto percentile = [&](double p) {
                const size_t index = static_cast<size_t>((samples.size() - 1) * p);
                return samples[index];
            };
            std::cout << "BENCHMARK task=" << benchmark_task
                      << " blocks=" << benchmark_blocks
                      << " p50_us=" << percentile(0.50)
                      << " p95_us=" << percentile(0.95)
                      << " p99_us=" << percentile(0.99)
                      << " max_us=" << samples.back() << std::endl;
            return 0;
        }

        if (dump_map) {
            std::vector<OrpheusResolvedData> all;
            runtime.resolve_all(&all);
            for (const auto& d : all) print_resolved(d);
            return 0;
        }
        if (have_resolve) {
            OrpheusResolvedData d;
            if (runtime.resolve(resolve_id, &d) == ORPHEUS_OK) {
                print_resolved(d);
            } else {
                std::cout << "ERR RESOLVE " << std::hex << "0x" << resolve_id << std::dec << std::endl;
            }
            return 0;
        }
        if (have_echo) {
            runtime.register_hook(echo_id, echo_hook, nullptr);
        }
        if (bridge_stdio) {
            /* stdout 独占长度前缀 Bridge 帧；诊断信息写 stderr。 */
            std::cout.rdbuf(std::cerr.rdbuf());
            std::atomic<bool> running{true};
            std::atomic<int> process_result{ORPHEUS_OK};
            std::atomic<bool> completed{false};
            std::atomic<bool> completed_full{false};
            std::atomic<uint64_t> observed_processed{0};
            const uint32_t tick = plan.schedule_tick > 0 ? plan.schedule_tick : plan.block_size;
            std::thread process_thread([&]() {
                uint32_t processed = 0;
                uint32_t total = plan.duration_frames > 0
                    ? plan.duration_frames : plan.sample_rate * 10;
                const std::string file_node=find_input_node(plan);
                if(!file_node.empty()) {
                    const auto& cfg=plan.node_configs.at(file_node);
                    auto path=cfg.params.find("file_path");
                    if(cfg.component=="orpheus.builtin.mp3_in") {
                        OrpheusValue value{};
                        if(runtime.get_parameter(file_node,"total_frames",&value)==ORPHEUS_OK && value.type==ORPHEUS_VALUE_INT && value.value.i32>0)
                            total=(uint32_t)value.value.i32;
                    } else if(path!=cfg.params.end() && !path->second.empty()) {
                        std::vector<float> samples; orpheus::WavInfo info;
                        if(orpheus::wav_read_f32(path->second,samples,info) && info.total_frames)
                            total=info.total_frames;
                    }
                }
                if (observation && observation->requested_frames())
                    total = file_node.empty() ? observation->requested_frames() : std::min(total, observation->requested_frames());
                const auto started = std::chrono::steady_clock::now();
                while (running && processed < total) {
                    uint32_t frames = std::min(tick, total - processed);
                    int result = runtime.process_block(frames);
                    if (result != ORPHEUS_OK) {
                        if(process_result==ORPHEUS_OK) process_result=result;
                    }
                    processed += frames;
                    if (pace) {
                        const double target_ms = (double)processed / plan.sample_rate * 1000.0;
                        const double elapsed_ms = std::chrono::duration<double, std::milli>(
                            std::chrono::steady_clock::now() - started).count();
                        if (target_ms - elapsed_ms > 1.0) {
                            std::this_thread::sleep_for(std::chrono::milliseconds(
                                (long)(target_ms - elapsed_ms)));
                        }
                    }
                }
                observed_processed=processed;
                completed_full=(processed>=total);
                completed=true;
            });
            orpheus::RuntimeBridgeEndpoint endpoint(runtime, plan, running, &completed);
            std::cerr << "LOG bridge ready (protocol=" << ORPHEUS_BRIDGE_PROTOCOL_VERSION
                      << ", id_count=" << plan.id_map.size() << ")" << std::endl;
            int bridge_result = endpoint.serve_stdio();
            running = false;
            if (process_thread.joinable()) process_thread.join();
            bool observation_saved = true;
            if (observation) {
                runtime.set_offline_observer(nullptr);
                observation_saved = observation->finish(observed_processed.load(),completed_full.load(),process_result.load());
            }
            if (live_observation) {
                runtime.set_offline_observer(nullptr);
                if (!live_observation->finish(observed_processed.load(),completed_full.load(),process_result.load()))
                    std::cerr << "Live observation could not finalize artifact" << std::endl;
            }
            if(completed_full && process_result==ORPHEUS_OK && !snapshot_end.empty()){
                runtime.quiesce();
                orpheus::try_tuning_snapshot(runtime,plan_path,snapshot_end,dump_category,"post_run");
            }
            return bridge_result == ORPHEUS_OK && process_result == ORPHEUS_OK && observation_saved ? 0 : 1;
        }
        if (have_msg) {
            for (const auto& act : actions) {
                if (act.first == "run") {
                    int n = std::atoi(act.second.c_str());
                    const uint32_t tick = plan.schedule_tick > 0 ? plan.schedule_tick : plan.block_size;
                    for (int i = 0; i < n; ++i) {
                        if (runtime.process_block(tick) != 0) return 1;
                    }
                    continue;
                }
                std::vector<uint8_t> in;
                if (!from_hex(act.second, &in)) {
                    std::cout << "ERR MSG hex" << std::endl;
                    return 1;
                }
                uint8_t out[65536];
                size_t out_len = 0;
                if (runtime.message(in.data(), in.size(), out, sizeof(out), &out_len) != 0) {
                    std::cout << "ERR MSG dispatch" << std::endl;
                    return 1;
                }
                if (out_len == 0) {
                    std::cout << "MSGNONE" << std::endl;
                } else {
                    std::cout << "MSGRSP " << to_hex(out, out_len) << std::endl;
                }
            }
            return 0;
        }
        bool did_id_cmd = false;
        if (have_rw) {
            OrpheusValue v;
            char* end = nullptr;
            float f = std::strtof(rw_value.c_str(), &end);
            if (end != rw_value.c_str() && end && *end == '\0') {
                v.type = ORPHEUS_VALUE_FLOAT;
                v.value.f32 = f;
            } else {
                v.type = ORPHEUS_VALUE_STRING;
                v.value.str = rw_value.c_str();
            }
            int r = runtime.write_id(rw_id, v);
            std::cout << (r == ORPHEUS_OK ? "OK RW " : "ERR RW ")
                      << std::hex << "0x" << rw_id << std::dec << std::endl;
            did_id_cmd = true;
        }
        if (have_rwb) {
            OrpheusResolvedData d;
            if (runtime.resolve(rwb_id, &d) != ORPHEUS_OK ||
                d.form != ORPHEUS_FORM_BULK || rwb_vals.size() > d.count ||
                (d.type != ORPHEUS_VALUE_INT && d.type != ORPHEUS_VALUE_FLOAT)) {
                std::cerr << "ERR RWB 无效的槽类型或元素数量" << std::endl;
                return 1;
            }
            std::vector<uint32_t> words(rwb_vals.size());
            for (size_t k = 0; k < rwb_vals.size(); ++k) {
                const char* text = rwb_vals[k].c_str();
                char* end = nullptr;
                errno = 0;
                if (d.type == ORPHEUS_VALUE_INT) {
                    long long value = std::strtoll(text, &end, 10);
                    if (errno || end == text || *end || value < INT32_MIN || value > INT32_MAX) {
                        std::cerr << "ERR RWB 需要 int32 整数" << std::endl;
                        return 1;
                    }
                    int32_t integer = static_cast<int32_t>(value);
                    std::memcpy(&words[k], &integer, sizeof(integer));
                } else {
                    float value = std::strtof(text, &end);
                    if (errno || end == text || *end) {
                        std::cerr << "ERR RWB 无效的 float32 数值" << std::endl;
                        return 1;
                    }
                    std::memcpy(&words[k], &value, sizeof(value));
                }
            }
            int r = runtime.write_bulk_id(rwb_id, words.data(), words.size());
            std::cout << (r == ORPHEUS_OK ? "OK RWB " : "ERR RWB ")
                      << std::hex << "0x" << rwb_id << std::dec << std::endl;
            if (r != ORPHEUS_OK) return 1;
            did_id_cmd = true;
        }
        if (run_blocks > 0 && (did_id_cmd || !load_tuning.empty())) {
            did_id_cmd = true;
            const uint32_t tick = plan.schedule_tick > 0 ? plan.schedule_tick : plan.block_size;
            for (uint32_t i = 0; i < run_blocks; ++i) {
                if (runtime.process_block(tick) != 0) return 1;
            }
        }
        if (have_rr) {
            OrpheusValue v;
            int r = runtime.read_id(rr_id, &v);
            if (r == ORPHEUS_OK) {
                if (v.type == ORPHEUS_VALUE_FLOAT)
                    std::cout << "RVALUE " << std::hex << "0x" << rr_id << std::dec
                              << " " << v.value.f32 << std::endl;
                else if (v.type == ORPHEUS_VALUE_INT)
                    std::cout << "RVALUE " << std::hex << "0x" << rr_id << std::dec
                              << " " << v.value.i32 << std::endl;
                else if (v.type == ORPHEUS_VALUE_STRING)
                    std::cout << "RVALUE " << std::hex << "0x" << rr_id << std::dec
                              << " " << v.value.str << std::endl;
                else
                    std::cout << "RVALUE " << std::hex << "0x" << rr_id << std::dec << " ?" << std::endl;
            } else {
                std::cout << "ERR RR " << std::hex << "0x" << rr_id << std::dec << std::endl;
            }
            did_id_cmd = true;
        }
        if (have_gb || have_rgb) {
            uint32_t id = 0;
            bool have_id = false;
            if (have_rgb) {
                id = rgb_id;
                have_id = true;
            } else {
                have_id = runtime.lookup_id(gb_node, gb_key, &id);
            }
            OrpheusResolvedData d;
            if (!have_id || runtime.resolve(id, &d) != ORPHEUS_OK ||
                d.form != ORPHEUS_FORM_BULK ||
                (d.type != ORPHEUS_VALUE_INT && d.type != ORPHEUS_VALUE_FLOAT)) {
                std::cout << "ERR GETBULK " << std::hex << "0x" << id << std::dec << std::endl;
                return 1;
            } else {
                std::vector<uint32_t> vals(d.count);
                if (runtime.get_bulk_id(id, vals.data(), vals.size()) == ORPHEUS_OK) {
                    std::cout << "BULKVALUE " << std::hex << "0x" << id << std::dec;
                    for (const uint32_t word : vals) {
                        if (d.type == ORPHEUS_VALUE_INT) {
                            int32_t value;
                            std::memcpy(&value, &word, sizeof(value));
                            std::cout << " " << value;
                        } else {
                            float value;
                            std::memcpy(&value, &word, sizeof(value));
                            std::cout << " " << value;
                        }
                    }
                    std::cout << std::endl;
                } else {
                    std::cout << "ERR GETBULK " << std::hex << "0x" << id << std::dec << std::endl;
                    return 1;
                }
            }
            did_id_cmd = true;
        }
        if (did_id_cmd || !dump_tuning.empty()) return 0;

        // Determine total frames from the file input node
        std::string input_node = find_input_node(plan);
        uint32_t total_frames = 0;
        if (!input_node.empty()) {
            const auto& cfg = plan.node_configs.at(input_node);
            auto it = cfg.params.find("file_path");
            std::string input_file = it != cfg.params.end() ? it->second : "";
            if (cfg.component == "orpheus.builtin.mp3_in") {
                OrpheusValue v{};
                if (!input_file.empty() &&
                    runtime.get_parameter(input_node, "total_frames", &v) == ORPHEUS_OK &&
                    v.type == ORPHEUS_VALUE_INT) {
                    total_frames = (uint32_t)v.value.i32;
                    std::cout << "Input: " << input_file << " " << total_frames
                              << " frames (mp3, resampled to graph rate)" << std::endl;
                }
            } else if (!input_file.empty()) {
                std::vector<float> samples;
                orpheus::WavInfo info;
                if (orpheus::wav_read_f32(input_file, samples, info)) {
                    total_frames = info.total_frames;
                    std::cout << "Input: " << input_file << " " << info.total_frames
                              << " frames @ " << info.sample_rate << " Hz" << std::endl;
                }
            }
        }

        if (total_frames == 0) {
            total_frames = plan.duration_frames > 0
                ? plan.duration_frames
                : plan.sample_rate * 10;  // 10 seconds default（按图采样率）
        }

        // 静态调度：按编译器推导的主步长推进（旧 plan 回退 plan.block_size）。
        if (observation && observation->requested_frames())
            total_frames = input_node.empty() ? observation->requested_frames() : std::min(total_frames, observation->requested_frames());
        uint32_t block_size = plan.schedule_tick > 0 ? plan.schedule_tick : plan.block_size;
        uint32_t processed = 0;
        std::atomic<bool> probes_running{true};
        std::thread probe_thread;
        if (probe_interval_ms > 0) {
            probe_thread = std::thread([&]() {
                while (probes_running) {
                    std::this_thread::sleep_for(std::chrono::milliseconds(probe_interval_ms));
                    if (!probes_running) break;
                    dump_probes(runtime, plan);
                }
            });
        }
        auto t_start = std::chrono::steady_clock::now();
        while (processed < total_frames) {
            uint32_t this_block = block_size;
            if (processed + this_block > total_frames) {
                this_block = total_frames - processed;
            }
            rc = runtime.process_block(this_block);
            if (rc != 0) {
                std::cerr << "Process block failed: " << rc << std::endl;
                if (observation) {
                    runtime.set_offline_observer(nullptr);
                    observation->finish(processed,false,rc);
                }
                return 1;
            }
            processed += this_block;
            if (pace) {
                /* 按真实时长播放：处理完的音频时长 ≈ 墙钟流逝时间 */
                double target_ms = (double)processed / (double)plan.sample_rate * 1000.0;
                double elapsed = std::chrono::duration<double, std::milli>(
                    std::chrono::steady_clock::now() - t_start).count();
                double slp = target_ms - elapsed;
                if (slp > 1.0) {
                    std::this_thread::sleep_for(std::chrono::milliseconds((long)slp));
                }
            }
        }
        probes_running = false;
        if (probe_thread.joinable()) probe_thread.join();

        if (observation) {
            runtime.set_offline_observer(nullptr);
            if (!observation->finish(processed,true,ORPHEUS_OK)) return 1;
        }
        std::cout << "Processed " << processed << " frames" << std::endl;
        dump_probes(runtime, plan);
        if(!snapshot_end.empty()){runtime.quiesce();orpheus::try_tuning_snapshot(runtime,plan_path,snapshot_end,dump_category,"post_run");}
    } catch (const std::exception& e) {
        std::cerr << "Error: " << e.what() << std::endl;
        return 1;
    }

    return 0;
}
