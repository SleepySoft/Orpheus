#ifndef ORPHEUS_RUNTIME_LIVE_OBSERVATION_H
#define ORPHEUS_RUNTIME_LIVE_OBSERVATION_H

#include "orpheus_runtime/runtime.h"
#include "json.hpp"
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cmath>
#include <cstring>
#include <fstream>
#include <functional>
#include <iostream>
#include <limits>
#include <set>
#include <stdexcept>
#include <thread>
#include <tuple>
#include <vector>

namespace orpheus {

// Versioned append-only capture. Publication and block_end run on the single
// paced graph thread. All allocations, encoding, I/O and sleeps occur outside
// that thread. A slow consumer loses publications; it never delays DSP.
class LiveRecording final : public OfflineObserver {
    using Json = nlohmann::json;
    static constexpr uint32_t max_values = 32768;
    static constexpr uint32_t max_tracks = 32;
    static constexpr uint64_t max_bytes = 128ull * 1024 * 1024;
    static constexpr uint64_t footer_reserve = 16384;
    static constexpr uint32_t header_bytes = 72;
    static constexpr uint64_t unknown = UINT64_MAX;

    struct Track {
        std::string node, name;
        uint32_t channels = 0, capacity = 0;
        bool interleaved = true;
        double rate = 0;
        // Producer-only statistics; consumer reads after done_.acquire.
        uint64_t seen = 0, dropped_queue = 0, dropped_invalid = 0;
        // Consumer-only statistics.
        uint64_t rows = 0, dropped_budget = 0, gap_rows = 0, last_seq = 0;
    };
    struct Event {
        uint64_t sequence = 0, frame = 0, graph_frame = 0, graph_tick = 0, epoch = 0;
        uint32_t track = 0, frames = 0, flags = 0;
    };
    std::vector<Track> tracks_;
    std::vector<Event> events_;
    std::vector<float> samples_;
    uint32_t slot_values_ = 0, slots_ = 0;
    std::atomic<uint32_t> head_{0}, tail_{0};
    std::atomic<bool> stop_requested_{false}, done_{false};
    uint64_t processed_ = 0;  // published via done_
    bool complete_ = false, duration_limited_ = false;
    int run_rc_ = ORPHEUS_OK;
    uint32_t requested_frames_ = 0;
    uint64_t limit_ = 0, bytes_ = 0, rows_ = 0;
    std::ofstream file_;
    std::thread writer_;
    bool budget_ = false, write_error_ = false, footer_saved_ = false;

    static uint64_t integer(const Json& value, uint64_t low, uint64_t high, const char* key) {
        if (!value.is_number_integer() ||
            (!value.is_number_unsigned() && value.get<int64_t>() < 0))
            throw std::invalid_argument(std::string("Invalid live observation ") + key);
        const auto n = value.get<uint64_t>();
        if (n < low || n > high) throw std::invalid_argument(std::string("Invalid live observation ") + key);
        return n;
    }
    static void put32(uint8_t* dst, uint32_t value) noexcept {
        for (unsigned i=0; i<4; ++i) dst[i] = uint8_t(value >> (8*i));
    }
    static void put64(uint8_t* dst, uint64_t value) noexcept {
        for (unsigned i=0; i<8; ++i) dst[i] = uint8_t(value >> (8*i));
    }
    bool write_record(uint32_t type, const Event& e, double rate,
                      const void* payload, uint32_t size) {
        if (write_error_) return false;
        const uint64_t reserve = type == 3 ? 0 : footer_reserve;
        if (bytes_ > limit_ || header_bytes + uint64_t(size) + reserve > limit_ - bytes_) {
            budget_ = true;
            stop_requested_.store(true, std::memory_order_release);
            return false;
        }
        uint8_t raw[header_bytes]{'O','L','V','1'};
        put32(raw+4,type); put64(raw+8,e.sequence); put64(raw+16,e.frame);
        put64(raw+24,e.graph_frame); put64(raw+32,e.graph_tick); put64(raw+40,e.epoch);
        uint64_t rate_bits; std::memcpy(&rate_bits,&rate,sizeof(rate_bits)); put64(raw+48,rate_bits);
        put32(raw+56,e.track); put32(raw+60,e.frames); put32(raw+64,e.flags); put32(raw+68,size);
        file_.write(reinterpret_cast<const char*>(raw),sizeof(raw));
        if (size) file_.write(static_cast<const char*>(payload),size);
        if (!file_) {
            write_error_ = true;
            stop_requested_.store(true,std::memory_order_release);
            std::cerr << "Live observation write failed; DSP continues" << std::endl;
            return false;
        }
        bytes_ += header_bytes + size;
        return true;
    }
    bool gap(Track& t, uint32_t ordinal, uint64_t first, uint64_t count) {
        while (count) {
            Event event;
            event.track = ordinal;
            event.sequence = first;
            event.frame = event.graph_frame = event.graph_tick = event.epoch = unknown;
            event.frames = static_cast<uint32_t>(std::min<uint64_t>(count,UINT32_MAX));
            if (!write_record(2,event,t.rate,nullptr,0)) return false;
            ++t.gap_rows;
            first += event.frames;
            count -= event.frames;
        }
        return true;
    }
    void consume(const Event& e, const float* values) {
        Track& t = tracks_[e.track];
        const auto previous = t.last_seq;
        t.last_seq = e.sequence;
        if (budget_ || write_error_) { ++t.dropped_budget; return; }
        if (e.sequence > previous + 1 &&
            !gap(t,e.track,previous+1,e.sequence-previous-1)) {
            ++t.dropped_budget; return;
        }
        const uint32_t size = e.frames * t.channels * sizeof(float);
        if (write_record(1,e,t.rate,values,size)) { ++t.rows; ++rows_; }
        else ++t.dropped_budget;
    }
    void write_footer() {
        Json summaries = Json::array();
        for (uint32_t i=0; i<tracks_.size(); ++i) {
            Track& t=tracks_[i];
            if (!budget_ && !write_error_ && t.seen > t.last_seq)
                gap(t,i,t.last_seq+1,t.seen-t.last_seq);
            summaries.push_back(Json{{"rows",t.rows},{"observed_boundaries",t.seen},
                {"dropped_queue",t.dropped_queue},{"dropped_invalid",t.dropped_invalid},
                {"dropped_budget",t.dropped_budget},{"gap_rows",t.gap_rows}});
        }
        const char* status = write_error_ ? "write_error" : budget_ ? "byte_budget" :
            run_rc_ != ORPHEUS_OK ? "run_error" : duration_limited_ ? "duration_limit" :
            complete_ ? "complete" : "interrupted";
        const std::string payload = Json{{"record","footer"},{"status",status},{"run_complete",complete_},
            {"run_rc",run_rc_},{"processed_frames",processed_},{"rows",rows_},{"track_summary",summaries}}.dump();
        Event end; end.track=UINT32_MAX;
        footer_saved_=write_record(3,end,0,payload.data(),static_cast<uint32_t>(payload.size()));
        file_.flush();
        footer_saved_ = footer_saved_ && bool(file_);
    }
    void writer_loop() noexcept {
        try {
            auto last_flush=std::chrono::steady_clock::now();
            for (;;) {
                const uint32_t read=tail_.load(std::memory_order_relaxed);
                const uint32_t write=head_.load(std::memory_order_acquire);
                if (read != write) {
                    const uint32_t slot=read%slots_;
                    consume(events_[slot],samples_.data()+size_t(slot)*slot_values_);
                    tail_.store(read+1,std::memory_order_release);
                } else {
                    // Recheck head after observing producer completion, so its
                    // final publication cannot be missed by an earlier load.
                    if (done_.load(std::memory_order_acquire) &&
                        read==head_.load(std::memory_order_acquire)) break;
                    std::this_thread::sleep_for(std::chrono::milliseconds(1));
                }
                const auto now=std::chrono::steady_clock::now();
                if (now-last_flush>=std::chrono::milliseconds(50)) {
                    file_.flush();
                    if (!file_ && !write_error_) {
                        write_error_=true;
                        stop_requested_.store(true,std::memory_order_release);
                        std::cerr << "Live observation flush failed; DSP continues" << std::endl;
                    }
                    last_flush=now;
                }
            }
            write_footer();
        } catch (...) {
            write_error_=true;
            stop_requested_.store(true,std::memory_order_release);
            std::cerr << "Live observation writer failed; DSP continues" << std::endl;
        }
    }

public:
    LiveRecording(Runtime& runtime, const Plan& plan, const std::string& config_path,
                  const std::string& output_path, std::function<void()> before_consumer = {}) {
        const uint16_t endian=1;
        if (*reinterpret_cast<const uint8_t*>(&endian)!=1 || sizeof(float)!=4 || sizeof(double)!=8 ||
            !std::numeric_limits<float>::is_iec559 || !std::numeric_limits<double>::is_iec559 ||
            !head_.is_lock_free() || !tail_.is_lock_free() || !done_.is_lock_free() ||
            !stop_requested_.is_lock_free())
            throw std::invalid_argument("Unsupported live capture platform");
        std::set<std::string> released;
        for (const auto& kv : plan.node_configs) {
            if (kv.second.release_policy=="direct") released.insert(kv.second.release_task);
            if (kv.second.component=="orpheus.builtin.device_in" ||
                kv.second.component=="orpheus.builtin.device_out")
                throw std::invalid_argument("Live observation does not support device callbacks");
        }
        if (plan.tasks.size()>released.size()+1)
            throw std::invalid_argument("Live observation requires a single master clock");
        std::ifstream cfg(config_path,std::ios::binary|std::ios::ate);
        if (!cfg || cfg.tellg()<=0 || cfg.tellg()>1024*1024)
            throw std::invalid_argument("Invalid live observation configuration file");
        cfg.seekg(0); Json j; cfg>>j;
        if (!j.is_object() || j.value("schema",0)!=1 || !j.contains("tracks") ||
            !j["tracks"].is_array() || j["tracks"].empty() || j["tracks"].size()>max_tracks)
            throw std::invalid_argument("Invalid live observation schema/track count");
        const std::string run_id=j.value("run_id","");
        if (run_id.size()>128) throw std::invalid_argument("Invalid capture run_id");
        limit_=integer(j.value("max_bytes",Json(uint64_t(max_bytes))),128*1024,max_bytes,"max_bytes");
        if (j.contains("duration_frames"))
            requested_frames_=static_cast<uint32_t>(integer(j["duration_frames"],1,
                std::min<uint64_t>(UINT32_MAX,600ull*plan.sample_rate),"duration_frames"));
        std::set<std::pair<std::string,std::string>> unique;
        Json specs=Json::array();
        for (const auto& spec : j["tracks"]) {
            Track t;
            t.node=spec.at("node").get<std::string>();
            t.name=spec.at("name").get<std::string>();
            if (t.node.empty() || t.name.empty() || t.node.size()>512 || t.name.size()>256 ||
                !unique.emplace(t.node,t.name).second || spec.at("kind")!="output" ||
                spec.at("mode")!="publication" || integer(spec.value("every",Json(1)),1,1,"every")!=1)
                throw std::invalid_argument("Live capture requires unique F32 audio output publications, every=1");
            const auto ni=plan.node_configs.find(t.node);
            if (ni==plan.node_configs.end()) throw std::invalid_argument("Unknown live observation node");
            const NodeConfig& nc=ni->second;
            const auto drive=nc.output_drive_ports.find(t.name);
            const auto kind=nc.port_types.find(t.name);
            const auto rate=nc.port_sample_rates.find(t.name);
            const auto* b=runtime.get_output_buffer(t.node,t.name);
            if (drive==nc.output_drive_ports.end() || !drive->second ||
                kind==nc.port_types.end() || kind->second!="audio" ||
                rate==nc.port_sample_rates.end() || !std::isfinite(rate->second) || rate->second<=0 ||
                !b || !b->data || b->format!=ORPHEUS_FORMAT_F32 || !b->channels || !b->frame_capacity ||
                uint64_t(b->channels)*b->frame_capacity>max_values)
                throw std::invalid_argument("Invalid/unconnected live observation audio port: "+t.node+":"+t.name);
            t.rate=rate->second; t.channels=b->channels; t.capacity=b->frame_capacity; t.interleaved=b->interleaved;
            slot_values_=std::max(slot_values_,t.channels*t.capacity);
            specs.push_back(Json{{"node",t.node},{"name",t.name},{"kind","output"},{"mode","publication"},
                {"dtype","f32"},{"channels",t.channels},{"frame_capacity",t.capacity},
                {"interleaved",t.interleaved},{"every",1},{"rate",t.rate},{"task",nc.task},{"component",nc.component}});
            tracks_.push_back(std::move(t));
        }
        slots_=std::min<uint32_t>(256,8u*1024*1024/(slot_values_*sizeof(float)));
        events_.resize(slots_); samples_.resize(size_t(slots_)*slot_values_);
        std::ifstream exists(output_path,std::ios::binary);
        if (exists.good()) throw std::invalid_argument("Live observation output must be a new file");
        file_.open(output_path,std::ios::binary|std::ios::out);
        if (!file_) throw std::runtime_error("Cannot create live observation output");
        const std::string header=Json{{"record","header"},{"schema",1},{"format","orpheus-live-f32-v1"},
            {"run_id",run_id},{"tracks",specs},{"max_bytes",limit_},{"requested_frames",requested_frames_},
            {"graph_sample_rate",plan.sample_rate},{"graph_hash",std::to_string(plan.bridge_graph_hash)},
            {"plan_hash",std::to_string(plan.bridge_plan_hash)},{"id_map_hash",std::to_string(plan.bridge_id_map_hash)}}.dump()+"\n";
        if (header.size()+footer_reserve>limit_) throw std::runtime_error("Live observation header exceeds budget");
        file_.write(header.data(),header.size()); file_.flush();
        if (!file_) throw std::runtime_error("Cannot write live observation header");
        bytes_=header.size();
        // Injectable startup barrier for deterministic slow-consumer tests.
        // Production callers use the default empty callback; no graph-thread wait.
        writer_=std::thread([this,before_consumer] {
            try { if (before_consumer) before_consumer(); }
            catch (...) {
                write_error_=true;
                stop_requested_.store(true,std::memory_order_release);
                return;
            }
            writer_loop();
        });
    }
    ~LiveRecording() override {
        if (writer_.joinable()) {
            if (!done_.load(std::memory_order_acquire)) done_.store(true,std::memory_order_release);
            writer_.join();
        }
    }
    void publication(const std::string& node,const std::string& port,const OrpheusDelivery& delivery,
                     double /*node_rate*/,uint64_t graph_frame,uint64_t graph_tick) noexcept override {
        if (done_.load(std::memory_order_relaxed) || stop_requested_.load(std::memory_order_relaxed)
            || (requested_frames_ && graph_frame>=requested_frames_)) return;
        for (uint32_t i=0;i<tracks_.size();++i) {
            Track& t=tracks_[i];
            if (t.node!=node || t.name!=port) continue;
            const uint64_t seq=++t.seen;
            const auto* b=delivery.buffer;
            if (!b || !b->data || b->format!=ORPHEUS_FORMAT_F32 || b->channels!=t.channels ||
                b->interleaved!=t.interleaved || !b->frame_count || b->frame_count>t.capacity ||
                b->frame_count>b->frame_capacity ||
                (!b->interleaved && b->channels>1 && b->frame_count!=b->frame_capacity)) { ++t.dropped_invalid; continue; }
            const uint32_t write=head_.load(std::memory_order_relaxed);
            if (write-tail_.load(std::memory_order_acquire)>=slots_) { ++t.dropped_queue; continue; }
            const uint32_t slot=write%slots_;
            Event& e=events_[slot];
            e.sequence=seq; e.frame=delivery.frame_index; e.graph_frame=graph_frame;
            e.graph_tick=graph_tick; e.epoch=delivery.epoch; e.track=i;
            e.frames=b->frame_count; e.flags=delivery.timeline_flags;
            std::memcpy(samples_.data()+size_t(slot)*slot_values_,b->data,
                        size_t(b->channels)*b->frame_count*sizeof(float));
            head_.store(write+1,std::memory_order_release);
        }
    }
    void block_end(Runtime&,uint64_t frame,uint64_t,uint64_t,uint32_t,uint32_t,uint32_t,int rc) noexcept override {
        if (done_.load(std::memory_order_relaxed)) return;
        processed_=frame;
        if (rc!=ORPHEUS_OK) run_rc_=rc;
        duration_limited_=requested_frames_ && frame>=requested_frames_;
        if (duration_limited_ || stop_requested_.load(std::memory_order_acquire))
            done_.store(true,std::memory_order_release);
    }
    bool finish(uint64_t processed,bool complete,int rc) {
        // Processing thread has joined. No producer is active.
        if (!done_.load(std::memory_order_acquire)) {
            processed_=processed; complete_=complete; run_rc_=rc;
            done_.store(true,std::memory_order_release);
        }
        if (writer_.joinable()) writer_.join();
        return footer_saved_;
    }
};

} // namespace orpheus
#endif
