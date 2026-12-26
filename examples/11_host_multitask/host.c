#include <math.h>
#include <stdio.h>
#include <string.h>
#include "orpheus_graph.h"
#include "orpheus_control.h"

/* 检查必须在 Release 构建中同样执行，不能使用被 NDEBUG 去掉的 assert。 */
#define CHECK(expr) do { if (!(expr)) { fprintf(stderr, "失败：%s，行 %d\n", #expr, __LINE__); return 1; } } while (0)

static int probe(const char* key) {
    OrpheusValue value;
    if (orpheus_control_get_value("model__bridge", key, &value)) return -1;
    return value.value.i32;
}

int main(void) {
    float input[64], output[64];
    CHECK(orpheus_graph_init(48000, 32) == ORPHEUS_OK);
    for (unsigned block = 0; block < 20; ++block) {
        for (unsigned i = 0; i < 64; ++i) input[i] = (float)(block * 64 + i) / 4096.0f;
        CHECK(orpheus_host_audio_submit_input(input, 64) == ORPHEUS_OK);
        /* 先供数，再生产，再消费。两个 Task 由本宿主顺序调用，并非自动多线程。 */
        CHECK(PRODUCE(32) == ORPHEUS_OK);
        CHECK(CONSUME(32) == ORPHEUS_OK);
        CHECK(orpheus_host_audio_read_output(output, 64) == ORPHEUS_OK);
        CHECK(memcmp(input, output, sizeof(input)) == 0);
        CHECK(orpheus_host_audio_read_output(output, 64) == ORPHEUS_ERR_PROCESSING);
    }
    CHECK(probe("underruns") == 0 && probe("overruns") == 0);
    /* 故意欠载：消费一次空桥，检查统计，而不是误当作新采集数据。 */
    CHECK(CONSUME(32) == ORPHEUS_OK);
    CHECK(orpheus_host_audio_read_output(output, 64) == ORPHEUS_OK);
    CHECK(probe("underruns") == 1);
    /* 128 帧容量只能容纳四个 32 帧块，第五次生产形成溢出。 */
    for (unsigned block = 0; block < 5; ++block) {
        CHECK(orpheus_host_audio_submit_input(input, 64) == ORPHEUS_OK);
        CHECK(PRODUCE(32) == ORPHEUS_OK);
    }
    CHECK(CONSUME(32) == ORPHEUS_OK);
    CHECK(probe("overruns") > 0);
    orpheus_graph_teardown();
    puts("通过：20 块逐字节传递、一次性读取、欠载与溢出统计。");
    return 0;
}
