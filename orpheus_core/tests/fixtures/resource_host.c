#include "orpheus_model.h"
#include "orpheus_control.h"
#include <stdlib.h>
#define CHECK(x) do { if (!(x)) return __LINE__; } while (0)
int main(void) {
    float input[ORPHEUS_AUDIO_in_SAMPLES] = {0};
    float f = 0.125f, readback = 0;
    uint32_t bytes = 0, a = 0, b = 0;
    uint64_t seq = 0;
    CHECK(orpheus_resource_read(PARAM, 0, 4, &readback));
    CHECK(!orpheus_model_init());
    /* 未启用的条件槽不应在字典中占用 ID 和标定内存。 */
    size_t count;
    const OrpheusResource* items = orpheus_resources(&count);
    for (size_t i = 0; i < count; ++i) {
        const OrpheusResource* e = &items[i];
        if (e->source == ORPHEUS_RES_PORT || !(e->access & ORPHEUS_RES_READ)) continue;
        CHECK(!orpheus_resource_info(e->id, &bytes, NULL) && bytes);
        void* data = malloc(bytes);
        CHECK(data && !orpheus_resource_read(e->id, 0, bytes, data));
        free(data);
    }
    CHECK(!orpheus_resource_read(CHANNELS, 0, 4, &a) && a == 2);
    CHECK(orpheus_resource_write(CHANNELS, 0, 4, &a));
    CHECK(!orpheus_resource_read(NUM, 0, 4, &b) && a == b);
    CHECK(!orpheus_resource_info(REGION, &bytes, NULL) && bytes >= 4);
    CHECK(!orpheus_resource_read(REGION, 0, 4, &a));
    CHECK(!orpheus_resource_read(FIRST, 0, 4, &b) && a == b);
    CHECK(orpheus_resource_read(REGION, bytes - 1, 4, &a));
    CHECK(orpheus_resource_read(PARAM, UINT32_MAX, 4, &a));
    CHECK(orpheus_resource_write(FIRST, 0, 4, &b));
    CHECK(orpheus_resource_write(PARAM, OFFSET + 1, 4, &f));
    CHECK(!orpheus_resource_write(PARAM, OFFSET, 4, &f));
    CHECK(!orpheus_resource_read(PARAM, OFFSET, 4, &readback) && readback == f);
    /* 处理前，组件槽、用户监测点和 TUNE 必须已经是同一份数据。 */
    CHECK(!orpheus_resource_read(LIVE, OFFSET, 4, &readback) && readback == f);
    float changed = 0.25f;
#if OFFSET > 0
    CHECK(!orpheus_control_write_bulk(NODE, KEY, &changed, 1));
    CHECK(!orpheus_resource_read(PARAM, OFFSET, 4, &readback) && readback == f);
#else
    OrpheusValue v = {0};
    v.type = ORPHEUS_VALUE_FLOAT;
    v.value.f32 = changed;
    CHECK(!orpheus_control_set_value(NODE, KEY, v));
#endif
    CHECK(!orpheus_resource_read(PARAM, 0, 4, &readback) && readback == changed);
    CHECK(orpheus_resource_read(AUDIO, 0, 4, &readback));
    CHECK(!orpheus_model_submit_in(0, input, ORPHEUS_AUDIO_in_SAMPLES));
    CHECK(!orpheus_model_trigger_tick(0));
    CHECK(!orpheus_resource_info(AUDIO, &bytes, &seq) && seq == 1);
    CHECK(!orpheus_resource_read(AUDIO, 0, 4, &readback) && readback == 0);
    OrpheusProbeBlock block;
    CHECK(!orpheus_probe_read(AUDIO, 1, &block, input, sizeof(input)) && block.sequence == 1);
    for (int i = 1; i <= 2; ++i) {
        CHECK(!orpheus_model_submit_in(i, input, ORPHEUS_AUDIO_in_SAMPLES));
        CHECK(!orpheus_model_trigger_tick(i));
    }
    CHECK(orpheus_probe_read(AUDIO, 1, &block, input, sizeof(input)) == ORPHEUS_ERR_NOT_FOUND);
    CHECK(!orpheus_probe_read(AUDIO, 2, &block, input, sizeof(input)) && block.sequence == 2);
    orpheus_model_teardown();
    CHECK(orpheus_resource_read(PARAM, 0, 4, &readback));
    return 0;
}
