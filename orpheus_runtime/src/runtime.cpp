namespace orpheus {
struct DebugChainHooks {
    static void result(void* user, int raw, int rc);
};
}
// 只在本翻译单元的静态链函数中观察故障归属后的最终返回值。
#define ORPHEUS_CHAIN_ON_RESULT(user, raw, rc) ::orpheus::DebugChainHooks::result(user, raw, rc)
#include "orpheus_runtime/runtime.h"
#undef ORPHEUS_CHAIN_ON_RESULT
#include "orpheus_runtime/debug_execution.h"

#include <cstring>
#include <cstdlib>
#include <cmath>
#include <limits>
#include <algorithm>
#include <functional>
#include <iostream>

#ifdef _WIN32
#include <windows.h>
#else
#include <limits.h>
#include <stdlib.h>
#endif

namespace orpheus {

namespace {
bool valid_graph_parameter(const std::string& kind, double value) {
    if (kind == "float")
        return std::isfinite(value) && std::abs(value) <= std::numeric_limits<float>::max();
    if (kind == "int")
        return value >= INT32_MIN && value <= INT32_MAX && std::trunc(value) == value;
    return kind == "bool" && (value == 0 || value == 1);
}
}

bool Runtime::set_graph_parameter(const std::string& node, const std::string& port, double value) {
    auto params = graph_parameters_.find(node);
    if (params == graph_parameters_.end()) return false;
    auto slot = params->second.find(port);
    if (slot == params->second.end() || slot->second.linked || !valid_graph_parameter(slot->second.kind, value)) return false;
    auto& state = slot->second.value;
    state.committed = slot->second.kind == "float" ? static_cast<float>(value) : value;
    ++state.version;
    return true;
}

const Runtime::GraphParameterValue* Runtime::graph_parameter(const std::string& node, const std::string& port) const {
    auto params = graph_parameters_.find(node);
    if (params == graph_parameters_.end()) return nullptr;
    auto slot = params->second.find(port);
    return slot == params->second.end() ? nullptr : &slot->second.value;
}
static std::string to_absolute_path(const std::string& path) {
#ifdef _WIN32
    char buffer[MAX_PATH];
    DWORD len = GetFullPathNameA(path.c_str(), MAX_PATH, buffer, nullptr);
    if (len > 0 && len < MAX_PATH) {
        return std::string(buffer);
    }
#else
    char buffer[PATH_MAX];
    if (realpath(path.c_str(), buffer) != nullptr) {
        return std::string(buffer);
    }
#endif
    return path;
}

static size_t align_up(size_t v, size_t a) {
    if (a == 0) return v;
    return (v + a - 1) & ~(a - 1);
}

static bool bulk_values_valid(const SlotEntry& slot, const void* data, size_t count) {
    if (count > 0 && data == nullptr) return false;
    if (slot.type != ORPHEUS_VALUE_INT || (slot.min_i32 == 0 && slot.max_i32 == 0))
        return true;
    if (slot.size != sizeof(int32_t)) return false;
    for (size_t i = 0; i < count; ++i) {
        int32_t value;
        std::memcpy(&value, static_cast<const uint8_t*>(data) + i * sizeof(value), sizeof(value));
        if (value < slot.min_i32 || value > slot.max_i32) return false;
    }
    return true;
}

struct PortRef {
    std::string node_id;
    std::string port_id;
    explicit PortRef(const std::string& s) {
        size_t pos = s.find(':');
        if (pos == std::string::npos) {
            node_id = s;
            port_id = "";
        } else {
            node_id = s.substr(0, pos);
            port_id = s.substr(pos + 1);
        }
    }
};

Runtime::Runtime() {}

Runtime::~Runtime() {
    // Destroy instances in reverse order
    for (auto it = instances_.rbegin(); it != instances_.rend(); ++it) {
        Instance& inst = *it->second;
        if (inst.interface_ && inst.interface_->destroy) {
            inst.interface_->destroy(inst.state);
        }
    }
}

int Runtime::load_plan(const Plan& plan, const std::string& component_dir) {
    plan_ = plan;
    ready_ = false;
    orpheus_fault_store(&process_gate_.requested,0);
    orpheus_fault_store(&process_gate_.active,0);
    fault_index_.clear();
    faults_.clear();
    for(const auto& id : plan.execution_order) faults_[id] = OrpheusFaultSlot{};
    for(auto& entry : faults_) fault_index_.push_back({&entry.first,&entry.second});
    block_counter_ = 0;
    releases_.clear();
    for (const auto& entry : plan_.node_configs)
        if (!entry.second.release_task.empty()) releases_[entry.second.release_task] = ReleaseState{};
    task_counters_.clear();
    frame_index_ = 0;
    timeline_epoch_ = 1;
    timeline_flags_ = ORPHEUS_TIMELINE_DISCONTINUITY;
    task_frame_indices_.clear();
    task_timeline_flags_.clear();
    for (const auto& task : plan_.tasks) {
        task_counters_[task.id] = 0;
        task_frame_indices_[task.id] = 0;
        task_timeline_flags_[task.id] = ORPHEUS_TIMELINE_DISCONTINUITY;
    }
    std::string abs_component_dir = to_absolute_path(component_dir);

    // Create component interfaces (one per component type)
    for (const auto& node_id : plan_.nodes) {
        const auto& cfg = plan_.node_configs[node_id];
        if (interfaces_.find(cfg.component) != interfaces_.end()) {
            continue;
        }

        // Map component id to library file name: orpheus.builtin.gain -> liborpheus_builtin_gain.dll
        std::string lib_name = cfg.component;
        for (char& c : lib_name) {
            if (c == '.') c = '_';
        }

#ifdef _WIN32
        std::string lib_path = abs_component_dir + "\\lib" + lib_name + ".dll";
#elif defined(__APPLE__)
    std::string lib_path = abs_component_dir + "/lib" + lib_name + ".dylib";
#else
        std::string lib_path = abs_component_dir + "/lib" + lib_name + ".so";
#endif

        if (!cfg.library_path.empty()) {
            lib_path = cfg.library_path;
        }
        const OrpheusComponentInterface* iface = loader_.load(lib_path);
        if (!iface) {
            orpheus_fault_update(&faults_.at(node_id),ORPHEUS_FAULT_INITIALIZE,0,ORPHEUS_ERR_PROCESSING,0,timeline_epoch_);
            std::cerr << "[Runtime] failed to load " << lib_path << std::endl;
            return -1;
        }
        interfaces_[cfg.component] = iface;
    }

    // Allocate buffers
    for (const auto& kv : plan_.buffers) {
        const BufferConfig& bc = kv.second;
        auto buf = std::unique_ptr<OrpheusBuffer>(new OrpheusBuffer());
        buf->data = nullptr;
        if (bc.sample_format == "i32" && !bc.rate_bridge && !bc.task_bridge) {
            buf->format = ORPHEUS_FORMAT_I32;
        } else if (bc.sample_format.empty() || bc.sample_format == "f32") {
            buf->format = ORPHEUS_FORMAT_F32;
        } else {
            std::cerr << "[Runtime] unsupported buffer format or bridge: "
                      << bc.id << " (" << bc.sample_format << ")" << std::endl;
            return ORPHEUS_ERR_UNSUPPORTED;
        }
        buf->channels = bc.channels;
        buf->frame_capacity = bc.frame_count;
        buf->frame_count = bc.initially_empty ? 0 : bc.frame_count;
        buf->interleaved = true;
        buffers_[bc.id] = std::move(buf);
    }

    // 按元素类型分别分配，避免把整数写入float对象。
    size_t total_floats = 0, total_integers = 0;
    for (const auto& kv : buffers_) {
        const size_t count = static_cast<size_t>(kv.second->frame_capacity) * kv.second->channels;
        if (kv.second->format == ORPHEUS_FORMAT_I32) total_integers += count;
        else total_floats += count;
    }
    buffer_memory_.resize(total_floats, 0.0f);
    integer_buffer_memory_.resize(total_integers, 0);

    size_t offset = 0, integer_offset = 0;
    for (const auto& kv : buffers_) {
        OrpheusBuffer* buf = kv.second.get();
        const size_t count = static_cast<size_t>(buf->frame_capacity) * buf->channels;
        if (buf->format == ORPHEUS_FORMAT_I32) {
            buf->data = integer_buffer_memory_.data() + integer_offset;
            integer_offset += count;
        } else {
            buf->data = buffer_memory_.data() + offset;
            offset += count;
        }
    }

    // Create instances
    // v2 模块连续内存：按 plan.modules 递归布局，每个模块（含根）一块连续内存，
    // 叶子状态按执行序排在模块内、子模块紧随其后——与生成路径的嵌套结构体同一规则。
    const size_t kAlign = 8;
    std::map<std::string, std::vector<std::string>> module_children;
    std::map<std::string, uint32_t> module_id_of;
    for (const auto& m : plan_.modules) {
        module_id_of[m.path] = m.id;
        if (m.path.empty()) continue;
        size_t sep = m.path.rfind("__");
        std::string parent = sep == std::string::npos ? "" : m.path.substr(0, sep);
        module_children[parent].push_back(m.path);
    }
    std::map<std::string, std::pair<size_t, size_t>> node_size_align;
    for (const auto& node_id : plan_.execution_order) {
        auto iface_it = interfaces_.find(plan_.node_configs[node_id].component);
        if (iface_it == interfaces_.end()) return -1;
        const OrpheusComponentDescriptor* desc = iface_it->second->get_descriptor();
        node_size_align[node_id] = {
            (size_t)desc->state_size,
            desc->alignment > 0 ? (size_t)desc->alignment : kAlign,
        };
    }
    std::map<std::string, size_t> module_alignment;
    std::function<size_t(const std::string&)> resolve_alignment =
        [&](const std::string& path) -> size_t {
        size_t alignment = 1;
        for (const auto& module : plan_.modules) {
            if (module.path != path) continue;
            for (const auto& leaf : module.leaves) {
                auto node = node_size_align.find(leaf.first);
                if (node != node_size_align.end())
                    alignment = std::max(alignment, node->second.second);
            }
        }
        for (const auto& child : module_children[path])
            alignment = std::max(alignment, resolve_alignment(child));
        module_alignment[path] = alignment;
        return alignment;
    };
    const size_t arena_alignment = resolve_alignment("");
    std::map<std::string, size_t> node_offset;
    std::function<size_t(const std::string&, size_t)> assign_layout =
        [&](const std::string& path, size_t base) -> size_t {
        size_t cursor = base;
        for (const auto& m : plan_.modules) {
            if (m.path != path) continue;
            for (const auto& leaf : m.leaves) {
                auto it = node_size_align.find(leaf.first);
                if (it == node_size_align.end() || it->second.first == 0) continue;
                cursor = align_up(cursor, it->second.second);
                node_offset[leaf.first] = cursor;
                cursor += align_up(it->second.first, it->second.second);
            }
        }
        for (const auto& child : module_children[path]) {
            size_t cb = align_up(cursor, module_alignment[child]);
            cursor = assign_layout(child, cb);
            module_layout_[module_id_of[child]] = {cb, cursor - cb};
        }
        return base + align_up(cursor - base, module_alignment[path]);
    };
    const size_t arena_total = assign_layout("", 0);
    module_layout_[0] = {0, arena_total};
    if (arena_total > std::numeric_limits<size_t>::max() - (arena_alignment - 1)) {
        std::cerr << "[Runtime] 组件状态 Arena 容量溢出" << std::endl;
        return ORPHEUS_ERR_OUT_OF_MEMORY;
    }
    state_arena_.assign(arena_total + arena_alignment - 1, 0);
    const uintptr_t arena_address = reinterpret_cast<uintptr_t>(state_arena_.data());
    state_arena_offset_ = (arena_alignment - arena_address % arena_alignment) % arena_alignment;

    for (const auto& node_id : plan_.execution_order) {
        const auto& cfg = plan_.node_configs[node_id];
        auto iface_it = interfaces_.find(cfg.component);
        if (iface_it == interfaces_.end()) {
            return -1;
        }
        const OrpheusComponentInterface* iface = iface_it->second;
        const OrpheusComponentDescriptor* desc = iface->get_descriptor();

        auto inst = std::unique_ptr<Instance>(new Instance());
        inst->node_id = node_id;
        inst->fault = &faults_.at(node_id);
        inst->interface_ = iface;
        inst->state = nullptr;
        inst->state_size = desc->state_size;

        auto no_it = node_offset.find(node_id);
        void* state_block = (no_it != node_offset.end())
                                ? static_cast<void*>(state_arena_.data() + state_arena_offset_ + no_it->second)
                                : nullptr;

        int result = initialize_instance(*inst, cfg, state_block);
        if (result != ORPHEUS_OK) {
            orpheus_fault_update(inst->fault,ORPHEUS_FAULT_INITIALIZE,0,result,0,timeline_epoch_);
            if(inst->state && iface->destroy) iface->destroy(inst->state);
            return result;
        }

        // 槽维度和初值可能由 prepare 决定，注册与影子初始化必须在其后。
        // v2 主动注册：组件把槽（地址/类型/说明）注册进实例槽表。
        // 旧 DLL（abi_version=1）或未实现 register_slots 的组件走 v1 回调路径。
        if (desc->abi_version >= 2 && iface->register_slots) {
            OrpheusRegistry reg;
            reg.ctx = inst.get();
            reg.add = [](void* ctx, const OrpheusSlotInfo* info) -> OrpheusSlotId {
                Instance* inst = static_cast<Instance*>(ctx);
                if (info == nullptr || info->key == nullptr || info->count == 0) {
                    return ORPHEUS_SLOT_ID_INVALID;
                }
                /* 上下边界：整块越界与内部越界在此拒绝 */
                if (!info->size || info->offset > inst->state_size ||
                    info->count > (inst->state_size - info->offset) / info->size) {
                    return ORPHEUS_SLOT_ID_INVALID;
                }
                if (inst->slot_index.find(info->key) != inst->slot_index.end()) {
                    return ORPHEUS_SLOT_ID_INVALID;  /* 键重复 */
                }
                SlotEntry e;
                e.key = info->key;
                e.name = info->name ? info->name : "";
                e.kind = info->kind;
                e.type = info->type;
                e.offset = info->offset;
                e.data = static_cast<char*>(inst->state) + info->offset;
                if (info->flags & ORPHEUS_SLOT_TUNE) e.bind_tune = info->bind_tune;
                e.size = info->size;
                e.count = info->count;
                e.min_f32 = info->min_f32;
                e.max_f32 = info->max_f32;
                e.min_i32 = info->min_i32;
                e.max_i32 = info->max_i32;
                e.unit = info->unit ? info->unit : "";
                e.update_policy = info->update_policy;
                e.flags = info->flags;
                size_t idx = inst->slots.size();
                inst->slots.push_back(std::move(e));
                inst->slot_index[info->key] = idx;
                return static_cast<OrpheusSlotId>(idx);
            };
            reg.update = nullptr;
            result = iface->register_slots(inst->state, &reg);
            if (result != ORPHEUS_OK) {
                orpheus_fault_update(inst->fault,ORPHEUS_FAULT_INITIALIZE,0,result,0,timeline_epoch_);
                std::cerr << "[Runtime] register_slots failed for node " << node_id
                          << ": " << result << std::endl;
                iface->destroy(inst->state);
                return result;
            }
        }

        instances_[node_id] = std::move(inst);
    }

    // 在控制链和宿主缓存槽地址之前完成唯一一次标定绑定。
    int result = init_resources();
    if (result != ORPHEUS_OK) return result;

    // Size port arrays and build port id -> slot index maps
    for (auto& kv : instances_) {
        Instance& inst = *kv.second;
        const NodeConfig& cfg = plan_.node_configs[inst.node_id];
        for (size_t i = 0; i < cfg.input_ports.size(); ++i) {
            inst.input_index[cfg.input_ports[i]] = i;
        }
        for (size_t i = 0; i < cfg.output_ports.size(); ++i) {
            inst.output_index[cfg.output_ports[i]] = i;
        }
        inst.inputs.resize(cfg.input_ports.size(), nullptr);
        inst.outputs.resize(cfg.output_ports.size(), nullptr);
    }

    // Bind buffers to instance inputs/outputs by port id (unconnected pins stay nullptr).
    // Fan-out: connections sharing the same source port share one buffer, so every
    // downstream node reads the data written by the producer (consumers are read-only).
    // rate-bridge 边（merge 节点输入）：生产者不直写桥接 buffer，而是写共享 staging
    // （自己的块长），触发后由 process_block 按写游标滚入桥接 buffer（深度=合流量子）。
    std::map<std::string, OrpheusBuffer*> fanout_buffer;
    for (const auto& conn : plan_.connections) {
        PortRef from_ref(conn.from);
        PortRef to_ref(conn.to);
        OrpheusBuffer* edge_buf = buffers_[conn.buffer].get();
        const BufferConfig& buffer_cfg = plan_.buffers[conn.buffer];
        const bool is_bridge = buffer_cfg.rate_bridge || buffer_cfg.task_bridge;

        Instance* from_inst = instances_[from_ref.node_id].get();
        Instance* to_inst = instances_[to_ref.node_id].get();
        if (!from_inst || !to_inst) {
            std::cerr << "[Runtime] connection references unknown node: "
                      << conn.from << " -> " << conn.to << std::endl;
            return -1;
        }

        // 源端口直写 buffer：普通边=共享 fanout 边 buffer；桥接源=独立 staging。
        OrpheusBuffer* src_buf = nullptr;
        auto shared = fanout_buffer.find(conn.from);
        if (shared != fanout_buffer.end()) {
            src_buf = shared->second;
        } else if (!is_bridge) {
            src_buf = edge_buf;
            fanout_buffer[conn.from] = src_buf;
        } else {
            const NodeConfig& from_cfg = plan_.node_configs[from_ref.node_id];
            uint32_t stride = 0;
            auto bs_it = from_cfg.output_port_block_sizes.find(from_ref.port_id);
            if (bs_it != from_cfg.output_port_block_sizes.end()) stride = bs_it->second;
            if (stride == 0) stride = from_cfg.block_size > 0 ? from_cfg.block_size : plan_.block_size;
            uint32_t chans = 1;
            auto ch_it = from_cfg.output_port_channels.find(from_ref.port_id);
            if (ch_it != from_cfg.output_port_channels.end()) chans = ch_it->second;
            auto staging = std::unique_ptr<OrpheusBuffer>(new OrpheusBuffer());
            staging->format = ORPHEUS_FORMAT_F32;
            staging->channels = chans;
            staging->frame_capacity = stride;
            staging->frame_count = stride;
            staging->interleaved = true;
            auto mem = std::unique_ptr<float[]>(new float[static_cast<size_t>(stride) * chans]());
            staging->data = mem.get();
            staging_memory_.push_back(std::move(mem));
            src_buf = staging.get();
            staging_buffers_.push_back(std::move(staging));
            fanout_buffer[conn.from] = src_buf;
        }

        auto oi = from_inst->output_index.find(from_ref.port_id);
        if (oi != from_inst->output_index.end()) {
            from_inst->outputs[oi->second] = src_buf;
        } else if (from_inst->output_index.empty()) {
            from_inst->outputs.push_back(src_buf);  // legacy plans without port lists
        } else {
            std::cerr << "[Runtime] unknown output port: " << conn.from << std::endl;
            return -1;
        }

        OrpheusBuffer* dst_buf = is_bridge ? edge_buf : src_buf;
        auto ii = to_inst->input_index.find(to_ref.port_id);
        if (ii != to_inst->input_index.end()) {
            to_inst->inputs[ii->second] = dst_buf;
        } else if (to_inst->input_index.empty()) {
            to_inst->inputs.push_back(dst_buf);  // legacy plans without port lists
        } else {
            std::cerr << "[Runtime] unknown input port: " << conn.to << std::endl;
            return -1;
        }

        if (buffer_cfg.rate_bridge) {
            BridgeCopy cp;
            cp.staging = src_buf;
            cp.bridge = edge_buf;
            cp.frames = src_buf->frame_capacity;
            cp.channels = src_buf->channels;
            bridge_copies_[from_ref.node_id].push_back(cp);
        }
        if (buffer_cfg.task_bridge) {
            auto bridge = std::unique_ptr<TaskBridge>(new TaskBridge());
            bridge->staging = src_buf;
            bridge->consumer = edge_buf;
            bridge->consumer_node = to_ref.node_id;
            bridge->channels = edge_buf->channels;
            bridge->legacy_rate_bridge = buffer_cfg.rate_bridge;
            bridge->capacity_frames = buffer_cfg.capacity_frames > 0
                                          ? buffer_cfg.capacity_frames
                                          : edge_buf->frame_capacity * 2;
            bridge->ring.reset(new float[static_cast<size_t>(bridge->capacity_frames)
                                         * bridge->channels]());
            TaskBridge* ptr = bridge.get();
            task_bridges_.push_back(std::move(bridge));
            task_bridge_writes_[from_ref.node_id].push_back(ptr);
            task_bridge_reads_[to_ref.node_id].push_back(ptr);
        }
    }

    graph_parameter_publishers_.clear();
    graph_parameters_.clear();
    for (const auto& setup : plan_.graph_parameter_slots) {
        const auto instance = instances_.find(setup.node);
        if (instance == instances_.end() || !valid_graph_parameter(setup.kind, setup.value))
            return ORPHEUS_ERR_INVALID_ARG;
        auto& inst = *instance->second;
        const auto input = inst.input_index.find(setup.port);
        const bool linked = !setup.source_node.empty();
        if (input == inst.input_index.end() || bool(inst.inputs[input->second]) != linked)
            return ORPHEUS_ERR_INVALID_ARG;
        auto inserted = graph_parameters_[setup.node].emplace(setup.port, GraphParameter{});
        if (!inserted.second) return ORPHEUS_ERR_INVALID_ARG;
        auto& slot = inserted.first->second;
        slot.kind = setup.kind;
        slot.linked = linked;
        slot.dormant = setup.dormant;
        slot.input_index = input->second;
        if (slot.dormant && linked) return ORPHEUS_ERR_INVALID_ARG;
        if (linked) {
            const auto publisher = plan_.node_configs.find(setup.source_node);
            if (publisher == plan_.node_configs.end()) return ORPHEUS_ERR_INVALID_ARG;
            const auto output = publisher->second.output_drive_ports.find(setup.source_port);
            const auto buffer = fanout_buffer.find(setup.source_node + ":" + setup.source_port);
            if (output == publisher->second.output_drive_ports.end() || buffer == fanout_buffer.end()
                || buffer->second != inst.inputs[input->second]) return ORPHEUS_ERR_INVALID_ARG;
            graph_parameter_publishers_[setup.source_node][output->second].push_back(&slot);
            slot.value.version = 0;
        } else {
            slot.value.committed = setup.kind == "float" ? static_cast<float>(setup.value) : setup.value;
        }
        slot.buffer.format = setup.kind == "float" ? ORPHEUS_FORMAT_F32 : ORPHEUS_FORMAT_I32;
        slot.buffer.channels = slot.buffer.frame_capacity = slot.buffer.frame_count = 1;
        slot.buffer.interleaved = true;
        slot.buffer.data = setup.kind == "float" ? static_cast<void*>(&slot.float_sample) : &slot.int_sample;
        if (slot.dormant) slot.value.version = 0;
        else inst.inputs[input->second] = &slot.buffer;
    }

    // 为悬空输出端口分配丢弃缓冲区，使组件 process 永远看不到 NULL 输出。
    // 块长优先使用 compiler 解析后的端口 block_size；未记录则回退到节点输入块长。
    // v2 悬空输出丢弃缓冲区：先全局累计各端口大小并 reserve，
    // 避免后续 resize 移动 vector 时使先前已绑定的 data 指针变为野指针。
    {
        size_t total_discard = 0;
        for (auto& kv : instances_) {
            const NodeConfig& cfg = plan_.node_configs[kv.second->node_id];
            for (size_t i = 0; i < cfg.output_ports.size(); ++i) {
                if (std::find(cfg.trigger_output_ports.begin(), cfg.trigger_output_ports.end(),
                              cfg.output_ports[i]) != cfg.trigger_output_ports.end()) continue;
                if (kv.second->outputs[i] != nullptr) continue;
                size_t bs = cfg.block_size > 0 ? cfg.block_size
                          : (cfg.frames > 0 ? cfg.frames : plan_.block_size);
                const std::string& port_id = cfg.output_ports[i];
                auto bs_it = cfg.output_port_block_sizes.find(port_id);
                if (bs_it != cfg.output_port_block_sizes.end()) bs = bs_it->second;
                uint32_t chans = 1;
                const OrpheusComponentDescriptor* desc = kv.second->interface_->get_descriptor();
                auto ch_it = cfg.output_port_channels.find(port_id);
                if (ch_it != cfg.output_port_channels.end()) {
                    chans = ch_it->second;
                } else if (desc != nullptr) {
                    for (uint32_t pi = 0; pi < desc->port_count; ++pi) {
                        const OrpheusPort* p = &desc->ports[pi];
                        if (p->id == nullptr || port_id != p->id) continue;
                        if (p->channels > 0) chans = p->channels;
                        else if (p->is_variable && p->channels_param != nullptr) {
                            auto pit = cfg.params.find(p->channels_param);
                            if (pit != cfg.params.end()) {
                                try { chans = static_cast<uint32_t>(std::stoul(pit->second)); }
                                catch (...) { chans = 1; }
                            }
                        }
                        break;
                    }
                }
                total_discard += static_cast<size_t>(chans) * bs;
            }
        }
        discard_memory_.clear();
        integer_discard_memory_.clear();
        discard_memory_.reserve(total_discard);   // 预分配，后续 resize 不再移动
    }

    {
        size_t cursor = 0;
        for (auto& kv : instances_) {
            Instance& inst = *kv.second;
            const NodeConfig& cfg = plan_.node_configs[inst.node_id];
            const OrpheusComponentDescriptor* desc = inst.interface_->get_descriptor();
            for (size_t i = 0; i < cfg.output_ports.size(); ++i) {
                if (std::find(cfg.trigger_output_ports.begin(), cfg.trigger_output_ports.end(),
                              cfg.output_ports[i]) != cfg.trigger_output_ports.end()) continue;
                if (inst.outputs[i] != nullptr) continue;
                const std::string& port_id = cfg.output_ports[i];
                uint32_t block_size = cfg.block_size > 0 ? cfg.block_size : (cfg.frames > 0 ? cfg.frames : plan_.block_size);
                auto bs_it = cfg.output_port_block_sizes.find(port_id);
                if (bs_it != cfg.output_port_block_sizes.end()) {
                    block_size = bs_it->second;
                }
                uint32_t channels = 1;
                auto ch_it = cfg.output_port_channels.find(port_id);
                if (ch_it != cfg.output_port_channels.end()) {
                    channels = ch_it->second;
                } else if (desc != nullptr) {
                    for (uint32_t pi = 0; pi < desc->port_count; ++pi) {
                        const OrpheusPort* p = &desc->ports[pi];
                        if (p->id == nullptr || port_id != p->id) continue;
                        if (p->channels > 0) {
                            channels = p->channels;
                        } else if (p->is_variable && p->channels_param != nullptr) {
                            auto pit = cfg.params.find(p->channels_param);
                            if (pit != cfg.params.end()) {
                                try {
                                    channels = static_cast<uint32_t>(std::stoul(pit->second));
                                } catch (...) {
                                    channels = 1;
                                }
                            }
                        }
                        break;
                    }
                }
                size_t n = static_cast<size_t>(channels) * block_size;
                auto discard = std::unique_ptr<OrpheusBuffer>(new OrpheusBuffer());
                auto format_it = cfg.output_port_sample_formats.find(port_id);
                const std::string format = format_it == cfg.output_port_sample_formats.end() ? "f32" : format_it->second;
                if (format != "f32" && format != "i32") {
                    std::cerr << "[Runtime] unsupported output format: " << inst.node_id
                              << ":" << port_id << " (" << format << ")" << std::endl;
                    return ORPHEUS_ERR_UNSUPPORTED;
                }
                discard->format = format == "i32" ? ORPHEUS_FORMAT_I32 : ORPHEUS_FORMAT_F32;
                discard->channels = channels;
                discard->frame_capacity = block_size;
                discard->frame_count = block_size;
                discard->interleaved = true;
                if (discard->format == ORPHEUS_FORMAT_I32) {
                    std::unique_ptr<int32_t[]> memory(new int32_t[n]());
                    discard->data = memory.get();
                    integer_discard_memory_.push_back(std::move(memory));
                } else {
                    // 已reserve，后续resize不移动已绑定的float指针。
                    discard_memory_.resize(cursor + n, 0.0f);
                    discard->data = discard_memory_.data() + cursor;
                    cursor += n;
                }
                inst.outputs[i] = discard.get();
                discard_buffers_.push_back(std::move(discard));
            }
        }
    }

    for (const auto& cfg : plan_.node_configs) {
        const Instance& inst = *instances_.at(cfg.first);
        for (const auto& port : cfg.second.host_ports) {
            auto data = inst.slot_index.find(port.slot);
            auto status = inst.slot_index.find(port.status);
            if (data == inst.slot_index.end() || status == inst.slot_index.end()) {
                std::cerr << "[Runtime] 宿主端口缺少注册资源：" << cfg.first << ":" << port.port << "\n";
                return ORPHEUS_ERR_INVALID_ARG;
            }
            const SlotEntry& buffer = inst.slots[data->second];
            const SlotEntry& flag = inst.slots[status->second];
            if (port.sample_format != "f32" || !port.channels || !port.frames ||
                buffer.kind != ORPHEUS_SLOT_BULK || buffer.type != ORPHEUS_VALUE_FLOAT ||
                buffer.size != sizeof(float) || buffer.count != size_t(port.channels) * port.frames ||
                flag.type != ORPHEUS_VALUE_BOOL || flag.count != 1 || flag.size != sizeof(bool) ||
                (port.access != "read" && port.access != "write") ||
                (port.access == "write" && flag.kind != ORPHEUS_SLOT_SETTING)) {
                std::cerr << "[Runtime] 宿主端口声明与注册签名不一致：" << cfg.first << ":" << port.port << "\n";
                return ORPHEUS_ERR_INVALID_ARG;
            }
        }
    }

    // BULK 双 bank（可选）：仅对「生效」的槽分配影子区（工程 auto/on/off × 组件声明）
    std::map<std::string, bool> db_enabled;
    for (const auto& e : plan_.id_map) {
        db_enabled[e.node + "\x1f" + e.key] = e.double_bank;
    }
    size_t shadow_total = 0;
    for (auto& kv : instances_) {
        for (const auto& e : kv.second->slots) {
            if (e.kind == ORPHEUS_SLOT_BULK) {
                auto db = db_enabled.find(kv.first + "\x1f" + e.key);
                bool enabled = db != db_enabled.end()
                    ? db->second
                    : (e.flags & ORPHEUS_SLOT_DOUBLE_BUFFERED) != 0;
                if (enabled && !(e.flags & ORPHEUS_SLOT_TUNE)) shadow_total += align_up(e.count * e.size, 8);
            }
        }
    }
    bulk_shadow_.assign(shadow_total, 0);
    bulk_shadow_map_.clear();
    bulk_active_map_.clear();
    bulk_span_map_.clear();
    bulk_pending_.clear();
    bulk_tasks_.clear();
    size_t shadow_offset = 0;
    for (auto& kv : instances_) {
        for (const auto& e : kv.second->slots) {
            if (e.kind != ORPHEUS_SLOT_BULK) continue;
            std::string key = kv.first + "\x1f" + e.key;
            auto db = db_enabled.find(key);
            bool enabled = db != db_enabled.end()
                ? db->second
                : (e.flags & ORPHEUS_SLOT_DOUBLE_BUFFERED) != 0;
            if (!enabled || (e.flags & ORPHEUS_SLOT_TUNE)) continue;  // 未开启双 bank：直写 active（部署省内存）
            bulk_shadow_map_[key] = bulk_shadow_.data() + shadow_offset;
            bulk_active_map_[key] = static_cast<uint8_t*>(kv.second->state) + e.offset;
            bulk_span_map_[key] = e.count * e.size;
            bulk_pending_[key] = false;
            bulk_tasks_[key] = &plan_.node_configs.at(kv.first).task;
            std::memcpy(bulk_shadow_.data() + shadow_offset,
                        static_cast<uint8_t*>(kv.second->state) + e.offset,
                        e.count * e.size);
            shadow_offset += align_up(e.count * e.size, 8);
        }
    }

    // 在准备阶段绑定快照目标，音频线程不构造键、不分配临时空间。
    auto bind_snapshot = [&](Snapshot& target, const SnapshotConfig& spec) {
        if (spec.src.empty()) return true;
        const auto key = spec.dst + "\x1f" + spec.write;
        auto shadow = bulk_shadow_map_.find(key);
        if (!spec.count || shadow == bulk_shadow_map_.end() ||
            bulk_span_map_.at(key) != sizeof(float) * spec.count) return false;
        auto src = instances_.find(spec.src);
        if (src == instances_.end()) return false;
        auto slot = src->second->slot_index.find(spec.read);
        if (slot == src->second->slot_index.end()) return false;
        auto& info = src->second->slots[slot->second];
        if (info.count != spec.count || info.size != sizeof(float) || info.type != ORPHEUS_VALUE_FLOAT)
            return false;
        auto dst = instances_.find(spec.dst);
        if (dst == instances_.end()) return false;
        auto output = dst->second->slot_index.find(spec.write);
        if (output == dst->second->slot_index.end()) return false;
        const auto& receiving = dst->second->slots[output->second];
        if (receiving.count != spec.count || receiving.type != ORPHEUS_VALUE_FLOAT) return false;
        target.config = &spec;
        target.shadow = shadow->second;
        target.pending = &bulk_pending_.at(key);
        return true;
    };
    for (const auto& entry : plan_.node_configs) {
        const auto& cfg = entry.second;
        if (cfg.release_task.empty()) continue;
        auto& state = releases_.at(cfg.release_task);
        if (!bind_snapshot(state.request, cfg.snapshot_request) ||
            !bind_snapshot(state.response, cfg.snapshot_response)) return ORPHEUS_ERR_INVALID_ARG;
    }

    // 数据 ID 索引：plan.id_map → 条目（指向 plan_ 内部存储，加载后不再变动）
    id_index_.clear();
    key_to_id_.clear();
    for (const auto& e : plan_.id_map) {
        id_index_[e.id] = &e;
        key_to_id_[e.node + "\x1f" + e.key] = e.id;
    }

    // 控制链路运行态初始化：标量、字符串及 BULK 快照均在此预分配。
    control_links_.clear();
    size_t skipped_links = 0;
    for (const auto& cl : plan_.control_links) {
        ControlLinkState st;
        st.cfg = &cl;
        if (cl.transport == "bulk") {
            auto src_instance = instances_.find(cl.src_node);
            if (src_instance != instances_.end()) {
                for (const auto& slot : src_instance->second->slots) {
                    if (slot.kind == ORPHEUS_SLOT_BULK && slot.key == cl.src_slot) {
                        size_t bytes = cl.count * slot.size;
                        st.bulk_source = reinterpret_cast<const uint8_t*>(slot.data);
                        st.bulk_snapshot.resize(bytes);
                        break;
                    }
                }
            }
            const std::string dst_key = cl.dst_node + "\x1f" + cl.dst_slot;
            auto shadow = bulk_shadow_map_.find(dst_key);
            auto pending = bulk_pending_.find(dst_key);
            auto span = bulk_span_map_.find(dst_key);
            if (shadow != bulk_shadow_map_.end() && pending != bulk_pending_.end() &&
                span != bulk_span_map_.end() && span->second >= st.bulk_snapshot.size()) {
                st.bulk_target_shadow = shadow->second;
                st.bulk_target_active = bulk_active_map_.at(dst_key);
                st.bulk_target_pending = &pending->second;
            }
            auto dst_instance = instances_.find(cl.dst_node);
            if (dst_instance != instances_.end()) {
                auto slot = dst_instance->second->slot_index.find(cl.dst_slot);
                if (slot != dst_instance->second->slot_index.end())
                    st.bulk_target_slot = &dst_instance->second->slots[slot->second];
            }
            if (st.bulk_target_slot && (st.bulk_target_slot->flags & ORPHEUS_SLOT_TUNE) &&
                st.bulk_target_slot->count * st.bulk_target_slot->size == st.bulk_snapshot.size())
                st.bulk_target_active = reinterpret_cast<uint8_t*>(st.bulk_target_slot->data);
            st.skip = !st.bulk_source || !st.bulk_target_active || !st.bulk_target_slot;
        } else if (cl.type == "string") {
            st.str_buf.assign(256, '\0');  // 预分配上限，超长截断
        }
        if (st.skip) ++skipped_links;
        control_links_.push_back(std::move(st));
    }
    if (skipped_links > 0) {
        std::cerr << "[Runtime] 控制链路：" << skipped_links
                  << " 条控制链缺少可执行槽映射，加载失败" << std::endl;
        return ORPHEUS_ERR_INVALID_ARG;
    }

    device_outputs_.clear();
    result = build_chain(global_chain_, plan_.execution_order);
    if (result != ORPHEUS_OK) return result;
    task_chains_.clear();
    for (const auto& task : plan_.tasks) {
        result = build_chain(task_chains_[task.id], task.execution_order,
                             &task.periods, &task.phases);
        if (result != ORPHEUS_OK) return result;
    }
    ready_ = true;
    return ORPHEUS_OK;
}

int Runtime::initialize_instance(Instance& inst, const NodeConfig& cfg, void* state_block) {
    // Build parameter arrays
    std::vector<OrpheusValue> param_values;
    std::vector<std::string> param_id_storage;
    const OrpheusComponentDescriptor* descriptor = inst.interface_->get_descriptor();

    uint32_t channels = 2;
    for (const auto& kv : cfg.params) {
        param_id_storage.push_back(kv.first);
        OrpheusValue v;
        const OrpheusParameter* declared = nullptr;
        for (uint32_t i = 0; i < descriptor->param_count; ++i) {
            if (kv.first == descriptor->params[i].id) {
                declared = &descriptor->params[i];
                break;
            }
        }
        // 数字形式的路由、文件名等仍须遵循组件声明的字符串类型。
        const bool array_parameter = std::find(cfg.array_parameters.begin(),
            cfg.array_parameters.end(), kv.first) != cfg.array_parameters.end();
        if (array_parameter || (declared && declared->type == ORPHEUS_VALUE_STRING)) {
            v.type = ORPHEUS_VALUE_STRING;
            v.value.str = kv.second.c_str();
        } else if ((declared && declared->type == ORPHEUS_VALUE_INT) ||
                   kv.first == "channels" || kv.first == "sample_rate") {
            char* end = nullptr;
            const double number = std::strtod(kv.second.c_str(), &end);
            if (end == kv.second.c_str() || !end || *end != '\0' ||
                !std::isfinite(number) || std::floor(number) != number ||
                number < std::numeric_limits<int32_t>::min() ||
                number > std::numeric_limits<int32_t>::max()) {
                std::cerr << "[Runtime] 无效整数参数 " << inst.node_id << ":"
                          << kv.first << "=" << kv.second << std::endl;
                return ORPHEUS_ERR_INVALID_ARG;
            }
            v.type = ORPHEUS_VALUE_INT;
            v.value.i32 = static_cast<int32_t>(number);
            if (kv.first == "channels") {
                channels = static_cast<uint32_t>(v.value.i32);
            }
        } else if (declared && declared->type == ORPHEUS_VALUE_BOOL) {
            if (kv.second != "true" && kv.second != "false" &&
                kv.second != "1" && kv.second != "0") {
                std::cerr << "[Runtime] 无效布尔参数 " << inst.node_id << ":"
                          << kv.first << "=" << kv.second << std::endl;
                return ORPHEUS_ERR_INVALID_ARG;
            }
            v.type = ORPHEUS_VALUE_BOOL;
            v.value.b = kv.second == "true" || kv.second == "1";
        } else {
            // numeric strings become FLOAT, anything else (e.g. "lowpass") stays STRING
            const std::string& s = kv.second;
            char* end = nullptr;
            float f = std::strtof(s.c_str(), &end);
            if (end != s.c_str() && end && *end == '\0') {
                v.type = ORPHEUS_VALUE_FLOAT;
                v.value.f32 = f;
            } else {
                v.type = ORPHEUS_VALUE_STRING;
                v.value.str = s.c_str();
            }
        }
        param_values.push_back(v);
    }

    std::vector<const char*> param_ids;
    for (const auto& s : param_id_storage) {
        param_ids.push_back(s.c_str());
    }

    OrpheusConfig config;
    config.sample_rate = cfg.sample_rate > 0 ? cfg.sample_rate : plan_.sample_rate;
    config.block_size = cfg.block_size > 0 ? cfg.block_size : (cfg.frames > 0 ? cfg.frames : plan_.block_size);
    config.channels = channels;
    config.state_block = state_block;
    config.param_ids = param_ids.empty() ? nullptr : param_ids.data();
    config.param_values = param_values.empty() ? nullptr : param_values.data();
    config.param_count = static_cast<uint32_t>(param_values.size());

    int result = inst.interface_->create(&inst.state, &config);
    if (result != ORPHEUS_OK) {
        std::cerr << "[Runtime] 组件创建失败：" << inst.node_id
                  << " (" << cfg.component << "): " << result << std::endl;
        return result;
    }
    config.state_block = inst.state;
    result = inst.interface_->prepare(inst.state, &config);
    if (result != ORPHEUS_OK) {
        std::cerr << "[Runtime] 组件准备失败：" << inst.node_id
                  << " (" << cfg.component << "): " << result << std::endl;
    }
    return result;
}

const HostPortConfig* Runtime::host_port(const std::string& node_id, const std::string& port_id) const {
    auto cfg = plan_.node_configs.find(node_id);
    if (cfg == plan_.node_configs.end()) return nullptr;
    for (const auto& port : cfg->second.host_ports)
        if (port.port == port_id) return &port;
    return nullptr;
}

bool Runtime::host_resource_writable(const std::string& node_id, const std::string& key) const {
    auto cfg = plan_.node_configs.find(node_id);
    if (cfg == plan_.node_configs.end()) return false;
    auto access = cfg->second.resource_access.find(key);
    if (access != cfg->second.resource_access.end() && access->second == "read") return false;
    for (const auto& port : cfg->second.host_ports) {
        if (port.slot == key || port.status == key)
            return port.access == "write" && !port.connected;
    }
    return true;
}

int Runtime::submit_audio(const std::string& node_id, const std::string& port_id,
                          const float* samples, size_t count) {
    const HostPortConfig* port = host_port(node_id, port_id);
    if (!port) return ORPHEUS_ERR_NOT_FOUND;
    if (port->access != "write" || port->connected) return ORPHEUS_ERR_UNSUPPORTED;
    if (!samples || count != size_t(port->channels) * port->frames) return ORPHEUS_ERR_INVALID_ARG;
    OrpheusValue ready{};
    int rc = get_parameter(node_id, port->status, &ready);
    if (rc != ORPHEUS_OK) return rc;
    if (ready.type != ORPHEUS_VALUE_BOOL) return ORPHEUS_ERR_INVALID_ARG;
    if (ready.value.b) return ORPHEUS_ERR_PROCESSING;
    rc = write_bulk(node_id, port->slot, samples, count);
    if (rc != ORPHEUS_OK) return rc;
    ready.value.b = true;
    return set_parameter(node_id, port->status, ready);
}

int Runtime::read_audio(const std::string& node_id, const std::string& port_id,
                        float* samples, size_t count) {
    const HostPortConfig* port = host_port(node_id, port_id);
    if (!port) return ORPHEUS_ERR_NOT_FOUND;
    if (port->access != "read") return ORPHEUS_ERR_UNSUPPORTED;
    if (!samples || count != size_t(port->channels) * port->frames) return ORPHEUS_ERR_INVALID_ARG;
    OrpheusValue valid{};
    int rc = get_parameter(node_id, port->status, &valid);
    if (rc != ORPHEUS_OK) return rc;
    if (valid.type != ORPHEUS_VALUE_BOOL) return ORPHEUS_ERR_INVALID_ARG;
    if (!valid.value.b) return ORPHEUS_ERR_PROCESSING;
    rc = get_bulk(node_id, port->slot, samples, count);
    if (rc != ORPHEUS_OK) return rc;
    Instance& inst = *instances_.at(node_id);
    const SlotEntry& flag = inst.slots.at(inst.slot_index.at(port->status));
    const bool consumed = false;
    std::memcpy(static_cast<char*>(inst.state) + flag.offset, &consumed, sizeof(consumed));
    return ORPHEUS_OK;
}

int Runtime::set_parameter(const std::string& node_id, const std::string& param_id, const OrpheusValue& value) {
    if (!host_resource_writable(node_id, param_id)) return ORPHEUS_ERR_UNSUPPORTED;
    auto it = instances_.find(node_id);
    if (it == instances_.end()) return -1;
    Instance& inst = *it->second;
    // v2 槽直写：SETTING 标量且非 restart_required 时，按注册地址类型化写入。
    auto si = inst.slot_index.find(param_id);
    if (si != inst.slot_index.end()) {
        const SlotEntry& e = inst.slots[si->second];
        if (e.kind == ORPHEUS_SLOT_SETTING && e.count == 1 && inst.state != nullptr &&
            e.update_policy != ORPHEUS_UPDATE_RESTART_REQUIRED &&
            (e.flags & ORPHEUS_SLOT_DIRECT_WRITE) != 0 &&
            value.type == e.type && e.offset + e.size <= inst.state_size) {
            char* p = e.data;
            if (e.type == ORPHEUS_VALUE_FLOAT && e.size >= sizeof(float)) {
                std::memcpy(p, &value.value.f32, sizeof(float));
                return ORPHEUS_OK;
            }
            if (e.type == ORPHEUS_VALUE_INT && e.size >= sizeof(int32_t)) {
                std::memcpy(p, &value.value.i32, sizeof(int32_t));
                return ORPHEUS_OK;
            }
            if (e.type == ORPHEUS_VALUE_BOOL && e.size >= 1) {
                *p = value.value.b ? 1 : 0;
                return ORPHEUS_OK;
            }
        }
    }
    if (!inst.interface_->set_parameter) return -1;
    return inst.interface_->set_parameter(inst.state, param_id.c_str(), &value);
}

int Runtime::get_parameter(const std::string& node_id, const std::string& param_id, OrpheusValue* value) {
    auto cfg = plan_.node_configs.find(node_id);
    if (cfg != plan_.node_configs.end()) {
        auto access = cfg->second.resource_access.find(param_id);
        if (access != cfg->second.resource_access.end() && access->second == "write")
            return ORPHEUS_ERR_UNSUPPORTED;
    }
    auto it = instances_.find(node_id);
    if (it == instances_.end()) return -1;
    Instance& inst = *it->second;
    // v2 槽直读：PROBE 槽始终直读；SETTING 槽仅 DIRECT_WRITE（存储值即语义值）时直读，
    // 其余回退回调——保留派生读回语义（如 bass gain_db 读的是平滑后的当前值）。
    auto si = inst.slot_index.find(param_id);
    if (si != inst.slot_index.end()) {
        const SlotEntry& e = inst.slots[si->second];
        if (e.count == 1 && inst.state != nullptr &&
            (e.kind == ORPHEUS_SLOT_PROBE ||
             (e.kind == ORPHEUS_SLOT_SETTING && (e.flags & ORPHEUS_SLOT_DIRECT_WRITE) != 0)) &&
            e.offset + e.size <= inst.state_size) {
            const char* p = e.data;
            if (e.type == ORPHEUS_VALUE_FLOAT && e.size >= sizeof(float)) {
                value->type = ORPHEUS_VALUE_FLOAT;
                std::memcpy(&value->value.f32, p, sizeof(float));
                return ORPHEUS_OK;
            }
            if (e.type == ORPHEUS_VALUE_INT && e.size >= sizeof(int32_t)) {
                value->type = ORPHEUS_VALUE_INT;
                std::memcpy(&value->value.i32, p, sizeof(int32_t));
                return ORPHEUS_OK;
            }
            if (e.type == ORPHEUS_VALUE_BOOL && e.size >= 1) {
                value->type = ORPHEUS_VALUE_BOOL;
                value->value.b = *p != 0;
                return ORPHEUS_OK;
            }
        }
    }
    if (!inst.interface_->get_parameter) return -1;
    return inst.interface_->get_parameter(inst.state, param_id.c_str(), value);
}

int Runtime::write_bulk(const std::string& node_id, const std::string& key,
                        const void* data, size_t count) {
    if (!host_resource_writable(node_id, key)) return ORPHEUS_ERR_UNSUPPORTED;
    for (const auto& port : plan_.node_configs.at(node_id).host_ports) {
        if (port.slot != key) continue;
        OrpheusValue ready{};
        int rc = get_parameter(node_id, port.status, &ready);
        if (rc != ORPHEUS_OK) return rc;
        if (ready.value.b) return ORPHEUS_ERR_PROCESSING;
    }
    auto it = instances_.find(node_id);
    if (it == instances_.end()) return -1;
    Instance& inst = *it->second;
    auto si = inst.slot_index.find(key);
    if (si == inst.slot_index.end()) return -1;
    const SlotEntry& e = inst.slots[si->second];
    if (e.kind != ORPHEUS_SLOT_BULK) return -1;
    if (count > e.count) return -1;                  /* 内部边界：不超过槽容量 */
    if (!bulk_values_valid(e, data, count)) return ORPHEUS_ERR_INVALID_ARG;
    size_t span = count * e.size;
    if (inst.state == nullptr || e.offset + span > inst.state_size) return -1; /* 上下边界 */
    /* 双 bank：写影子区，process_block 块边界提交到 active（process 读的是 active） */
    auto sm = bulk_shadow_map_.find(node_id + "\x1f" + key);
    if (sm == bulk_shadow_map_.end()) {
        /* 未开启双 bank：直写 active（部署时内存受限路径） */
        std::memmove(e.data, data, span);
        return ORPHEUS_OK;
    }
    std::memmove(sm->second, data, span);
    bulk_pending_[node_id + "\x1f" + key] = true;
    return ORPHEUS_OK;
}

int Runtime::get_bulk(const std::string& node_id, const std::string& key,
                      void* out, size_t count) {
    auto cfg = plan_.node_configs.find(node_id);
    if (cfg != plan_.node_configs.end()) {
        auto access = cfg->second.resource_access.find(key);
        if (access != cfg->second.resource_access.end() && access->second == "write")
            return ORPHEUS_ERR_UNSUPPORTED;
    }
    if (out == nullptr) return -1;
    auto it = instances_.find(node_id);
    if (it == instances_.end()) return -1;
    const Instance& inst = *it->second;
    auto si = inst.slot_index.find(key);
    if (si == inst.slot_index.end()) return -1;
    const SlotEntry& e = inst.slots[si->second];
    if (e.kind != ORPHEUS_SLOT_BULK && e.kind != ORPHEUS_SLOT_PROBE) return -1;
    if (count > e.count) return -1;                  /* 内部边界 */
    size_t span = count * e.size;
    if (inst.state == nullptr || e.offset + span > inst.state_size) return -1; /* 上下边界 */
    std::memcpy(out, e.data, span);   /* 仅拷贝 */
    return ORPHEUS_OK;
}

int Runtime::get_bulk_id(uint32_t id, void* out, size_t count) {
    OrpheusResolvedData d;
    if (resolve(id, &d) != ORPHEUS_OK) return ORPHEUS_ERR_NOT_FOUND;
    if (d.form != ORPHEUS_FORM_BULK) return ORPHEUS_ERR_INVALID_ARG;
    return get_bulk(d.node, d.key, out, count);
}

static void clear_bulk_pending(void* pending) {
    *static_cast<bool*>(pending) = false;
}

int Runtime::bridge_bulk_target(uint32_t id, OrpheusBridgeBulkTarget* target) {
    if (target == nullptr) return ORPHEUS_ERR_INVALID_ARG;
    OrpheusResolvedData data;
    if (resolve(id, &data) != ORPHEUS_OK || data.form != ORPHEUS_FORM_BULK ||
        data.node == nullptr || data.key == nullptr) return ORPHEUS_ERR_NOT_FOUND;
    const auto& access = plan_.node_configs.at(data.node).resource_access;
    auto permission = access.find(data.key);
    if (permission != access.end() && permission->second == "write") return ORPHEUS_ERR_UNSUPPORTED;
    const Instance& inst = *instances_.at(data.node);
    const SlotEntry& slot = inst.slots.at(inst.slot_index.at(data.key));
    if (slot.size != 4u ||
        (slot.kind != ORPHEUS_SLOT_BULK && slot.kind != ORPHEUS_SLOT_PROBE))
        return ORPHEUS_ERR_INVALID_ARG;
    *target = {};
    target->active = data.base;
    target->task = plan_.node_configs.at(data.node).task.c_str();
    target->count = slot.count;
    target->type = slot.type;
    target->writable = host_resource_writable(data.node, data.key) && slot.kind == ORPHEUS_SLOT_BULK &&
        (data.kind == ORPHEUS_ID_RTC || data.kind == ORPHEUS_ID_TUNE);
    target->min_i32 = slot.min_i32;
    target->max_i32 = slot.max_i32;
    const std::string key = std::string(data.node) + "\x1f" + data.key;
    auto shadow = bulk_shadow_map_.find(key);
    if (shadow != bulk_shadow_map_.end()) {
        target->shadow = shadow->second;
        target->pending = &bulk_pending_.at(key);
        target->clear_pending = clear_bulk_pending;
    }
    return ORPHEUS_OK;
}

bool Runtime::lookup_id(const std::string& node_id, const std::string& key,
                        uint32_t* out_id) const {
    auto it = key_to_id_.find(node_id + "\x1f" + key);
    if (it == key_to_id_.end()) return false;
    if (out_id) *out_id = it->second;
    return true;
}

namespace {
constexpr size_t kMsgHdrSize = sizeof(OrpheusMessageHeader);

uint32_t msg_event_of(uint32_t kind, bool write) {
    switch (kind) {
        case ORPHEUS_ID_RTC: return write ? ORPHEUS_EVENT_RTC_WRITE : ORPHEUS_EVENT_RTC_READ;
        case ORPHEUS_ID_TUNE: return write ? ORPHEUS_EVENT_TUNE_WRITE : ORPHEUS_EVENT_TUNE_READ;
        case ORPHEUS_ID_PROBE: return ORPHEUS_EVENT_PROBE_READ;
        case ORPHEUS_ID_STATE: return ORPHEUS_EVENT_STATE_READ;
        default: return ORPHEUS_EVENT_CUSTOM;
    }
}

size_t msg_write_response(uint8_t* out, size_t out_cap, uint32_t route,
                          uint32_t call_id, uint32_t flags, uint32_t words) {
    if (out_cap < kMsgHdrSize) return 0;
    if (words > ORPHEUS_MSG_MAX_PAYLOAD_WORDS ||
        out_cap < kMsgHdrSize + (size_t)words * 4) {
        flags |= ORPHEUS_MSG_FLAG_ERROR;
        words = 0;
    }
    OrpheusMessageHeader* h = reinterpret_cast<OrpheusMessageHeader*>(out);
    h->route_id = route;
    h->bits = ORPHEUS_MSG_MAKE(ORPHEUS_MSG_RESPONSE, flags, call_id, words);
    return kMsgHdrSize + (size_t)words * 4;
}
}  // namespace

int Runtime::register_hook(uint32_t id, OrpheusHookFn fn, void* ctx) {
    if (fn == nullptr) return -1;
    hooks_[id] = {fn, ctx};
    return 0;
}

int Runtime::message(const uint8_t* in, size_t in_len, uint8_t* out,
                     size_t out_cap, size_t* out_len) {
    if (out_len == nullptr) return -1;
    *out_len = 0;
    if (in == nullptr || in_len < kMsgHdrSize || out == nullptr || out_cap < kMsgHdrSize) return -1;
    const OrpheusMessageHeader* hdr = reinterpret_cast<const OrpheusMessageHeader*>(in);
    size_t words = ORPHEUS_MSG_PAYLOAD_WORDS(hdr);
    if (kMsgHdrSize + words * 4 != in_len) return -1;
    uint32_t route = hdr->route_id;
    uint32_t call_id = ORPHEUS_MSG_CALL_ID(hdr);
    OrpheusBlob req{in + kMsgHdrSize, static_cast<uint32_t>(words * 4)};
    uint32_t msg_type = ORPHEUS_MSG_TYPE(hdr);
    if (ORPHEUS_MSG_FLAGS(hdr) != 0u) {
        if (msg_type != ORPHEUS_MSG_CALL) return ORPHEUS_ERR_INVALID_ARG;
        *out_len = msg_write_response(out, out_cap, route, call_id, ORPHEUS_MSG_FLAG_ERROR, 0u);
        return ORPHEUS_OK;
    }

    if (msg_type == ORPHEUS_MSG_NOTIFICATION) {
        /* 单向分发：外部 hook 或组件 hook；resp=NULL（notification 无返回） */
        auto h = hooks_.find(route);
        if (h != hooks_.end()) {
            h->second.fn(h->second.ctx, route, ORPHEUS_EVENT_CUSTOM, &req, nullptr);
            return 0;
        }
        OrpheusResolvedData d;
        if (resolve(route, &d) == ORPHEUS_OK && d.node && d.key && d.form != ORPHEUS_FORM_MODULE) {
            auto ii = instances_.find(d.node);
            if (ii != instances_.end() &&
                ii->second->interface_->get_descriptor()->abi_version >= 3 &&
                ii->second->interface_->hook) {
                ii->second->interface_->hook(ii->second->state, route,
                                             msg_event_of(d.kind, false), &req, nullptr);
            }
        }
        return 0;
    }
    if (msg_type != ORPHEUS_MSG_CALL) return -1;

    /* CALL → 同步 RESPONSE（回显 call_id；错误置 flags 错误位） */
    OrpheusBlob resp{out + kMsgHdrSize, 0};
    auto hook_resp = [&](OrpheusHookFn fn, void* ctx, uint32_t event) -> size_t {
        int r = fn(ctx, route, event, &req, &resp);
        if (r == ORPHEUS_HOOK_ERROR ||
            resp.len > ORPHEUS_MSG_MAX_PAYLOAD_WORDS * 4u ||
            resp.len > out_cap - kMsgHdrSize) {
            return msg_write_response(out, out_cap, route, call_id, ORPHEUS_MSG_FLAG_ERROR, 0);
        }
        if (r == ORPHEUS_HOOK_HANDLED) {
            return msg_write_response(out, out_cap, route, call_id, 0, (resp.len + 3) / 4);
        }
        return 0;  /* CONTINUE */
    };

    size_t len = 0;
    auto h = hooks_.find(route);
    if (h != hooks_.end()) {
        OrpheusResolvedData d0;
        uint32_t event = ORPHEUS_EVENT_CUSTOM;
        if (resolve(route, &d0) == ORPHEUS_OK) event = msg_event_of(d0.kind, words > 0);
        len = hook_resp(h->second.fn, h->second.ctx, event);
        if (len > 0) { *out_len = len; return 0; }
    }
    {
        OrpheusResolvedData d;
        if (resolve(route, &d) == ORPHEUS_OK && d.node && d.key && d.form != ORPHEUS_FORM_MODULE) {
            auto ii = instances_.find(d.node);
            if (ii != instances_.end() &&
                ii->second->interface_->get_descriptor()->abi_version >= 3 &&
                ii->second->interface_->hook) {
                len = hook_resp(ii->second->interface_->hook, ii->second->state,
                                msg_event_of(d.kind, words > 0));
                if (len > 0) { *out_len = len; return 0; }
            }
        }
    }
    /* 默认语义 */
    uint32_t resp_words = 0, resp_flags = 0;
    int rc = msg_default(route, req, words > 0, out, out_cap, &resp_words, &resp_flags);
    if (rc != 0) return rc;
    len = msg_write_response(out, out_cap, route, call_id, resp_flags, resp_words);
    if (len == 0) return -1;
    *out_len = len;
    return 0;
}

int Runtime::msg_default(uint32_t route, const OrpheusBlob& req, bool write,
                         uint8_t* out, size_t out_cap, uint32_t* resp_words, uint32_t* resp_flags) {
    OrpheusResolvedData d;
    if (resolve(route, &d) != ORPHEUS_OK) { *resp_flags = ORPHEUS_MSG_FLAG_ERROR; return 0; }
    if (d.kind == ORPHEUS_ID_CUSTOM || d.form == ORPHEUS_FORM_MODULE) {
        *resp_flags = ORPHEUS_MSG_FLAG_ERROR;  /* CUSTOM 必须由 hook 处理；模块包整块暂不支持 */
        return 0;
    }
    if ((d.kind == ORPHEUS_ID_PROBE || d.kind == ORPHEUS_ID_STATE) && write) {
        *resp_flags = ORPHEUS_MSG_FLAG_ERROR;  /* 只读 */
        return 0;
    }
    if (write) {
        if (d.form == ORPHEUS_FORM_BULK) {
            size_t n = req.len / 4;
            if (n == 0 || n > d.count || write_bulk_id(route, req.data, n) != ORPHEUS_OK) {
                *resp_flags = ORPHEUS_MSG_FLAG_ERROR;
            }
            return 0;
        }
        if (d.type == ORPHEUS_VALUE_STRING) {
            const uint8_t* bytes = static_cast<const uint8_t*>(req.data);
            size_t len = 0;
            while (len < req.len && bytes[len] != 0) ++len;
            std::string text(reinterpret_cast<const char*>(bytes), len);
            OrpheusValue v;
            v.type = ORPHEUS_VALUE_STRING;
            v.value.str = text.c_str();
            if (write_id(route, v) != ORPHEUS_OK) *resp_flags = ORPHEUS_MSG_FLAG_ERROR;
            return 0;
        }
        if (req.len < 4) { *resp_flags = ORPHEUS_MSG_FLAG_ERROR; return 0; }
        OrpheusValue v;
        if (d.type == ORPHEUS_VALUE_FLOAT) {
            v.type = ORPHEUS_VALUE_FLOAT;
            std::memcpy(&v.value.f32, req.data, 4);
        } else if (d.type == ORPHEUS_VALUE_INT) {
            v.type = ORPHEUS_VALUE_INT;
            std::memcpy(&v.value.i32, req.data, 4);
        } else if (d.type == ORPHEUS_VALUE_BOOL) {
            v.type = ORPHEUS_VALUE_BOOL;
            v.value.b = *reinterpret_cast<const uint8_t*>(req.data) != 0;
        } else {
            *resp_flags = ORPHEUS_MSG_FLAG_ERROR;
            return 0;
        }
        if (write_id(route, v) != ORPHEUS_OK) *resp_flags = ORPHEUS_MSG_FLAG_ERROR;
        return 0;
    }
    /* 读 */
    if (d.form == ORPHEUS_FORM_BULK) {
        size_t n = d.count;
        if (n == 0 || n > ORPHEUS_MSG_MAX_PAYLOAD_WORDS ||
            n * 4 > out_cap - kMsgHdrSize) { *resp_flags = ORPHEUS_MSG_FLAG_ERROR; return 0; }
        if (get_bulk_id(route, out + kMsgHdrSize, n) != ORPHEUS_OK) {
            *resp_flags = ORPHEUS_MSG_FLAG_ERROR;
            return 0;
        }
        *resp_words = static_cast<uint32_t>(n);
        return 0;
    }
    if (out_cap - kMsgHdrSize < 4u) { *resp_flags = ORPHEUS_MSG_FLAG_ERROR; return 0; }
    OrpheusValue v;
    if (read_id(route, &v) != ORPHEUS_OK) { *resp_flags = ORPHEUS_MSG_FLAG_ERROR; return 0; }
    if (v.type == ORPHEUS_VALUE_FLOAT) {
        std::memcpy(out + kMsgHdrSize, &v.value.f32, 4);
        *resp_words = 1;
    } else if (v.type == ORPHEUS_VALUE_INT) {
        std::memcpy(out + kMsgHdrSize, &v.value.i32, 4);
        *resp_words = 1;
    } else if (v.type == ORPHEUS_VALUE_BOOL) {
        out[kMsgHdrSize] = v.value.b ? 1 : 0;
        *resp_words = 1;
    } else if (v.type == ORPHEUS_VALUE_STRING && v.value.str != nullptr) {
        size_t capacity = out_cap - kMsgHdrSize;
        size_t len = std::strlen(v.value.str);
        if (len + 1 > capacity) { *resp_flags = ORPHEUS_MSG_FLAG_ERROR; return 0; }
        size_t bytes = len + 1;
        size_t padded = ((bytes + 3) / 4) * 4;
        std::memset(out + kMsgHdrSize, 0, padded);
        std::memcpy(out + kMsgHdrSize, v.value.str, len);
        *resp_words = static_cast<uint32_t>(padded / 4);
    } else {
        *resp_flags = ORPHEUS_MSG_FLAG_ERROR;
    }
    return 0;
}

size_t Runtime::build_notification(uint32_t route_id, uint32_t call_id,
                                   const void* data, size_t len, uint8_t* out, size_t out_cap) const {
    size_t words = (len + 3) / 4;
    if (out == nullptr || out_cap < kMsgHdrSize + words * 4) return 0;
    OrpheusMessageHeader* h = reinterpret_cast<OrpheusMessageHeader*>(out);
    h->route_id = route_id;
    h->bits = ORPHEUS_MSG_MAKE(ORPHEUS_MSG_NOTIFICATION, 0, call_id, static_cast<uint32_t>(words));
    if (words > 0) std::memcpy(out + kMsgHdrSize, data, len);
    return kMsgHdrSize + words * 4;
}

std::vector<const SlotEntry*> Runtime::probe_slots(const std::string& node_id) const {
    std::vector<const SlotEntry*> out;
    auto it = instances_.find(node_id);
    if (it == instances_.end()) return out;
    for (const auto& e : it->second->slots) {
        if (e.kind == ORPHEUS_SLOT_PROBE) out.push_back(&e);
    }
    return out;
}

int Runtime::resolve(uint32_t id, OrpheusResolvedData* out) const {
    if (out == nullptr) return -1;
    std::memset(out, 0, sizeof(*out));
    out->id = id;

    auto it = id_index_.find(id);
    if (it == id_index_.end()) {
        /* 模块包条目：用途=TUNE、槽=ORPHEUS_ID_SLOT_MODULE（不占数据点槽） */
        uint32_t module_id = ORPHEUS_ID_MODULE(id);
        if (ORPHEUS_ID_KIND(id) == ORPHEUS_ID_TUNE &&
            ORPHEUS_ID_SLOT(id) == ORPHEUS_ID_SLOT_MODULE) {
            for (const auto& m : plan_.modules) {
                if (m.id != module_id) continue;
                out->kind = ORPHEUS_ID_TUNE;
                out->form = ORPHEUS_FORM_MODULE;
                out->type = ORPHEUS_VALUE_BULK_REF;
                out->count = 1;
                out->module_id = module_id;
                out->slot = ORPHEUS_ID_SLOT_MODULE;
                out->name = m.path.c_str();
                auto ml = module_layout_.find(module_id);
                if (ml != module_layout_.end()) {
                    out->base = const_cast<uint8_t*>(state_arena_.data()) + state_arena_offset_ + ml->second.first;
                    out->byte_size = ml->second.second;
                }
                return ORPHEUS_OK;
            }
        }
        return ORPHEUS_ERR_NOT_FOUND;
    }

    const IdMapEntry* e = it->second;
    auto ii = instances_.find(e->node);
    if (ii == instances_.end()) return ORPHEUS_ERR_NOT_FOUND;
    const Instance& inst = *ii->second;
    auto si = inst.slot_index.find(e->key);
    if (si == inst.slot_index.end()) {
        if (e->kind == ORPHEUS_ID_CUSTOM) {
            /* CUSTOM 消息入口：无槽内存，但可按 ID 路由到组件 hook */
            out->kind = ORPHEUS_ID_CUSTOM;
            out->form = ORPHEUS_FORM_SCALAR;
            out->module_id = ORPHEUS_ID_MODULE(id);
            out->slot = ORPHEUS_ID_SLOT(id);
            out->node = e->node.c_str();
            out->key = e->key.c_str();
            out->name = e->name.c_str();
            return ORPHEUS_OK;
        }
        return ORPHEUS_ERR_NOT_FOUND;
    }
    const SlotEntry& slot = inst.slots[si->second];

    out->kind = e->kind;
    out->form = e->form;
    out->type = slot.type;
    out->count = slot.count;
    out->byte_size = slot.count * slot.size;
    out->module_id = ORPHEUS_ID_MODULE(id);
    out->slot = ORPHEUS_ID_SLOT(id);
    out->base = slot.data;
    out->offset = slot.offset;
    out->node = e->node.c_str();
    out->key = e->key.c_str();
    out->name = slot.name.empty() ? e->name.c_str() : slot.name.c_str();
    return ORPHEUS_OK;
}

int Runtime::resolve_all(std::vector<OrpheusResolvedData>* out) const {
    if (out == nullptr) return -1;
    out->clear();
    OrpheusResolvedData d;
    for (const auto& e : plan_.id_map) {
        if (resolve(e.id, &d) == ORPHEUS_OK) out->push_back(d);
    }
    for (const auto& m : plan_.modules) {
        if (m.path.empty()) continue;
        uint32_t mid = ORPHEUS_ID_MAKE(ORPHEUS_ID_TUNE, m.id, ORPHEUS_ID_SLOT_MODULE);
        if (resolve(mid, &d) == ORPHEUS_OK) out->push_back(d);
    }
    return ORPHEUS_OK;
}

int Runtime::write_id(uint32_t id, const OrpheusValue& value) {
    OrpheusResolvedData d;
    if (resolve(id, &d) != ORPHEUS_OK) return ORPHEUS_ERR_NOT_FOUND;
    if (d.kind == ORPHEUS_ID_PROBE || d.kind == ORPHEUS_ID_STATE) return ORPHEUS_ERR_INVALID_ARG;
    if (d.form == ORPHEUS_FORM_MODULE) return ORPHEUS_ERR_UNSUPPORTED;
    return set_parameter(d.node, d.key, value);
}

int Runtime::read_id(uint32_t id, OrpheusValue* value) {
    OrpheusResolvedData d;
    if (resolve(id, &d) != ORPHEUS_OK) return ORPHEUS_ERR_NOT_FOUND;
    if (d.form == ORPHEUS_FORM_MODULE) return ORPHEUS_ERR_UNSUPPORTED;
    return get_parameter(d.node, d.key, value);
}

int Runtime::tuning_replay_id(uint32_t id, bool requires_conditional) const {
    OrpheusResolvedData d{};
    const int rc = resolve(id, &d);
    if (rc != ORPHEUS_OK) return rc;
    if ((d.kind != ORPHEUS_ID_RTC && d.kind != ORPHEUS_ID_TUNE) || !d.node || !d.key)
        return ORPHEUS_ERR_UNSUPPORTED;
    const auto ii = instances_.find(d.node);
    if (ii == instances_.end()) return ORPHEUS_ERR_NOT_FOUND;
    const Instance& inst = *ii->second;
    const auto si = inst.slot_index.find(d.key);
    if (si == inst.slot_index.end()) return ORPHEUS_ERR_NOT_FOUND;
    const SlotEntry& slot = inst.slots[si->second];
    if ((slot.flags & (ORPHEUS_SLOT_AFFECTS_SIGNATURE | ORPHEUS_SLOT_TUNING_INACTIVE)) != 0 ||
        (requires_conditional && (slot.flags & ORPHEUS_SLOT_TUNING_CONDITIONAL) == 0) ||
        !host_resource_writable(d.node,d.key))
        return ORPHEUS_ERR_UNSUPPORTED;
    const auto cfg = plan_.node_configs.find(d.node);
    if (cfg != plan_.node_configs.end()) {
        const auto access = cfg->second.resource_access.find(d.key);
        if (access != cfg->second.resource_access.end() && access->second == "write")
            return ORPHEUS_ERR_UNSUPPORTED;
    }
    if (!inst.state || slot.offset > inst.state_size ||
        slot.size == 0 || slot.count > (inst.state_size - slot.offset) / slot.size)
        return ORPHEUS_ERR_INVALID_ARG;
    if (d.form == ORPHEUS_FORM_BULK)
        return slot.kind == ORPHEUS_SLOT_BULK ? ORPHEUS_OK : ORPHEUS_ERR_UNSUPPORTED;
    if (d.form != ORPHEUS_FORM_SCALAR || slot.kind != ORPHEUS_SLOT_SETTING ||
        slot.count != 1 || slot.update_policy == ORPHEUS_UPDATE_RESTART_REQUIRED)
        return ORPHEUS_ERR_UNSUPPORTED;
    const bool direct = (slot.flags & ORPHEUS_SLOT_DIRECT_WRITE) != 0;
    const bool persistent = (slot.flags & ORPHEUS_SLOT_PERSISTENT) != 0;
    if ((!direct && !inst.interface_->set_parameter) ||
        (!direct && !persistent && !inst.interface_->get_parameter))
        return ORPHEUS_ERR_UNSUPPORTED;
    return ORPHEUS_OK;
}

bool RuntimeHotScalar::valid(uint32_t bits)const noexcept {
    if(type==ORPHEUS_VALUE_FLOAT){
        float value=0;std::memcpy(&value,&bits,4);
        return std::isfinite(value)&&((min_f32==0.f&&max_f32==0.f)||(value>=min_f32&&value<=max_f32));
    }
    if(type==ORPHEUS_VALUE_INT){
        int32_t value=0;std::memcpy(&value,&bits,4);
        return (min_i32==0&&max_i32==0)||(value>=min_i32&&value<=max_i32);
    }
    return type==ORPHEUS_VALUE_BOOL&&bits<=1u;
}
bool RuntimeHotScalar::read(void* context,uint32_t* bits)noexcept{
    auto& t=*static_cast<RuntimeHotScalar*>(context);
    if(!bits||!t.storage)return false;
    *bits=0;
    if(t.width==1){uint8_t b=0;std::memcpy(&b,t.storage,1);*bits=b;}
    else if(t.width==4)std::memcpy(bits,t.storage,4);
    else return false;
    return t.valid(*bits);
}
bool RuntimeHotScalar::write(void* context,uint32_t bits)noexcept{
    auto& t=*static_cast<RuntimeHotScalar*>(context);
    if(!t.storage||!t.valid(bits))return false;
    if(t.direct){
        if(t.width==1){const uint8_t b=static_cast<uint8_t>(bits);std::memcpy(t.storage,&b,1);}
        else if(t.width==4)std::memcpy(t.storage,&bits,4);
        else return false;
        return true;
    }
    OrpheusValue value{};value.type=t.type;
    if(t.type==ORPHEUS_VALUE_FLOAT)std::memcpy(&value.value.f32,&bits,4);
    else if(t.type==ORPHEUS_VALUE_INT)std::memcpy(&value.value.i32,&bits,4);
    else if(t.type==ORPHEUS_VALUE_BOOL)value.value.b=bits!=0;
    else return false;
    // Only a registered realtime-safe component with an explicit online,
    // persistent setting is admitted. That component's setter must honor
    // its online/RT metadata contract; no host allocation or lookup here.
    try{return t.setter&&t.setter(t.state,t.key,&value)==ORPHEUS_OK;}
    catch(...){return false;}
}
bool Runtime::admit_hot_target(uint32_t id,bool requires_conditional,OrpheusResolvedData& d,
                              const Instance*& instance,const SlotEntry*& selected) const{
    // Metadata is immutable for a loaded plan; the actual state is only
    // accessed by the scheduler during the transaction, never by this call.
    if(!ready_||plan_.tasks.size()>1||tuning_replay_id(id,requires_conditional)!=ORPHEUS_OK)return false;
    if(resolve(id,&d)!=ORPHEUS_OK||!d.base||!d.node||!d.key)return false;
    const auto ii=instances_.find(d.node);if(ii==instances_.end())return false;
    const Instance& inst=*ii->second;const auto si=inst.slot_index.find(d.key);
    if(si==inst.slot_index.end())return false;
    const SlotEntry& slot=inst.slots[si->second];
    if((slot.flags&(ORPHEUS_SLOT_TUNING_INACTIVE|ORPHEUS_SLOT_AFFECTS_SIGNATURE))
       ||slot.count==0||slot.update_policy==ORPHEUS_UPDATE_RESTART_REQUIRED)return false;
    // No other writable declared slot may alias the selected storage.
    for(const auto& other:inst.slots){
        if(&other==&slot||(other.kind!=ORPHEUS_SLOT_SETTING&&other.kind!=ORPHEUS_SLOT_BULK))continue;
        if(other.count&&other.size&&other.offset<=inst.state_size&&other.count<=(inst.state_size-other.offset)/other.size
           &&slot.offset<other.offset+other.count*other.size&&other.offset<slot.offset+slot.count*slot.size)return false;
    }
    const auto* desc=inst.interface_->get_descriptor?inst.interface_->get_descriptor():nullptr;
    if(!desc||!desc->realtime_safe)return false;
    if((slot.type==ORPHEUS_VALUE_BOOL&&slot.size!=1)||
       ((slot.type==ORPHEUS_VALUE_INT||slot.type==ORPHEUS_VALUE_FLOAT)&&slot.size!=4)||
       (slot.type!=ORPHEUS_VALUE_BOOL&&slot.type!=ORPHEUS_VALUE_INT&&slot.type!=ORPHEUS_VALUE_FLOAT))return false;
    // The graph must not own this target via another control delivery or host IO.
    for(const auto& link:plan_.control_links)
        if(link.dst_node==d.node&&(link.dst_param==d.key||link.dst_slot==d.key))return false;
    const auto cfg=plan_.node_configs.find(d.node);
    if(cfg==plan_.node_configs.end())return false;
    for(const auto& port:cfg->second.host_ports)
        if(port.slot==d.key||port.status==d.key)return false;
    for(const auto& g:plan_.graph_parameter_slots)
        if(g.node==d.node)return false;
    // A connected BULK data input can be consumed by arbitrary component code
    // and overwrite parameter storage without a ControlLink declaration.
    for(const auto& edge:plan_.connections){
        PortRef dst(edge.to);
        if(dst.node_id!=d.node)continue;
        const auto type=cfg->second.port_types.find(dst.port_id);
        if(type!=cfg->second.port_types.end()&&type->second=="bulk")return false;
    }
    instance=&inst;selected=&slot;return true;
}
bool Runtime::prepare_hot_scalar(uint32_t id,uint32_t target,bool requires_conditional,RuntimeHotScalar& out) const{
    OrpheusResolvedData d{};const Instance* inst=nullptr;const SlotEntry* slot=nullptr;
    if(!admit_hot_target(id,requires_conditional,d,inst,slot)||d.form!=ORPHEUS_FORM_SCALAR||
       slot->kind!=ORPHEUS_SLOT_SETTING||slot->count!=1||!(slot->flags&ORPHEUS_SLOT_PERSISTENT)||
       (slot->update_policy!=ORPHEUS_UPDATE_IMMEDIATE&&slot->update_policy!=ORPHEUS_UPDATE_BLOCK_BOUNDARY&&
        slot->update_policy!=ORPHEUS_UPDATE_SMOOTHED))return false;
    RuntimeHotScalar binding;
    binding.state=inst->state;binding.storage=d.base;binding.key=d.key;
    binding.setter=inst->interface_->set_parameter;binding.type=slot->type;binding.width=slot->size;
    binding.direct=(slot->flags&ORPHEUS_SLOT_DIRECT_WRITE)!=0;
    binding.min_f32=slot->min_f32;binding.max_f32=slot->max_f32;
    binding.min_i32=slot->min_i32;binding.max_i32=slot->max_i32;
    if((!binding.direct&&!binding.setter)||!binding.valid(target))return false;
    out=binding;return true;
}
bool RuntimeHotBulk::valid(const uint8_t* data,size_t n)const noexcept{
    if(!data||!bytes||n!=bytes||!width||n%width)return false;
    for(size_t i=0;i<n;i+=width){
        if(type==ORPHEUS_VALUE_BOOL){if(width!=1||data[i]>1)return false;}
        else if(type==ORPHEUS_VALUE_FLOAT){
            if(width!=4)return false;
            float value=0;std::memcpy(&value,data+i,4);
            if(!std::isfinite(value)||((min_f32!=0||max_f32!=0)&&(value<min_f32||value>max_f32)))return false;
        }else if(type==ORPHEUS_VALUE_INT){
            if(width!=4)return false;
            int32_t value=0;std::memcpy(&value,data+i,4);
            if((min_i32!=0||max_i32!=0)&&(value<min_i32||value>max_i32))return false;
        }else return false;
    }
    return true;
}
bool RuntimeHotBulk::backup(void* context,uint8_t* dst,size_t n)noexcept{
    auto& t=*static_cast<RuntimeHotBulk*>(context);
    if(!dst||!t.active||n!=t.backup_bytes()||(t.shadow&&!t.pending)||(t.pending&&*t.pending))return false;
    std::memcpy(dst,t.active,t.bytes);
    if(t.shadow){std::memcpy(dst+t.bytes,t.shadow,t.bytes);dst[2u*t.bytes]=*t.pending?1u:0u;}
    return true;
}
bool RuntimeHotBulk::write(void* context,const uint8_t* src,size_t n)noexcept{
    auto& t=*static_cast<RuntimeHotBulk*>(context);
    // Target bytes are immutable and fully range-checked on control side.
    if(!src||!t.active||n!=t.bytes||(t.shadow&&(!t.pending||*t.pending)))return false;
    std::memcpy(t.active,src,t.bytes);
    if(t.shadow){std::memcpy(t.shadow,src,t.bytes);*t.pending=false;}
    return true;
}
bool RuntimeHotBulk::verify_target(void* context,const uint8_t* src,size_t n)noexcept{
    auto& t=*static_cast<RuntimeHotBulk*>(context);
    return src&&t.active&&n==t.bytes&&std::memcmp(t.active,src,n)==0&&
        (!t.shadow||(t.pending&&!*t.pending&&std::memcmp(t.shadow,src,n)==0));
}
bool RuntimeHotBulk::restore(void* context,const uint8_t* src,size_t n)noexcept{
    auto& t=*static_cast<RuntimeHotBulk*>(context);
    if(!src||!t.active||n!=t.backup_bytes()||(t.shadow&&!t.pending))return false;
    std::memcpy(t.active,src,t.bytes);
    if(t.shadow){std::memcpy(t.shadow,src+t.bytes,t.bytes);*t.pending=src[2u*t.bytes]!=0;}
    return true;
}
bool RuntimeHotBulk::verify_backup(void* context,const uint8_t* src,size_t n)noexcept{
    auto& t=*static_cast<RuntimeHotBulk*>(context);
    return src&&t.active&&n==t.backup_bytes()&&std::memcmp(t.active,src,t.bytes)==0&&
        (!t.shadow||(t.pending&&(*t.pending==(src[2u*t.bytes]!=0))&&
          std::memcmp(t.shadow,src+t.bytes,t.bytes)==0));
}
bool Runtime::prepare_hot_bulk(uint32_t id,const uint8_t* target,size_t bytes,bool requires_conditional,RuntimeHotBulk& out){
    OrpheusResolvedData d{};const Instance* inst=nullptr;const SlotEntry* slot=nullptr;
    if(!admit_hot_target(id,requires_conditional,d,inst,slot)||d.form!=ORPHEUS_FORM_BULK||
       slot->kind!=ORPHEUS_SLOT_BULK||!(slot->flags&ORPHEUS_SLOT_READBACK)||
       !(slot->flags&(ORPHEUS_SLOT_PERSISTENT|ORPHEUS_SLOT_TUNING_HOT_BULK))||
       slot->count!=d.count||d.byte_size!=bytes||slot->count*slot->size!=bytes||
       (slot->update_policy!=ORPHEUS_UPDATE_IMMEDIATE&&slot->update_policy!=ORPHEUS_UPDATE_BLOCK_BOUNDARY&&
        slot->update_policy!=ORPHEUS_UPDATE_SMOOTHED&&slot->update_policy!=ORPHEUS_UPDATE_TRANSACTIONAL)||
       bytes>HotTuningTransaction::target_capacity)return false;
    RuntimeHotBulk binding;
    binding.active=d.base;binding.bytes=bytes;binding.width=slot->size;binding.type=slot->type;
    binding.min_f32=slot->min_f32;binding.max_f32=slot->max_f32;
    binding.min_i32=slot->min_i32;binding.max_i32=slot->max_i32;
    const std::string key=std::string(d.node)+"\x1f"+d.key;
    auto sm=bulk_shadow_map_.find(key);auto pm=bulk_pending_.find(key);
    if(sm!=bulk_shadow_map_.end()){
        auto am=bulk_active_map_.find(key);auto span=bulk_span_map_.find(key);
        if(pm==bulk_pending_.end()||am==bulk_active_map_.end()||span==bulk_span_map_.end()||
           am->second!=d.base||span->second!=bytes||!sm->second)return false;
        binding.shadow=sm->second;binding.pending=&pm->second;
    }else if(pm!=bulk_pending_.end())return false;
    // Do not read pending/sample state here; validate only pinned target bytes.
    if(!binding.valid(target,bytes))return false;
    out=binding;return true;
}

int Runtime::read_persistent_id_quiescent(uint32_t id, OrpheusValue* value) const {
    if (!value) return ORPHEUS_ERR_INVALID_ARG;
    if (!tuning_snapshot_ready()) return ORPHEUS_ERR_PROCESSING;
    OrpheusResolvedData d{};
    const int rc = resolve(id, &d);
    if (rc != ORPHEUS_OK) return rc;
    if (d.form != ORPHEUS_FORM_SCALAR || (d.kind != ORPHEUS_ID_RTC && d.kind != ORPHEUS_ID_TUNE))
        return ORPHEUS_ERR_UNSUPPORTED;
    if (!d.node || !d.key) return ORPHEUS_ERR_NOT_FOUND;
    const auto ii = instances_.find(d.node);
    if (ii == instances_.end()) return ORPHEUS_ERR_NOT_FOUND;
    const Instance& inst = *ii->second;
    const auto si = inst.slot_index.find(d.key);
    if (si == inst.slot_index.end()) return ORPHEUS_ERR_NOT_FOUND;
    const SlotEntry& slot = inst.slots[si->second];
    if (slot.kind != ORPHEUS_SLOT_SETTING || (slot.flags & ORPHEUS_SLOT_PERSISTENT) == 0)
        return ORPHEUS_ERR_UNSUPPORTED;
    // A marked persistent setting is a target stored in registered component memory.
    // Never use this path for commands, probes, internal state or signature-changing settings.
    if ((slot.flags & ORPHEUS_SLOT_AFFECTS_SIGNATURE) != 0 ||
        slot.update_policy == ORPHEUS_UPDATE_RESTART_REQUIRED ||
        !host_resource_writable(d.node, d.key)) return ORPHEUS_ERR_UNSUPPORTED;
    const auto cfg = plan_.node_configs.find(d.node);
    if (cfg != plan_.node_configs.end()) {
        const auto access = cfg->second.resource_access.find(d.key);
        if (access != cfg->second.resource_access.end() && access->second == "write")
            return ORPHEUS_ERR_INVALID_ARG;
    }
    if (slot.count != 1 || d.count != 1 || d.type != slot.type || d.byte_size != slot.size ||
        !inst.state || slot.offset > inst.state_size || slot.size > inst.state_size - slot.offset)
        return ORPHEUS_ERR_INVALID_ARG;
    const char* p = slot.data;
    OrpheusValue candidate{};
    candidate.type = slot.type;
    if (slot.type == ORPHEUS_VALUE_FLOAT) {
        if (slot.size != sizeof(float)) return ORPHEUS_ERR_INVALID_ARG;
        std::memcpy(&candidate.value.f32, p, sizeof(float));
        if (!std::isfinite(candidate.value.f32)) return ORPHEUS_ERR_INVALID_ARG;
        // The ABI uses zero-initialized min/max for absent numeric range metadata.
        if ((slot.min_f32 != 0.0f || slot.max_f32 != 0.0f) &&
            (candidate.value.f32 < slot.min_f32 || candidate.value.f32 > slot.max_f32))
            return ORPHEUS_ERR_INVALID_ARG;
    } else if (slot.type == ORPHEUS_VALUE_INT) {
        if (slot.size != sizeof(int32_t)) return ORPHEUS_ERR_INVALID_ARG;
        std::memcpy(&candidate.value.i32, p, sizeof(int32_t));
        if ((slot.min_i32 != 0 || slot.max_i32 != 0) &&
            (candidate.value.i32 < slot.min_i32 || candidate.value.i32 > slot.max_i32))
            return ORPHEUS_ERR_INVALID_ARG;
    } else if (slot.type == ORPHEUS_VALUE_BOOL) {
        if (slot.size != 1) return ORPHEUS_ERR_INVALID_ARG;
        uint8_t raw = 0;
        std::memcpy(&raw, p, 1);
        if (raw > 1) return ORPHEUS_ERR_INVALID_ARG;
        candidate.value.b = raw != 0;
    } else {
        return ORPHEUS_ERR_UNSUPPORTED;
    }
    *value = candidate;
    return ORPHEUS_OK;
}

int Runtime::write_bulk_id(uint32_t id, const void* data, size_t count) {
    OrpheusResolvedData d;
    if (resolve(id, &d) != ORPHEUS_OK) return ORPHEUS_ERR_NOT_FOUND;
    if (d.form != ORPHEUS_FORM_BULK) return ORPHEUS_ERR_INVALID_ARG;
    return write_bulk(d.node, d.key, data, count);
}

const OrpheusComponentInterface* Runtime::get_interface(const std::string& node_id) {
    auto it = instances_.find(node_id);
    if (it == instances_.end()) return nullptr;
    return it->second->interface_;
}

int Runtime::control_tick() {
    return control_tick_for_task(nullptr);
}

int Runtime::control_tick_for_task(const std::string* task_id, const std::string* before_node) {
    if (control_links_.empty()) return ORPHEUS_OK;
    /* 第一相：读 —— 全部源参数 → 快照（经 ABI get_parameter / 槽直读）。
       字符串源拷贝进预分配缓冲，process 路径零分配。 */
    for (auto& l : control_links_) {
        if (l.skip) continue;
        const bool before_call = plan_.flow_mode == "task_sequence" &&
            l.cfg->delivery == "before_call";
        if (before_node != nullptr
            ? (!before_call || l.cfg->dst_node != *before_node)
            : before_call) continue;
        if (task_id != nullptr &&
            (plan_.node_configs[l.cfg->src_node].task != *task_id ||
             plan_.node_configs[l.cfg->dst_node].task != *task_id)) continue;
        if (l.cfg->transport == "bulk") {
            std::memcpy(l.bulk_snapshot.data(), l.bulk_source, l.bulk_snapshot.size());
            l.read_ok = true;
            continue;
        }
        const int result = get_parameter(l.cfg->src_node, l.cfg->src_param, &l.snapshot);
        l.read_ok = result == ORPHEUS_OK;
        if (!l.read_ok) return result;
        if (l.read_ok && l.snapshot.type == ORPHEUS_VALUE_STRING && !l.str_buf.empty()) {
            const char* s = l.snapshot.value.str != nullptr ? l.snapshot.value.str : "";
            size_t n = std::strlen(s);
            if (n >= l.str_buf.size()) n = l.str_buf.size() - 1;  /* 超长截断 */
            std::memcpy(l.str_buf.data(), s, n);
            l.str_buf[n] = '\0';
        }
    }
    /* 第二相：写 —— 快照 → 全部目标（经 ABI set_parameter / 槽直写）。
       读写分相保证顺序无关：多跳链每链固定 1 块延迟。 */
    for (auto& l : control_links_) {
        if (l.skip || !l.read_ok) continue;
        const bool before_call = plan_.flow_mode == "task_sequence" &&
            l.cfg->delivery == "before_call";
        if (before_node != nullptr
            ? (!before_call || l.cfg->dst_node != *before_node)
            : before_call) continue;
        if (task_id != nullptr &&
            (plan_.node_configs[l.cfg->src_node].task != *task_id ||
             plan_.node_configs[l.cfg->dst_node].task != *task_id)) continue;
        if (l.cfg->transport == "bulk") {
            if (!bulk_values_valid(*l.bulk_target_slot, l.bulk_snapshot.data(), l.cfg->count))
                return ORPHEUS_ERR_INVALID_ARG;
            if (!l.bulk_target_shadow) {
                std::memcpy(l.bulk_target_active, l.bulk_snapshot.data(), l.bulk_snapshot.size());
                continue;
            }
            std::memcpy(l.bulk_target_shadow, l.bulk_snapshot.data(), l.bulk_snapshot.size());
            if (before_node != nullptr) {
                std::memcpy(l.bulk_target_active, l.bulk_target_shadow,
                            l.bulk_target_slot->count * l.bulk_target_slot->size);
                *l.bulk_target_pending = false;
            } else {
                *l.bulk_target_pending = true;
            }
            continue;
        }
        OrpheusValue v = l.snapshot;
        if (v.type == ORPHEUS_VALUE_STRING && !l.str_buf.empty()) {
            v.value.str = l.str_buf.data();
        }
        const int result = set_parameter(l.cfg->dst_node, l.cfg->dst_param, v);
        if (result != ORPHEUS_OK) return result;
    }
    return ORPHEUS_OK;
}

bool Runtime::tuning_startup_ready() const {
    if (!ready_ || block_counter_ != 0 || orpheus_fault_load(&process_gate_.active) ||
        orpheus_fault_load(&process_gate_.requested)) return false;
    for (const auto& task : task_counters_) if (task.second != 0) return false;
    return true;
}

bool Runtime::tuning_snapshot_ready() const {
    // Caller serialization also excludes concurrent setters; quiesce prevents new process calls.
    return ready_ && (quiesced() || tuning_startup_ready());
}

bool Runtime::commit_startup_bulk() {
    if (!tuning_startup_ready()) return false;
    commit_bulk();
    return true;
}

void Runtime::commit_bulk(const std::string* task_id) {
    /* 块边界提交：待写的 BULK 影子区一次性 memcpy 到 active（单控制写者假设） */
    for (auto& kv : bulk_pending_) {
        if (!kv.second) continue;
        if (task_id != nullptr && *bulk_tasks_.at(kv.first) != *task_id) continue;
        auto sm = bulk_shadow_map_.find(kv.first);
        auto am = bulk_active_map_.find(kv.first);
        auto span_it = bulk_span_map_.find(kv.first);
        if (sm != bulk_shadow_map_.end() && am != bulk_active_map_.end() &&
            span_it != bulk_span_map_.end()) {
            std::memcpy(am->second, sm->second, span_it->second);
        }
        kv.second = false;
    }
}

void Runtime::task_bridge_push(TaskBridge& bridge, const OrpheusBuffer* delivered) {
    const OrpheusBuffer* source = delivered ? delivered : bridge.staging;
    const uint32_t frames = source->frame_count;
    const uint64_t read = bridge.read_pos.load(std::memory_order_acquire);
    const uint64_t write = bridge.write_pos.load(std::memory_order_relaxed);
    if (frames > bridge.capacity_frames || write - read + frames > bridge.capacity_frames) {
        bridge.overruns.fetch_add(1, std::memory_order_relaxed);
        return;
    }
    for (uint32_t frame = 0; frame < frames; ++frame) {
        const uint32_t slot = static_cast<uint32_t>((write + frame) % bridge.capacity_frames);
        std::memcpy(bridge.ring.get() + static_cast<size_t>(slot) * bridge.channels,
                    static_cast<const float*>(source->data)
                        + static_cast<size_t>(frame) * bridge.channels,
                    bridge.channels * sizeof(float));
    }
    bridge.write_pos.store(write + frames, std::memory_order_release);
}

void Runtime::task_bridge_pop(TaskBridge& bridge) {
    const uint32_t wanted = bridge.consumer->frame_capacity;
    const uint64_t read = bridge.read_pos.load(std::memory_order_relaxed);
    const uint64_t write = bridge.write_pos.load(std::memory_order_acquire);
    const uint32_t available = static_cast<uint32_t>(write - read);
    const uint32_t copied = available < wanted ? available : wanted;
    float* output = static_cast<float*>(bridge.consumer->data);
    for (uint32_t frame = 0; frame < copied; ++frame) {
        const uint32_t slot = static_cast<uint32_t>((read + frame) % bridge.capacity_frames);
        std::memcpy(output + static_cast<size_t>(frame) * bridge.channels,
                    bridge.ring.get() + static_cast<size_t>(slot) * bridge.channels,
                    bridge.channels * sizeof(float));
    }
    if (copied < wanted) {
        std::memset(output + static_cast<size_t>(copied) * bridge.channels, 0,
                    static_cast<size_t>(wanted - copied) * bridge.channels * sizeof(float));
        bridge.underruns.fetch_add(1, std::memory_order_relaxed);
    }
    bridge.consumer->frame_count = wanted;
    bridge.read_pos.store(read + copied, std::memory_order_release);
}

int Runtime::update_task_bridge_probes(TaskBridge& bridge) {
    auto instance_it = instances_.find(bridge.consumer_node);
    if (instance_it == instances_.end()) return ORPHEUS_ERR_INVALID_ARG;
    Instance& instance = *instance_it->second;
    if (std::strcmp(instance.interface_->get_descriptor()->id, "orpheus.builtin.async_bridge"))
        return ORPHEUS_OK;
    if (!instance.interface_->hook) return ORPHEUS_ERR_UNSUPPORTED;
    const OrpheusTaskBridgeStats stats = {
        static_cast<int32_t>(bridge.write_pos.load(std::memory_order_acquire)
            - bridge.read_pos.load(std::memory_order_acquire)),
        static_cast<int32_t>(bridge.underruns.load(std::memory_order_relaxed)),
        static_cast<int32_t>(bridge.overruns.load(std::memory_order_relaxed))
    };
    const OrpheusBlob request{&stats, sizeof(stats)};
    const int result = instance.interface_->hook(instance.state, 0,
        ORPHEUS_EVENT_BRIDGE_STATS, &request, nullptr);
    return result == ORPHEUS_HOOK_HANDLED ? ORPHEUS_OK : ORPHEUS_ERR_PROCESSING;
}

int Runtime::build_chain(ChainScope& scope, const std::vector<std::string>& nodes,
                         const std::map<std::string, uint32_t>* periods,
                         const std::map<std::string, uint32_t>* phases) {
    scope.bindings.clear();
    scope.entries.clear();
    for (const auto& id : nodes) {
        auto& binding = scope.bindings[id];
        binding.runtime = this;
        binding.instance = instances_.at(id).get();
        binding.config = &plan_.node_configs.at(id);
        const auto& cfg = *binding.config;
        auto& node = binding.node;
        node.user = &binding;
        node.fault = binding.instance->fault;
        node.fault_reporting = true;
        if (&scope==&global_chain_ && cfg.component=="orpheus.builtin.device_out") {
            device_outputs_.push_back(&node);
            auto& inst=*binding.instance;
            if(!inst.inputs.empty() && inst.inputs[0]) {
                inst.device_output.reset(new DeviceOutputSnapshot());
                auto& output=*inst.device_output;
                output.buffer=*inst.inputs[0];
                output.samples.resize((size_t)output.buffer.frame_capacity*output.buffer.channels);
                output.buffer.data=output.samples.data();
                output.buffer.frame_count=0;
            }
        }
        node.invoke = invoke_chain;
        node.publish = publish_chain;
        node.publish_outlet = publish_outlet;
        binding.delivery_inputs.resize(binding.instance->inputs.size());
        for (size_t i = 0; i < cfg.output_ports.size(); ++i) {
            const auto outlet = cfg.output_drive_ports.find(cfg.output_ports[i]);
            if (outlet != cfg.output_drive_ports.end())
                binding.delivery_outputs.push_back({outlet->second, binding.instance->outputs[i]});
        }
        node.period = cfg.period > 0 ? cfg.period : cfg.divisor;
        if (periods && periods->count(id)) node.period = periods->at(id);
        if (!node.period) return ORPHEUS_ERR_INVALID_ARG;
        node.phase = plan_.flow_mode == "task_sequence"
            ? (phases ? (phases->count(id) ? phases->at(id) : 0u)
                      : (cfg.phase >= 0 ? static_cast<uint32_t>(cfg.phase) : 0u))
            : node.period - 1;
        if (node.phase >= node.period) return ORPHEUS_ERR_INVALID_ARG;
    }
    for (const auto& edge : plan_.call_graph) {
        auto src = scope.bindings.find(edge.first);
        if (src == scope.bindings.end()) continue;
        for (const auto& dst : edge.second) {
            if (!dst.every || dst.phase >= dst.every) return ORPHEUS_ERR_INVALID_ARG;
            auto target = scope.bindings.find(dst.node);
            if (target == scope.bindings.end()) continue;
            if (dst.output_port && dst.input_port >= target->second.instance->inputs.size())
                return ORPHEUS_ERR_INVALID_ARG;
            src->second.children.push_back(
                {&target->second.node, dst.every, dst.phase, 0, dst.output_port, dst.input_port});
        }
    }
    for (const auto& id : nodes) {
        auto& binding = scope.bindings.at(id);
        binding.node.children = binding.children.data();
        binding.node.child_count = static_cast<uint32_t>(binding.children.size());
        if (std::find(plan_.entry_nodes.begin(), plan_.entry_nodes.end(), id)
            != plan_.entry_nodes.end() && !(binding.config->released_entry && &scope == &global_chain_)) scope.entries.push_back(&binding.node);
    }
    return ORPHEUS_OK;
}

OrpheusBuffer* Runtime::device_output_buffer(const std::string& id) {
    auto it=instances_.find(id);
    return it==instances_.end() || !it->second->device_output?nullptr:&it->second->device_output->buffer;
}
const OrpheusChainNode* Runtime::output_status(const std::string& id) const {
    auto it=global_chain_.bindings.find(id);
    return it==global_chain_.bindings.end()?nullptr:&it->second.node;
}
int Runtime::fault_get(size_t index, OrpheusFaultRecord* out) const {
    if (!out || index >= fault_index_.size()) return ORPHEUS_ERR_NOT_FOUND;
    return orpheus_fault_read(fault_index_[index].second,static_cast<uint32_t>(index),out);
}
const char* Runtime::fault_name(size_t index) const {
    if(index>=fault_index_.size()) return nullptr;
    return fault_index_[index].first->c_str();
}
int Runtime::fault_clear(size_t index,uint32_t generation,uint32_t mask) {
    if(index >= fault_index_.size() || !ready_) return ORPHEUS_ERR_NOT_FOUND;
    return orpheus_fault_request_clear(fault_index_[index].second,generation,mask);
}

void DebugChainHooks::result(void* user, int raw, int rc) {
    auto& binding = *static_cast<Runtime::ChainBinding*>(user);
    if (auto* debug = binding.runtime->inspector_)
        debug->finish(*binding.instance, *binding.config, raw, rc);
}

int Runtime::debug_continue(void* user, uint32_t branch) {
    const int rc = orpheus_chain_continue(user, branch);
    if (branch != ORPHEUS_FAULT_QUERY) {
        auto& binding = *static_cast<ChainBinding*>(static_cast<OrpheusChainCall*>(user)->node->user);
        binding.runtime->inspector_->resume(*binding.instance, *binding.config, rc);
    }
    return rc;
}

int Runtime::debug_emit(void* user, uint32_t port, const OrpheusDelivery* delivery) {
    const int rc = orpheus_chain_emit(user, port, delivery);
    auto& binding = *static_cast<ChainBinding*>(static_cast<OrpheusChainCall*>(user)->node->user);
    binding.runtime->inspector_->resume(*binding.instance, *binding.config, rc);
    return rc;
}

int Runtime::invoke_chain(OrpheusChainNode* node, const OrpheusChainRun* run) {
    auto& binding = *static_cast<ChainBinding*>(node->user);
    Runtime& runtime = *binding.runtime;
    const std::string& node_id = binding.instance->node_id;
    const NodeConfig& cfg = *binding.config;
    if (!cfg.release_task.empty()) return runtime.dispatch_release(cfg);
    auto* debug = runtime.inspector_;
    if (debug) debug->begin_call();
    if (cfg.timeline_from_delivery && !run->delivery) {
        return ORPHEUS_ERR_INVALID_ARG;
    }
    OrpheusProcessContext ctx{};
    OrpheusChainCall call{node, run};
    OrpheusFaultContinuation continuation{
        {&call, orpheus_chain_continue, node->child_count, orpheus_chain_emit}, orpheus_chain_report_fault};
    if (debug) {
        continuation.base.call = debug_continue;
        continuation.base.emit = debug_emit;
    }
    ctx.continuation = &continuation.base;
    ctx.scratch = nullptr;
    ctx.scratch_size = 0;
    auto reads = runtime.task_bridge_reads_.find(node_id);
    if (reads != runtime.task_bridge_reads_.end()) {
        for (TaskBridge* bridge : reads->second) {
            if (run->task_mode || !bridge->legacy_rate_bridge) {
                runtime.task_bridge_pop(*bridge);
                const int result = runtime.update_task_bridge_probes(*bridge);
                if (result != ORPHEUS_OK) {
                    return result;
                }
            }
        }
    }
    Instance& inst = *binding.instance;
    ctx.state = inst.state;
    // 设备周期尾块使用宿主真实帧数，不把配置量子误当成有效采集量。
    ctx.frame_count = cfg.component == "orpheus.builtin.device_in"
        ? run->frame_count : (cfg.frames > 0 ? cfg.frames : run->frame_count);
    ctx.inputs = inst.inputs.empty() ? nullptr : const_cast<const OrpheusBuffer**>(inst.inputs.data());
    ctx.outputs = inst.outputs.empty() ? nullptr : inst.outputs.data();
    ctx.input_count = static_cast<uint32_t>(inst.inputs.size());
    ctx.output_count = static_cast<uint32_t>(inst.outputs.size());
    ctx.sample_rate = cfg.sample_rate > 0 ? cfg.sample_rate : runtime.plan_.sample_rate;
    ctx.frame_index = (node->calls - 1) *
        static_cast<uint64_t>(cfg.frame_step > 0 ? cfg.frame_step : ctx.frame_count);
    if (runtime.plan_.flow_mode == "task_sequence") ctx.frame_index += cfg.frame_origin;
    ctx.timestamp = ctx.sample_rate > 0
        ? static_cast<double>(ctx.frame_index) / static_cast<double>(ctx.sample_rate)
        : 0.0;
    ctx.epoch = run->epoch;
    ctx.valid_frames = ctx.frame_count;
    ctx.timeline_flags = run->timeline_flags
        | (node->calls == 1 ? ORPHEUS_TIMELINE_DISCONTINUITY : ORPHEUS_TIMELINE_NONE);
    ctx.trigger_input = UINT32_MAX;
    ctx.delivery = run->delivery;
    if (run->delivery) {
        if (run->input_port >= inst.inputs.size() || run->input_port >= cfg.input_is_audio.size()
            || run->input_port >= cfg.input_is_audio_payload.size())
            return ORPHEUS_ERR_INVALID_ARG;
        ctx.trigger_input = run->input_port;
        const OrpheusBuffer* delivered = run->delivery->buffer;
        if (delivered) {
            const OrpheusBuffer* expected = inst.inputs[run->input_port];
            if (!expected || delivered->format != expected->format
                || delivered->channels != expected->channels
                || delivered->interleaved != expected->interleaved
                || delivered->frame_count > expected->frame_capacity)
                return ORPHEUS_ERR_INVALID_ARG;
            for (size_t i = 0; i < inst.inputs.size(); ++i)
                binding.delivery_inputs[i] = inst.inputs[i];
            binding.delivery_inputs[run->input_port] = delivered;
            ctx.inputs = binding.delivery_inputs.data();
            if (cfg.input_is_audio[run->input_port] && !cfg.input_is_audio_payload[run->input_port]) {
                ctx.frame_count = delivered->frame_count;
                ctx.valid_frames = delivered->frame_count;
            }
        }
        ctx.frame_index = run->delivery->frame_index;
        ctx.epoch = run->delivery->epoch;
        ctx.timeline_flags = run->delivery->timeline_flags
            | (node->calls == 1 ? ORPHEUS_TIMELINE_DISCONTINUITY : ORPHEUS_TIMELINE_NONE);
        ctx.timestamp = ctx.sample_rate > 0
            ? static_cast<double>(ctx.frame_index) / ctx.sample_rate : 0.0;
    }

    if (debug) debug->enter(inst, cfg, ctx, true);
    if (runtime.plan_.flow_mode == "task_sequence") {
        const int result = runtime.control_tick_for_task(
            runtime.releases_.empty() ? nullptr : &cfg.task, &node_id);
        if (result != ORPHEUS_OK) return result;
    }
    const auto parameters = runtime.graph_parameters_.find(node_id);
    if (parameters != runtime.graph_parameters_.end()) {
        for (const auto& pair : parameters->second)
            if (pair.second.linked && !pair.second.value.version) return ORPHEUS_ERR_PROCESSING;
        for (auto& pair : parameters->second) {
            auto& slot = pair.second;
            if (!slot.value.version) continue;
            slot.value.bound = slot.value.committed;
            slot.value.bound_version = slot.value.version;
            if (slot.kind == "float") slot.float_sample = static_cast<float>(slot.value.bound);
            else slot.int_sample = static_cast<int32_t>(slot.value.bound);
            if (slot.dormant) {
                if (ctx.inputs != binding.delivery_inputs.data()) {
                    std::copy(inst.inputs.begin(), inst.inputs.end(), binding.delivery_inputs.begin());
                    ctx.inputs = binding.delivery_inputs.data();
                }
                binding.delivery_inputs[slot.input_index] = &slot.buffer;
            }
        }
    }
    node->fault_frame=ctx.frame_index; node->fault_epoch=ctx.epoch;
    if (debug) debug->enter(inst, cfg, ctx);
    int result = inst.interface_->process(inst.state, &ctx);
    if(result==ORPHEUS_OK && inst.device_output && !orpheus_fault_load(&inst.fault->words[1])) {
        auto& output=*inst.device_output;
        std::memcpy(output.samples.data(),ctx.inputs[0]->data,(size_t)ctx.frame_count*output.buffer.channels*sizeof(float));
        output.buffer.frame_count=ctx.frame_count;
    }
    if (result != ORPHEUS_OK) {
        return result;
    }
    return ORPHEUS_OK;
}

int Runtime::publish_chain(OrpheusChainNode* node, const OrpheusChainRun* run) {
    auto& binding = *static_cast<ChainBinding*>(node->user);
    Runtime& runtime = *binding.runtime;
    const auto& node_id = binding.instance->node_id;
    // rate-bridge：生产者触发后，把 staging 里的新鲜块按写游标滚入桥接 buffer
    auto bc = runtime.bridge_copies_.find(node_id);
    if (!run->task_mode && bc != runtime.bridge_copies_.end()) {
        for (auto& cp : bc->second) {
            float* dst = static_cast<float*>(cp.bridge->data)
                         + static_cast<size_t>(cp.cursor) * cp.channels;
            const size_t n = static_cast<size_t>(cp.frames) * cp.channels;
            std::memcpy(dst, cp.staging->data, n * sizeof(float));
            cp.cursor = (cp.cursor + cp.frames) % cp.bridge->frame_capacity;
        }
    }
    auto writes = runtime.task_bridge_writes_.find(node_id);
    if (writes != runtime.task_bridge_writes_.end()) {
        for (TaskBridge* bridge : writes->second) {
            if (run->task_mode || !bridge->legacy_rate_bridge) runtime.task_bridge_push(*bridge);
        }
    }
    if (runtime.inspector_)
        runtime.inspector_->publish(*binding.instance, *binding.config, 0, nullptr);
    return ORPHEUS_OK;
}

int Runtime::publish_outlet(OrpheusChainNode* node, const OrpheusChainRun* run,
                            uint32_t output_port, const OrpheusDelivery* delivery) {
    auto& binding = *static_cast<ChainBinding*>(node->user);
    Runtime& runtime = *binding.runtime;
    const OrpheusBuffer* source = nullptr;
    bool found = false;
    for (const auto& outlet : binding.delivery_outputs)
        if (outlet.first == output_port) { source = outlet.second; found = true; break; }
    if (!found || !delivery) return ORPHEUS_ERR_INVALID_ARG;
    if (!source) {
        if (delivery->buffer) return ORPHEUS_ERR_INVALID_ARG;
        if (runtime.inspector_)
            runtime.inspector_->publish(*binding.instance, *binding.config, output_port, delivery);
        return ORPHEUS_OK;
    }
    if (!delivery->buffer) return ORPHEUS_ERR_INVALID_ARG;
    const OrpheusBuffer* buffer = delivery->buffer;
    if (buffer->format != source->format || buffer->channels != source->channels
        || buffer->interleaved != source->interleaved
        || buffer->frame_count > source->frame_capacity)
        return ORPHEUS_ERR_INVALID_ARG;
    const auto& node_id = binding.instance->node_id;
    const auto publishers = runtime.graph_parameter_publishers_.find(node_id);
    if (publishers != runtime.graph_parameter_publishers_.end()) {
        const auto outlets = publishers->second.find(output_port);
        if (outlets != publishers->second.end()) {
            if (buffer->frame_count != 1 || buffer->channels != 1 || !buffer->data
                || (buffer->format != ORPHEUS_FORMAT_F32 && buffer->format != ORPHEUS_FORMAT_I32))
                return ORPHEUS_ERR_INVALID_ARG;
            const double value = buffer->format == ORPHEUS_FORMAT_F32
                ? double(*static_cast<const float*>(buffer->data)) : double(*static_cast<const int32_t*>(buffer->data));
            for (const auto* slot : outlets->second) {
                if (buffer->format != slot->buffer.format || !valid_graph_parameter(slot->kind, value))
                    return ORPHEUS_ERR_INVALID_ARG;
            }
            for (auto* slot : outlets->second) {
                slot->value.committed = value;
                ++slot->value.version;
            }
        }
    }
    auto copies = runtime.bridge_copies_.find(node_id);
    if (!run->task_mode && copies != runtime.bridge_copies_.end()) {
        for (auto& copy : copies->second) {
            if (copy.staging != source) continue;
            uint32_t offset = 0;
            while (offset < buffer->frame_count) {
                const uint32_t frames = std::min(buffer->frame_count - offset,
                                                copy.bridge->frame_capacity - copy.cursor);
                float* dst = static_cast<float*>(copy.bridge->data)
                    + static_cast<size_t>(copy.cursor) * copy.channels;
                const float* src = static_cast<const float*>(buffer->data)
                    + static_cast<size_t>(offset) * copy.channels;
                std::memcpy(dst, src, static_cast<size_t>(frames) * copy.channels * sizeof(float));
                offset += frames;
                copy.cursor = (copy.cursor + frames) % copy.bridge->frame_capacity;
            }
        }
    }
    auto writes = runtime.task_bridge_writes_.find(node_id);
    if (writes != runtime.task_bridge_writes_.end()) {
        for (TaskBridge* bridge : writes->second) {
            if (bridge->staging != source || (!run->task_mode && bridge->legacy_rate_bridge))
                continue;
            runtime.task_bridge_push(*bridge, buffer);
        }
    }
    if (!runtime.port_probes_.empty()) {
        auto probes = runtime.port_probes_.find(node_id);
        if (probes != runtime.port_probes_.end())
            for (auto& pair : probes->second)
                if (pair.first == output_port)
                    orpheus_resource_capture(&runtime.resource_bindings_[pair.second],
                                             &runtime.resources_[pair.second], delivery);
    }
    // The offline observer sees the actual named delivery before downstream
    // processing can overwrite or reuse its borrowed buffer.
    if (runtime.observer_) {
        for (const auto& outlet : binding.config->output_drive_ports) {
            if (outlet.second != output_port) continue;
            runtime.observer_->publication(node_id, outlet.first, *delivery,
                binding.config->sample_rate > 0 ? binding.config->sample_rate : runtime.plan_.sample_rate,
                runtime.frame_index_, runtime.block_counter_);
            break;
        }
    }
    if (runtime.inspector_)
        runtime.inspector_->publish(*binding.instance, *binding.config, output_port, delivery);
    return ORPHEUS_OK;
}

int Runtime::process_chain(ChainScope& scope, const OrpheusChainRun& run) {
    int first_error=ORPHEUS_OK;
    for (auto* entry : scope.entries) {
        if (!orpheus_chain_due(entry, &run)) continue;
        const int result = orpheus_chain_enter(entry, &run);
        if (result != ORPHEUS_OK && !first_error) first_error=result;
    }
    return first_error;
}

/* 栈上作用域覆盖所有提前返回，不在实时线程等待控制线程。 */
struct ProcessGateScope {
    OrpheusProcessGate* gate;
    bool entered;
    explicit ProcessGateScope(OrpheusProcessGate* value):gate(value),entered(orpheus_process_enter(value)) {}
    ~ProcessGateScope() { if(entered) orpheus_process_leave(gate); }
};

int Runtime::process_block(uint32_t frame_count) {
    ProcessGateScope scope(&process_gate_);
    if(!scope.entered) return ORPHEUS_OK;
    for(auto* output : device_outputs_) output->succeeded=false;
    if(!ready_) return ORPHEUS_ERR_PROCESSING;
    if (inspector_)
        inspector_->tick_begin(block_counter_, frame_index_, timeline_epoch_, timeline_flags_,
                               frame_count, plan_.sample_rate);
    // 单主动根的全局入口只提交本任务的控制数据。子任务在实际交付时自行提交。
    const std::string* primary = nullptr;
    if (!releases_.empty()) {
        for (const auto& task : plan_.tasks) {
            if (releases_.count(task.id)) continue;
            if (primary) return ORPHEUS_ERR_UNSUPPORTED;
            primary = &task.id;
        }
    }
    commit_bulk(primary);
    orpheus_bridge_bulk_service(bulk_bridge_.load(std::memory_order_acquire),
                                primary ? primary->c_str() : nullptr);
    const uint32_t advance = frame_count > 0
        ? frame_count
        : (plan_.schedule_tick > 0 ? plan_.schedule_tick : plan_.block_size);
    const OrpheusChainRun run{block_counter_, frame_count, timeline_flags_,
                              timeline_epoch_, nullptr, false};
    const int result = process_chain(global_chain_, run);
    const int control_result = control_tick_for_task(primary);
    if (observer_) observer_->block_end(*this, frame_index_ + advance, block_counter_,
        timeline_epoch_, timeline_flags_, advance, plan_.sample_rate,
        result != ORPHEUS_OK ? result : control_result);
    block_counter_++;
    frame_index_ += advance;
    timeline_flags_ = ORPHEUS_TIMELINE_NONE;
    if (inspector_) inspector_->tick_end(result != ORPHEUS_OK ? result : control_result);
    return result != ORPHEUS_OK ? result : control_result;
}

int Runtime::process_task(const std::string& task_id, uint32_t frame_count) {
    // Offline recording uses the single global block timeline only. Do not
    // attach it to independent Task clocks with misleading graph timestamps.
    if (observer_) return ORPHEUS_ERR_UNSUPPORTED;
    ProcessGateScope scope(&process_gate_);
    if(!scope.entered) return ORPHEUS_OK;
    if(!ready_) return ORPHEUS_ERR_PROCESSING;
    return execute_task(task_id, frame_count);
}

int Runtime::transfer_snapshot(Snapshot& snapshot, bool& sent) {
    sent = true;
    if (!snapshot.config) return ORPHEUS_OK;
    const auto& s = *snapshot.config;
    OrpheusValue value{};
    int rc = get_parameter(s.src, s.sequence, &value);
    if (rc || value.type != ORPHEUS_VALUE_INT) return ORPHEUS_ERR_INVALID_ARG;
    const auto next = value.value.i32;
    if (next == snapshot.sequence) { sent = false; return ORPHEUS_OK; }
    if (next <= 0 || next - 1 != snapshot.sequence || *snapshot.pending) return ORPHEUS_ERR_PROCESSING;
    rc = get_parameter(s.dst, s.ready, &value);
    if (rc || value.type != ORPHEUS_VALUE_BOOL || value.value.b) return ORPHEUS_ERR_PROCESSING;
    rc = get_bulk(s.src, s.read, snapshot.shadow, s.count);
    if (rc) return rc;
    value.value.b = true;
    rc = set_parameter(s.dst, s.ready, value);
    if (rc) return rc;
    *snapshot.pending = true;
    snapshot.sequence = next;
    return ORPHEUS_OK;
}

int Runtime::dispatch_release(const NodeConfig& cfg) {
    auto& state = releases_.at(cfg.release_task);
    if (state.pending) return ORPHEUS_ERR_PROCESSING;
    if (cfg.release_policy != "direct" && !release_handler_) return ORPHEUS_ERR_UNSUPPORTED;
    bool sent;
    const int result = transfer_snapshot(state.request, sent);
    if (result || !sent) return result;
    state.pending = true;
    ++state.sequence;
    if (cfg.release_policy == "direct") return execute_task(cfg.release_task, 0);
    const int rc = release_handler_(release_context_, cfg.release_endpoint.c_str(),
                                    cfg.release_task.c_str(), state.sequence);
    if (rc != ORPHEUS_OK) state.pending = false;
    return rc;
}

int Runtime::execute_task(const std::string& task_id, uint32_t frame_count) {
    const TaskConfig* task = nullptr;
    for (const auto& candidate : plan_.tasks) {
        if (candidate.id == task_id) {
            task = &candidate;
            break;
        }
    }
    if (task == nullptr) return ORPHEUS_ERR_NOT_FOUND;
    auto release = releases_.find(task_id);
    if (release != releases_.end()) {
        if (!release->second.pending || (frame_count && frame_count != task->block_size))
            return ORPHEUS_ERR_PROCESSING;
        release->second.pending = false;
        frame_count = task->block_size;
    }

    if (inspector_)
        inspector_->tick_begin(task_counters_.at(task_id), task_frame_indices_.at(task_id),
                               timeline_epoch_, task_timeline_flags_.at(task_id),
                               frame_count, task->sample_rate);
    commit_bulk(plan_.flow_mode == "task_sequence" ? &task_id : nullptr);
    orpheus_bridge_bulk_service(bulk_bridge_.load(std::memory_order_acquire), task_id.c_str());
    uint64_t& counter = task_counters_[task_id];
    uint64_t& frame_index = task_frame_indices_[task_id];
    uint32_t& timeline_flags = task_timeline_flags_[task_id];
    const uint32_t advance = frame_count > 0
        ? frame_count
        : (task->schedule_tick > 0 ? task->schedule_tick : task->block_size);
    const OrpheusChainRun run{counter, frame_count, timeline_flags,
                              timeline_epoch_, nullptr, true};
    const int result = process_chain(task_chains_.at(task_id), run);
    int control_result = control_tick_for_task(&task_id);
    if (!result && !control_result && release != releases_.end()) {
        bool sent;
        control_result = transfer_snapshot(release->second.response, sent);
    }
    counter++;
    frame_index += advance;
    timeline_flags = ORPHEUS_TIMELINE_NONE;
    if (inspector_) inspector_->tick_end(result != ORPHEUS_OK ? result : control_result);
    return result != ORPHEUS_OK ? result : control_result;
}

OrpheusBuffer* Runtime::get_input_buffer(const std::string& node_id, const std::string& port_id) {
    auto it = instances_.find(node_id);
    if (it == instances_.end()) return nullptr;
    Instance& inst = *it->second;
    auto idx = inst.input_index.find(port_id);
    if (idx != inst.input_index.end()) return inst.inputs[idx->second];
    return !port_id.empty() || inst.inputs.empty() ? nullptr : inst.inputs[0];
}

OrpheusBuffer* Runtime::get_output_buffer(const std::string& node_id, const std::string& port_id) {
    auto it = instances_.find(node_id);
    if (it == instances_.end()) return nullptr;
    Instance& inst = *it->second;
    auto idx = inst.output_index.find(port_id);
    if (idx != inst.output_index.end()) return inst.outputs[idx->second];
    return !port_id.empty() || inst.outputs.empty() ? nullptr : inst.outputs[0];
}

} // namespace orpheus
