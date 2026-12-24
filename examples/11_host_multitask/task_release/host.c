#include <inttypes.h>
#include <stdio.h>
#include <string.h>
#ifdef _WIN32
#include <process.h>
#include <windows.h>
#endif

#include "orpheus_graph.h"
#include "orpheus_task_release.h"
#include "release_adapter.h"

#define CHECK(expr) do { if (!(expr)) { fprintf(stderr, "%s at line %d\n", #expr, __LINE__); return 1; } } while (0)

enum { SOURCE_FRAMES = 24, RATE = 48000, FACTOR = 8 };

typedef struct Host {
    const OrpheusTaskReleaseRoute* route;
    ReleaseAdapter adapter;
    ReleaseBlock capture;
    unsigned source_ticks, captured_frames, releases, bad_capture;
    uint64_t result_epoch, result_sequence;
    unsigned result_valid, result_discontinuity;
    uint64_t digest;
#ifdef _WIN32
    DWORD producer_thread;
#endif
} Host;

static float expected(uint64_t frame) { return (float)frame / 4096.0f; }

static int result_is_current(const Host* host) {
    return host->result_valid && host->result_epoch == host->adapter.epoch;
}

static int run_analysis(void* context, const ReleaseBlock* b, int discontinuity) {
    Host* host = context;
    float output[RELEASE_FRAMES];
#ifdef _WIN32
    const int queued = strcmp(release_profile_name(), "queued") == 0;
    CHECK((GetCurrentThreadId() != host->producer_thread) == queued);
#endif
    /* Guard the same target against a nested attempt during its own callback. */
    CHECK(release_offer(&host->adapter, b) == RELEASE_REJECTED);
    CHECK(orpheus_host_audio_submit_analysis__input(b->samples, RELEASE_FRAMES) == ORPHEUS_OK);
    CHECK(host->route->target(b->frames) == ORPHEUS_OK);
    CHECK(orpheus_host_audio_read_analysis__output(output, RELEASE_FRAMES) == ORPHEUS_OK);
    for (unsigned i = 0; i < RELEASE_FRAMES; ++i) {
        CHECK(output[i] == 2.0f * expected(b->first + i));
        host->digest = host->digest * UINT64_C(131) + (uint64_t)(output[i] * 4096.0f);
    }
    /* Result commit, not release acceptance, changes the observable result. */
    host->result_epoch = b->epoch;
    host->result_sequence = b->sequence;
    host->result_valid = 1;
    host->result_discontinuity = (unsigned)discontinuity;
    return 0;
}

static int tick(Host* host, int capture_valid) {
    float input[SOURCE_FRAMES], published[SOURCE_FRAMES];
    const uint64_t first = (uint64_t)host->source_ticks * SOURCE_FRAMES;
    const unsigned pos = host->source_ticks % host->route->every;
    for (unsigned i = 0; i < SOURCE_FRAMES; ++i) input[i] = expected(first + i);
    CHECK(orpheus_host_audio_submit_source_in(input, SOURCE_FRAMES) == ORPHEUS_OK);
    CHECK(host->route->source(SOURCE_FRAMES) == ORPHEUS_OK);
    CHECK(orpheus_host_audio_read_source_out(published, SOURCE_FRAMES) == ORPHEUS_OK);
    CHECK(memcmp(input, published, sizeof input) == 0);
    host->source_ticks++;
    if (capture_valid) {
        memcpy(&host->capture.samples[pos * SOURCE_FRAMES], published, sizeof published);
        host->captured_frames += SOURCE_FRAMES;
    }
    if (pos != host->route->phase) return 0;
    host->releases++;
    if (host->captured_frames == RELEASE_FRAMES) {
        host->capture.epoch = host->adapter.epoch;
        host->capture.sequence = host->releases;
        host->capture.first = first + SOURCE_FRAMES - RELEASE_FRAMES;
        host->capture.frames = RELEASE_FRAMES;
        int offered = release_offer(&host->adapter, &host->capture);
        CHECK(offered == RELEASE_ACCEPTED || offered == RELEASE_DROPPED);
    } else {
        host->bad_capture++;
    }
    host->captured_frames = 0;
    /* Reuse acquisition storage immediately; a queued capture must be immutable. */
    memset(host->capture.samples, 0, sizeof host->capture.samples);
    return 0;
}

static int begin(Host* host, const OrpheusTaskReleaseRoute* route, uint64_t epoch) {
    memset(host, 0, sizeof *host);
    host->route = route;
#ifdef _WIN32
    host->producer_thread = GetCurrentThreadId();
#endif
    CHECK(orpheus_graph_init(RATE, SOURCE_FRAMES) == ORPHEUS_OK);
    CHECK(orpheus_graph_process(SOURCE_FRAMES) == ORPHEUS_ERR_UNSUPPORTED);
    release_reset(&host->adapter, epoch, run_analysis, host);
    return 0;
}
static int run_window(Host* host, int missing) {
    for (unsigned k = 0; k < FACTOR; ++k) CHECK(tick(host, missing != (int)k) == 0);
    return 0;
}
static int drain_here(Host* host, unsigned expected_count) {
    unsigned count = 0;
    int state;
    while ((state = release_drain(&host->adapter)) > 0) ++count;
    CHECK(state == 0 && count == expected_count);
    return 0;
}

#ifdef _WIN32
typedef struct WorkerRequest { Host* host; unsigned expected; } WorkerRequest;
static unsigned __stdcall worker_drain(void* arg) {
    WorkerRequest* request = arg;
    return (unsigned)drain_here(request->host, request->expected);
}
#endif

static int drain(Host* host, unsigned expected) {
#ifdef _WIN32
    if (strcmp(release_profile_name(), "queued") == 0) {
        /* Non-realtime verification only. The producer stops entering the
           graph until worker completion, so no shared generated function is
           called concurrently. */
        WorkerRequest request = {host, expected};
        const uintptr_t raw = _beginthreadex(NULL, 0, worker_drain, &request, 0, NULL);
        CHECK(raw != 0);
        const HANDLE worker = (HANDLE)raw;
        const DWORD status = WaitForSingleObject(worker, INFINITE);
        DWORD result = 1;
        const BOOL read = GetExitCodeThread(worker, &result);
        CloseHandle(worker);
        CHECK(status == WAIT_OBJECT_0 && read && result == 0);
        return 0;
    }
#endif
    return drain_here(host, expected);
}

int main(void) {
    size_t count = 0;
    const OrpheusTaskReleaseRoute* route = orpheus_task_release_routes(&count);
    CHECK(count == 1 && strcmp(route->id, "analysis_release") == 0 && strcmp(route->entry, "block") == 0);
    CHECK(route->sample_rate == RATE && route->source_frames == SOURCE_FRAMES && route->target_frames == RELEASE_FRAMES);
    CHECK(route->every == FACTOR && route->phase == FACTOR - 1);
    const int queued = strcmp(release_profile_name(), "queued") == 0;
    Host host;
    CHECK(begin(&host, route, 20) == 0);
    /* First complete capture at beat 8, never earlier. Queue may defer it. */
    for (unsigned k = 0; k < FACTOR - 1; ++k) CHECK(tick(&host, 1) == 0);
    CHECK(host.releases == 0 && !host.result_valid);
    CHECK(tick(&host, 1) == 0);
    CHECK(host.releases == 1 && host.adapter.accepted == 1 && host.result_valid == !queued);
    CHECK(run_window(&host, -1) == 0);
    CHECK(host.adapter.finished == (queued ? 0u : 2u));
    CHECK(drain(&host, queued ? 2u : 0u) == 0);
    CHECK(run_window(&host, -1) == 0 && drain(&host, queued ? 1u : 0u) == 0);
    CHECK(result_is_current(&host) && host.result_sequence == 3 && host.adapter.finished == 3 && host.adapter.gaps == 0);
    CHECK(host.adapter.notifications == (queued ? 3u : 0u));
    printf("profile=%s completed=3 digest=%" PRIu64 "\n", release_profile_name(), host.digest);
    orpheus_graph_teardown();

    CHECK(begin(&host, route, 21) == 0);
    /* A window missing 24 samples cannot offer a release or refresh result. */
    CHECK(run_window(&host, 3) == 0 && host.bad_capture == 1 && host.adapter.accepted == 0 && !host.result_valid);
    CHECK(run_window(&host, -1) == 0 && drain(&host, queued ? 1u : 0u) == 0);
    CHECK(host.adapter.gaps == 1 && host.result_discontinuity && host.result_sequence == 2);
    const ReleaseBlock stale = host.capture;
    CHECK(release_offer(&host.adapter, &stale) == RELEASE_REJECTED);
    orpheus_graph_teardown();

    CHECK(begin(&host, route, 22) == 0);
    CHECK(release_offer(&host.adapter, &stale) == RELEASE_REJECTED);
    if (queued) {
        CHECK(run_window(&host, -1) == 0 && run_window(&host, -1) == 0 && run_window(&host, -1) == 0);
        CHECK(!host.result_valid && host.adapter.dropped == 1 && host.adapter.notifications == 2);
        CHECK(drain(&host, 2) == 0 && host.result_sequence == 2);
        CHECK(run_window(&host, -1) == 0 && drain(&host, 1) == 0);
        CHECK(host.result_sequence == 4 && host.adapter.gaps == 1 && host.result_discontinuity);
        /* Discard pending old-epoch ownership at an idle reset boundary. */
        CHECK(run_window(&host, -1) == 0 && host.adapter.count == 1);
        release_reset(&host.adapter, 23, run_analysis, &host);
        CHECK(!result_is_current(&host));
        CHECK(drain(&host, 0) == 0 && release_offer(&host.adapter, &stale) == RELEASE_REJECTED);
        puts("bounded queue overflow and immutable delayed capture verified");
#ifdef _WIN32
        puts("queued target executed on a distinct Windows worker; graph calls were serialized");
#endif
    }
    orpheus_graph_teardown();
    puts("missing capture, duplicate, stale epoch, and reentrant admission verified");
    return 0;
}
