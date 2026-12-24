#ifndef ORPHEUS_TASK_RELEASE_HOST_H
#define ORPHEUS_TASK_RELEASE_HOST_H

#include "orpheus_task_release.h"
#include <string.h>

/* One serialized host owner per generated graph and source timeline.
 * Reset the graph and source/capture state at an epoch boundary. Do not
 * call these APIs reentrantly from a notification. frame_index is the
 * first sample frame (not sample word) of the accepted root block.
 */
typedef struct { uint64_t epoch, next_beat, next_frame; int fault; } OrpheusReleaseClock;
typedef void (*OrpheusReleaseNotify)(void* context, const OrpheusTaskReleaseRoute* route,
    uint64_t epoch, uint64_t beat, uint64_t frame_index);

static inline void orpheus_release_reset(OrpheusReleaseClock* clock, uint64_t epoch) {
    if (clock) {
        clock->epoch = epoch;
        clock->next_beat = 0;
        clock->next_frame = 0;
        clock->fault = ORPHEUS_OK;
    }
}

static inline int orpheus_release_check(const OrpheusReleaseClock* clock,
    const OrpheusTaskReleaseRoute* routes, size_t count, const char* source_task,
    uint32_t frames) {
    size_t matched = 0;
    if (!clock || !routes || !count || !source_task || !frames
        || clock->next_beat == UINT64_MAX || clock->next_frame > UINT64_MAX - frames)
        return ORPHEUS_ERR_INVALID_ARG;
    if (clock->fault != ORPHEUS_OK) return clock->fault;
    for (size_t i = 0; i < count; ++i) {
        const OrpheusTaskReleaseRoute* r = routes + i;
        if (!r->source_task || strcmp(r->source_task, source_task)) continue;
        if (r->source_frames != frames || !r->every || r->phase >= r->every)
            return ORPHEUS_ERR_INVALID_ARG;
        ++matched;
    }
    return matched ? ORPHEUS_OK : ORPHEUS_ERR_INVALID_ARG;
}

/* Call only AFTER the source and its direct calls succeed with one full block.
 * The callback must do bounded work, e.g. immutable snapshot + enqueue; never
 * block, allocate, or run a slow target in a real-time callback.
 */
static inline int orpheus_release_accept(OrpheusReleaseClock* clock,
    const OrpheusTaskReleaseRoute* routes, size_t count, const char* source_task,
    uint32_t frames, OrpheusReleaseNotify notify, void* context) {
    const int rc = orpheus_release_check(clock, routes, count, source_task, frames);
    if (!notify) return ORPHEUS_ERR_INVALID_ARG;
    if (rc != ORPHEUS_OK) return rc;
    const uint64_t beat = clock->next_beat++;
    const uint64_t frame = clock->next_frame;
    clock->next_frame += frames;
    for (size_t i = 0; i < count; ++i) {
        const OrpheusTaskReleaseRoute* r = routes + i;
        if (r->source_task && !strcmp(r->source_task, source_task) && beat % r->every == r->phase)
            notify(context, r, clock->epoch, beat, frame);
    }
    return ORPHEUS_OK;
}

/* File host: a short final block is left unconsumed. No synthetic silence
 * enters a routed timeline. The stock non-routed WAV behavior is unchanged.
 * Source errors latch in the clock. Reset/reprepare the graph before clearing
 * the clock and starting a new epoch: a failed source can partly update state.
 */
static inline int orpheus_release_file_next(OrpheusReleaseClock* clock,
    const OrpheusTaskReleaseRoute* routes, size_t count, OrpheusReleaseNotify notify,
    void* context, uint32_t* accepted) {
    uint32_t remaining;
    int rc;
    if (!accepted) return ORPHEUS_ERR_INVALID_ARG;
    *accepted = 0;
    if (!routes || !count || !notify || !routes[0].file_remaining || !routes[0].source)
        return ORPHEUS_ERR_INVALID_ARG;
    const OrpheusTaskReleaseRoute* r = routes;
    rc = orpheus_release_check(clock, routes, count, r->source_task, r->source_frames);
    if (rc != ORPHEUS_OK) return rc;
    rc = r->file_remaining(&remaining);
    if (rc != ORPHEUS_OK || remaining < r->source_frames) return rc;
    rc = r->source(r->source_frames);
    if (rc != ORPHEUS_OK) return clock->fault = rc;
    *accepted = 1;
    return orpheus_release_accept(clock, routes, count, r->source_task, r->source_frames, notify, context);
}

/* WAV compatibility entry, intentionally rejects non-WAV routes. */
static inline int orpheus_release_wav_next(OrpheusReleaseClock* clock,
    const OrpheusTaskReleaseRoute* routes, size_t count, OrpheusReleaseNotify notify,
    void* context, uint32_t* accepted) {
    if (!routes || !count || !routes[0].wave_remaining) {
        if (accepted) *accepted = 0;
        return ORPHEUS_ERR_INVALID_ARG;
    }
    return orpheus_release_file_next(clock, routes, count, notify, context, accepted);
}

/* Interleaved f32 staging uses caller-provided storage. The host
 * must supply the buffer for this route's actual device_in node. A single
 * callback owns this state; no allocation, waiting or playback policy here.
 * Reset/reprepare the graph and clear capture filled/fault alongside clock
 * at a discontinuity. Never clear only one of those states to retry a failure.
 */
typedef struct { float* staging; size_t capacity_samples; uint32_t filled; int fault; } OrpheusReleaseCapture;
static inline int orpheus_release_buffers_overlap(const void* a, size_t na,
    const void* b, size_t nb) {
    const uintptr_t ap = (uintptr_t)a, bp = (uintptr_t)b;
    return na && nb && (ap >= bp ? ap - bp < nb : bp - ap < na);
}

static inline int orpheus_release_device_capture(OrpheusReleaseClock* clock,
    OrpheusReleaseCapture* capture, const OrpheusTaskReleaseRoute* routes, size_t count,
    OrpheusBuffer* input_buffer, const float* samples, uint32_t frames, uint32_t channels,
    OrpheusReleaseNotify notify, void* context) {
    int rc;
    if (!routes || !count || !capture || !notify || !input_buffer || !input_buffer->data
        || !routes[0].source || !routes[0].source_kind || strcmp(routes[0].source_kind, "device_capture")
        || input_buffer->format != ORPHEUS_FORMAT_F32 || channels != input_buffer->channels
        || !channels || !capture->staging || capture->staging == input_buffer->data
        || (uint64_t)routes[0].source_frames * channels > capture->capacity_samples
        || capture->filled >= routes[0].source_frames
        || (uint64_t)frames * channels > SIZE_MAX / sizeof(float))
        return ORPHEUS_ERR_INVALID_ARG;
    if (capture->fault != ORPHEUS_OK) return capture->fault;
    if (frames && !samples) return capture->fault = ORPHEUS_ERR_INVALID_ARG;
    if (routes[0].source_frames > input_buffer->frame_capacity) return ORPHEUS_ERR_INVALID_ARG;
    const OrpheusTaskReleaseRoute* r = routes;
    if ((uint64_t)r->source_frames * channels > SIZE_MAX / sizeof(float))
        return ORPHEUS_ERR_INVALID_ARG;
    const size_t size = (size_t)r->source_frames * channels * sizeof(float);
    const size_t offered = (size_t)frames * channels * sizeof(float);
    if (orpheus_release_buffers_overlap(capture->staging, size, input_buffer->data, size) ||
        orpheus_release_buffers_overlap(samples, offered, capture->staging, size) ||
        orpheus_release_buffers_overlap(samples, offered, input_buffer->data, size))
        return ORPHEUS_ERR_INVALID_ARG;
    rc = orpheus_release_check(clock, routes, count, r->source_task, r->source_frames);
    if (rc != ORPHEUS_OK) return rc;
    while (frames) {
        uint32_t n = r->source_frames - capture->filled;
        if (n > frames) n = frames;
        memcpy(capture->staging + (size_t)capture->filled * channels, samples,
               (size_t)n * channels * sizeof(float));
        capture->filled += n;
        samples += (size_t)n * channels;
        frames -= n;
        if (capture->filled == r->source_frames) {
            memcpy(input_buffer->data, capture->staging,
                   (size_t)r->source_frames * channels * sizeof(float));
            input_buffer->frame_count = r->source_frames;
            capture->filled = 0;
            rc = r->source(r->source_frames);
            if (rc == ORPHEUS_OK)
                rc = orpheus_release_accept(clock, routes, count, r->source_task, r->source_frames, notify, context);
            if (rc != ORPHEUS_OK) return capture->fault = rc;
        }
    }
    return ORPHEUS_OK;
}
#endif
