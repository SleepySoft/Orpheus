#include "orpheus_runtime/runtime.h"

namespace orpheus {

int Runtime::resource_slot(void* ctx, const OrpheusResource* e, int write, void* data,
                         uint32_t offset, uint32_t size) {
    Runtime& runtime = *static_cast<Runtime*>(ctx);
    if (e->bulk) {
        const auto instance = runtime.instances_.find(e->node);
        if (instance == runtime.instances_.end()) return ORPHEUS_ERR_NOT_FOUND;
        const auto& inst = *instance->second;
        auto index = inst.slot_index.find(e->key);
        if (index == inst.slot_index.end()) return ORPHEUS_ERR_NOT_FOUND;
        const auto& slot = inst.slots[index->second];
        if (!slot.count || !slot.size || slot.type != e->type || slot.count != e->count ||
            slot.size > UINT32_MAX / slot.count || slot.size * slot.count != e->size)
            return ORPHEUS_ERR_INVALID_ARG;
        if (write) return runtime.write_bulk(e->node, e->key, data, e->count);
        if (!offset && size == e->size) return runtime.get_bulk(e->node, e->key, data, e->count);
        const auto& access = runtime.plan_.node_configs.at(e->node).resource_access;
        auto permission = access.find(e->key);
        if (permission != access.end() && permission->second == "write") return ORPHEUS_ERR_UNSUPPORTED;
        if ((slot.kind != ORPHEUS_SLOT_BULK && slot.kind != ORPHEUS_SLOT_PROBE) ||
            !inst.state || slot.offset > inst.state_size || e->size > inst.state_size - slot.offset)
            return ORPHEUS_ERR_INVALID_ARG;
        std::memcpy(data, slot.data + offset, size);
        return ORPHEUS_OK;
    }
    OrpheusValue v{};
    int rc = write ? orpheus_resource_scalar(e, &v, 1, data)
                   : runtime.get_parameter(e->node, e->key, &v);
    if (rc) return rc;
    return write ? runtime.set_parameter(e->node, e->key, v)
                 : orpheus_resource_scalar(e, &v, 0, data);
}

int Runtime::init_resources() {
    resources_.clear();
    probe_buffers_.clear();
    probe_records_.clear();
    port_probes_.clear();
    resource_bindings_.resize(plan_.resources.size());
    tune_words_.assign(plan_.tune_bytes / 4 + (plan_.tune_bytes % 4 != 0), 0);
    for (const auto& spec : plan_.resources) {
        const size_t i = resources_.size();
        const auto instance = instances_.find(spec.node);
        if (instance == instances_.end()) return ORPHEUS_ERR_NOT_FOUND;
        resources_.push_back({spec.id, spec.size, spec.offset, spec.count, spec.source,
                              spec.type, spec.access, spec.bulk, spec.node.c_str(), spec.key.c_str()});
        void* base = tune_words_.data();
        size_t capacity = plan_.tune_bytes;
        if (spec.source == ORPHEUS_RES_REGION || spec.source == ORPHEUS_RES_SLICE) {
            base = instance->second->state;
            capacity = instance->second->state_size;
        } else if (spec.source == ORPHEUS_RES_PORT) {
            const auto& outputs = plan_.node_configs.at(spec.node).output_drive_ports;
            auto port = outputs.find(spec.port);
            if (port == outputs.end()) return ORPHEUS_ERR_INVALID_ARG;
            port_probes_[spec.node].emplace_back(port->second, i);
            if (!spec.blocks || spec.blocks > UINT16_MAX || !spec.size || spec.size > UINT32_MAX / spec.blocks)
                return ORPHEUS_ERR_INVALID_ARG;
            probe_buffers_[i].resize(spec.size * spec.blocks);
            base = probe_buffers_[i].data();
            capacity = probe_buffers_[i].size();
        }
        int rc = orpheus_resource_bind(&resource_bindings_[i], &resources_[i], base,
                                       capacity);
        if (rc) return rc;
        if ((spec.id >> 28) == ORPHEUS_RES_TUNE) {
            auto& inst = *instance->second;
            auto pos = inst.slot_index.find(spec.key);
            if (pos == inst.slot_index.end()) return ORPHEUS_ERR_NOT_FOUND;
            auto& slot = inst.slots[pos->second];
            if (!slot.bind_tune || slot.type != spec.type || !spec.count || slot.count != spec.count ||
                slot.size * slot.count != spec.size || spec.offset % 4 || spec.source != ORPHEUS_RES_SLOT)
                return ORPHEUS_ERR_INVALID_ARG;
            auto* active = resource_bindings_[i].bytes;
            std::memcpy(active, slot.data, spec.size);
            slot.data = reinterpret_cast<char*>(active);
            slot.bind_tune(inst.state, active);
        }
        if (spec.source == ORPHEUS_RES_PORT) {
            probe_records_[i].resize(spec.blocks);
            resource_bindings_[i].history = probe_records_[i].data();
            resource_bindings_[i].blocks = spec.blocks;
        }
    }
    return ORPHEUS_OK;
}

int Runtime::probe_read(uint32_t id, uint64_t sequence, OrpheusProbeBlock* info,
                        void* data, size_t capacity) const {
    const size_t i = orpheus_resource_index(resources_.data(), resources_.size(), id);
    if (!ready_ || i == resources_.size()) return ORPHEUS_ERR_NOT_FOUND;
    return orpheus_probe_copy(&resource_bindings_[i], &resources_[i], sequence, info, data, capacity);
}

int Runtime::resource_info(uint32_t id, uint32_t* bytes, uint64_t* publications) const {
    const size_t i = orpheus_resource_index(resources_.data(), resources_.size(), id);
    if (!ready_ || i == resources_.size()) return ORPHEUS_ERR_NOT_FOUND;
    const auto& b = resource_bindings_[i];
    if (bytes) *bytes = b.length;
    if (publications) *publications = b.publications;
    return b.available ? ORPHEUS_OK : ORPHEUS_ERR_NOT_FOUND;
}

int Runtime::transfer_resource(uint32_t id, int write, uint32_t offset, uint32_t size, void* data) {
    const size_t i = orpheus_resource_index(resources_.data(), resources_.size(), id);
    if (!ready_ || i == resources_.size()) return ORPHEUS_ERR_NOT_FOUND;
    return orpheus_resource_transfer(&resources_[i], &resource_bindings_[i], write,
                                      offset, size, data, this, resource_slot);
}

int Runtime::resource_read(uint32_t id, uint32_t offset, uint32_t size, void* data) {
    return transfer_resource(id, 0, offset, size, data);
}

int Runtime::resource_write(uint32_t id, uint32_t offset, uint32_t size, const void* data) {
    return transfer_resource(id, 1, offset, size, const_cast<void*>(data));
}

} // namespace orpheus
