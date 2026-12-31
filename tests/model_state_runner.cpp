// Dynamic counterpart to the standalone generated model state ABI regression.
#include "orpheus_runtime/runtime.h"
#include <cmath>
#include <cstdio>
#define CHECK(expr) do { if (!(expr)) { std::fprintf(stderr, "%d: %s\n", __LINE__, #expr); return 1; } } while(0)
int main(int argc, char** argv) {
    CHECK(argc == 3);
    auto plan = orpheus::Plan::load_from_file(argv[1]);
    orpheus::Runtime rt;
    CHECK(rt.load_plan(plan, argv[2]) == ORPHEUS_OK);
    auto set = [&](float scalar) {
        OrpheusValue value{};
        value.type = ORPHEUS_VALUE_FLOAT;
        value.value.f32 = scalar;
        return rt.set_parameter("supply_scale", "value", value);
    };
    auto expected = [&](float a, float b, float c, float d) {
        float values[8];
        if (rt.get_bulk("capture_result", "values", values, 8) != ORPHEUS_OK) return false;
        const float want[] = {a,b,a,b,c,d,c,d};
        for (int i = 0; i < 8; ++i) if (std::abs(want[i] - values[i]) > 1e-6) return false;
        return true;
    };
    CHECK(rt.process_block(24) == ORPHEUS_OK); // default, no host submission
    CHECK(expected(0,1,1.5f,2)); // default tiny value rounds to f32 zero
    const float gains[] = {2,4,6,8};
    CHECK(set(0.25f) == ORPHEUS_OK);
    CHECK(rt.write_bulk("supply_gains", "values", gains, 4) == ORPHEUS_OK);
    CHECK(expected(0,1,1.5f,2)); // no processing during host write
    CHECK(rt.process_block(24) == ORPHEUS_OK); // skip
    CHECK(expected(0,1,1.5f,2));
    CHECK(rt.process_block(24) == ORPHEUS_OK); // updated array × .25
    CHECK(expected(.5f,1,1.5f,2));
    CHECK(set(2) == ORPHEUS_OK);
    CHECK(rt.process_block(24) == ORPHEUS_OK); // skip
    CHECK(expected(.5f,1,1.5f,2));
    CHECK(rt.process_block(24) == ORPHEUS_OK);
    CHECK(expected(4,8,12,16));
    CHECK(rt.process_block(24) == ORPHEUS_OK); // skip
    CHECK(expected(4,8,12,16));
    CHECK(rt.process_block(24) == ORPHEUS_OK); // state persists
    CHECK(expected(4,8,12,16));
    std::puts("Dynamic runtime latest defaults, host typed state writes, matrix output and skipped update retention passed.");
    return 0;
}
