#include "release_adapter.h"

const char* release_profile_name(void) { return "queued"; }

int release_profile_offer(ReleaseAdapter* a, const ReleaseBlock* b) {
    if (a->count == RELEASE_CAPACITY) {
        a->dropped++;
        return RELEASE_DROPPED;
    }
    /* Copy capture and identity together. Notification does not run graph code. */
    a->pending[(a->next + a->count) % RELEASE_CAPACITY] = *b;
    a->count++;
    a->accepted++;
    a->notifications++;
    return RELEASE_ACCEPTED;
}

int release_drain(ReleaseAdapter* a) {
    if (a->busy) return RELEASE_REJECTED;
    if (!a->count) return 0;
    const ReleaseBlock* b = &a->pending[a->next];
    if (release_execute(a, b) != RELEASE_ACCEPTED) return RELEASE_REJECTED;
    a->next = (a->next + 1) % RELEASE_CAPACITY;
    a->count--;
    return 1;
}
