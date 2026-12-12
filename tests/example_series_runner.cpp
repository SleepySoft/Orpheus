#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>
#ifdef ORPHEUS_TEST_GENERATED
extern "C" {
#include "orpheus_graph.h"
#include "orpheus_control.h"
}
#else
#include "orpheus_runtime/runtime.h"
#endif

#define CHECK(expr) do { if (!(expr)) { std::fprintf(stderr, "失败，行 %d：%s\n", __LINE__, #expr); return 1; } } while (0)

int main(int argc, char** argv) {
#ifdef ORPHEUS_TEST_GENERATED
    CHECK(argc >= 3);
    int first = 3;
    unsigned quantum = (unsigned)std::atoi(argv[1]), blocks = (unsigned)std::atoi(argv[2]);
    CHECK(orpheus_graph_init(ORPHEUS_GRAPH_SAMPLE_RATE, ORPHEUS_GRAPH_BLOCK_SIZE) == ORPHEUS_OK);
#define PROCESS() orpheus_graph_process(quantum)
#define GET(n,k,v) orpheus_control_get_value(n,k,v)
#define GETBULK(n,k,v,c) orpheus_control_get_bulk(n,k,v,c)
#else
    CHECK(argc >= 5);
    int first = 5;
    unsigned quantum = (unsigned)std::atoi(argv[3]), blocks = (unsigned)std::atoi(argv[4]);
    orpheus::Runtime runtime;
    const orpheus::Plan plan = orpheus::Plan::load_from_file(argv[1]);
    CHECK(runtime.load_plan(plan, argv[2]) == ORPHEUS_OK);
#define PROCESS() runtime.process_block(quantum)
#define GET(n,k,v) runtime.get_parameter(n,k,v)
#define GETBULK(n,k,v,c) runtime.get_bulk(n,k,v,c)
#endif
    CHECK((argc-first)%2 == 0 && quantum > 0 && blocks > 0);
    for (unsigned block=0; block<blocks; ++block) {
        CHECK(PROCESS() == ORPHEUS_OK);
        if (block != 0 && block != blocks/2 && block+1 != blocks) continue;
        for (int i=first; i<argc; i+=2) {
            const char* separator=std::strchr(argv[i+1], '@');
            if (separator) {
                std::string key(argv[i+1], (size_t)(separator-argv[i+1]));
                unsigned count=(unsigned)std::strtoul(separator+1, NULL, 10);
                std::vector<uint32_t> data(count);
                CHECK(GETBULK(argv[i], key.c_str(), data.data(), count) == ORPHEUS_OK);
                uint32_t hash=2166136261u;
                const unsigned char* bytes=(const unsigned char*)data.data();
                for (size_t byte=0; byte<data.size()*sizeof(uint32_t); ++byte) hash=(hash^bytes[byte])*16777619u;
                std::printf("ARRAY %u %s %s %08x\n", block+1, argv[i], key.c_str(), hash);
                continue;
            }
            OrpheusValue value;
            CHECK(GET(argv[i], argv[i+1], &value) == ORPHEUS_OK);
            double number = value.type == ORPHEUS_VALUE_FLOAT ? value.value.f32 : value.value.i32;
            std::printf("RESULT %u %s %s %.9g\n", block+1, argv[i], argv[i+1], number);
        }
    }
#ifdef ORPHEUS_TEST_GENERATED
    orpheus_graph_teardown();
#endif
    return 0;
}
