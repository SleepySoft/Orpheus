#ifndef ORPHEUS_HARDWARE_CAPTURE_H
#define ORPHEUS_HARDWARE_CAPTURE_H

#include "orpheus_abi.h"

#include <stdint.h>
#include <string.h>

/* Optional single-producer recorder for generated embed/SPORT release adapters.
 * Only call on the serialized source owner. Before freeze/handoff, disarm on
 * that owner or otherwise establish quiescence and a happens-before edge.
 * DMA keeps running; the recorder is neither a DMA lock nor a shared queue.
 * Caller owns nonoverlapping storage, disjoint from live DMA and replay buffers.
 * Capture is memory-only and opt-in. Before replay the caller must select
 * the same generated graph/configuration, rate, encoding, resource order and
 * channel/slot layout. Matching byte counts do not establish that identity.
 * This records inputs, not the hardware's graph history or downstream state.
 */
#define ORPHEUS_CAPTURE_MAX_SPANS 16u

typedef struct {
    uint64_t epoch, frame_index, sequence;
    uint32_t frames, flags;
} OrpheusCaptureStamp;

typedef enum {
    ORPHEUS_CAPTURE_OPEN = 0,
    ORPHEUS_CAPTURE_FULL,
    ORPHEUS_CAPTURE_GAP,
    ORPHEUS_CAPTURE_REJECTED,
    ORPHEUS_CAPTURE_INVALID
} OrpheusCaptureStatus;

typedef struct {
    OrpheusCaptureStamp* stamps;
    unsigned char* bytes;
    size_t capacity, count, span_count, spans[ORPHEUS_CAPTURE_MAX_SPANS], block_bytes;
    OrpheusCaptureStatus status;
    bool pending, frozen;
} OrpheusHardwareCapture;

static inline bool orpheus_capture_init(OrpheusHardwareCapture* c,
    OrpheusCaptureStamp* stamps, size_t stamp_capacity, void* bytes, size_t byte_capacity,
    const size_t* spans, size_t span_count) {
    if (!c) return false;
    memset(c, 0, sizeof(*c));
    c->status = ORPHEUS_CAPTURE_INVALID;
    if (!stamps || !stamp_capacity || !bytes || !spans || !span_count ||
        span_count > ORPHEUS_CAPTURE_MAX_SPANS) return false;
    for (size_t i = 0; i < span_count; ++i) {
        if (!spans[i] || spans[i] > SIZE_MAX - c->block_bytes) return false;
        c->spans[i] = spans[i];
        c->block_bytes += spans[i];
    }
    const size_t blocks_by_bytes = byte_capacity / c->block_bytes;
    c->capacity = stamp_capacity < blocks_by_bytes ? stamp_capacity : blocks_by_bytes;
    if (!c->capacity) return false;
    c->stamps = stamps;
    c->bytes = (unsigned char*)bytes;
    c->span_count = span_count;
    c->status = ORPHEUS_CAPTURE_OPEN;
    return true;
}

/* Copy a bounded candidate before invoking the real generated adapter (RX may
 * alias TX). Pass adapter return status to finish even if processing rejects.
 * The live adapter must run independently of the recorder's status.
 */
static inline bool orpheus_capture_stage(OrpheusHardwareCapture* c, OrpheusCaptureStamp stamp,
    const void* const* data, const size_t* sizes, size_t spans) {
    if (!c || c->frozen || c->status != ORPHEUS_CAPTURE_OPEN) return false;
    if (c->pending || !data || !sizes || spans != c->span_count || !stamp.frames ||
        stamp.frame_index > UINT64_MAX - stamp.frames) {
        c->pending = false;
        c->status = ORPHEUS_CAPTURE_INVALID;
        return false;
    }
    if (c->count) {
        const OrpheusCaptureStamp* prev = c->stamps + c->count - 1;
        if (stamp.epoch != prev->epoch || stamp.frames != prev->frames ||
            stamp.frame_index != prev->frame_index + prev->frames ||
            prev->sequence == UINT64_MAX || stamp.sequence != prev->sequence + 1 ||
            (stamp.flags & ORPHEUS_TIMELINE_DISCONTINUITY)) {
            c->status = ORPHEUS_CAPTURE_GAP;
            return false;
        }
    }
    for (size_t i = 0; i < spans; ++i) {
        if (!data[i] || sizes[i] != c->spans[i]) {
            c->status = ORPHEUS_CAPTURE_INVALID;
            return false;
        }
    }
    unsigned char* dst = c->bytes + c->count * c->block_bytes;
    for (size_t i = 0; i < spans; ++i) {
        memcpy(dst, data[i], c->spans[i]);
        dst += c->spans[i];
    }
    c->stamps[c->count] = stamp;
    c->pending = true;
    return true;
}

static inline bool orpheus_capture_finish(OrpheusHardwareCapture* c, int adapter_rc) {
    if (!c || !c->pending || c->frozen || c->status != ORPHEUS_CAPTURE_OPEN) return false;
    c->pending = false;
    if (adapter_rc != ORPHEUS_OK) {
        c->status = ORPHEUS_CAPTURE_REJECTED;
        return false;
    }
    if (++c->count == c->capacity) c->status = ORPHEUS_CAPTURE_FULL;
    return true;
}

/* Caller ensures the producer can no longer modify this recorder. */
static inline bool orpheus_capture_freeze(OrpheusHardwareCapture* c) {
    if (!c || c->pending || !c->stamps || !c->bytes) return false;
    c->frozen = true;
    return true;
}

typedef struct {
    const OrpheusHardwareCapture* capture;
    size_t cursor;
    bool pending, failed;
} OrpheusHardwareReplay;

/* Reinitialize/prepare the generated graph and reset its release state to
 * this epoch before replay. The supported adapters start at frame zero so
 * an arbitrary mid-epoch clip without history cannot be silently replayed.
 */
static inline bool orpheus_capture_replay_begin(OrpheusHardwareReplay* r,
    const OrpheusHardwareCapture* c, uint64_t epoch) {
    if (!r) return false;
    memset(r, 0, sizeof(*r));
    if (!c || !c->frozen || !c->count || c->stamps[0].frame_index ||
        c->stamps[0].epoch != epoch) return false;
    r->capture = c;
    return true;
}

/* Copy one exact block into caller-owned typed/aligned RX scratch. Use its
 * stamp on the existing SPORT adapter; for embed, check the generated release
 * clock matches epoch/frame/sequence (sequence = next_beat) before submitting.
 */
static inline bool orpheus_capture_replay_next(OrpheusHardwareReplay* r, OrpheusCaptureStamp* stamp,
    void* const* dst, const size_t* sizes, size_t spans) {
    if (!r || !r->capture || r->pending || r->failed || !stamp || !dst || !sizes) return false;
    const OrpheusHardwareCapture* c = r->capture;
    if (r->cursor >= c->count || spans != c->span_count) return false;
    for (size_t i = 0; i < spans; ++i)
        if (!dst[i] || sizes[i] != c->spans[i]) return false;
    const unsigned char* src = c->bytes + r->cursor * c->block_bytes;
    for (size_t i = 0; i < spans; ++i) {
        memcpy(dst[i], src, c->spans[i]);
        src += c->spans[i];
    }
    *stamp = c->stamps[r->cursor];
    r->pending = true;
    return true;
}

/* A failed replay can have advanced algorithm state: never retry that cursor
 * in the same graph instance. Reprepare and start a fresh replay instead.
 */
static inline bool orpheus_capture_replay_finish(OrpheusHardwareReplay* r, int adapter_rc) {
    if (!r || !r->pending) return false;
    r->pending = false;
    if (adapter_rc != ORPHEUS_OK) {
        r->failed = true;
        return false;
    }
    ++r->cursor;
    return true;
}

#endif /* ORPHEUS_HARDWARE_CAPTURE_H */
