#pragma once
#include <stddef.h>
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
int app_graph_open(void);
void app_graph_close(void);
int app_graph_tick(const float* in, float* out);
int app_graph_validate(uint32_t id, int dtype, size_t count, int bulk, int conditional);
int app_graph_validate_hot_set(const uint32_t* ids,size_t count);
int app_graph_validate_hot_values(uint32_t id,const void* values,size_t count);
typedef struct {
    uint8_t* active;
    uint8_t* shadow;
    uint32_t* pending;
    size_t bytes;
} AppGraphHotBulkTarget;
// Trusted in-process host prebinding. The complete set must pass disjoint admission before enqueue.
int app_graph_prepare_hot_bulk(uint32_t id,int dtype,size_t count,AppGraphHotBulkTarget* out);
int app_graph_write(uint32_t id, int dtype, size_t count, int bulk, const void* raw);
int app_graph_read(uint32_t id, int dtype, size_t count, int bulk, void* raw);
void app_graph_commit(void);
#ifdef __cplusplus
}
#endif
