#include "orpheus_fault.h"
#include <atomic>
#include <thread>
#include <cstdio>

/* 一个实时写者与外部查询并发，所有字段须来自同一完整更新。 */
int main() {
    OrpheusFaultSlot slot{};
    std::atomic<bool> done(false);
    std::thread writer([&]() {
        for(uint32_t i=1;i<=50000;i++)
            orpheus_fault_update(&slot,1,0,-5,i,(uint64_t)i+100);
        done.store(true);
    });
    int failure=0;
    do {
        OrpheusFaultRecord r{};
        if(orpheus_fault_read(&slot,7,&r)!=ORPHEUS_OK || !r.count) continue;
        if(r.instance_index!=7 || r.flags!=1 || r.count!=r.frame_low || r.epoch_low!=r.frame_low+100 || r.code!=(uint32_t)-5)
            failure=1;
    } while(!done.load());
    writer.join();
    OrpheusFaultRecord r{};
    if(orpheus_fault_read(&slot,7,&r) || r.count!=50000) failure=1;
    if(orpheus_fault_request_clear(&slot,r.generation,UINT32_MAX)) failure=1;
    if(orpheus_fault_request_clear(&slot,r.generation,1)==ORPHEUS_OK) failure=1;
    /* 旧宿主仅有ABI v7 continuation，探测必须安全失败，不读取扩展尾部。 */
    OrpheusContinuation legacy{};
    legacy.call=[](void*,uint32_t)->int { return ORPHEUS_ERR_INVALID_ARG; };
    OrpheusProcessContext ctx{};ctx.continuation=&legacy;
    if(orpheus_report_fault(&ctx,1,0)!=ORPHEUS_ERR_INVALID_ARG) failure=1;
    if(failure) std::fprintf(stderr,"故障快照/兼容协议断言失败\n");
    return failure;
}
