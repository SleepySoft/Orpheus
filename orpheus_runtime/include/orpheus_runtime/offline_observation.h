#ifndef ORPHEUS_RUNTIME_OFFLINE_OBSERVATION_H
#define ORPHEUS_RUNTIME_OFFLINE_OBSERVATION_H

#include "orpheus_runtime/runtime.h"
#include "json.hpp"
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <fstream>
#include <set>
#include <stdexcept>
#include <tuple>

namespace orpheus {

// Only the offline Runtime owner calls these hooks, synchronously on its
// processing thread. The artifact writer does I/O, so it is NOT RT safe.
// Every event retains its actual type, length, and boundary semantics.
class OfflineRecording final : public OfflineObserver {
    using Json = nlohmann::json;
    static constexpr uint32_t kMaxValues = 32768;
    static constexpr uint32_t kMaxTracks = 32;
    static constexpr uint32_t kMaxEvery = 1000000;
    static constexpr uint32_t kMaxRows = 1000000;
    static constexpr uint64_t kMaxBytes = 128ull * 1024 * 1024;
    static constexpr uint64_t kFooterReserve = 16384;

    struct Track {
        std::string node, name, kind, mode, dtype;
        uint32_t every = 1, id = 0, channels = 0, capacity = 0;
        uint32_t form = 0;
        bool interleaved = true;
        uint64_t seen = 0, rows = 0, first_frame = 0, last_frame = 0;
        uint64_t invalid = 0;
    };
    std::vector<Track> tracks_;
    std::ofstream file_;
    uint64_t limit_ = 0, bytes_ = 0, rows_ = 0;
    uint32_t requested_frames_ = 0;
    std::string reason_;
    bool finished_ = false;

    static uint64_t integer(const Json& value, uint64_t low, uint64_t high, const char* key) {
        if (!value.is_number_integer() ||
            (!value.is_number_unsigned() && value.get<int64_t>() < 0))
            throw std::invalid_argument(std::string("Invalid observation ") + key);
        const auto n = value.get<uint64_t>();
        if (n < low || n > high) throw std::invalid_argument(std::string("Invalid observation ") + key);
        return n;
    }

    static Json numeric(float value) {
        if (std::isnan(value)) return "nan";
        if (!std::isfinite(value)) return value < 0 ? "-inf" : "+inf";
        return value;
    }

    bool line(const Json& value, bool footer = false) {
        const std::string data = value.dump() + "\n";
        const uint64_t reserved = footer ? 0 : kFooterReserve;
        if (bytes_ > limit_ || data.size() + reserved > limit_ - bytes_) {
            reason_ = "byte_budget";
            return false;
        }
        file_.write(data.data(), static_cast<std::streamsize>(data.size()));
        if (!file_) { reason_ = "write_error"; return false; }
        bytes_ += data.size();
        return true;
    }

    static const char* buffer_dtype(const OrpheusBuffer* b) {
        if (!b) return "";
        if (b->format == ORPHEUS_FORMAT_F32) return "f32";
        if (b->format == ORPHEUS_FORMAT_I32) return "i32";
        return "";
    }

    static bool valid_buffer(const Track& t, const OrpheusBuffer* b) {
        return b && b->data && b->channels == t.channels &&
            b->frame_count <= b->frame_capacity && b->frame_count <= t.capacity &&
            b->interleaved == t.interleaved && t.dtype == buffer_dtype(b) &&
            uint64_t(b->channels) * b->frame_count <= kMaxValues;
    }

    static Json buffer_values(const Track& t, const OrpheusBuffer* b) {
        Json values = Json::array();
        const size_t n = size_t(b->channels) * b->frame_count;
        if (t.dtype == "f32") {
            const auto* p = static_cast<const float*>(b->data);
            for (size_t i = 0; i < n; ++i) values.push_back(numeric(p[i]));
        } else {
            const auto* p = static_cast<const int32_t*>(b->data);
            for (size_t i = 0; i < n; ++i) values.push_back(p[i]);
        }
        return values;
    }

    bool take(Track& t) {
        if (!reason_.empty() || finished_) return false;
        return t.seen++ % t.every == 0;
    }

    void emit(Track& t, Json event, uint64_t frame, bool valid) {
        if (rows_ >= kMaxRows) { reason_ = "row_budget"; return; }
        event["track"] = &t - tracks_.data();
        event["sequence"] = t.seen;   // source boundary ordinal, including skipped events
        event["valid"] = valid;
        if (!line(event)) return;
        if (!t.rows) t.first_frame = frame;
        t.last_frame = frame;
        ++t.rows;
        ++rows_;
        if (!valid) ++t.invalid;
    }

public:
    OfflineRecording(Runtime& runtime, const Plan& plan, const std::string& config_path,
                     const std::string& output_path) {
        std::set<std::string> released;
        for (const auto& pair : plan.node_configs) {
            const auto& cfg = pair.second;
            if (cfg.release_policy == "direct") released.insert(cfg.release_task);
        }
        if (plan.tasks.size() > released.size() + 1) throw std::invalid_argument("Observation supports the single-clock offline host only");
        for (const auto& kv : plan.node_configs) {
            if (kv.second.component == "orpheus.builtin.device_in" ||
                kv.second.component == "orpheus.builtin.device_out")
                throw std::invalid_argument("Observation does not support device callbacks");
        }
        std::ifstream cfg(config_path, std::ios::binary | std::ios::ate);
        if (!cfg || cfg.tellg() <= 0 || cfg.tellg() > 1024 * 1024)
            throw std::invalid_argument("Invalid observation configuration file");
        cfg.seekg(0);
        Json j; cfg >> j;
        if (!j.is_object() || j.value("schema", 0) != 1 || !j.contains("tracks") ||
            !j["tracks"].is_array() || j["tracks"].empty() || j["tracks"].size() > kMaxTracks)
            throw std::invalid_argument("Invalid observation schema/track count");
        limit_ = integer(j.value("max_bytes", Json(uint64_t(kMaxBytes))), 128 * 1024, kMaxBytes, "max_bytes");
        if (j.contains("duration_frames"))
            requested_frames_ = static_cast<uint32_t>(integer(j["duration_frames"], 1,
                std::min<uint64_t>(UINT32_MAX, 600ull * plan.sample_rate), "duration_frames"));
        std::set<std::tuple<std::string, std::string, std::string, std::string>> unique;
        Json specs = Json::array();
        for (const auto& spec : j["tracks"]) {
            if (!spec.is_object()) throw std::invalid_argument("Invalid observation track");
            Track t;
            t.node = spec.at("node").get<std::string>();
            t.name = spec.at("name").get<std::string>();
            t.kind = spec.at("kind").get<std::string>();
            t.mode = spec.at("mode").get<std::string>();
            t.every = static_cast<uint32_t>(integer(spec.value("every", Json(1)), 1, kMaxEvery, "every"));
            if (t.node.empty() || t.name.empty() || t.node.size() > 512 || t.name.size() > 256 ||
                !unique.emplace(t.node, t.name, t.kind, t.mode).second)
                throw std::invalid_argument("Empty or duplicate observation selector");
            const auto ni = plan.node_configs.find(t.node);
            if (ni == plan.node_configs.end())
                throw std::invalid_argument("Observation node not in compiled model: " + t.node);
            const auto& nc = ni->second;
            if (t.kind == "task") {
                if (t.mode != "block_end" || !nc.released_entry || nc.task != t.name || !released.count(t.name))
                    throw std::invalid_argument("只能在根拍末观察直接交付的子任务");
                t.channels = 1; t.capacity = 1; t.dtype = "u64";
            } else if (t.kind == "slot") {
                if (t.mode != "block_end" || !runtime.lookup_id(t.node, t.name, &t.id))
                    throw std::invalid_argument("Invalid observation slot: " + t.node + ":" + t.name);
                OrpheusResolvedData d{};
                if (runtime.resolve(t.id, &d) != ORPHEUS_OK || !d.node || !d.key ||
                    d.node != t.node || d.key != t.name || !d.count || d.count > kMaxValues ||
                    (d.form != ORPHEUS_FORM_SCALAR && d.form != ORPHEUS_FORM_BULK) ||
                    d.kind == ORPHEUS_ID_CUSTOM)
                    throw std::invalid_argument("Unresolvable observation slot");
                const auto access = nc.resource_access.find(t.name);
                if (access != nc.resource_access.end() && access->second == "write")
                    throw std::invalid_argument("Observation slot is write-only");
                if (d.type == ORPHEUS_VALUE_FLOAT) t.dtype = "f32";
                else if (d.type == ORPHEUS_VALUE_INT) t.dtype = "i32";
                else if (d.type == ORPHEUS_VALUE_BOOL && d.form == ORPHEUS_FORM_SCALAR) t.dtype = "bool";
                else throw std::invalid_argument("Unsupported observation slot type");
                t.form = d.form;
                t.capacity = d.count;
                t.channels = 1;
                if (d.form == ORPHEUS_FORM_BULK && d.byte_size != size_t(d.count) * 4)
                    throw std::invalid_argument("Invalid bulk observation storage width");
                // Check actual accessor support; never read unregistered memory.
                OrpheusValue v{};
                std::vector<uint32_t> tmp(d.count);
                const int rc = t.form == ORPHEUS_FORM_SCALAR ? runtime.read_id(t.id, &v) :
                    runtime.get_bulk_id(t.id, tmp.data(), d.count);
                if (rc != ORPHEUS_OK) throw std::invalid_argument("Observation slot is not readable");
            } else if (t.kind == "input" || t.kind == "output") {
                if (t.mode != "block_end" && (t.mode != "publication" || t.kind != "output" ||
                    !nc.output_drive_ports.count(t.name) || !nc.output_drive_ports.at(t.name)))
                    throw std::invalid_argument("Publication requires an explicit named output drive port");
                const auto* buf = t.kind == "input" ? runtime.get_input_buffer(t.node, t.name) :
                    runtime.get_output_buffer(t.node, t.name);
                t.dtype = buffer_dtype(buf);
                if (!buf || !buf->data || t.dtype.empty() || !buf->channels || !buf->frame_capacity ||
                    uint64_t(buf->channels) * buf->frame_capacity > kMaxValues)
                    throw std::invalid_argument("Invalid/unconnected/unsupported observation port: " + t.node + ":" + t.name);
                t.channels = buf->channels; t.capacity = buf->frame_capacity; t.interleaved = buf->interleaved;
            } else throw std::invalid_argument("Unknown observation selector kind");
            specs.push_back(Json{{"node",t.node},{"name",t.name},{"kind",t.kind},{"mode",t.mode},
                {"dtype",t.dtype},{"channels",t.channels},{"frame_capacity",t.capacity},
                {"interleaved",t.interleaved},{"every",t.every},{"resolved_data_id",t.kind == "slot" ? Json(t.id) : Json(nullptr)},
                {"task",nc.task},{"component",nc.component},{"rate",nc.sample_rate > 0 ? nc.sample_rate : plan.sample_rate}});
            tracks_.push_back(std::move(t));
        }
        std::ifstream exists(output_path, std::ios::binary);
        if (exists.good()) throw std::invalid_argument("Observation output must be a new file");
        file_.open(output_path, std::ios::binary | std::ios::out);
        if (!file_) throw std::runtime_error("Cannot create observation output");
        if (!line(Json{{"record","header"},{"schema",1},{"tracks",specs},{"max_bytes",limit_},
            {"requested_frames",requested_frames_},{"graph_sample_rate",plan.sample_rate},
            {"graph_hash",std::to_string(plan.bridge_graph_hash)},{"plan_hash",std::to_string(plan.bridge_plan_hash)},
            {"id_map_hash",std::to_string(plan.bridge_id_map_hash)}}))
            throw std::runtime_error("Observation header exceeds budget");
    }

    uint32_t requested_frames() const { return requested_frames_; }

    void publication(const std::string& node, const std::string& port,
                     const OrpheusDelivery& delivery, double rate,
                     uint64_t graph_frame, uint64_t graph_tick) noexcept override {
        if (!reason_.empty()) return;
        try {
            for (auto& t : tracks_) {
                if (t.mode != "publication" || t.node != node || t.name != port || !take(t)) continue;
                const auto* b = delivery.buffer;
                const bool shape = valid_buffer(t,b);
                const bool valid = shape && b->frame_count > 0;
                emit(t, Json{{"record","sample"},{"boundary","publication"},{"freshness","published"},
                    {"frame",delivery.frame_index},{"rate",rate},{"graph_frame",graph_frame},
                    {"graph_tick",graph_tick},{"epoch",delivery.epoch},{"flags",delivery.timeline_flags},
                    {"frames",shape ? b->frame_count : 0},{"channels",t.channels},
                    {"values",valid ? buffer_values(t,b) : Json::array()},
                    {"reason",valid ? "" : shape ? "empty_delivery" : "invalid_delivery"}},
                    graph_frame,valid);
            }
        } catch (...) { reason_ = "capture_error"; }
    }

    void block_end(Runtime& runtime, uint64_t frame, uint64_t tick, uint64_t epoch,
                   uint32_t flags, uint32_t frames, uint32_t rate, int rc) noexcept override {
        if (!reason_.empty()) return;
        try {
            for (auto& t : tracks_) {
                if (t.mode != "block_end" || !take(t)) continue;
                bool valid = rc == ORPHEUS_OK;
                std::string error = valid ? "" : "block_failed";
                uint32_t values_frames = 0;
                Json values = Json::array();
                if (valid && t.kind == "task") {
                    values.push_back(runtime.task_calls(t.name));
                    values_frames = 1;
                } else if (valid && t.kind == "slot") {
                    int read_rc = ORPHEUS_OK;
                    if (t.form == ORPHEUS_FORM_SCALAR) {
                        OrpheusValue v{}; read_rc = runtime.read_id(t.id, &v);
                        if (read_rc == ORPHEUS_OK) {
                            if (t.dtype == "f32" && v.type == ORPHEUS_VALUE_FLOAT) values.push_back(numeric(v.value.f32));
                            else if (t.dtype == "i32" && v.type == ORPHEUS_VALUE_INT) values.push_back(v.value.i32);
                            else if (t.dtype == "bool" && v.type == ORPHEUS_VALUE_BOOL) values.push_back(!!v.value.b);
                            else read_rc = ORPHEUS_ERR_INVALID_ARG;
                        }
                    } else if (t.dtype == "f32") {
                        std::vector<float> src(t.capacity);
                        read_rc = runtime.get_bulk_id(t.id,src.data(),src.size());
                        if (read_rc == ORPHEUS_OK) for (float f : src) values.push_back(numeric(f));
                    } else {
                        std::vector<int32_t> src(t.capacity);
                        read_rc = runtime.get_bulk_id(t.id,src.data(),src.size());
                        if (read_rc == ORPHEUS_OK) for (auto n : src) values.push_back(n);
                    }
                    valid = read_rc == ORPHEUS_OK;
                    if (valid) values_frames = t.capacity;
                    else error = "slot_read_failed";
                } else if (valid) {
                    const auto* b = t.kind == "input" ? runtime.get_input_buffer(t.node,t.name) :
                        runtime.get_output_buffer(t.node,t.name);
                    valid = valid_buffer(t,b) && b->frame_count > 0;
                    if (valid) { values_frames = b->frame_count; values = buffer_values(t,b); }
                    else error = "buffer_unavailable";
                }
                emit(t, Json{{"record","sample"},{"boundary","block_end"},{"freshness","snapshot_unknown"},
                    {"frame",frame},{"rate",rate},{"graph_frame",frame},{"graph_tick",tick},
                    {"epoch",epoch},{"flags",flags},{"block_frames",frames},{"frames",values_frames},
                    {"channels",t.channels},{"values",valid ? values : Json::array()},{"reason",error}}, frame,valid);
            }
        } catch (...) { reason_ = "capture_error"; }
    }

    bool finish(uint64_t processed, bool complete, int rc) {
        if (finished_) return false;
        finished_ = true;
        Json summaries = Json::array();
        for (const auto& t : tracks_) summaries.push_back(Json{{"rows",t.rows},{"invalid",t.invalid},
            {"observed_boundaries",t.seen},{"first_graph_frame",t.rows ? Json(t.first_frame) : Json(nullptr)},
            {"last_graph_frame",t.rows ? Json(t.last_frame) : Json(nullptr)}});
        const std::string result = reason_.empty() ? (rc == ORPHEUS_OK ? (complete ? "complete" : "interrupted") : "run_error") : reason_;
        const bool saved = line(Json{{"record","footer"},{"status",result},{"run_complete",complete},
            {"run_rc",rc},{"processed_frames",processed},{"rows",rows_},{"track_summary",summaries}},true);
        file_.flush();
        return saved && bool(file_);
    }
};

} // namespace orpheus
#endif
