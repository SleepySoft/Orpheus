/* 仅由生成图引入，可直接绑定本实例状态，不导出私有状态指针。 */
static int resource_slot(void* context, const OrpheusResource* e, int write, void* data,
                         uint32_t offset, uint32_t size) {
    (void)context;
    if (e->bulk) {
        if (!orpheus_control_bulk_matches(e->node, e->key, e->type, e->count, e->size)) return ORPHEUS_ERR_NOT_FOUND;
        return write ? orpheus_control_write_bulk(e->node, e->key, data, e->count)
                     : orpheus_control_read_slice(e->node, e->key, data, offset, size);
    }
    OrpheusValue value = {0};
    int rc = write ? orpheus_resource_scalar(e, &value, 1, data)
                   : orpheus_control_get_value(e->node, e->key, &value);
    if (rc) return rc;
    return write ? orpheus_control_set_value(e->node, e->key, value)
                 : orpheus_resource_scalar(e, &value, 0, data);
}

static int resource_bind_item(size_t i, void* base, size_t capacity) {
    const OrpheusResource* e = &resource_items[i];
    int rc = orpheus_resource_bind(&resource_bindings[i], e, base, capacity);
    if (rc || (e->id >> 28) != ORPHEUS_RES_TUNE) return rc;
    return orpheus_control_bind_tune(e->node, e->key, e->type, e->count, e->size,
                                     resource_bindings[i].bytes);
}

const OrpheusResource* orpheus_resources(size_t* count) {
    if (count) *count = resource_count;
    return resource_items;
}

int orpheus_resource_info(uint32_t id, uint32_t* bytes, uint64_t* publications) {
    size_t i = orpheus_resource_index(resource_items, resource_count, id);
    if (!g_graph_initialized || i == resource_count) return ORPHEUS_ERR_NOT_FOUND;
    if (bytes) *bytes = resource_bindings[i].length;
    if (publications) *publications = resource_bindings[i].publications;
    return resource_bindings[i].available ? ORPHEUS_OK : ORPHEUS_ERR_NOT_FOUND;
}

int orpheus_probe_read(uint32_t id, uint64_t sequence, OrpheusProbeBlock* info, void* data, size_t capacity) {
    size_t i = orpheus_resource_index(resource_items, resource_count, id);
    if (!g_graph_initialized || i == resource_count) return ORPHEUS_ERR_NOT_FOUND;
    return orpheus_probe_copy(&resource_bindings[i], &resource_items[i], sequence, info, data, capacity);
}

static int resource_access(uint32_t id, int write, uint32_t offset, uint32_t size, void* data) {
    size_t i = orpheus_resource_index(resource_items, resource_count, id);
    if (!g_graph_initialized || i == resource_count) return ORPHEUS_ERR_NOT_FOUND;
    return orpheus_resource_transfer(&resource_items[i], &resource_bindings[i], write,
                                      offset, size, data, NULL, resource_slot);
}

int orpheus_resource_read(uint32_t id, uint32_t offset, uint32_t size, void* data) {
    return resource_access(id, 0, offset, size, data);
}

int orpheus_resource_write(uint32_t id, uint32_t offset, uint32_t size, const void* data) {
    return resource_access(id, 1, offset, size, (void*)data);
}
