#include "orpheus_audio_output.h"
#define MINIAUDIO_IMPLEMENTATION
#include "miniaudio.h"
#include "orpheus_host_audio.h"

#include "orpheus_runtime/plan.h"
#include "orpheus_runtime/runtime.h"
#include "orpheus_runtime/tuning_cli_io.h"
#include "orpheus_runtime/runtime_tuning.h"
#include "orpheus_runtime/runtime_bridge.h"

#include <atomic>
#include <chrono>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <string>
#include <thread>
#include <vector>
#include <fstream>
#include <cmath>
#include <memory>

struct HostContext {
    orpheus::Runtime* runtime;
    OrpheusBuffer* device_in_buf;
    OrpheusBuffer* device_out_buf;
    const OrpheusChainNode* output_status = nullptr;
    uint32_t in_channels;   // capture side channels (device_in port)
    uint32_t out_channels;  // playback side channels (device_out port)
    uint32_t buffer_size;   // async ring buffer capacity in frames (0 = auto: sample_rate/10)
    uint32_t block_size;  // graph buffers are sized for this; chunk larger device periods
    ma_pcm_rb* rb;        // async bridge: ring buffer from capture to playback device
    uint32_t rb_capacity = 0;   // ring buffer capacity in frames (0 if no async bridge)
    std::atomic<uint32_t> rb_level{0}; // last consumer-side ring level; Bridge only reads this atomic
    std::atomic<uint32_t> underruns{0};  // playback starved (rb empty)
    std::atomic<uint32_t> overruns{0};   // capture dropped (rb full, clock drift)
    std::atomic<bool> primed{false};     // async bridge: capture pre-filled the cushion?
    std::vector<uint8_t> launch_plan;
    uint32_t sample_rate=48000;
    bool hot_supported=false;
    orpheus::TuningSwitchController switcher;
    // Retain this even after timeout/unknown, until callbacks stop.
    std::unique_ptr<orpheus::PreparedHotTuning> hot_pending;
    uint32_t prime_target{0};             // frames the buffer must reach before playback consumes
};

// ---------------------------------------------------------------- helpers

static std::string get_param(const orpheus::Plan& plan, const std::string& node_id,
                             const std::string& param, const std::string& fallback = "") {
    auto it = plan.node_configs.find(node_id);
    if (it == plan.node_configs.end()) return fallback;
    auto pit = it->second.params.find(param);
    return pit != it->second.params.end() ? pit->second : fallback;
}

static int list_devices() {
    ma_context ctx;
    if (ma_context_init(NULL, 0, NULL, &ctx) != MA_SUCCESS) {
        std::cerr << "Failed to init audio context" << std::endl;
        return 1;
    }
    ma_device_info* pPlayback = nullptr;
    ma_device_info* pCapture = nullptr;
    ma_uint32 playbackCount = 0, captureCount = 0;
    ma_result r = ma_context_get_devices(&ctx, &pPlayback, &playbackCount, &pCapture, &captureCount);
    if (r != MA_SUCCESS) {
        std::cerr << "Failed to enumerate devices" << std::endl;
        ma_context_uninit(&ctx);
        return 1;
    }
    std::cout << "{\"playback\":[";
    for (ma_uint32 i = 0; i < playbackCount; ++i) {
        std::cout << (i ? "," : "") << "{\"name\":\"" << pPlayback[i].name
                  << "\",\"default\":" << (pPlayback[i].isDefault ? "true" : "false") << "}";
    }
    std::cout << "],\"capture\":[";
    for (ma_uint32 i = 0; i < captureCount; ++i) {
        std::cout << (i ? "," : "") << "{\"name\":\"" << pCapture[i].name
                  << "\",\"default\":" << (pCapture[i].isDefault ? "true" : "false") << "}";
    }
    std::cout << "]}" << std::endl;
    ma_context_uninit(&ctx);
    return 0;
}

// Find a device id by case-insensitive substring of its name. Returns false if no match.
static bool find_device_id(ma_device_type type, const std::string& match, ma_device_id* outId) {
    if (match.empty()) return false;
    ma_context ctx;
    if (ma_context_init(NULL, 0, NULL, &ctx) != MA_SUCCESS) return false;
    ma_device_info* pPlayback = nullptr;
    ma_device_info* pCapture = nullptr;
    ma_uint32 playbackCount = 0, captureCount = 0;
    bool found = false;
    if (ma_context_get_devices(&ctx, &pPlayback, &playbackCount, &pCapture, &captureCount) == MA_SUCCESS) {
        ma_device_info* infos = (type == ma_device_type_playback) ? pPlayback : pCapture;
        ma_uint32 count = (type == ma_device_type_playback) ? playbackCount : captureCount;
        std::string needle = match;
        for (auto& c : needle) c = (char)tolower((unsigned char)c);
        for (ma_uint32 i = 0; i < count && !found; ++i) {
            std::string name = infos[i].name;
            for (auto& c : name) c = (char)tolower((unsigned char)c);
            if (name.find(needle) != std::string::npos) {
                *outId = infos[i].id;
                found = true;
            }
        }
    }
    ma_context_uninit(&ctx);
    return found;
}

// Query device native formats and report whether the requested channels and
// sample rate are natively supported (0), require miniaudio conversion (1), or
// could not be determined (2). msg receives a human-readable summary.
static int check_device_caps(ma_device_type type, const ma_device_id* pId,
                             uint32_t channels, uint32_t sample_rate,
                             std::string& msg) {
    msg.clear();
    ma_context ctx;
    if (ma_context_init(NULL, 0, NULL, &ctx) != MA_SUCCESS) {
        msg = "cannot init audio context for capability query";
        return 2;
    }

    ma_device_id default_id;
    const ma_device_id* query_id = pId;
    if (query_id == nullptr) {
        ma_device_info* pPlay = nullptr;
        ma_device_info* pCap = nullptr;
        ma_uint32 nPlay = 0, nCap = 0;
        if (ma_context_get_devices(&ctx, &pPlay, &nPlay, &pCap, &nCap) == MA_SUCCESS) {
            ma_device_info* infos = (type == ma_device_type_playback) ? pPlay : pCap;
            ma_uint32 count = (type == ma_device_type_playback) ? nPlay : nCap;
            for (ma_uint32 i = 0; i < count; ++i) {
                if (infos[i].isDefault) {
                    default_id = infos[i].id;
                    query_id = &default_id;
                    break;
                }
            }
        }
    }

    ma_device_info info;
    ma_result r = ma_context_get_device_info(&ctx, type, query_id, &info);
    ma_context_uninit(&ctx);
    if (r != MA_SUCCESS) {
        msg = "device capability info unavailable";
        return 2;
    }

    std::string devname = info.name;
    if (info.nativeDataFormatCount == 0) {
        msg = devname + ": no native format info (conversion handled automatically)";
        return 2;
    }

    bool native = false, ch_any = false, rate_any = false;
    for (ma_uint32 i = 0; i < info.nativeDataFormatCount; ++i) {
        const auto& f = info.nativeDataFormats[i];
        bool e_ch = (f.channels == 0 || f.channels == channels);
        bool e_rate = (f.sampleRate == 0 || f.sampleRate == sample_rate);
        if (e_ch) ch_any = true;
        if (e_rate) rate_any = true;
        if (e_ch && e_rate) { native = true; break; }
    }

    if (native) {
        msg = devname + ": native support";
        return 0;
    }
    msg = devname + ": device will convert (";
    if (!ch_any && !rate_any) {
        msg += "channels " + std::to_string(channels) + ", rate " + std::to_string(sample_rate) + "Hz";
    } else if (!ch_any) {
        msg += "channels -> " + std::to_string(channels);
    } else {
        msg += "rate -> " + std::to_string(sample_rate) + "Hz";
    }
    msg += ")";
    return 1;
}

// ---------------------------------------------------------------- callbacks

// duplex (microphone) mode: capture+playback in one device.
// The device period may exceed the graph block size -> process in chunks.
void data_callback(ma_device* pDevice, void* pOutput, const void* pInput, ma_uint32 frameCount) {
    HostContext* host = (HostContext*)pDevice->pUserData;
    if (!host || !host->runtime) return;

    float* out = (float*)pOutput;
    const float* in = (const float*)pInput;
    uint32_t in_ch = host->in_channels;
    uint32_t out_ch = host->out_channels;
    uint32_t bs = host->block_size > 0 ? host->block_size : frameCount;

    for (ma_uint32 done = 0; done < frameCount; done += bs) {
        uint32_t n = (uint32_t)((frameCount - done) < bs ? (frameCount - done) : bs);
        if (host->device_in_buf && in) {
            std::memcpy(host->device_in_buf->data, in + (size_t)done * in_ch, n * in_ch * sizeof(float));
            host->device_in_buf->frame_count = n;
        }
        if(host->hot_supported)host->switcher.before_block();
        const int process_result = host->runtime->process_block(n);
        if (out && (host->output_status ? !host->runtime->output_current(host->output_status) : process_result != ORPHEUS_OK)) {
            std::memset(out + (size_t)done * out_ch, 0, n * out_ch * sizeof(float));
        } else if (host->device_out_buf && out) {
            orpheus_copy_audio_output(out + (size_t)done * out_ch, n, out_ch, host->device_out_buf);
        } else if (out) {
            std::memset(out + (size_t)done * out_ch, 0, n * out_ch * sizeof(float));
        }
        if(host->hot_supported)host->switcher.after_block(
            out?out+(size_t)done*out_ch:nullptr,n,out_ch,process_result==ORPHEUS_OK);
    }
}

// async bridge: capture side pushes input into the ring buffer (any capture source)
void rb_capture_callback(ma_device* pDevice, void* pOutput, const void* pInput, ma_uint32 frameCount) {
    (void)pOutput;
    HostContext* host = (HostContext*)pDevice->pUserData;
    if (!host || !host->rb || !pInput) return;
    if (orpheus_pcm_rb_write_f32(host->rb, (const float*)pInput, frameCount) < frameCount)
        host->overruns++;
}

// async bridge: playback side is the master clock; pull input from the ring buffer
void rb_playback_callback(ma_device* pDevice, void* pOutput, const void* pInput, ma_uint32 frameCount) {
    (void)pInput;
    HostContext* host = (HostContext*)pDevice->pUserData;
    if (!host || !host->runtime) return;
    float* out = (float*)pOutput;
    uint32_t in_ch = host->in_channels;
    uint32_t out_ch = host->out_channels;
    uint32_t bs = host->block_size > 0 ? host->block_size : frameCount;

    // Priming: the ring buffer starts empty. Wait for capture to pre-fill a cushion
    // (prime_target frames) before playback consumes, otherwise playback starves on a
    // near-empty buffer and chronic underruns occur even when capture/playback rates match.
    if (host->rb && host->prime_target > 0 && !host->primed.load(std::memory_order_relaxed)) {
        const uint32_t level = ma_pcm_rb_available_read(host->rb);
        host->rb_level.store(level, std::memory_order_relaxed);
        if (level < host->prime_target) {
            std::memset(out, 0, (size_t)frameCount * out_ch * sizeof(float));
            return;
        }
        host->primed.store(true, std::memory_order_relaxed);
    }

    for (ma_uint32 done = 0; done < frameCount; done += bs) {
        uint32_t n = (uint32_t)((frameCount - done) < bs ? (frameCount - done) : bs);
        if (host->device_in_buf) {
            float* buf = (float*)host->device_in_buf->data;
            ma_uint32 got = host->rb ? orpheus_pcm_rb_read_f32(host->rb, buf, n) : 0;
            if (host->rb)
                host->rb_level.store(ma_pcm_rb_available_read(host->rb), std::memory_order_relaxed);
            if (got < n) {
                host->underruns++;
                std::memset(buf + (size_t)got * in_ch, 0, (n - got) * in_ch * sizeof(float));
            }
            host->device_in_buf->frame_count = n;
        }
        if(host->hot_supported)host->switcher.before_block();
        const int process_result = host->runtime->process_block(n);
        if (out && (host->output_status ? !host->runtime->output_current(host->output_status) : process_result != ORPHEUS_OK)) {
            std::memset(out + (size_t)done * out_ch, 0, n * out_ch * sizeof(float));
        } else if (host->device_out_buf && out) {
            orpheus_copy_audio_output(out + (size_t)done * out_ch, n, out_ch, host->device_out_buf);
        } else if (out) {
            std::memset(out + (size_t)done * out_ch, 0, n * out_ch * sizeof(float));
        }
        if(host->hot_supported)host->switcher.after_block(
            out?out+(size_t)done*out_ch:nullptr,n,out_ch,process_result==ORPHEUS_OK);
    }
}

// The control thread never reads the live ring indices or samples directly.
// rb_level is measured by the existing consumer after each playback read.
static int host_audio_status(void* context, OrpheusBridgeHostAudioStatus* out) {
    if (context == nullptr || out == nullptr) return ORPHEUS_ERR_INVALID_ARG;
    const auto* host = static_cast<const HostContext*>(context);
    out->bridge = host->rb != nullptr;
    out->primed = out->bridge && (host->prime_target == 0 || host->primed.load(std::memory_order_relaxed));
    out->level = out->bridge ? host->rb_level.load(std::memory_order_relaxed) : 0u;
    out->capacity = out->bridge ? host->rb_capacity : 0u;
    out->underruns = host->underruns.load(std::memory_order_relaxed);
    out->overruns = host->overruns.load(std::memory_order_relaxed);
    return ORPHEUS_OK;
}

// Bridge owns this control thread; request is a single host operation, not
// N separately timed messages. Preparation/logging/waiting stay off audio.
static int host_hot_tuning(void* context,const uint8_t* path,size_t n,OrpheusBridgeHotTuningResult* result){
    if(!context||!path||!n||!result)return ORPHEUS_ERR_INVALID_ARG;
    auto& host=*static_cast<HostContext*>(context);
    *result={1u,0u,0u};
    if(!host.hot_supported||!host.runtime->ready()||host.runtime->quiesced())return ORPHEUS_OK;
    const auto state=host.switcher.state();
    if(state==orpheus::HotSwitchState::fault_muted||
       (host.hot_pending&&state!=orpheus::HotSwitchState::complete)){
        result->status=3u;return ORPHEUS_OK;
    }
    try{
        auto next=std::unique_ptr<orpheus::PreparedHotTuning>(new orpheus::PreparedHotTuning);
        std::string error;
        if(!orpheus::prepare_hot_tuning(*host.runtime,host.launch_plan,
                                      std::string(reinterpret_cast<const char*>(path),n),
                                      host.sample_rate,*next,error)){
            std::cerr<<"TUNING hot rejected: "<<error<<std::endl;return ORPHEUS_OK;
        }
        if(!host.switcher.begin(orpheus::HotScalarTransaction::commit,&next->transaction,
                               (host.sample_rate+49u)/50u,next->settle_frames)){
            result->status=3u;host.switcher.request_fault();return ORPHEUS_OK;
        }
        // The controller may have already observed the published context. Ownership
        // transfer is noexcept and retains the exact heap address.
        host.hot_pending=std::move(next);
        const auto deadline=std::chrono::steady_clock::now()+std::chrono::seconds(15);
        do{
            auto st=host.switcher.state();
            if(st==orpheus::HotSwitchState::complete||st==orpheus::HotSwitchState::fault_muted){
                const auto r=host.switcher.result();
                result->status=static_cast<uint32_t>(r.status);result->written=r.written;result->verified=r.verified;
                std::cerr<<"TUNING hot result status="<<result->status<<" writes="<<result->written<<" verified="<<result->verified<<std::endl;
                return ORPHEUS_OK;
            }
            std::this_thread::sleep_for(std::chrono::milliseconds(1));
        }while(std::chrono::steady_clock::now()<deadline);
        // Even if a callback resumes late, it cannot start/release the switch.
        host.switcher.request_fault();result->status=3u;
        std::cerr<<"TUNING hot deadline: mute requested, completion unknown; restart host"<<std::endl;
        return ORPHEUS_OK;
    }catch(const std::exception& e){
        // Preparation errors happen before publication. A published operation
        // always retains its storage. Fail safely if unexpected control error.
        if(host.switcher.state()!=orpheus::HotSwitchState::idle&&host.switcher.state()!=orpheus::HotSwitchState::complete){
            host.switcher.request_fault();result->status=3u;
        }
        std::cerr<<"TUNING hot error: "<<e.what()<<std::endl;return ORPHEUS_OK;
    }
}

// Explicit no-device integration fixture. It runs the identical device callback
// with synthetic PCM on a paced worker and writes the returned PCM outside the
// callback. Nothing here enumerates, opens or plays through a real soundcard.
static int paced_pcm_fixture(HostContext& host,const orpheus::Plan& plan,const std::string& path,bool ring){
    if(!host.hot_supported||!host.device_in_buf||!host.device_out_buf)return 1;
    {std::ifstream existing(path,std::ios::binary);if(existing)return 1;}
    std::ofstream out(path,std::ios::binary|std::ios::trunc);if(!out)return 1;
    const uint32_t bs=host.block_size;
    if(!bs||bs>65536||!host.in_channels||!host.out_channels)return 1;
    std::vector<float> input(size_t(bs)*host.in_channels),output(size_t(bs)*host.out_channels);
    ma_pcm_rb rb{};
    if(ring){
        if(ma_pcm_rb_init(ma_format_f32,host.in_channels,bs*16u,nullptr,nullptr,&rb)!=MA_SUCCESS)return 1;
        host.rb=&rb;host.rb_capacity=bs*16u;host.prime_target=bs*3u;
        for(uint32_t i=0;i<3;++i)orpheus_pcm_rb_write_f32(&rb,input.data(),bs);
    }
    ma_device fake{};fake.pUserData=&host;
    std::atomic<bool> running{true},failed{false};
    orpheus::RuntimeBridgeEndpoint endpoint(*host.runtime,plan,running,nullptr,&host,host_audio_status,host_hot_tuning);
    std::thread worker([&](){
        uint64_t frame=0;
        const auto period=std::chrono::duration<double>(double(bs)/host.sample_rate);
        auto next=std::chrono::steady_clock::now();
        while(running.load(std::memory_order_acquire)){
            for(uint32_t i=0;i<bs;++i){
                const double t=double(frame+i)/host.sample_rate;
                for(uint32_t c=0;c<host.in_channels;++c)
                    input[size_t(i)*host.in_channels+c]=float(0.05*std::sin(6.283185307179586*100*t)+0.05*std::sin(6.283185307179586*(c?2111:1000)*t));
            }
            if(ring){
                rb_capture_callback(&fake,nullptr,input.data(),bs);
                rb_playback_callback(&fake,output.data(),nullptr,bs);
            }else data_callback(&fake,output.data(),input.data(),bs);
            out.write(reinterpret_cast<const char*>(output.data()),static_cast<std::streamsize>(output.size()*sizeof(float)));
            if(!out){failed.store(true);host.switcher.request_fault();}
            frame+=bs;next+=std::chrono::duration_cast<std::chrono::steady_clock::duration>(period);
            std::this_thread::sleep_until(next);
        }
    });
    const int rc=endpoint.serve_stdio();
    running.store(false,std::memory_order_release);
    worker.join(); // No callback accesses endpoint or its bulk state after destroy.
    if(ring){ma_pcm_rb_uninit(&rb);host.rb=nullptr;}
    return rc==ORPHEUS_OK&&!failed.load()?0:1;
}

// ---------------------------------------------------------------- main

void print_usage(const char* prog) {
    std::cerr << "Usage: " << prog << " <plan.json> <component_dir> [sample_rate] [block_size]\n"
              << "       " << prog << " --list-devices" << std::endl;
}

int main(int argc, char** argv) {
    // unbuffered stdout: log/probe lines must reach the parent process immediately
    setvbuf(stdout, NULL, _IONBF, 0);
    std::cout << std::unitbuf;

    if (argc < 2) {
        print_usage(argv[0]);
        return 1;
    }
    if (std::string(argv[1]) == "--list-devices") {
        return list_devices();
    }
    /* 正常运行时 stdout 独占二进制 Bridge；宿主/组件日志统一到 stderr。 */
    std::cout.rdbuf(std::cerr.rdbuf());
    if (argc < 3) {
        print_usage(argv[0]);
        return 1;
    }

    std::string plan_path = argv[1];
    std::string component_dir = argv[2];
    int argi=3;
    uint32_t sample_rate=48000,block_size=128;
    if(argi<argc && std::string(argv[argi]).compare(0,2,"--")!=0) sample_rate=(uint32_t)std::atoi(argv[argi++]);
    if(argi<argc && std::string(argv[argi]).compare(0,2,"--")!=0) block_size=(uint32_t)std::atoi(argv[argi++]);
    std::string load_tuning,snapshot_start,tuning_receipt,dump_category="all";
    std::vector<std::string> tuning_groups;
    bool prepare_only=false,test_ring=false;
    std::string test_pcm_clock;
    for(;argi<argc;++argi){
        const std::string arg=argv[argi];
        if(arg=="--prepare-only"){prepare_only=true;continue;}
        if(arg=="--test-ring"){test_ring=true;continue;}
        if(arg!="--load-tuning"&&arg!="--snapshot-start"&&arg!="--tuning-receipt"&&arg!="--dump-category"&&arg!="--tuning-group"&&arg!="--test-pcm-clock") {std::cerr<<"Unknown argument: "<<arg<<std::endl;return 1;}
        if(argi+1>=argc||!argv[argi+1][0]||std::string(argv[argi+1]).compare(0,2,"--")==0){std::cerr<<"Missing argument: "<<arg<<std::endl;return 1;}
        const std::string value=argv[++argi];
        if(arg=="--load-tuning")load_tuning=value;else if(arg=="--snapshot-start")snapshot_start=value;
        else if(arg=="--tuning-receipt")tuning_receipt=value;else if(arg=="--dump-category")dump_category=value;
        else if(arg=="--test-pcm-clock")test_pcm_clock=value;
        else tuning_groups.push_back(value);
    }
    if((prepare_only&&!test_pcm_clock.empty())||(test_ring&&test_pcm_clock.empty()))return 1;
    if(!tuning_groups.empty()&&load_tuning.empty()){std::cerr<<"--tuning-group requires --load-tuning"<<std::endl;return 1;}

    ma_pcm_rb rb;
    bool rb_inited = false;
    ma_device cap_device{}, play_device{};
    bool cap_inited = false, play_inited = false;

    try {
        orpheus::Plan plan = orpheus::Plan::load_from_file(plan_path);
        if (plan.flow_mode == "task_sequence" && plan.tasks.size() > 1) {
            std::cerr << "多个 Source 必须由对应的独立 Task 入口驱动；"
                         "当前设备宿主不提供多 Task 自动分派。" << std::endl;
            return 1;
        }
        if((!load_tuning.empty()||!snapshot_start.empty()||prepare_only) && (plan.sample_rate!=sample_rate||plan.block_size!=block_size)) {
            std::cerr<<"Tuning plan sample rate/block size mismatch"<<std::endl;return 1;
        }
        plan.sample_rate = sample_rate;
        plan.block_size = block_size;

        orpheus::Runtime runtime;
        int rc = runtime.load_plan(plan, component_dir);
        if (rc != 0) {
            std::cerr << "Failed to load plan: " << rc << std::endl;
            if(!load_tuning.empty()) orpheus::write_tuning_receipt(tuning_receipt,"failed","Failed to load plan: "+std::to_string(rc));
            if(prepare_only)return 1;
            {
                std::atomic<bool> diagnostic_running{true};
                orpheus::RuntimeBridgeEndpoint endpoint(runtime,plan,diagnostic_running);
                return endpoint.serve_stdio();
            }
            return 1;
        }

        // Apply the common dispatcher before any device enumeration/open or callback.
        if(!load_tuning.empty()){
            std::string report,error;
            if(!orpheus::startup_tuning(runtime,plan_path,load_tuning,tuning_groups,"",dump_category,report,error)){
                orpheus::write_tuning_receipt(tuning_receipt,"failed",error);
                std::cerr<<"TUNING startup failed: "<<error<<std::endl;return 1;
            }
            std::cerr<<report<<std::endl;
            if(!orpheus::write_tuning_receipt(tuning_receipt,"loaded",report))return 1;
        }
        bool snapshot_ok=true;
        if(!snapshot_start.empty()) snapshot_ok=orpheus::try_tuning_snapshot(runtime,plan_path,snapshot_start,dump_category,prepare_only?"prepare_only":"cold_start");
        if(prepare_only)return snapshot_ok?0:1;
        std::string device_in_id, device_out_id;
        unsigned output_count=0;
        for (const auto& kv : plan.node_configs) {
            if (kv.second.component == "orpheus.builtin.device_in") device_in_id = kv.first;
            else if (kv.second.component == "orpheus.builtin.device_out") {device_out_id = kv.first;++output_count;}
        }
        bool has_in = !device_in_id.empty();
        bool has_out = !device_out_id.empty();
        if (!has_in && !has_out) {
            std::cerr << "Plan has no device_in/device_out nodes; "
                         "use orpheus_runtime (file-clocked host) instead" << std::endl;
            return 1;
        }

        HostContext host;
        host.runtime = &runtime;
        host.device_in_buf = has_in ? runtime.get_output_buffer(device_in_id, "out") : nullptr;
        host.device_out_buf = has_out ? runtime.device_output_buffer(device_out_id) : nullptr;
        host.output_status = has_out ? runtime.output_status(device_out_id) : nullptr;
        host.in_channels = 2;
        host.out_channels = 2;
        // 静态调度：按编译器推导的主步长分块推进（旧 plan 回退 CLI block_size）。
        host.block_size = plan.schedule_tick > 0 ? plan.schedule_tick : block_size;
        host.buffer_size = plan.buffer_size;
        host.rb = nullptr;

        if (has_in) {
            std::string chs = get_param(plan, device_in_id, "channels");
            if (!chs.empty()) host.in_channels = (uint32_t)std::atoi(chs.c_str());
        }
        if (has_out) {
            std::string chs = get_param(plan, device_out_id, "channels");
            if (!chs.empty()) host.out_channels = (uint32_t)std::atoi(chs.c_str());
        }

        host.sample_rate=sample_rate;
        host.hot_supported=has_out&&output_count==1&&plan.tasks.size()<=1&&host.device_out_buf!=nullptr&&
                           plan.bridge_graph_hash&&plan.bridge_plan_hash&&plan.bridge_id_map_hash&&host.switcher.lock_free();
        if(host.hot_supported){
            std::string reason;
            if(!orpheus::capture_hot_tuning_plan(runtime,plan,plan_path,host.launch_plan,reason)){
                host.hot_supported=false;std::cerr<<"TUNING hot disabled: "<<reason<<std::endl;
            }
        }
        if(!test_pcm_clock.empty())return paced_pcm_fixture(host,plan,test_pcm_clock,test_ring);

        std::string in_device = has_in ? get_param(plan, device_in_id, "device") : "";
        std::string out_device = has_out ? get_param(plan, device_out_id, "device") : "";
        std::string source = has_in ? get_param(plan, device_in_id, "source", "microphone") : "";
        bool loopback = (source == "loopback");

        ma_device_id in_id, out_id;
        ma_device_id* p_in_id = find_device_id(
            loopback ? ma_device_type_playback : ma_device_type_capture, in_device, &in_id) ? &in_id : nullptr;
        ma_device_id* p_out_id = find_device_id(ma_device_type_playback, out_device, &out_id) ? &out_id : nullptr;
        if (!in_device.empty() && !p_in_id) {
            std::cerr << "Input device not found: " << in_device << std::endl;
            return 1;
        }
        if (!out_device.empty() && !p_out_id) {
            std::cerr << "Output device not found: " << out_device << std::endl;
            return 1;
        }

        // Validate device capabilities: warn when miniaudio will convert; a true
        // unsupported configuration surfaces as an init failure below (error).
        if (has_in) {
            std::string caps;
            int cs = check_device_caps(loopback ? ma_device_type_playback : ma_device_type_capture,
                                       p_in_id, host.in_channels, sample_rate, caps);
            if (cs == 1) std::cout << "LOG WARN input device will convert: " << caps << std::endl;
            else if (cs == 0) std::cout << "LOG input device native: " << caps << std::endl;
            else std::cout << "LOG input device caps unknown: " << caps << std::endl;
        }
        if (has_out) {
            std::string caps;
            int cs = check_device_caps(ma_device_type_playback, p_out_id,
                                       host.out_channels, sample_rate, caps);
            if (cs == 1) std::cout << "LOG WARN output device will convert: " << caps << std::endl;
            else if (cs == 0) std::cout << "LOG output device native: " << caps << std::endl;
            else std::cout << "LOG output device caps unknown: " << caps << std::endl;
        }

        // Device topology by graph content (IO is the graph's business):
        //   in+out, both default devices: one duplex device (same clock domain, lowest latency)
        //   in+out, any explicit device or loopback: async bridge (capture -> ring buffer ->
        //     playback master clock) — decouples mismatched device clocks (e.g. virtual cable
        //     + headphones) and enables under/overrun detection via ring buffer water level
        //   out only: playback device clock (e.g. wav_in -> speakers)
        //   in only:  capture/loopback device clock (e.g. system audio -> wav_out)
        bool async_bridge = has_in && has_out && (loopback || !in_device.empty() || !out_device.empty());
        if (has_in && has_out && !async_bridge) {
            ma_device_config cfg = ma_device_config_init(ma_device_type_duplex);
            cfg.capture.pDeviceID = p_in_id;
            cfg.capture.format = ma_format_f32;
            cfg.capture.channels = host.in_channels;
            cfg.playback.pDeviceID = p_out_id;
            cfg.playback.format = ma_format_f32;
            cfg.playback.channels = host.out_channels;
            cfg.sampleRate = sample_rate;
            cfg.periodSizeInFrames = orpheus_device_period_frames(sample_rate, block_size);
            cfg.dataCallback = data_callback;
            cfg.pUserData = &host;
            if (ma_device_init(NULL, &cfg, &play_device) != MA_SUCCESS) {
                std::cerr << "Failed to initialize audio device" << std::endl;
                return 1;
            }
            play_inited = true;
            if (ma_device_start(&play_device) != MA_SUCCESS) {
                std::cerr << "Failed to start audio device" << std::endl;
                ma_device_uninit(&play_device);
                return 1;
            }
        } else if (has_in && has_out) {
            // async bridge (covers loopback and mismatched capture/playback devices)
            uint32_t rb_frames = host.buffer_size ? host.buffer_size : (sample_rate / 10);
            if (ma_pcm_rb_init(ma_format_f32, host.in_channels, rb_frames, NULL, NULL, &rb) != MA_SUCCESS) {
                std::cerr << "Failed to init ring buffer" << std::endl;
                return 1;
            }
            rb_inited = true;
            host.rb = &rb;
            host.rb_capacity = rb_frames;
            host.prime_target = rb_frames / 3;  // pre-fill cushion before playback consumes

            ma_device_config cap_cfg = ma_device_config_init(
                loopback ? ma_device_type_loopback : ma_device_type_capture);
            cap_cfg.capture.pDeviceID = p_in_id;  // loopback target = playback device to tap
            cap_cfg.capture.format = ma_format_f32;
            cap_cfg.capture.channels = host.in_channels;
            cap_cfg.sampleRate = sample_rate;
            cap_cfg.periodSizeInFrames = orpheus_device_period_frames(sample_rate, block_size);
            cap_cfg.dataCallback = rb_capture_callback;
            cap_cfg.pUserData = &host;
            if (ma_device_init(NULL, &cap_cfg, &cap_device) != MA_SUCCESS) {
                std::cerr << "Failed to initialize loopback capture" << std::endl;
                ma_pcm_rb_uninit(&rb);
                return 1;
            }
            cap_inited = true;

            ma_device_config play_cfg = ma_device_config_init(ma_device_type_playback);
            play_cfg.playback.pDeviceID = p_out_id;
            play_cfg.playback.format = ma_format_f32;
            play_cfg.playback.channels = host.out_channels;
            play_cfg.sampleRate = sample_rate;
            play_cfg.periodSizeInFrames = orpheus_device_period_frames(sample_rate, block_size);
            play_cfg.dataCallback = rb_playback_callback;
            play_cfg.pUserData = &host;
            if (ma_device_init(NULL, &play_cfg, &play_device) != MA_SUCCESS) {
                std::cerr << "Failed to initialize playback device" << std::endl;
                ma_device_uninit(&cap_device);
                ma_pcm_rb_uninit(&rb);
                return 1;
            }
            play_inited = true;

            if (ma_device_start(&play_device) != MA_SUCCESS ||
                ma_device_start(&cap_device) != MA_SUCCESS) {
                std::cerr << "Failed to start audio devices" << std::endl;
                ma_device_uninit(&play_device);
                ma_device_uninit(&cap_device);
                ma_pcm_rb_uninit(&rb);
                return 1;
            }
        } else {
            // single device: it is the clock; data_callback handles null in/out
            ma_device_config cfg = ma_device_config_init(
                has_out ? ma_device_type_playback
                        : (loopback ? ma_device_type_loopback : ma_device_type_capture));
            if (has_out) {
                cfg.playback.pDeviceID = p_out_id;
                cfg.playback.format = ma_format_f32;
                cfg.playback.channels = host.out_channels;
            } else {
                cfg.capture.pDeviceID = p_in_id;
                cfg.capture.format = ma_format_f32;
                cfg.capture.channels = host.in_channels;
            }
            cfg.sampleRate = sample_rate;
            cfg.periodSizeInFrames = orpheus_device_period_frames(sample_rate, block_size);
            cfg.dataCallback = data_callback;
            cfg.pUserData = &host;
            if (ma_device_init(NULL, &cfg, &play_device) != MA_SUCCESS) {
                std::cerr << "Failed to initialize audio device" << std::endl;
                return 1;
            }
            play_inited = true;
            if (ma_device_start(&play_device) != MA_SUCCESS) {
                std::cerr << "Failed to start audio device" << std::endl;
                ma_device_uninit(&play_device);
                return 1;
            }
        }

        std::cout << "LOG rt_host running (in="
                  << (has_in ? (loopback ? "loopback" : "mic") : "none")
                  << ", out=" << (has_out ? "playback" : "none")
                  << ", mode=" << (async_bridge ? "async-bridge" : (cap_inited || play_inited) ? "device-clock" : "duplex")
                  << ", in_channels=" << host.in_channels
                  << ", out_channels=" << host.out_channels
                  << ", sample_rate=" << sample_rate
                  << ", block_size=" << block_size << ")" << std::endl;
        if (play_inited) {
            std::cout << "LOG device period: playback="
                      << play_device.playback.internalPeriodSizeInFrames << " frames";
            if (cap_inited) {
                std::cout << ", capture=" << cap_device.capture.internalPeriodSizeInFrames << " frames";
            } else if (has_in) {
                std::cout << ", capture=" << play_device.capture.internalPeriodSizeInFrames << " frames";
            }
            std::cout << std::endl;
        }

        std::atomic<bool> running{true};
        orpheus::RuntimeBridgeEndpoint bridge_endpoint(runtime, plan, running, nullptr, &host, host_audio_status,host.hot_supported?host_hot_tuning:nullptr);
        std::cerr << "LOG bridge ready (protocol=" << ORPHEUS_BRIDGE_PROTOCOL_VERSION
                  << ", id_count=" << plan.id_map.size() << ")" << std::endl;
        int bridge_result = bridge_endpoint.serve_stdio();
        running = false;

        if (play_inited) ma_device_uninit(&play_device);
        if (cap_inited) ma_device_uninit(&cap_device);
        if (rb_inited) ma_pcm_rb_uninit(&rb);
        std::cout << "LOG rt_host stopped" << std::endl;
        if (bridge_result != ORPHEUS_OK) return 1;
    } catch (const std::exception& e) {
        std::cerr << "Error: " << e.what() << std::endl;
        if (play_inited) ma_device_uninit(&play_device);
        if (cap_inited) ma_device_uninit(&cap_device);
        if (rb_inited) ma_pcm_rb_uninit(&rb);
        return 1;
    }

    return 0;
}
