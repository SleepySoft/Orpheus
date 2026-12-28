#pragma once
#include "orpheus_resource.h"
#include "orpheus_export_ids.h"
#include "orpheus_tune_ids.h"
#include "orpheus_probe_ids.h"
#include "orpheus_memory_ids.h"
#ifdef __cplusplus
extern "C" {
#endif
/* 产品资源接口。只在初始化后的串行安全点调用，偏移与长度均为字节。
 * TUNE 与算法共享内存，写入立即可见。多段操作期间须保持相关任务停稳。 */
const char* orpheus_resource_fingerprint(void);
const OrpheusResource* orpheus_resources(size_t* count);
int orpheus_probe_read(uint32_t id, uint64_t sequence, OrpheusProbeBlock* info, void* data, size_t capacity);
int orpheus_resource_info(uint32_t id, uint32_t* bytes, uint64_t* publications);
int orpheus_resource_read(uint32_t id, uint32_t offset, uint32_t size, void* data);
int orpheus_resource_write(uint32_t id, uint32_t offset, uint32_t size, const void* data);
#ifdef __cplusplus
}
#endif
