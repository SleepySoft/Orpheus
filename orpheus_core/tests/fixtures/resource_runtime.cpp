#include "orpheus_runtime/runtime.h"
#include <cstring>

#define CHECK(x) do { if (!(x)) return __LINE__; } while (0)

int main(int argc, char** argv) {
    CHECK(argc == 3);
    auto plan = orpheus::Plan::load_from_file(argv[1]);
    orpheus::Runtime runtime;
    CHECK(!runtime.load_plan(plan, argv[2]));
    int checked = 0;
    for (const auto& e : plan.resources) {
        if (e.source == ORPHEUS_RES_PORT) {
            uint32_t length;
            uint64_t seq;
            CHECK(runtime.resource_info(e.id, &length, &seq) == ORPHEUS_ERR_NOT_FOUND);
            CHECK(!runtime.process_block(plan.block_size));
            CHECK(!runtime.resource_info(e.id, &length, &seq));
            CHECK(seq == 1 && length == e.size);
            std::vector<float> data(length / sizeof(float));
            OrpheusProbeBlock record{};
            CHECK(!runtime.probe_read(e.id, 1, &record, data.data(), length) && record.sequence == 1);
            float sample;
            CHECK(!runtime.resource_read(e.id, 4, sizeof(sample), &sample));
            CHECK(runtime.resource_write(e.id, 0, sizeof(sample), &sample));
            checked |= 1;
        }
        if ((e.id >> 28) == ORPHEUS_RES_TUNE && e.key == "threshold_db") {
            float f = -12, output = 0;
            CHECK(!runtime.resource_write(e.id, 0, 4, &f));
            CHECK(!runtime.resource_read(e.id, 0, 4, &output) && output == f);
            OrpheusValue value{};
            CHECK(!runtime.get_parameter(e.node, e.key, &value) && value.value.f32 == f);
            value.value.f32 = -9;
            CHECK(!runtime.set_parameter(e.node, e.key, value));
            CHECK(!runtime.resource_read(e.id, 0, 4, &output) && output == -9);
            CHECK(runtime.resource_write(e.id, UINT32_MAX, 4, &f));
            checked |= 2;
        }
        if ((e.id >> 28) == ORPHEUS_RES_MEMORY) {
            uint32_t length;
            CHECK(!runtime.resource_info(e.id, &length, nullptr));
            CHECK(runtime.resource_read(e.id, length, 1, &checked));
            checked |= 4;
        }
    }
    CHECK(checked == 7);
    return 0;
}
