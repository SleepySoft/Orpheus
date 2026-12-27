/* 具名回调按值保存请求，来源任务返回成功后，宿主再串行交付。 */
#include "orpheus_model.h"
#define CHECK(expr) do { if (!(expr)) return __LINE__; } while (0)

static OrpheusRequest_B pending_b;
static OrpheusRequest_C pending_c;

static int on_release_B(void *user, OrpheusRequest_B request) {
    (void)user;
    pending_b = request;
    return 0;
}

static int on_release_C(void *user, OrpheusRequest_C request) {
    (void)user;
    pending_c = request;
    return 0;
}

int main(void) {
    OrpheusModelCallbacks callbacks = {0};
    callbacks.on_release_B = on_release_B;
    callbacks.on_release_C = on_release_C;
    CHECK(!orpheus_model_init());
    CHECK(!orpheus_model_set_callbacks(&callbacks));

    for (unsigned i = 1; i <= 8; ++i) {
        CHECK(!orpheus_model_trigger_A(i));
        CHECK(orpheus_model_published_release_B() == (i % 2 == 0));
        CHECK(pending_b.sequence == (i % 2 ? 0 : i / 2));
        if (pending_b.sequence) {
            CHECK(!orpheus_model_run_B(pending_b));
            CHECK(orpheus_model_published_release_C() == (i == 8));
            pending_b.sequence = 0;
        }
        CHECK(pending_c.sequence == (i == 8));
        if (pending_c.sequence) {
            CHECK(!orpheus_model_run_C(pending_c));
            pending_c.sequence = 0;
        }
    }
    orpheus_model_teardown();
    return 0;
}
