/* 独立模型的串行调度示例。通知期间只记下请求，返回主循环后再交付。 */
#include "orpheus_model.h"
#include <string.h>
#define CHECK(expr) do { if (!(expr)) return __LINE__; } while (0)

static uint64_t pending_b, pending_c;
static int notify(void *user, const char *port, const char *task, uint64_t sequence) {
    (void)user;
    (void)task;
    if (!strcmp(port, "release_B")) pending_b = sequence;
    else if (!strcmp(port, "release_C")) pending_c = sequence;
    else return -1;
    return 0;
}

int main(void) {
    CHECK(!orpheus_model_init());
    orpheus_graph_set_release_handler(notify, 0);
    CHECK(orpheus_model_trigger_B(1));
    CHECK(orpheus_model_trigger_C(1));
    for (unsigned i = 1; i <= 8; ++i) {
        CHECK(!orpheus_model_trigger_A(i));
        CHECK(orpheus_model_published_release_B() == (i % 2 == 0));
        CHECK(pending_b == (i % 2 ? 0 : i / 2));
        if (pending_b) {
            CHECK(!orpheus_model_trigger_B(pending_b));
            CHECK(orpheus_model_trigger_B(pending_b + 1));
            CHECK(orpheus_model_published_release_C() == (i == 8));
            pending_b = 0;
        }
        CHECK(pending_c == (i == 8));
        if (pending_c) {
            CHECK(!orpheus_model_trigger_C(pending_c));
            pending_c = 0;
        }
    }
    orpheus_model_teardown();
    return 0;
}
