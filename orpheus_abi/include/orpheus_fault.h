#ifndef ORPHEUS_FAULT_H
#define ORPHEUS_FAULT_H
#include "orpheus_abi.h"
#include <string.h>
#ifdef _MSC_VER
#include <intrin.h>
typedef volatile long OrpheusFaultAtomic;
static inline uint32_t orpheus_fault_load(const OrpheusFaultAtomic* p) { return (uint32_t)_InterlockedCompareExchange((volatile long*)p,0,0); }
static inline void orpheus_fault_store(OrpheusFaultAtomic* p,uint32_t v) { _InterlockedExchange(p,(long)v); }
static inline bool orpheus_fault_claim(OrpheusFaultAtomic* p) { return _InterlockedCompareExchange(p,1,0)==0; }
static inline void orpheus_fault_add(OrpheusFaultAtomic* p,int32_t v) { _InterlockedExchangeAdd(p,(long)v); }
#else
typedef uint32_t OrpheusFaultAtomic;
static inline uint32_t orpheus_fault_load(const OrpheusFaultAtomic* p) { return __atomic_load_n(p,__ATOMIC_SEQ_CST); }
static inline void orpheus_fault_store(OrpheusFaultAtomic* p,uint32_t v) { __atomic_store_n(p,v,__ATOMIC_SEQ_CST); }
static inline bool orpheus_fault_claim(OrpheusFaultAtomic* p) { uint32_t expected=0; return __atomic_compare_exchange_n(p,&expected,1,false,__ATOMIC_SEQ_CST,__ATOMIC_SEQ_CST); }
static inline void orpheus_fault_add(OrpheusFaultAtomic* p,int32_t v) { __atomic_fetch_add(p,(uint32_t)v,__ATOMIC_SEQ_CST); }
#endif
#define ORPHEUS_FAULT_INITIALIZE (UINT32_C(1)<<29)
#define ORPHEUS_FAULT_PROCESS (UINT32_C(1)<<31)
#define ORPHEUS_FAULT_COMPONENT_MASK UINT32_C(0x0FFFFFFF)
#define ORPHEUS_FAULT_QUERY UINT32_C(0xFFFFFFFE)
#define ORPHEUS_FAULT_SUPPORTED 0x4F464C54
/* 记录单执行者写，查询只读原子字；重试有界，不使用锁或原子64位。 */
typedef struct { OrpheusFaultAtomic words[13]; } OrpheusFaultSlot;
typedef struct {
    uint32_t instance_index, flags, last_flags, code, count, generation;
    uint32_t frame_low, frame_high, epoch_low, epoch_high;
} OrpheusFaultRecord;
static inline void orpheus_fault_update(OrpheusFaultSlot* s,uint32_t set,uint32_t clear,int code,uint64_t frame,uint64_t epoch) {
    uint32_t seq=orpheus_fault_load(&s->words[0]);
    uint32_t previous=orpheus_fault_load(&s->words[1]);
    uint32_t flags=(previous&~clear)|set;
    if(!set && flags==previous) return;
    orpheus_fault_store(&s->words[0],seq+1);
    orpheus_fault_store(&s->words[1],flags);
    if(set) {
        uint32_t count=orpheus_fault_load(&s->words[4]);
        orpheus_fault_store(&s->words[2],set);
        orpheus_fault_store(&s->words[3],(uint32_t)code);
        orpheus_fault_store(&s->words[4],count==UINT32_MAX?count:count+1);
        orpheus_fault_store(&s->words[6],(uint32_t)frame);
        orpheus_fault_store(&s->words[7],(uint32_t)(frame>>32));
        orpheus_fault_store(&s->words[8],(uint32_t)epoch);
        orpheus_fault_store(&s->words[9],(uint32_t)(epoch>>32));
    }
    orpheus_fault_store(&s->words[5],orpheus_fault_load(&s->words[5])+1);
    orpheus_fault_store(&s->words[0],seq+2);
}
static inline void orpheus_fault_return_code(OrpheusFaultSlot* s,int code) {
    uint32_t seq=orpheus_fault_load(&s->words[0]);
    orpheus_fault_store(&s->words[0],seq+1);
    orpheus_fault_store(&s->words[3],(uint32_t)code);
    orpheus_fault_store(&s->words[5],orpheus_fault_load(&s->words[5])+1);
    orpheus_fault_store(&s->words[0],seq+2);
}
static inline int orpheus_fault_read(const OrpheusFaultSlot* s,uint32_t index,OrpheusFaultRecord* out) {
    unsigned attempt,i;uint32_t v[10];
    for(attempt=0;attempt<8;attempt++) {
        uint32_t seq=orpheus_fault_load(&s->words[0]);
        if(seq&1u) continue;
        for(i=0;i<9;i++) v[i]=orpheus_fault_load(&s->words[i+1]);
        if(seq!=orpheus_fault_load(&s->words[0])) continue;
        out->instance_index=index;memcpy(&out->flags,v,9*sizeof(uint32_t));return ORPHEUS_OK;
    }
    return ORPHEUS_ERR_PROCESSING;
}
/* 单槽清除邮箱：先占有再写入，执行者只消费 ready 状态。 */
static inline int orpheus_fault_request_clear(OrpheusFaultSlot* s,uint32_t generation,uint32_t mask) {
    if(!orpheus_fault_claim(&s->words[12])) return ORPHEUS_ERR_PROCESSING;
    orpheus_fault_store(&s->words[11],generation);
    orpheus_fault_store(&s->words[10],mask);
    orpheus_fault_store(&s->words[12],2);
    return ORPHEUS_OK;
}
/* ABI v7 前缀不变；查询成功后才访问扩展尾部，旧宿主拒绝保留分支号。 */
typedef struct {
    OrpheusContinuation base;
    int (*report)(void*,uint32_t,uint32_t,uint64_t,uint64_t);
} OrpheusFaultContinuation;
static inline int orpheus_report_fault(const OrpheusProcessContext* ctx,uint32_t set,uint32_t clear) {
    const OrpheusFaultContinuation* ext;
    if(!ctx || !ctx->continuation || !ctx->continuation->call ||
       ctx->continuation->call(ctx->continuation->user,ORPHEUS_FAULT_QUERY)!=ORPHEUS_FAULT_SUPPORTED)
        return ORPHEUS_ERR_INVALID_ARG;
    ext=(const OrpheusFaultContinuation*)ctx->continuation;
    return ext->report ? ext->report(ext->base.user,set,clear,ctx->frame_index,ctx->epoch) : ORPHEUS_ERR_INVALID_ARG;
}
#endif
