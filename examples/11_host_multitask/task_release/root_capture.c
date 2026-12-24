#include "orpheus_task_release_host.h"
#include <stdio.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "check failed at %d: %s\n", __LINE__, #x); exit(1); } } while (0)
#ifndef FILE_BLOCK
#define FILE_BLOCK 24
#endif
#define BLOCK_WORDS (2 * FILE_BLOCK)
static unsigned notices;
#ifdef MP3_ROOT
static unsigned any_audio;
#endif

static void on_release(void* context, const OrpheusTaskReleaseRoute* route,
                       uint64_t epoch, uint64_t beat, uint64_t frame) {
    float block[BLOCK_WORDS], staged[BLOCK_WORDS] = {0}, target[BLOCK_WORDS];
    (void)context;
#ifdef MP3_ROOT
    CHECK(epoch == 42 && beat == 2 * (uint64_t)notices + 1 && frame == beat * FILE_BLOCK);
#else
    CHECK(epoch == 42 && beat == 1 && frame == 24);
#endif
    CHECK(route->source_frames == FILE_BLOCK && route->target_frames == 2 * FILE_BLOCK);
    CHECK(orpheus_host_audio_read_source_out(block, BLOCK_WORDS) == ORPHEUS_OK);
#ifdef MP3_ROOT
    for (unsigned i = 0; i < BLOCK_WORDS; ++i) {
        CHECK(isfinite(block[i]));
        any_audio |= fabsf(block[i]) > 0.0001f;
    }
#else
    for (unsigned i = 0; i < 24; ++i) {
        const float n = (float)(i + 24);
        CHECK(block[2*i] == n / 32768.0f && block[2*i+1] == (-n - 1) / 32768.0f);
    }
#endif
    ++notices;
    /* Native harness is offline, intentionally serialized, NOT an RT notification. */
    staged[0] = block[0];
    CHECK(orpheus_host_audio_submit_analysis__input(staged, BLOCK_WORDS) == ORPHEUS_OK);
    CHECK(route->target(route->target_frames) == ORPHEUS_OK);
    CHECK(orpheus_host_audio_read_analysis__output(target, BLOCK_WORDS) == ORPHEUS_OK);
    CHECK(target[0] == 2.0f * staged[0]);
}

int main(void) {
    OrpheusReleaseClock clock;
    size_t count;
    const OrpheusTaskReleaseRoute* routes = orpheus_task_release_routes(&count);
    CHECK(count == 1 && orpheus_generated_init(48000, FILE_BLOCK) == ORPHEUS_OK);
    orpheus_release_reset(&clock, 42);
#ifdef DEVICE_ROOT
    float stage[48], stimulus[154];
    OrpheusReleaseCapture capture = {stage, 48, 0, ORPHEUS_OK};
    OrpheusBuffer* input = orpheus_host_device_in_buffer();
    unsigned offset = 0;
    const unsigned chunks[] = {7, 1, 41, 23, 5};
    CHECK(strcmp(routes[0].source_kind, "device_capture") == 0);
    for (unsigned i = 0; i < 77; ++i) {
        stimulus[2*i] = (float)i / 32768.0f;
        stimulus[2*i+1] = (-(float)i - 1) / 32768.0f;
    }
    CHECK(orpheus_release_device_capture(&clock, &capture, routes, count, input,
        NULL, 0, 2, on_release, NULL) == ORPHEUS_OK && clock.next_beat == 0);
    CHECK(orpheus_release_device_capture(&clock, &capture, routes, count, input,
        stage + 1, 1, 2, on_release, NULL) != ORPHEUS_OK);
    CHECK(orpheus_release_device_capture(&clock, &capture, routes, count, input,
        (const float*)input->data, 1, 2, on_release, NULL) != ORPHEUS_OK);
    CHECK(!capture.filled && clock.next_beat == 0);
    for (unsigned n = 0; n < sizeof chunks / sizeof chunks[0]; ++n) {
        CHECK(orpheus_release_device_capture(&clock, &capture, routes, count, input,
            stimulus + offset*2, chunks[n], 2, on_release, NULL) == ORPHEUS_OK);
        offset += chunks[n];
        CHECK(clock.next_beat == offset / 24 && capture.filled == offset % 24);
    }
    CHECK(orpheus_release_device_capture(&clock, &capture, routes, count, input,
        NULL, 1, 2, on_release, NULL) != ORPHEUS_OK);
    CHECK(orpheus_release_device_capture(&clock, &capture, routes, count, input,
        stimulus, 24, 2, on_release, NULL) != ORPHEUS_OK);
    printf("device exact callback reblocking: 3 full blocks, 5 pending, null gap fail-closed\n");
#elif defined(MP3_ROOT)
    uint32_t accepted, total, remaining;
    CHECK(strcmp(routes[0].source_kind, "mp3_delivery") == 0);
    CHECK(routes[0].file_remaining && !routes[0].wave_remaining);
    CHECK(routes[0].file_remaining(&total) == ORPHEUS_OK && total > 72);
    CHECK(orpheus_release_wav_next(&clock, routes, count, on_release, NULL, &accepted) != ORPHEUS_OK);
    for (unsigned i = 0; i < total / FILE_BLOCK + 2; ++i) {
        CHECK(orpheus_release_file_next(&clock, routes, count, on_release, NULL, &accepted) == ORPHEUS_OK);
        CHECK(accepted == (i < total / FILE_BLOCK));
    }
    CHECK(routes[0].file_remaining(&remaining) == ORPHEUS_OK && remaining > 0 && remaining == total % FILE_BLOCK);
    CHECK(any_audio && notices == (total / FILE_BLOCK) / 2);
    CHECK(clock.next_beat == total / FILE_BLOCK && clock.next_frame == total - remaining);
    printf("MP3: %u decoded frames; %u exact blocks, %u retained at EOF, %u releases\n",
           total, total / FILE_BLOCK, remaining, notices);
#else
    uint32_t accepted, remaining;
    CHECK(strcmp(routes[0].source_kind, "wav_delivery") == 0);
    for (unsigned i = 0; i < 5; ++i) {
        CHECK(orpheus_release_wav_next(&clock, routes, count, on_release, NULL, &accepted) == ORPHEUS_OK);
        CHECK(accepted == (i < 3));
    }
    CHECK(routes[0].wave_remaining(&remaining) == ORPHEUS_OK && remaining == 7);
    printf("WAV: 3 full blocks, 7 real tail frames held, no synthetic release at EOF\n");
#endif
#ifndef MP3_ROOT
    CHECK(notices == 1 && clock.next_beat == 3 && clock.next_frame == 72);
#endif
    orpheus_generated_teardown();
    return 0;
}
