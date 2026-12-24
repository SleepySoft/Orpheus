#ifndef ORPHEUS_EXAMPLE_RELEASE_ADAPTER_H
#define ORPHEUS_EXAMPLE_RELEASE_ADAPTER_H

#include <stdint.h>

enum { RELEASE_FRAMES = 192, RELEASE_CAPACITY = 2 };
enum { RELEASE_ACCEPTED = 0, RELEASE_DROPPED = 1, RELEASE_REJECTED = -1 };

typedef struct ReleaseBlock {
    uint64_t epoch, sequence, first;
    uint32_t frames;
    float samples[RELEASE_FRAMES];
} ReleaseBlock;

typedef int (*ReleaseRun)(void* context, const ReleaseBlock* block, int discontinuity);

typedef struct ReleaseAdapter {
    ReleaseBlock pending[RELEASE_CAPACITY];
    unsigned next, count;
    unsigned accepted, dropped, notifications, finished, gaps;
    uint64_t epoch, offer_sequence, completed_sequence, completed_end;
    int busy;
    ReleaseRun run;
    void* context;
} ReleaseAdapter;

void release_reset(ReleaseAdapter* adapter, uint64_t epoch, ReleaseRun run, void* context);
int release_offer(ReleaseAdapter* adapter, const ReleaseBlock* block);
int release_execute(ReleaseAdapter* adapter, const ReleaseBlock* block);
/* 1 = processed one; 0 = idle; -1 = error. Only the explicit consumer drains. */
int release_drain(ReleaseAdapter* adapter);
const char* release_profile_name(void);
int release_profile_offer(ReleaseAdapter* adapter, const ReleaseBlock* block);

#endif
