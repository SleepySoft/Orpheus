#include "orpheus_runtime/runtime_bridge.h"
#include "orpheus_bridge_stdio.h"

namespace orpheus {

static uint32_t type_value(const std::string& type) {
    if (type == "int") return ORPHEUS_VALUE_INT;
    if (type == "bool") return ORPHEUS_VALUE_BOOL;
    if (type == "string") return ORPHEUS_VALUE_STRING;
    return ORPHEUS_VALUE_FLOAT;
}

static uint32_t type_size(const std::string& type) {
    return (type == "bool" || type == "string") ? 1u : 4u;
}

RuntimeBridgeEndpoint::RuntimeBridgeEndpoint(
    Runtime& runtime, const Plan& plan, std::atomic<bool>& running, std::atomic<bool>* completed,
    void* audio_context, OrpheusBridgeHostAudioStatusFn audio_status,
    OrpheusBridgeHotTuningFn hot_tuning)
    : context_{&runtime, &plan, &running, completed, audio_context, audio_status,hot_tuning} {
    OrpheusBridgeBackend backend{};
    backend.context = &context_;
    if (audio_status != nullptr) {
        backend.host_audio_status = [](void* c, OrpheusBridgeHostAudioStatus* status)->int {
            Context* ctx = static_cast<Context*>(c);
            return ctx->audio_status(ctx->audio_context, status);
        };
    }
    if(hot_tuning != nullptr){
        backend.tuning_hot_apply=[](void* c,const uint8_t* path,size_t n,OrpheusBridgeHotTuningResult* result)->int{
            auto* ctx=static_cast<Context*>(c);
            return ctx->hot_tuning(ctx->audio_context,path,n,result);
        };
    }
    backend.execution_state = [](void* c)->uint32_t {
        Context* ctx=static_cast<Context*>(c);
        if(!ctx->runtime->ready()) return 2;
        if(ctx->runtime->quiesced()) return 3;
        return ctx->completed && ctx->completed->load() ? 1u : 0u;
    };
    backend.fault_name = [](void* c,size_t i)->const char* { return static_cast<Context*>(c)->runtime->fault_name(i); };
    backend.fault_count = [](void* c)->size_t { return static_cast<Context*>(c)->runtime->fault_count(); };
    backend.fault_get = [](void* c,size_t i,OrpheusFaultRecord* r)->int { return static_cast<Context*>(c)->runtime->fault_get(i,r); };
    backend.fault_clear = [](void* c,size_t i,uint32_t g,uint32_t m)->int { return static_cast<Context*>(c)->runtime->fault_clear(i,g,m); };
    backend.dispatch = runtime.ready() ? dispatch : nullptr;
    if (runtime.ready() && !plan.resource_fingerprint.empty()) {
        backend.resource_fingerprint = plan.resource_fingerprint.c_str();
        backend.resource = [](void* c, uint32_t id, uint32_t offset, uint32_t size,
                              int write, void* data) -> int {
            auto* rt = static_cast<Context*>(c)->runtime;
            return write ? rt->resource_write(id, offset, size, data)
                         : rt->resource_read(id, offset, size, data);
        };
    }
    backend.map_count = map_count;
    backend.map_get = map_get;
    backend.request_stop = request_stop;
    backend.request_quiesce = [](void* c) { static_cast<Context*>(c)->runtime->quiesce(); };
    backend.bulk_target = runtime.ready() ? bulk_target : nullptr;

    OrpheusBridgeHello hello{};
    hello.endpoint_kind = ORPHEUS_BRIDGE_KIND_DYNAMIC_RUNTIME;
    // Explicit versioned extension; a scalar-only or external endpoint with
    // the old callback contract must not inherit mixed-array capability.
    if(hot_tuning!=nullptr)hello.capabilities|=ORPHEUS_BRIDGE_CAP_TUNING_HOT_BULK;
    OrpheusBridgeIdentity identity{};
    identity.graph_hash = plan.bridge_graph_hash;
    identity.plan_hash = plan.bridge_plan_hash;
    identity.id_map_hash = plan.bridge_id_map_hash;
    identity.sample_rate = plan.sample_rate;
    identity.block_size = plan.schedule_tick > 0 ? plan.schedule_tick : plan.block_size;
    identity.flags = runtime.ready() ? ORPHEUS_BRIDGE_IDENTITY_FLAG_WRITABLE : ORPHEUS_BRIDGE_IDENTITY_FLAG_FAULTED;
    orpheus_bridge_endpoint_init(&endpoint_, &backend, &hello, &identity);
    runtime.attach_bulk_bridge(endpoint_.bulk);
}

RuntimeBridgeEndpoint::~RuntimeBridgeEndpoint() {
    context_.runtime->attach_bulk_bridge(nullptr);
    orpheus_bridge_endpoint_destroy(&endpoint_);
}

int RuntimeBridgeEndpoint::bulk_target(void* context, uint32_t id, OrpheusBridgeBulkTarget* target) {
    return static_cast<Context*>(context)->runtime->bridge_bulk_target(id, target);
}

int RuntimeBridgeEndpoint::dispatch(
    void* context, const uint8_t* request, size_t request_len,
    uint8_t* response, size_t response_cap, size_t* response_len) {
    Context* bridge = static_cast<Context*>(context);
    return bridge->runtime->message(
        request, request_len, response, response_cap, response_len);
}

size_t RuntimeBridgeEndpoint::map_count(void* context) {
    return static_cast<Context*>(context)->plan->id_map.size();
}

int RuntimeBridgeEndpoint::map_get(
    void* context, size_t index, OrpheusBridgeMapEntry* output) {
    Context* bridge = static_cast<Context*>(context);
    if (output == nullptr || index >= bridge->plan->id_map.size()) {
        return ORPHEUS_ERR_NOT_FOUND;
    }
    const IdMapEntry& source = bridge->plan->id_map[index];
    output->id = source.id;
    output->kind = source.kind;
    output->form = source.form;
    output->type = type_value(source.type);
    output->count = source.count;
    output->byte_size = source.kind == ORPHEUS_ID_CUSTOM
        ? 0u : source.count * type_size(source.type);
    output->module_id = ORPHEUS_ID_MODULE(source.id);
    output->slot = ORPHEUS_ID_SLOT(source.id);
    return ORPHEUS_OK;
}

void RuntimeBridgeEndpoint::request_stop(void* context) {
    static_cast<Context*>(context)->running->store(false);
}

int RuntimeBridgeEndpoint::serve_stdio() {
    return orpheus_bridge_stdio_serve(&endpoint_, stdin, stdout);
}

} // namespace orpheus
