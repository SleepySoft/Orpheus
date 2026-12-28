#ifndef ORPHEUS_BRIDGE_ENDPOINT_H
#define ORPHEUS_BRIDGE_ENDPOINT_H

#include "orpheus_abi.h"
#include "orpheus_fault.h"
#include "orpheus_bridge_bulk.h"

#ifdef __cplusplus
extern "C" {
#endif

#define ORPHEUS_BRIDGE_PROTOCOL_VERSION 1u
#define ORPHEUS_BRIDGE_ROUTE_RESOURCES 0xFFFF000Bu
#define ORPHEUS_BRIDGE_CAP_RESOURCES (1u << 13)
#define ORPHEUS_BRIDGE_SYSTEM_PREFIX 0xFFFF0000u
#define ORPHEUS_BRIDGE_ROUTE_HELLO    (ORPHEUS_BRIDGE_SYSTEM_PREFIX | 0x0001u)
#define ORPHEUS_BRIDGE_ROUTE_IDENTITY (ORPHEUS_BRIDGE_SYSTEM_PREFIX | 0x0002u)
#define ORPHEUS_BRIDGE_ROUTE_STOP     (ORPHEUS_BRIDGE_SYSTEM_PREFIX | 0x0003u)
#define ORPHEUS_BRIDGE_ROUTE_STATS    (ORPHEUS_BRIDGE_SYSTEM_PREFIX | 0x0004u)
#define ORPHEUS_BRIDGE_ROUTE_FAULTS (ORPHEUS_BRIDGE_SYSTEM_PREFIX | 0x0006u)
#define ORPHEUS_BRIDGE_ROUTE_EXECUTION (ORPHEUS_BRIDGE_SYSTEM_PREFIX | 0x0008u)
#define ORPHEUS_BRIDGE_ROUTE_HOST_AUDIO (ORPHEUS_BRIDGE_SYSTEM_PREFIX | 0x0009u)
#define ORPHEUS_BRIDGE_ROUTE_TUNING_HOT_APPLY (ORPHEUS_BRIDGE_SYSTEM_PREFIX | 0x000au)
#define ORPHEUS_BRIDGE_ROUTE_FAULT_NAMES (ORPHEUS_BRIDGE_SYSTEM_PREFIX | 0x0007u)
#define ORPHEUS_BRIDGE_FAULT_SPARSE (1u << 31)
#define ORPHEUS_BRIDGE_CAP_FAULTS (1u << 8)
#define ORPHEUS_BRIDGE_CAP_QUIESCE (1u << 9)
#define ORPHEUS_BRIDGE_CAP_HOST_AUDIO (1u << 10)
#define ORPHEUS_BRIDGE_CAP_TUNING_HOT_APPLY (1u << 11)
#define ORPHEUS_BRIDGE_CAP_TUNING_HOT_BULK  (1u << 12) /* same route, mixed numeric group support */
#define ORPHEUS_BRIDGE_ROUTE_MAP      (ORPHEUS_BRIDGE_SYSTEM_PREFIX | 0x0005u)

#define ORPHEUS_BRIDGE_CAP_HALF_DUPLEX      (1u << 0)
#define ORPHEUS_BRIDGE_CAP_FULL_DUPLEX      (1u << 1)
#define ORPHEUS_BRIDGE_CAP_UNSOLICITED      (1u << 2)
#define ORPHEUS_BRIDGE_CAP_PIPELINED_CALLS  (1u << 3)
#define ORPHEUS_BRIDGE_CAP_FLOW_CONTROL     (1u << 4)
#define ORPHEUS_BRIDGE_CAP_MAP              (1u << 5)
#define ORPHEUS_BRIDGE_CAP_STOP             (1u << 6)
#define ORPHEUS_BRIDGE_CAP_BULK_FRAGMENT    (1u << 7)

#define ORPHEUS_BRIDGE_KIND_DYNAMIC_RUNTIME 1u
#define ORPHEUS_BRIDGE_KIND_GENERATED_APP   2u
#define ORPHEUS_BRIDGE_KIND_GENERATED_DSP   3u

#define ORPHEUS_BRIDGE_IDENTITY_FLAG_FAULTED (1u << 1)
#define ORPHEUS_BRIDGE_IDENTITY_FLAG_WRITABLE (1u << 0)
#define ORPHEUS_BRIDGE_MAX_MESSAGE (8u + 1023u * 4u)

typedef struct {
    uint32_t protocol_version;
    uint32_t abi_version;
    uint32_t capabilities;
    uint32_t max_message;
    uint32_t endpoint_kind;
    uint32_t reserved;
} OrpheusBridgeHello;

typedef struct {
    uint64_t graph_hash;
    uint64_t plan_hash;
    uint64_t id_map_hash;
    uint32_t sample_rate;
    uint32_t block_size;
    uint32_t id_count;
    uint32_t flags;
} OrpheusBridgeIdentity;

typedef struct {
    uint64_t calls;
    uint64_t errors;
    uint64_t notifications;
    uint64_t dropped;
} OrpheusBridgeStats;

typedef struct {
    uint32_t start;
    uint32_t limit;
} OrpheusBridgeMapRequest;

typedef struct {
    uint32_t start;
    uint32_t total;
    uint32_t count;
    uint32_t reserved;
} OrpheusBridgeMapPage;

typedef struct {
    uint32_t id;
    uint32_t kind;
    uint32_t form;
    uint32_t type;
    uint32_t count;
    uint32_t byte_size;
    uint32_t module_id;
    uint32_t slot;
} OrpheusBridgeMapEntry;

typedef int (*OrpheusBridgeDispatchFn)(
    void* context,
    const uint8_t* request,
    size_t request_len,
    uint8_t* response,
    size_t response_cap,
    size_t* response_len);

typedef size_t (*OrpheusBridgeMapCountFn)(void* context);
typedef int (*OrpheusBridgeMapGetFn)(
    void* context, size_t index, OrpheusBridgeMapEntry* entry);
typedef void (*OrpheusBridgeStopFn)(void* context);
/* Optional PC host diagnostics, not part of the graph ID map.
 * All fields uint32 on wire; level is a recent capture/playback ring sample.
 * bridge=0 explicitly indicates no independent ring. */
typedef struct {
    uint32_t bridge;
    uint32_t primed;
    uint32_t level;
    uint32_t capacity;
    uint32_t underruns;
    uint32_t overruns;
} OrpheusBridgeHostAudioStatus;
typedef int (*OrpheusBridgeHostAudioStatusFn)(void* context, OrpheusBridgeHostAudioStatus* status);
/* Optional local host capability. A bounded UTF8 package path, not a model
 * Data ID or portable serial interface. 0 applied, 1 rejected with no writes,
 * 2 verified scalar target rollback, 3 fault/unknown and mute requested. */
typedef struct { uint32_t status, written, verified; } OrpheusBridgeHotTuningResult;
typedef int (*OrpheusBridgeHotTuningFn)(void* context,const uint8_t* path,size_t path_len,OrpheusBridgeHotTuningResult* result);

typedef struct {
    void* context;
    OrpheusBridgeDispatchFn dispatch;
    OrpheusBridgeMapCountFn map_count;
    OrpheusBridgeMapGetFn map_get;
    OrpheusBridgeStopFn request_stop;
    OrpheusBridgeBulkTargetFn bulk_target;
    OrpheusBridgeClockFn now_ms;
    uint32_t (*execution_state)(void*);
    const char* (*fault_name)(void*,size_t);
    size_t (*fault_count)(void*);
    int (*fault_get)(void*,size_t,OrpheusFaultRecord*);
    int (*fault_clear)(void*,size_t,uint32_t,uint32_t);
    void (*request_quiesce)(void*);
    OrpheusBridgeHostAudioStatusFn host_audio_status;
    OrpheusBridgeHotTuningFn tuning_hot_apply;
    /* 资源 v2 仅在执行结束或暂停边界开放，拒绝远程原始内存访问。 */
    const char* resource_fingerprint;
    int (*resource)(void*, uint32_t, uint32_t, uint32_t, int, void*);
} OrpheusBridgeBackend;

typedef struct {
    OrpheusBridgeBackend backend;
    OrpheusBridgeHello hello;
    OrpheusBridgeIdentity identity;
    OrpheusBridgeStats stats;
    bool stop_requested;
    OrpheusBridgeBulkState* bulk;
} OrpheusBridgeEndpoint;

void orpheus_bridge_endpoint_init(
    OrpheusBridgeEndpoint* endpoint,
    const OrpheusBridgeBackend* backend,
    const OrpheusBridgeHello* hello,
    const OrpheusBridgeIdentity* identity);

int orpheus_bridge_endpoint_process(
    OrpheusBridgeEndpoint* endpoint,
    const uint8_t* request,
    size_t request_len,
    uint8_t* response,
    size_t response_cap,
    size_t* response_len);

bool orpheus_bridge_endpoint_should_stop(const OrpheusBridgeEndpoint* endpoint);
void orpheus_bridge_endpoint_destroy(OrpheusBridgeEndpoint* endpoint);

#ifdef __cplusplus
}
#endif

#endif /* ORPHEUS_BRIDGE_ENDPOINT_H */
