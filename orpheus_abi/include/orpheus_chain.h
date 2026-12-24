#ifndef ORPHEUS_CHAIN_H
#define ORPHEUS_CHAIN_H

#include "orpheus_abi.h"
#include "orpheus_fault.h"

typedef struct {
    uint64_t counter;
    uint32_t frame_count;
    uint32_t timeline_flags;
    uint64_t epoch;
    const void* trigger;
    bool task_mode;
    const OrpheusDelivery* delivery;
    uint32_t input_port;
} OrpheusChainRun;

typedef struct OrpheusChainNode OrpheusChainNode;
typedef struct {
    OrpheusChainNode* target;
    uint32_t every;
    uint32_t phase;
    uint64_t calls;
    uint32_t output_port;
    uint32_t input_port;
} OrpheusChainLink;

struct OrpheusChainNode {
    void* user;
    OrpheusFaultSlot* fault;
    int propagated_error;
    int suppressed_error;
    bool reported;
    bool fault_reporting;
    bool succeeded;
    uint64_t last_counter;
    uint64_t fault_frame, fault_epoch;
    int (*invoke)(OrpheusChainNode*, const OrpheusChainRun*);
    int (*publish)(OrpheusChainNode*, const OrpheusChainRun*);
    OrpheusChainLink* children;
    uint32_t child_count;
    uint32_t period;
    uint32_t phase;
    uint64_t calls;
    int (*publish_outlet)(OrpheusChainNode*, const OrpheusChainRun*,
                          uint32_t, const OrpheusDelivery*);
};

typedef struct {
    OrpheusChainNode* node;
    const OrpheusChainRun* run;
} OrpheusChainCall;

static inline bool orpheus_chain_due(const OrpheusChainNode* node,
                                     const OrpheusChainRun* run) {
    return node->period > 0 && run->counter % node->period == node->phase;
}

static inline int orpheus_chain_enter(OrpheusChainNode* node, const OrpheusChainRun* run) {
    int result;
    node->calls++;
    node->succeeded=false; node->last_counter=run->counter;
    if(node->fault) {
        if(orpheus_fault_load(&node->fault->words[12])==2) {
            uint32_t mask=orpheus_fault_load(&node->fault->words[10]);
            if(orpheus_fault_load(&node->fault->words[11])==orpheus_fault_load(&node->fault->words[5]))
                orpheus_fault_update(node->fault,0,mask,0,0,0);
            orpheus_fault_store(&node->fault->words[12],0);
        }
    }
    node->propagated_error=0; node->suppressed_error=0; node->reported=false;
    node->fault_frame=0; node->fault_epoch=run->epoch;
    result=node->invoke(node, run);
#ifdef ORPHEUS_CHAIN_ON_RESULT
    const int raw_result=result;
#endif
    if(result && node->reported && node->fault && result!=node->propagated_error)
        orpheus_fault_return_code(node->fault,result);
    if(result!=ORPHEUS_OK && node->fault && !node->reported && result!=node->propagated_error
       && result!=node->suppressed_error)
        orpheus_fault_update(node->fault,ORPHEUS_FAULT_PROCESS,0,result,node->fault_frame,node->fault_epoch);
    if((!result || (result==node->suppressed_error && !node->reported))
       && node->fault && orpheus_fault_load(&node->fault->words[1])) {
        int recorded=(int32_t)orpheus_fault_load(&node->fault->words[3]);
        result=recorded ? recorded : ORPHEUS_ERR_PROCESSING;
    }
    node->succeeded=result==ORPHEUS_OK;
#ifdef ORPHEUS_CHAIN_ON_RESULT
    /* 仅宿主内部的静态观察点，不改 ABI、返回码或生成图。 */
    ORPHEUS_CHAIN_ON_RESULT(node->user,raw_result,result);
#endif
    return result;
}

/* 发布缓冲必须先于下游调用，不能等整条递归链返回后再提交。 */
static inline int orpheus_chain_continue(void* user, uint32_t branch) {
    OrpheusChainCall* call = (OrpheusChainCall*)user;
    OrpheusChainNode* node = call->node;
    uint32_t i;
    int result, first_error=ORPHEUS_OK;
    if (branch == ORPHEUS_FAULT_QUERY) return node->fault_reporting ? ORPHEUS_FAULT_SUPPORTED : ORPHEUS_ERR_INVALID_ARG;
    if (node->fault && orpheus_fault_load(&node->fault->words[1])) {
        node->suppressed_error=ORPHEUS_ERR_PROCESSING;
        return node->suppressed_error;
    }
    if (branch != UINT32_MAX && branch >= node->child_count)
        return ORPHEUS_ERR_INVALID_ARG;
    result = node->publish ? node->publish(node, call->run) : ORPHEUS_OK;
    if (result != ORPHEUS_OK) return result;
    for (i = 0; i < node->child_count; ++i) {
        if (branch != UINT32_MAX && branch != i) continue;
        OrpheusChainLink* link = &node->children[i];
        if (link->calls++ % link->every != link->phase) continue;
        result = orpheus_chain_enter(link->target, call->run);
        if (result != ORPHEUS_OK) {
            if(!first_error) first_error=result;
            node->propagated_error=first_error;
            if(!node->fault) return result;
        }
    }
    return first_error;
}

static inline int orpheus_chain_emit(void* user, uint32_t output_port,
                                     const OrpheusDelivery* delivery) {
    OrpheusChainCall* call = (OrpheusChainCall*)user;
    OrpheusChainNode* node = call->node;
    uint32_t i;
    int result, first_error=ORPHEUS_OK;
    if (node->fault && orpheus_fault_load(&node->fault->words[1])) {
        node->suppressed_error=ORPHEUS_ERR_PROCESSING;
        return node->suppressed_error;
    }
    if (node->publish_outlet) {
        result = node->publish_outlet(node, call->run, output_port, delivery);
        if(result!=ORPHEUS_OK) return result;
    }
    for (i = 0; i < node->child_count; ++i) {
        OrpheusChainLink* link = &node->children[i];
        OrpheusChainRun child_run;
        if (link->output_port != output_port) continue;
        child_run = *call->run;
        child_run.delivery = delivery;
        child_run.input_port = link->input_port;
        result = orpheus_chain_enter(link->target, &child_run);
        if (result != ORPHEUS_OK) {
            if(!first_error) first_error=result;
            node->propagated_error=first_error;
            if(!node->fault) return result;
        }
    }
    return first_error;
}

static inline int orpheus_chain_report_fault(void* user,uint32_t set,uint32_t clear,uint64_t frame,uint64_t epoch) {
    OrpheusChainNode* node=((OrpheusChainCall*)user)->node;
    if(!node->fault) return ORPHEUS_ERR_INVALID_ARG;
    if(set & ~ORPHEUS_FAULT_COMPONENT_MASK) return ORPHEUS_ERR_INVALID_ARG;
    orpheus_fault_update(node->fault,set,clear,0,frame,epoch);
    /* reported 表示本次新发报告；查询式空报告不能把旧锁存当成新故障。 */
    if(set) node->reported=true;
    return ORPHEUS_OK;
}
#endif
