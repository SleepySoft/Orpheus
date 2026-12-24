#ifndef ORPHEUS_AUDIO_OUTPUT_H
#define ORPHEUS_AUDIO_OUTPUT_H
#include "orpheus_abi.h"
#include <string.h>

/* 设备帧必须全部写入；无有效交付的部分沿用宿主原有的零输出行为。 */
static inline void orpheus_copy_audio_output(float* out, uint32_t requested,
                                            uint32_t channels, const OrpheusBuffer* delivered) {
    uint32_t valid;
    if (!out) return;
    memset(out,0,(size_t)requested*channels*sizeof(float));
    if (!delivered || !delivered->data || delivered->channels!=channels) return;
    valid=delivered->frame_count<requested?delivered->frame_count:requested;
    memcpy(out,delivered->data,(size_t)valid*channels*sizeof(float));
}
#endif
