#include "graph_shim.h"
#include "orpheus_graph.h"
#include "orpheus_control.h"
#include "orpheus_audio_output.h"
#include <string.h>
static int type_of(int dtype) {
    switch(dtype) { case 1:return ORPHEUS_VALUE_FLOAT; case 2:return ORPHEUS_VALUE_INT; case 7:return ORPHEUS_VALUE_BOOL; default:return -1; }
}
int app_graph_open(void) { return orpheus_generated_init(48000,128); }
void app_graph_close(void) { orpheus_generated_teardown(); }
int app_graph_tick(const float* in,float* out) {
    OrpheusBuffer* ib=orpheus_host_device_in_buffer();
    OrpheusBuffer* ob=orpheus_host_device_out_buffer();
    memset(out,0,256*sizeof(float));
    if(!ib || !ob || !ib->data || ib->format!=ORPHEUS_FORMAT_F32 || ib->channels!=2 || ib->frame_capacity<128 || !ib->interleaved) return -1;
    memcpy(ib->data,in,256*sizeof(float)); ib->frame_count=128;
    orpheus_host_device_out_invalidate();
    int rc=orpheus_generated_process(128);
    if(rc || !orpheus_host_device_out_valid() || ob->format!=ORPHEUS_FORMAT_F32 || ob->frame_count!=128 || ob->channels!=2 || !ob->interleaved) return -1;
    orpheus_copy_audio_output(out,128,2,ob); return 0;
}
int app_graph_validate(uint32_t id,int dtype,size_t count,int bulk,int conditional) {
    int t=type_of(dtype); if(t<0) return -1;
    return orpheus_control_validate_tuning_id(id,(uint32_t)t,count,bulk,conditional);
}
int app_graph_validate_hot_set(const uint32_t* ids,size_t count) { return orpheus_control_validate_hot_tuning_set(ids,count); }
int app_graph_validate_hot_values(uint32_t id,const void* values,size_t count) { return orpheus_control_validate_hot_tuning_values(id,values,count); }
int app_graph_prepare_hot_bulk(uint32_t id,int dtype,size_t count,AppGraphHotBulkTarget* out) {
    if(!out||!count||count>65536u/4u||app_graph_validate(id,dtype,count,1,0))return -1;
    OrpheusBridgeBulkTarget binding={0};
    if(orpheus_control_bridge_target(id,&binding)||!binding.writable||
       binding.count!=count||binding.type!=(uint32_t)type_of(dtype)||!binding.active||!binding.pending)return -1;
    out->active=(uint8_t*)binding.active;out->shadow=(uint8_t*)binding.shadow;
    out->pending=(uint32_t*)binding.pending;out->bytes=count*4u;
    return 0;
}
int app_graph_write(uint32_t id,int dtype,size_t count,int bulk,const void* raw) {
    if(bulk) return orpheus_control_write_bulk_id(id,raw,count);
    OrpheusValue v={0}; v.type=(OrpheusValueType)type_of(dtype);
    switch(dtype) {
      case 1: memcpy(&v.value.f32,raw,4); break;
      case 2: memcpy(&v.value.i32,raw,4); break;
      case 7: v.value.b=*(const uint8_t*)raw!=0; break;
      default:return -1;
    }
    return orpheus_control_set_value_id(id,v);
}
int app_graph_read(uint32_t id,int dtype,size_t count,int bulk,void* raw) {
    if(bulk) return orpheus_control_get_bulk_id(id,raw,count);
    OrpheusValue v={0};
    if(orpheus_control_get_value_id(id,&v) || v.type!=type_of(dtype)) return -1;
    switch(dtype) {
      case 1: memcpy(raw,&v.value.f32,4); break;
      case 2: memcpy(raw,&v.value.i32,4); break;
      case 7: *(uint8_t*)raw=v.value.b?1:0; break;
      default:return -1;
    }
    return 0;
}
void app_graph_commit(void) { orpheus_control_commit_bulk(); }
