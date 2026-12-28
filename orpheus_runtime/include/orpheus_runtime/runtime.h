#ifndef ORPHEUS_RUNTIME_RUNTIME_H
#define ORPHEUS_RUNTIME_RUNTIME_H

#include "orpheus_abi.h"
#include "orpheus_resource.h"
#include "orpheus_chain.h"
#include "orpheus_process_gate.h"
#include "orpheus_bridge_bulk.h"
#include "orpheus_runtime/loader.h"
#include "orpheus_runtime/plan.h"
#include "orpheus_runtime/tuning_switch.h"

#include <string>
#include <vector>
#include <map>
#include <memory>
#include <cstdint>
#include <atomic>

namespace orpheus {

struct SlotEntry {
    std::string key;
    std::string name;
    OrpheusSlotKind kind;
    OrpheusValueType type;
    size_t offset;
    size_t size;
    uint32_t count;
    float min_f32 = 0.0f, max_f32 = 0.0f;
    int32_t min_i32 = 0, max_i32 = 0;
    std::string unit;
    OrpheusUpdatePolicy update_policy = ORPHEUS_UPDATE_IMMEDIATE;
    uint32_t flags = 0;
    char* data = nullptr;
    void (*bind_tune)(void*, void*) = nullptr;
};

struct DeviceOutputSnapshot {
    std::vector<float> samples;
    OrpheusBuffer buffer{};
};

struct Instance {
    OrpheusFaultSlot* fault = nullptr;
    std::unique_ptr<DeviceOutputSnapshot> device_output;
    std::string node_id;
    const OrpheusComponentInterface* interface_;
    void* state;
    size_t state_size = 0;
    std::vector<OrpheusBuffer*> inputs;   // indexed by input_ports order
    std::vector<OrpheusBuffer*> outputs;  // indexed by output_ports order
    std::map<std::string, size_t> input_index;   // port id -> slot
    std::map<std::string, size_t> output_index;
    std::vector<SlotEntry> slots;          // v2 注册的资源槽（SlotMap[instance]）
    std::map<std::string, size_t> slot_index;  // slot key -> slots 下标
};

// Immutable binding resolved on the control thread against live registration.
// Access is exclusively by the single graph scheduler at a block boundary.
struct RuntimeHotScalar {
    void* state=nullptr;
    void* storage=nullptr;
    const char* key=nullptr;
    int (*setter)(void*,const char*,const OrpheusValue*)=nullptr;
    OrpheusValueType type=ORPHEUS_VALUE_FLOAT;
    size_t width=0;
    bool direct=false;
    float min_f32=0,max_f32=0;
    int32_t min_i32=0,max_i32=0;
    bool valid(uint32_t bits)const noexcept;
    static bool read(void* context,uint32_t* bits)noexcept;
    static bool write(void* context,uint32_t bits)noexcept;
};
// Prebound whole numeric slot. Single-bank and double-bank use the same
// memory transaction; a pending older bank write rejects snapshot before ANY
// transaction writes. All active/shadow/pending access belongs to scheduler.
struct RuntimeHotBulk {
    void* active=nullptr;
    void* shadow=nullptr;
    bool* pending=nullptr;
    size_t bytes=0,width=0;
    OrpheusValueType type=ORPHEUS_VALUE_FLOAT;
    float min_f32=0,max_f32=0;
    int32_t min_i32=0,max_i32=0;
    size_t backup_bytes()const noexcept{return shadow?2u*bytes+1u:bytes;}
    bool valid(const uint8_t* data,size_t n)const noexcept;
    static bool backup(void*,uint8_t*,size_t)noexcept;
    static bool write(void*,const uint8_t*,size_t)noexcept;
    static bool verify_target(void*,const uint8_t*,size_t)noexcept;
    static bool restore(void*,const uint8_t*,size_t)noexcept;
    static bool verify_backup(void*,const uint8_t*,size_t)noexcept;
};
class DebugExecution;
class Runtime;

// Optional synchronous observer for an owned offline host only. Never install
// this observer on a realtime device callback. Delivery buffers are borrowed
// until this callback returns; block_end reads belong to the graph scheduler.
class OfflineObserver {
public:
    virtual ~OfflineObserver() = default;
    virtual void publication(const std::string& node, const std::string& port,
                             const OrpheusDelivery& delivery, double rate,
                             uint64_t graph_frame, uint64_t graph_tick) noexcept = 0;
    virtual void block_end(Runtime& runtime, uint64_t frame, uint64_t tick,
                           uint64_t epoch, uint32_t flags, uint32_t frames,
                           uint32_t rate, int rc) noexcept = 0;
};

class Runtime {
public:
    // 仅由独立调试宿主在无在途调用时安装；普通宿主不挂接。
    bool set_inspector(DebugExecution* inspector) {
        if (orpheus_fault_load(&process_gate_.active) || (inspector && observer_)) return false;
        inspector_ = inspector;
        return true;
    }
    bool set_offline_observer(OfflineObserver* observer) {
        if (orpheus_fault_load(&process_gate_.active) || (observer && inspector_)) return false;
        observer_ = observer;
        return true;
    }
    size_t fault_count() const { return fault_index_.size(); }
    int fault_get(size_t index, OrpheusFaultRecord* out) const;
    const char* fault_name(size_t index) const;
    int fault_clear(size_t index, uint32_t generation, uint32_t mask);
    OrpheusBuffer* device_output_buffer(const std::string& id);
    const OrpheusChainNode* output_status(const std::string& id) const;
    bool output_current(const OrpheusChainNode* node) const { return !orpheus_fault_load(&process_gate_.requested) && node && node->succeeded && node->last_counter+1==block_counter_; }
    void quiesce() { orpheus_process_quiesce(&process_gate_); }
    bool quiesced() const { return orpheus_process_quiesced(&process_gate_); }
    bool ready() const { return ready_; }
    Runtime();
    ~Runtime();

    // Load execution plan and component libraries from component_dir.
    int load_plan(const Plan& plan, const std::string& component_dir);
    // 仅由已暂停图的宿主控制线程访问。
    struct GraphParameterValue {
        double committed = 0, bound = 0;
        uint64_t version = 1, bound_version = 0;
    };
    bool set_graph_parameter(const std::string& node, const std::string& port, double value);
    const GraphParameterValue* graph_parameter(const std::string& node, const std::string& port) const;

    // Set a parameter on a node.
    int set_parameter(const std::string& node_id, const std::string& param_id, const OrpheusValue& value);

    // Get a parameter (e.g. probe readback values) from a node.
    int get_parameter(const std::string& node_id, const std::string& param_id, OrpheusValue* value);

    // v2 BULK 直写：把大块数据（系数/查表）写入注册的 BULK 数组槽，带边界校验。
    // 双 bank：写入影子区，块边界（process_block 开始）memcpy 提交到 active——glitch-free。
    int write_bulk(const std::string& node_id, const std::string& key,
                   const void* data, size_t count);

    // v2.1 BULK 读回（active bank）：越界检查后仅 memcpy，体现高速大块特性。
    int get_bulk(const std::string& node_id, const std::string& key, void* out, size_t count);
    int get_bulk_id(uint32_t id, void* out, size_t count);
    // Cold-start caller only: publish pending bulk banks before first task/block.
    bool commit_startup_bulk();
    // Caller owns this Runtime: no control writers or processing threads may race these calls.
    // Cold startup before any task/block, or snapshot after processing has been stopped and quiesced.
    bool tuning_startup_ready() const;
    bool tuning_snapshot_ready() const;
    // Read a persistent scalar SETTING's actual registered storage (requested target), not
    // its possibly derived/smoothed live getter. Only cold or fully quiesced Runtime.
    // UNSUPPORTED means this registered slot is not a persistent SETTING target.
    int read_persistent_id_quiescent(uint32_t id, OrpheusValue* value) const;
    // Check actual registered slot and access/update policy for replay through write_id
    // or write_bulk_id. Restart-required scalar setters are not initialization paths.
    int tuning_replay_id(uint32_t id, bool requires_conditional = false) const;
    // Control-side admission; this does not read/write live sample state.
    bool prepare_hot_scalar(uint32_t id,uint32_t target,bool requires_conditional,RuntimeHotScalar& out) const;
    bool prepare_hot_bulk(uint32_t id,const uint8_t* target,size_t bytes,bool requires_conditional,RuntimeHotBulk& out);

    // 按声明端口交付/读取完整交错 f32 块；只访问数据，必须与 Task 串行。
    int submit_audio(const std::string& node_id, const std::string& port_id,
                     const float* samples, size_t count);
    int read_audio(const std::string& node_id, const std::string& port_id,
                   float* samples, size_t count);
    int bridge_bulk_target(uint32_t id, OrpheusBridgeBulkTarget* target);
    void attach_bulk_bridge(OrpheusBridgeBulkState* state) {
        bulk_bridge_.store(state, std::memory_order_release);
    }

    // node/key → 32 位数据 ID（反查，GETBULK 等使用）
    bool lookup_id(const std::string& node_id, const std::string& key, uint32_t* out_id) const;

    // v2.2 统一 hook（外部注册优先于组件接口 hook，最后默认语义）
    int register_hook(uint32_t id, OrpheusHookFn fn, void* ctx);

    // v2.2 二进制消息：CALL → RESPONSE（同步返回）；NOTIFICATION → 单向分发（out_len=0）
    int message(const uint8_t* in, size_t in_len, uint8_t* out, size_t out_cap, size_t* out_len);

    // 构造 NOTIFICATION 帧（异步结果/事件向外推送）；返回帧长（0=缓冲不足）
    size_t build_notification(uint32_t route_id, uint32_t call_id, const void* data, size_t len,
                              uint8_t* out, size_t out_cap) const;

    // v2 探针发现：返回某节点的 PROBE 槽列表（替代宿主按组件名/描述符猜测）。
    std::vector<const SlotEntry*> probe_slots(const std::string& node_id) const;

    // v2.1 数据 ID 解析（内存透明）：ID → 类型/长度/基址/偏移。
    // 数据点返回真实地址（base = 实例状态块 + 槽偏移）；模块包返回元数据（base=NULL 直到模块连续分配）。
    int resolve(uint32_t id, OrpheusResolvedData* out) const;

    // 全表 dump：所有数据点 + 模块包条目（等价生成路径的 orpheus_id_map）。
    int resolve_all(std::vector<OrpheusResolvedData>* out) const;

    // v2.1 按 ID 实时控制（RTC 通道）：方向只在接口；
    // PROBE/STATE 拒写、命令拒读、模块包不直接读写（整块读回待 get_bulk）。
    int write_id(uint32_t id, const OrpheusValue& value);
    int read_id(uint32_t id, OrpheusValue* value);
    // 产品字典 v2，字节单位，仅供串行控制边界使用。
    int resource_read(uint32_t id, uint32_t offset, uint32_t size, void* data);
    int resource_write(uint32_t id, uint32_t offset, uint32_t size, const void* data);
    int probe_read(uint32_t id, uint64_t sequence, OrpheusProbeBlock* info, void* data, size_t capacity) const;
    int resource_info(uint32_t id, uint32_t* bytes, uint64_t* publications) const;
    int write_bulk_id(uint32_t id, const void* data, size_t count);

    // Access the component interface of a loaded node (metadata/introspection).
    const OrpheusComponentInterface* get_interface(const std::string& node_id);

    // Execute one block.
    int process_block(uint32_t frame_count);
    // 离线观测只在根拍结束时读取，子任务计数独立于根时钟。
    uint64_t task_calls(const std::string& id) const { return task_counters_.at(id); }

    // Execute one declared Task entry. Phase 1 is deterministic and caller-serialized;
    // task-local counters and periods are independent from the legacy graph scheduler.
    // 外部调度回调只通知宿主，宿主在图调用返回后串行消费请求。
    using ReleaseHandler = int (*)(void*, const char*, const char*, uint64_t);
    void set_release_handler(ReleaseHandler fn, void* context) {
        release_handler_ = fn;
        release_context_ = context;
    }
    int process_task(const std::string& task_id, uint32_t frame_count);

    // 控制链路：块边界两相快照（先读全部源、再写全部目标），每图块一次。
    // 读快照在上一个块末完成，故每条链固定 1 块延迟，闭环合法（无代数环）。
    int control_tick();

    // Process entire WAV file: input_path -> output_path.
    int process_wav(const std::string& input_path, const std::string& output_path);

    // Access buffers for I/O injection / monitoring.
    OrpheusBuffer* get_input_buffer(const std::string& node_id, const std::string& port_id);
    OrpheusBuffer* get_output_buffer(const std::string& node_id, const std::string& port_id);

private:
    friend struct DebugChainHooks;
    DebugExecution* inspector_ = nullptr;
    OfflineObserver* observer_ = nullptr;
    static int debug_continue(void* user, uint32_t branch);
    static int debug_emit(void* user, uint32_t port, const OrpheusDelivery* delivery);
    const HostPortConfig* host_port(const std::string& node_id, const std::string& port_id) const;
    bool host_resource_writable(const std::string& node_id, const std::string& key) const;
    bool admit_hot_target(uint32_t id,bool requires_conditional,OrpheusResolvedData& data,
                          const Instance*& instance,const SlotEntry*& slot) const;
    std::atomic<OrpheusBridgeBulkState*> bulk_bridge_{nullptr};
    Plan plan_;
    std::vector<OrpheusResource> resources_;
    std::vector<OrpheusResourceBinding> resource_bindings_;
    std::vector<uint32_t> tune_words_;
    std::map<size_t, std::vector<uint8_t>> probe_buffers_;
    std::map<size_t, std::vector<OrpheusProbeBlock>> probe_records_;
    std::map<std::string, std::vector<std::pair<uint32_t, size_t>>> port_probes_;
    int init_resources();
    int transfer_resource(uint32_t, int, uint32_t, uint32_t, void*);
    static int resource_slot(void*, const OrpheusResource*, int, void*, uint32_t, uint32_t);
    ComponentLoader loader_;
    std::map<std::string, const OrpheusComponentInterface*> interfaces_;
    std::map<std::string, std::unique_ptr<Instance>> instances_;
    std::map<std::string, OrpheusFaultSlot> faults_;
    std::vector<std::pair<const std::string*, OrpheusFaultSlot*>> fault_index_;
    bool ready_ = false;
    OrpheusProcessGate process_gate_{};
    std::map<std::string, std::unique_ptr<OrpheusBuffer>> buffers_;
    std::vector<float> buffer_memory_;
    std::vector<int32_t> integer_buffer_memory_;
    std::vector<std::unique_ptr<OrpheusBuffer>> discard_buffers_;
    std::vector<float> discard_memory_;
    std::vector<std::unique_ptr<int32_t[]>> integer_discard_memory_;
    // rate-bridge：合流（merge）节点输入边的滚动 FIFO。生产者照旧直写 staging
    // （自己的块长），触发后骨架按写游标 memcpy 进桥接 buffer（深度=合流量子），
    // merge 节点在同步点整块读出。staging 内存在 load_plan 分配，process 路径零 malloc。
    struct BridgeCopy {
        const OrpheusBuffer* staging;  // 生产者直写的暂存 buffer（自己的块长）
        OrpheusBuffer* bridge;         // 桥接 buffer（深度=合流量子）
        uint32_t frames = 0;           // 每次触发拷贝的帧数（源端口块长）
        uint32_t channels = 0;
        uint32_t cursor = 0;           // 写游标（帧）
    };
    std::map<std::string, std::vector<BridgeCopy>> bridge_copies_;  // 生产者节点 → 拷贝列表
    std::vector<std::unique_ptr<OrpheusBuffer>> staging_buffers_;
    std::vector<std::unique_ptr<float[]>> staging_memory_;
    struct TaskBridge {
        const OrpheusBuffer* staging = nullptr;
        OrpheusBuffer* consumer = nullptr;
        std::string consumer_node;
        std::unique_ptr<float[]> ring;
        uint32_t channels = 0;
        uint32_t capacity_frames = 0;
        bool legacy_rate_bridge = false;
        std::atomic<uint64_t> read_pos{0};
        std::atomic<uint64_t> write_pos{0};
        std::atomic<uint32_t> underruns{0};
        std::atomic<uint32_t> overruns{0};
    };
    std::vector<std::unique_ptr<TaskBridge>> task_bridges_;
    std::map<std::string, std::vector<TaskBridge*>> task_bridge_writes_;
    std::map<std::string, std::vector<TaskBridge*>> task_bridge_reads_;
    std::vector<uint8_t> state_arena_;   // v2：统一内存拼接（每实例一块连续切片）
    size_t state_arena_offset_ = 0;
    std::map<uint32_t, const IdMapEntry*> id_index_;   // 数据 ID → plan.id_map 条目
    std::map<std::string, uint32_t> key_to_id_;        // "node\x1fkey" → 数据 ID
    std::map<uint32_t, std::pair<size_t, size_t>> module_layout_;  // 模块 id → (arena 基址, 字节数)
    std::vector<uint8_t> bulk_shadow_;                 // BULK 槽影子区（双 bank 写侧）
    std::map<std::string, uint8_t*> bulk_shadow_map_;  // "node\x1fkey" -> 影子指针
    std::map<std::string, uint8_t*> bulk_active_map_;  // "node\x1fkey" -> active 指针
    std::map<std::string, size_t> bulk_span_map_;      // "node\x1fkey" -> 字节数
    std::map<std::string, bool> bulk_pending_;         // 待提交标志（块边界提交）
    std::map<std::string, const std::string*> bulk_tasks_;
    struct RegisteredHook { OrpheusHookFn fn; void* ctx; };
    std::map<uint32_t, RegisteredHook> hooks_;         // 外部注册 hook（按 route_id）
    uint64_t block_counter_ = 0;  // for rate-divisor scheduling
    struct Snapshot {
        const SnapshotConfig* config = nullptr;
        uint8_t* shadow = nullptr;
        bool* pending = nullptr;
        int32_t sequence = 0;
    };
    struct ReleaseState {
        bool pending = false;
        uint64_t sequence = 0;
        Snapshot request, response;
    };
    int transfer_snapshot(Snapshot& snapshot, bool& sent);
    std::map<std::string, ReleaseState> releases_;
    ReleaseHandler release_handler_ = nullptr;
    void* release_context_ = nullptr;
    int execute_task(const std::string& task_id, uint32_t frame_count);
    int dispatch_release(const NodeConfig& cfg);
    std::map<std::string, uint64_t> task_counters_;  // per-Task entry scheduling counters
    uint64_t frame_index_ = 0;    // 全局入口主时间线绝对帧位置
    uint64_t timeline_epoch_ = 1;
    uint32_t timeline_flags_ = ORPHEUS_TIMELINE_DISCONTINUITY;
    std::map<std::string, uint64_t> task_frame_indices_;  // 每 Task 所属时间线位置
    std::map<std::string, uint32_t> task_timeline_flags_;

    // 控制链路运行态：快照在 load_plan 预分配，process 路径零 malloc。
    struct ControlLinkState {
        const ControlLinkConfig* cfg = nullptr;  // 指向 plan_.control_links（加载后不变）
        bool skip = false;
        bool read_ok = false;    // 本 tick 源读取是否成功
        OrpheusValue snapshot{}; // 数值/布尔快照
        std::vector<char> str_buf;  // 字符串快照预分配缓冲（string 透传用）
        std::vector<uint8_t> bulk_snapshot;
        const uint8_t* bulk_source = nullptr;
        uint8_t* bulk_target_shadow = nullptr;
        uint8_t* bulk_target_active = nullptr;
        bool* bulk_target_pending = nullptr;
        const SlotEntry* bulk_target_slot = nullptr;
    };
    std::vector<ControlLinkState> control_links_;

    int msg_default(uint32_t route, const OrpheusBlob& req, bool write,
                    uint8_t* out, size_t out_cap, uint32_t* resp_words, uint32_t* resp_flags);

    int initialize_instance(Instance& inst, const NodeConfig& cfg, void* state_block);
    void commit_bulk(const std::string* task_id = nullptr);
    int control_tick_for_task(const std::string* task_id, const std::string* before_node = nullptr);
    struct GraphParameter {
        std::string kind;
        bool linked = false;
        bool dormant = false;
        size_t input_index = 0;
        GraphParameterValue value;
        OrpheusBuffer buffer{};
        float float_sample = 0;
        int32_t int_sample = 0;
    };
    std::map<std::string, std::map<std::string, GraphParameter>> graph_parameters_;
    std::map<std::string, std::map<uint32_t, std::vector<GraphParameter*>>> graph_parameter_publishers_;
    struct ChainBinding {
        OrpheusChainNode node{};
        Runtime* runtime = nullptr;
        Instance* instance = nullptr;
        const NodeConfig* config = nullptr;
        std::vector<OrpheusChainLink> children;
        std::vector<const OrpheusBuffer*> delivery_inputs;
        std::vector<std::pair<uint32_t, const OrpheusBuffer*>> delivery_outputs;
    };
    struct ChainScope {
        std::map<std::string, ChainBinding> bindings;
        std::vector<OrpheusChainNode*> entries;
    };
    ChainScope global_chain_;
    std::vector<OrpheusChainNode*> device_outputs_;
    std::map<std::string, ChainScope> task_chains_;
    int build_chain(ChainScope& scope, const std::vector<std::string>& nodes,
                    const std::map<std::string, uint32_t>* periods = nullptr,
                    const std::map<std::string, uint32_t>* phases = nullptr);
    static int invoke_chain(OrpheusChainNode* node, const OrpheusChainRun* run);
    static int publish_chain(OrpheusChainNode* node, const OrpheusChainRun* run);
    static int publish_outlet(OrpheusChainNode* node, const OrpheusChainRun* run,
                              uint32_t output_port, const OrpheusDelivery* delivery);
    int process_chain(ChainScope& scope, const OrpheusChainRun& run);
    void task_bridge_push(TaskBridge& bridge, const OrpheusBuffer* delivered = nullptr);
    void task_bridge_pop(TaskBridge& bridge);
    int update_task_bridge_probes(TaskBridge& bridge);
};

} // namespace orpheus

#endif
