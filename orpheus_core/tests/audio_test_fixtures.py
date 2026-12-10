"""音频真实交付测试的通用数据源与f32舍入辅助。"""
import struct

SOURCE = r'''
#include "component_state.h"
#include "component_api.h"
int orpheus_test_reduce_source_algorithm(orpheus_test_reduce_source_State* s,
    orpheus_test_reduce_source_IO* io,const OrpheusProcessContext* ctx) {
    for(unsigned repeat=0;repeat<2;repeat++) {
        int32_t call=s->calls++;
        for(uint32_t f=0;f<ctx->frame_count;f++) for(int32_t c=0;c<s->channels;c++)
            io->out.samples[f*s->channels+c]=((int)((f*17+c*31)%103)-51)*.03125f+call*.125f;
        int rc=orpheus_test_reduce_source_emit_out(ctx,&io->out);
        if(rc) return rc;
    }
    return ORPHEUS_OK;
}
'''

def f32(value):
    return struct.unpack("<f",struct.pack("<f",value))[0]
