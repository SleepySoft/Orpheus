#include <string.h>
#include "release_adapter.h"

void release_reset(ReleaseAdapter* a, uint64_t epoch, ReleaseRun run, void* context) {
    memset(a, 0, sizeof(*a));
    a->epoch = epoch;
    a->run = run;
    a->context = context;
}

int release_offer(ReleaseAdapter* a, const ReleaseBlock* b) {
    if (a->busy || !b || !a->run || b->epoch != a->epoch ||
        b->sequence <= a->offer_sequence || b->frames != RELEASE_FRAMES ||
        b->first > UINT64_MAX - b->frames) return RELEASE_REJECTED;
    a->offer_sequence = b->sequence;
    return release_profile_offer(a, b);
}

int release_execute(ReleaseAdapter* a, const ReleaseBlock* b) {
    if (a->busy || b->epoch != a->epoch || b->sequence <= a->completed_sequence)
        return RELEASE_REJECTED;
    int gap = b->sequence != a->completed_sequence + 1 || b->first != a->completed_end;
    a->busy = 1;
    const int rc = a->run(a->context, b, gap);
    a->busy = 0;
    if (rc != 0) return RELEASE_REJECTED;
    a->finished++;
    if (gap) a->gaps++;
    a->completed_sequence = b->sequence;
    a->completed_end = b->first + b->frames;
    return RELEASE_ACCEPTED;
}
