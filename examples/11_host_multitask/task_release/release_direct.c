#include "release_adapter.h"

const char* release_profile_name(void) { return "direct"; }

int release_profile_offer(ReleaseAdapter* a, const ReleaseBlock* b) {
    if (release_execute(a, b) != RELEASE_ACCEPTED) return RELEASE_REJECTED;
    a->accepted++;
    return RELEASE_ACCEPTED;
}

int release_drain(ReleaseAdapter* a) { (void)a; return 0; }
