#include "orpheus_runtime/plan.h"

#include "orpheus_abi.h"

#include "json.hpp"

#include <algorithm>
#include <fstream>
#include <iostream>
#include <stdexcept>

using json = nlohmann::json;

namespace orpheus {

static Plan load_plan(const std::string& path, bool replay) {
    std::ifstream f(path);
    json j;
    f >> j;
    // 动态宿主不消费任务释放路由，不能把目标入口当成普通独立时钟运行。
    for (const char* key : {"task_release_routes", "task_release_targets"}) {
        if (!j.contains(key)) continue;
        const auto& entries = j.at(key);
        if (!entries.is_array() || !entries.empty())
            throw std::invalid_argument("任务释放计划需要独立的生成宿主适配器；当前动态宿主不支持");
    }
    if (replay) {
        const auto target = j.value("target", "win");
        if ((target != "win" && target != "auto") ||
            (j.contains("backend") && !j.at("backend").is_null() && j.at("backend") != "dynamic"))
            throw std::invalid_argument("回放只支持本机动态目标");
        for (const char* key : {"bridges","clock_domains","trigger_groups","sport_bindings","declarations","ignored_nodes"})
            if (j.contains(key) && !j.at(key).empty())
                throw std::invalid_argument("回放不支持外部桥、时钟域或板端绑定");
        if (j.value("schedule", json::object()).value("multi_clock", false))
            throw std::invalid_argument("回放仅支持单一时钟");
        for (const auto& task : j.at("tasks"))
            if (!task.value("clock_domain", "").empty() || !task.value("trigger_group", "").empty())
                throw std::invalid_argument("回放不支持外部任务时钟");
        if (j.contains("implementations"))
            for (const auto& item : j.at("implementations"))
                if (item != json{{"kind", "source"}})
                    throw std::invalid_argument("回放不支持自定义组件库");
    }

    Plan p;
    p.abi_version = j.value("abi_version", 1u);
    p.sample_rate = j.value("sample_rate", 48000u);
    p.block_size = j.value("block_size", 128u);
    p.buffer_size = j.value("buffer_size", 0u);
    p.duration_frames = j.value("duration_frames", 0u);
    p.task_id = j.value("task_id", "default");
    p.flow_mode = j.value("flow_mode", "dataflow");
    p.entry_nodes = j.value("entry_nodes", std::vector<std::string>{});
    for (const auto& item : j.value("graph_parameter_slots", json::array())) {
        GraphParameterConfig slot;
        slot.node = item.at("node").get<std::string>();
        slot.port = item.at("port").get<std::string>();
        slot.kind = item.at("kind").get<std::string>();
        slot.source_node = item.value("source_node", "");
        slot.source_port = item.value("source_port", "");
        slot.dormant = item.value("dormant", false);
        const auto& value = item.at("value");
        slot.value = slot.kind == "bool" ? double(value.get<bool>()) : value.get<double>();
        p.graph_parameter_slots.push_back(std::move(slot));
    }
    for (auto it = j.at("call_graph").begin(); it != j.at("call_graph").end(); ++it) {
        auto& edges = p.call_graph[it.key()];
        for (const auto& edge : it.value()) {
            CallConfig call;
            call.node = edge.at("node").get<std::string>();
            call.every = edge.at("every").get<uint32_t>();
            call.phase = edge.at("phase").get<uint32_t>();
            call.output_port = edge.value("output_port", 0u);
            call.input_port = edge.value("input_port", 0u);
            edges.push_back(call);
        }
    }
    p.schedule_tick = j.value("schedule", json::object()).value("tick", 0u);
    const auto bridge_identity = j.value("bridge_identity", json::object());
    p.bridge_graph_hash = bridge_identity.value("graph_hash", UINT64_C(0));
    p.bridge_plan_hash = bridge_identity.value("plan_hash", UINT64_C(0));
    p.bridge_id_map_hash = bridge_identity.value("id_map_hash", UINT64_C(0));

    for (const auto& t : j.value("tasks", json::array())) {
        TaskConfig tc;
        tc.id = t.value("id", "default");
        tc.name = t.value("name", tc.id);
        tc.sample_rate = t.value("sample_rate", p.sample_rate);
        tc.block_size = t.value("block_size", p.block_size);
        tc.priority = t.value("priority", 0);
        tc.entry_nodes = t.value("entry_nodes", std::vector<std::string>{});
        const auto schedule = t.value("schedule", json::object());
        tc.schedule_tick = schedule.value("tick", tc.block_size);
        for (const auto& n : t.value("nodes", json::array())) {
            tc.nodes.push_back(n.get<std::string>());
        }
        for (const auto& n : t.value("execution_order", json::array())) {
            tc.execution_order.push_back(n.get<std::string>());
        }
        const auto task_periods = schedule.value("periods", json::object());
        for (auto it = task_periods.begin(); it != task_periods.end(); ++it) {
            tc.periods[it.key()] = it.value().get<uint32_t>();
        }
        const auto task_phases = schedule.value("phases", t.value("phases", json::object()));
        for (auto it = task_phases.begin(); it != task_phases.end(); ++it) {
            tc.phases[it.key()] = it.value().get<uint32_t>();
        }
        p.tasks.push_back(tc);
    }

    for (const auto& n : j.value("nodes", json::array())) {
        p.nodes.push_back(n.get<std::string>());
    }
    for (const auto& n : j.value("execution_order", json::array())) {
        p.execution_order.push_back(n.get<std::string>());
    }

    auto node_configs = j.value("node_configs", json::object());
    const auto implementations = j.value("implementations", json::object());
    for (auto it = node_configs.begin(); it != node_configs.end(); ++it) {
        try {
        NodeConfig cfg;
        cfg.id = it.key();
        cfg.component = it.value().value("component", "");
        if (j.contains("backend") && j["backend"] == "dynamic" && implementations.contains(cfg.component)) {
            cfg.library_path = implementations[cfg.component].value("artifact", "");
        }
        cfg.version = it.value().value("version", "");
        cfg.task = it.value().value("task", "default");
        cfg.output_drive_ports = it.value().value(
            "output_drive_ports", std::map<std::string, uint32_t>{});
        cfg.trigger_output_ports = it.value().value(
            "trigger_output_ports", std::vector<std::string>{});
        cfg.array_parameters = it.value().value(
            "array_parameters", std::vector<std::string>{});
        cfg.resource_access = it.value().value("resource_access", std::map<std::string, std::string>{});
        json params_json = it.value().value("params", json::object());
        for (auto pit = params_json.begin(); pit != params_json.end(); ++pit) {
            if (pit.value().is_string()) {
                cfg.params[pit.key()] = pit.value().get<std::string>();
            } else {
                cfg.params[pit.key()] = pit.value().dump();
            }
        }
        const auto audio_payloads = it.value().value(
            "input_audio_payload_ports", std::vector<std::string>{});
        for (const auto& pid : it.value().value("input_ports", json::array())) {
            const auto port_id = pid.get<std::string>();
            cfg.input_ports.push_back(port_id);
            cfg.input_is_audio.push_back(
                it.value().at("port_signatures").at(port_id).at("type").get<std::string>() == "audio");
            cfg.input_is_audio_payload.push_back(
                std::find(audio_payloads.begin(), audio_payloads.end(), port_id) != audio_payloads.end());
        }
        const auto signatures = it.value().value("port_signatures", json::object());
        for (auto signature = signatures.begin(); signature != signatures.end(); ++signature) {
            cfg.port_types.emplace(signature.key(), signature.value().value("type", ""));
            const auto rate = signature.value().find("sample_rate");
            if (rate != signature.value().end() && rate->is_number())
                cfg.port_sample_rates.emplace(signature.key(), rate->get<double>());
        }
        for (const auto& pid : it.value().value("output_ports", json::array())) {
            const auto port_id = pid.get<std::string>();
            cfg.output_ports.push_back(port_id);
            const auto signature = signatures.find(port_id);
            if (signature != signatures.end() && signature->value("type", "") == "audio")
                cfg.audio_output_ports.push_back(port_id);
        }
        for (const auto& hp : it.value().value("host_ports", json::array())) {
            HostPortConfig port;
            port.port = hp.at("port").get<std::string>();
            port.slot = hp.at("slot").get<std::string>();
            port.status = hp.at("status").get<std::string>();
            port.access = hp.at("access").get<std::string>();
            port.connected = hp.at("connected").get<bool>();
            port.channels = hp.at("channels").get<uint32_t>();
            port.frames = hp.at("frames").get<uint32_t>();
            port.sample_format = hp.at("sample_format").get<std::string>();
            cfg.host_ports.push_back(port);
        }
        {
            auto obs = it.value().value("output_port_block_sizes", json::object());
            for (auto oit = obs.begin(); oit != obs.end(); ++oit) {
                cfg.output_port_block_sizes[oit.key()] = static_cast<uint32_t>(oit.value().get<int>());
            }
            auto och = it.value().value("output_port_channels", json::object());
            for (auto oit = och.begin(); oit != och.end(); ++oit) {
                cfg.output_port_channels[oit.key()] = static_cast<uint32_t>(oit.value().get<int>());
            }
            auto formats = it.value().value("output_port_sample_formats", json::object());
            for (auto oit = formats.begin(); oit != formats.end(); ++oit) {
                cfg.output_port_sample_formats[oit.key()] = oit.value().get<std::string>();
            }
        }
        cfg.divisor = it.value().value("divisor", 1u);
        cfg.period = it.value().value("period", 0u);
        cfg.phase = it.value().value("phase", -1);
        cfg.block_size = it.value().value("block_size", 0u);
        cfg.frames = it.value().value("frames", 0u);
        cfg.frame_step = it.value().value("frame_step", 0u);
        cfg.frame_origin = it.value().value("frame_origin", UINT64_C(0));
        auto snapshot = [&](const char* key, SnapshotConfig& s) {
            if (!it.value().contains(key)) return;
            const auto& v = it.value().at(key);
            s.src = v.at("src").get<std::string>();
            s.read = v.at("read").get<std::string>();
            s.sequence = v.at("sequence").get<std::string>();
            s.dst = v.at("dst").get<std::string>();
            s.write = v.at("write").get<std::string>();
            s.ready = v.at("ready").get<std::string>();
            s.count = v.at("count").get<uint32_t>();
        };
        snapshot("snapshot_request", cfg.snapshot_request);
        snapshot("snapshot_response", cfg.snapshot_response);
        cfg.released_entry = it.value().value("released_entry", false);
        cfg.release_task = it.value().value("release_task", "");
        cfg.release_policy = it.value().value("release_policy", "");
        cfg.release_endpoint = it.value().value("release_endpoint", "");
        cfg.timeline_from_delivery = it.value().value("timeline_from_delivery", false);
        cfg.sample_rate = it.value().value("sample_rate", 0.0);
        p.node_configs[it.key()] = cfg;
        } catch (const std::exception& e) {
            std::cerr << "[Plan] parse node config failed: " << it.key()
                      << " json=" << it.value().dump() << " error=" << e.what() << "\n";
            throw;
        }
    }

    auto buffers = j.value("buffers", json::object());
    for (auto it = buffers.begin(); it != buffers.end(); ++it) {
        BufferConfig bc;
        bc.id = it.key();
        bc.from = it.value().value("from", "");
        bc.to = it.value().value("to", "");
        bc.sample_format = it.value().value("sample_format", "f32");
        bc.channels = it.value().value("channels", 2u);
        bc.frame_count = it.value().value("frame_count", p.block_size);
        bc.initially_empty = it.value().value("initially_empty", false);
        bc.rate_bridge = it.value().value("rate_bridge", false);
        bc.task_bridge = it.value().value("task_bridge", false);
        bc.producer_frames = it.value().value("producer_frames", 0u);
        bc.capacity_frames = it.value().value("capacity_frames", 0u);
        p.buffers[it.key()] = bc;
    }

    for (const auto& c : j.value("connections", json::array())) {
        ConnectionConfig cc;
        cc.from = c.value("from", "");
        cc.to = c.value("to", "");
        cc.buffer = c.value("buffer", "");
        p.connections.push_back(cc);
    }

    for (const auto& m : j.value("modules", json::array())) {
        ModuleConfig mc;
        mc.path = m.value("path", "");
        mc.id = m.value("id", 0u);
        for (const auto& leaf : m.value("leaves", json::array())) {
            mc.leaves.emplace_back(leaf.value("node", ""), leaf.value("slot", 0u));
        }
        p.modules.push_back(mc);
    }

    for (const auto& cl : j.value("control_links", json::array())) {
        ControlLinkConfig cc;
        cc.src_node = cl.value("src_node", "");
        cc.src_param = cl.value("src_param", "");
        cc.dst_node = cl.value("dst_node", "");
        cc.dst_param = cl.value("dst_param", "");
        cc.src_slot = cl.value("src_slot", cc.src_param);
        cc.dst_slot = cl.value("dst_slot", cc.dst_param);
        cc.type = cl.value("type", "float");
        cc.transport = cl.value("transport", "scalar");
        cc.delivery = cl.value("delivery", "");
        for (const auto& d : cl.value("shape", json::array())) {
            cc.shape.push_back(static_cast<uint32_t>(d.get<int>()));
        }
        cc.count = cl.value("count", 1u);
        p.control_links.push_back(cc);
    }

    if (j.contains("resources") && !j.at("resources").empty()) {
        const auto& layout = j.at("resources");
        if (layout.at("version") != 2) throw std::invalid_argument("未知模型资源版本");
        p.tune_bytes = layout.at("tune_bytes").get<uint32_t>();
        p.resource_fingerprint = layout.at("fingerprint").get<std::string>();
        const std::map<std::string,uint8_t> kinds{{"slot",0},{"memory",1},{"slice",2},{"port",3}};
        const std::map<std::string,uint8_t> types{{"float",0},{"int",1},{"bool",2},{"string",3},{"bytes",4}};
        const std::map<std::string,uint8_t> permissions{{"read",1},{"write",2},{"read_write",3}};
        for (const auto& item : layout.at("entries")) {
            ResourceSpec e{};
            e.id = item.at("id").get<uint32_t>();
            e.node = item.at("node").get<std::string>();
            e.key = item.value("target", item.at("key").get<std::string>());
            e.port = item.value("port", std::string());
            e.source = kinds.at(item.at("source").get<std::string>());
            e.type = types.at(item.at("type").get<std::string>());
            e.access = permissions.at(item.at("access").get<std::string>());
            e.size = item.at("size").get<uint32_t>();
            e.count = item.value("count", 0u);
            e.blocks = item.value("blocks", 1u);
            e.offset = item.value("offset", 0u);
            e.bulk = item.value("bulk", false);
            if (!p.resources.empty() && e.id <= p.resources.back().id)
                throw std::invalid_argument("模型资源 ID 重复或未排序");
            p.resources.push_back(e);
        }
    }
    for (const auto& e : j.value("id_map", json::array())) {
        IdMapEntry ie;
        ie.id = e.value("id", 0u);
        ie.node = e.value("node", "");
        ie.key = e.value("key", "");
        ie.kind = e.value("kind", "TUNE") == "RTC" ? ORPHEUS_ID_RTC
                 : e.value("kind", "TUNE") == "PROBE" ? ORPHEUS_ID_PROBE
                 : e.value("kind", "TUNE") == "STATE" ? ORPHEUS_ID_STATE
                 : e.value("kind", "TUNE") == "CUSTOM" ? ORPHEUS_ID_CUSTOM
                 : ORPHEUS_ID_TUNE;
        ie.form = e.value("form", "SCALAR") == "BULK" ? ORPHEUS_FORM_BULK
                  : e.value("form", "SCALAR") == "MODULE" ? ORPHEUS_FORM_MODULE
                  : ORPHEUS_FORM_SCALAR;
        ie.type = e.value("type", "float");
        ie.count = e.value("count", 1u);
        ie.name = e.value("name", ie.key);
        ie.runtime = e.value("runtime", false);
        ie.double_bank = e.value("double_bank", false);
        p.id_map.push_back(ie);
    }

    return p;
}

Plan Plan::load_from_file(const std::string& path) { return load_plan(path, false); }
Plan Plan::load_local_replay(const std::string& path) { return load_plan(path, true); }

} // namespace orpheus
