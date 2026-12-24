#include "orpheus_bridge_endpoint.h"
#include <string.h>
#define CHECK(x) do { if (!(x)) return __LINE__; } while (0)
static int get_status(void* context, OrpheusBridgeHostAudioStatus* out) {
    *out = *(OrpheusBridgeHostAudioStatus*)context;
    return ORPHEUS_OK;
}
int main(void) {
    OrpheusBridgeHostAudioStatus value = {1, 0, 12, 48, 2, 3}, actual;
    OrpheusBridgeBackend backend = {0};
    OrpheusBridgeEndpoint endpoint;
    OrpheusMessageHeader req, rsp;
    uint8_t response[128];
    size_t len = 0;
    req.route_id = ORPHEUS_BRIDGE_ROUTE_HOST_AUDIO;
    req.bits = ORPHEUS_MSG_MAKE(ORPHEUS_MSG_CALL, 0, 42, 0);
    backend.context = &value;
    /* Old/file/deployment endpoints do not advertise the optional route. */
    orpheus_bridge_endpoint_init(&endpoint, &backend, NULL, NULL);
    CHECK(!(endpoint.hello.capabilities & ORPHEUS_BRIDGE_CAP_HOST_AUDIO));
    CHECK(orpheus_bridge_endpoint_process(&endpoint, (const uint8_t*)&req, sizeof(req),
                                           response, sizeof(response), &len) == ORPHEUS_OK);
    memcpy(&rsp, response, sizeof(rsp));
    CHECK(ORPHEUS_MSG_FLAGS(&rsp) & ORPHEUS_MSG_FLAG_ERROR);
    orpheus_bridge_endpoint_destroy(&endpoint);
    backend.host_audio_status = get_status;
    orpheus_bridge_endpoint_init(&endpoint, &backend, NULL, NULL);
    CHECK(endpoint.hello.capabilities & ORPHEUS_BRIDGE_CAP_HOST_AUDIO);
    CHECK(orpheus_bridge_endpoint_process(&endpoint, (const uint8_t*)&req, sizeof(req),
                                           response, sizeof(response), &len) == ORPHEUS_OK);
    CHECK(len == sizeof(rsp) + sizeof(actual));
    memcpy(&rsp, response, sizeof(rsp));
    CHECK(ORPHEUS_MSG_FLAGS(&rsp) == 0 && ORPHEUS_MSG_CALL_ID(&rsp) == 42);
    memcpy(&actual, response + sizeof(rsp), sizeof(actual));
    CHECK(memcmp(&actual, &value, sizeof(actual)) == 0);
    /* Explicit no-ring state is different from zero occupancy. */
    memset(&value, 0, sizeof(value));
    CHECK(orpheus_bridge_endpoint_process(&endpoint, (const uint8_t*)&req, sizeof(req),
                                           response, sizeof(response), &len) == ORPHEUS_OK);
    memcpy(&actual, response + sizeof(rsp), sizeof(actual));
    CHECK(memcmp(&actual, &value, sizeof(actual)) == 0);
    orpheus_bridge_endpoint_destroy(&endpoint);
    return 0;
}
