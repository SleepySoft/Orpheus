#ifndef ORPHEUS_RESOURCE_H
#define ORPHEUS_RESOURCE_H
#include "orpheus_abi.h"
#include <string.h>

/* ADR-0026。仅在串行控制边界访问。字节序及数值表示与目标 ABI 一致。 */
#define ORPHEUS_RESOURCE_VERSION 2u
enum { ORPHEUS_RES_EXPORT, ORPHEUS_RES_TUNE, ORPHEUS_RES_PROBE, ORPHEUS_RES_MEMORY };
enum { ORPHEUS_RES_SLOT, ORPHEUS_RES_REGION, ORPHEUS_RES_SLICE, ORPHEUS_RES_PORT };
enum { ORPHEUS_RES_READ = 1, ORPHEUS_RES_WRITE = 2 };

typedef struct {
    uint32_t id, size, offset, count;
    uint8_t source, type, access, bulk;
    const char* node;
    const char* key;
} OrpheusResource;

typedef struct {
    uint64_t sequence, frame_index, epoch;
    uint32_t timeline_flags, bytes, frames, channels;
} OrpheusProbeBlock;

typedef struct {
    uint8_t* bytes; /* 标定数据、采集缓冲或受限只读区域 */
    uint32_t length;
    uint64_t publications;
    int available;
    OrpheusProbeBlock* history;
    uint32_t blocks;
} OrpheusResourceBinding;

typedef int (*OrpheusSlotTransfer)(void*, const OrpheusResource*, int, void*, uint32_t, uint32_t);

static inline int orpheus_resource_range(uint32_t limit, uint32_t off, uint32_t size) {
    return off <= limit && size <= limit - off;
}

static inline size_t orpheus_resource_index(const OrpheusResource* items, size_t count, uint32_t id) {
    size_t lo = 0, hi = count;
    while (lo < hi) {
        size_t mid = lo + (hi - lo) / 2;
        if (items[mid].id < id) lo = mid + 1;
        else hi = mid;
    }
    return lo < count && items[lo].id == id ? lo : count;
}

static inline int orpheus_resource_bind(OrpheusResourceBinding* b, const OrpheusResource* e,
    void* base, size_t capacity, void* context, OrpheusSlotTransfer transfer) {
    memset(b, 0, sizeof(*b));
    b->length = e->size;
    if (e->source == ORPHEUS_RES_REGION) {
        if (capacity > UINT32_MAX) return ORPHEUS_ERR_INVALID_ARG;
        b->length = (uint32_t)capacity;
    }
    if (e->source != ORPHEUS_RES_SLOT || (e->id >> 28) == ORPHEUS_RES_TUNE) {
        if (!base || e->offset > capacity || b->length > capacity - e->offset)
            return ORPHEUS_ERR_INVALID_ARG;
        b->bytes = (uint8_t*)base + e->offset;
    }
    /* 条件注册槽可随配置停用，未激活项不得用零值冒充。 */
    b->available = e->source != ORPHEUS_RES_PORT;
    if ((e->id >> 28) == ORPHEUS_RES_TUNE)
        b->available = transfer(context, e, 0, b->bytes, 0, e->size) == ORPHEUS_OK;
    return ORPHEUS_OK;
}

static inline void orpheus_resource_capture(OrpheusResourceBinding* b, const OrpheusResource* e,
                                            const OrpheusDelivery* delivery) {
    const OrpheusBuffer* buffer = delivery->buffer;
    uint64_t samples = buffer ? (uint64_t)buffer->channels * buffer->frame_count : 0;
    b->available = 0;
    if (!buffer || !buffer->data || buffer->format != ORPHEUS_FORMAT_F32 ||
        !samples || samples > e->size / sizeof(float)) return;
    b->length = (uint32_t)(samples * sizeof(float));
    const uint32_t slot = (uint32_t)(b->publications % b->blocks);
    OrpheusProbeBlock* record = &b->history[slot];
    memcpy(b->bytes + (size_t)slot * e->size, buffer->data, b->length);
    record->sequence = ++b->publications;
    record->frame_index = delivery->frame_index;
    record->epoch = delivery->epoch;
    record->timeline_flags = delivery->timeline_flags;
    record->bytes = b->length;
    record->frames = buffer->frame_count;
    record->channels = buffer->channels;
    b->available = 1;
}

/* 序号从 1 开始。已覆盖或未发布的块不得误回最新值。 */
static inline int orpheus_probe_copy(const OrpheusResourceBinding* b, const OrpheusResource* e,
    uint64_t sequence, OrpheusProbeBlock* info, void* data, size_t capacity) {
    if (!sequence || !b->blocks || !info || !data) return ORPHEUS_ERR_INVALID_ARG;
    size_t slot = (size_t)((sequence - 1) % b->blocks);
    if (b->history[slot].sequence != sequence) return ORPHEUS_ERR_NOT_FOUND;
    if (capacity < b->history[slot].bytes) return ORPHEUS_ERR_INVALID_ARG;
    *info = b->history[slot];
    memcpy(data, b->bytes + slot * e->size, info->bytes);
    return ORPHEUS_OK;
}

/* 标量沿用组件 getter/setter，禁止用半个标量构造新值。 */
static inline int orpheus_resource_scalar(const OrpheusResource* e, OrpheusValue* v,
                                          int write, void* data) {
    if (!write && v->type != (OrpheusValueType)e->type) return ORPHEUS_ERR_INVALID_ARG;
    v->type = (OrpheusValueType)e->type;
    void* field = NULL;
    switch (v->type) {
    case ORPHEUS_VALUE_FLOAT: field = &v->value.f32; break;
    case ORPHEUS_VALUE_INT: field = &v->value.i32; break;
    case ORPHEUS_VALUE_BOOL:
        if (e->size != 1 || (write && *(const uint8_t*)data > 1)) return ORPHEUS_ERR_INVALID_ARG;
        field = &v->value.b;
        break;
    case ORPHEUS_VALUE_STRING:
        if (write) {
            if (!memchr(data, 0, e->size)) return ORPHEUS_ERR_INVALID_ARG;
            v->value.str = (const char*)data;
        } else {
            if (!v->value.str || strlen(v->value.str) >= e->size) return ORPHEUS_ERR_INVALID_ARG;
            memset(data, 0, e->size);
            memcpy(data, v->value.str, strlen(v->value.str));
        }
        return ORPHEUS_OK;
    default: return ORPHEUS_ERR_UNSUPPORTED;
    }
    if (e->size != (v->type == ORPHEUS_VALUE_BOOL ? 1u : 4u)) return ORPHEUS_ERR_INVALID_ARG;
    if (write) memcpy(field, data, e->size);
    else memcpy(data, field, e->size);
    return ORPHEUS_OK;
}

static inline int orpheus_resource_transfer(const OrpheusResource* e, OrpheusResourceBinding* b,
    int write, uint32_t offset, uint32_t size, void* data, void* context,
    OrpheusSlotTransfer transfer) {
    if (!b->available) return ORPHEUS_ERR_NOT_FOUND;
    if (!(e->access & (write ? ORPHEUS_RES_WRITE : ORPHEUS_RES_READ)))
        return ORPHEUS_ERR_UNSUPPORTED;
    if (!data || !size || !orpheus_resource_range(b->length, offset, size))
        return ORPHEUS_ERR_INVALID_ARG;
    if (e->source != ORPHEUS_RES_SLOT) {
        if (write) return ORPHEUS_ERR_UNSUPPORTED;
        size_t start = b->blocks ? (size_t)((b->publications - 1) % b->blocks) * e->size : 0;
        memcpy(data, b->bytes + start + offset, size);
        return ORPHEUS_OK;
    }
    if (!b->bytes) {
        if ((write || !e->bulk) && (offset || size != e->size)) return ORPHEUS_ERR_INVALID_ARG;
        return transfer(context, e, write, data, offset, size);
    }
    if (!write) {
        memcpy(data, b->bytes + offset, size);
        return ORPHEUS_OK;
    }
    if (!e->bulk && (offset || size != e->size)) return ORPHEUS_ERR_INVALID_ARG;
    /* 同拍连续分片在标定区合并，交付完整值，保持原槽的双缓冲及生效策略。 */
    memmove(b->bytes + offset, data, size);
    int rc = transfer(context, e, 1, b->bytes, 0, e->size);
    if (rc != ORPHEUS_OK)
        b->available = transfer(context, e, 0, b->bytes, 0, e->size) == ORPHEUS_OK;
    return rc;
}
#endif
