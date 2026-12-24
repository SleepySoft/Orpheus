#ifndef ORPHEUS_PROCESS_GATE_H
#define ORPHEUS_PROCESS_GATE_H
#include "orpheus_fault.h"
/* 终止处理入口后等所有已进入的调用完成，通信端点继续提供最终快照。 */
typedef struct { OrpheusFaultAtomic requested, active; } OrpheusProcessGate;
static inline bool orpheus_process_enter(OrpheusProcessGate* gate) {
    orpheus_fault_add(&gate->active,1);
    if (!orpheus_fault_load(&gate->requested)) return true;
    orpheus_fault_add(&gate->active,-1);
    return false;
}
static inline void orpheus_process_leave(OrpheusProcessGate* gate) { orpheus_fault_add(&gate->active,-1); }
static inline void orpheus_process_quiesce(OrpheusProcessGate* gate) { orpheus_fault_store(&gate->requested,1); }
static inline bool orpheus_process_quiesced(const OrpheusProcessGate* gate) {
    return orpheus_fault_load(&gate->requested) && !orpheus_fault_load(&gate->active);
}
#endif
