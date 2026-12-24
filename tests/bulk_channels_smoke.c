#include "orpheus_abi.h"
#include "orpheus/builtin/bulk_interleave/generated/component_state.h"
#include "orpheus/builtin/bulk_deinterleave/generated/component_state.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CHECK(x) do {if (!(x)) {fprintf(stderr,"%d: %s\n",__LINE__,#x);return 1;}} while (0)
const OrpheusComponentInterface* native_bulk_join(void);
const OrpheusComponentInterface* native_bulk_split(void);
static int wide(unsigned channels) {
    const OrpheusComponentInterface* apis[]={native_bulk_join(),native_bulk_split()};
    const char* ids[]={"channels","elements"};
    OrpheusValue values[]={{.type=ORPHEUS_VALUE_INT,.value.i32=channels},{.type=ORPHEUS_VALUE_INT,.value.i32=5}};
    OrpheusConfig config={.sample_rate=48000,.block_size=32,.param_ids=ids,.param_values=values,.param_count=2};
    void* states[2]={NULL,NULL};
    orpheus_builtin_bulk_interleave_State join_state={0};
    orpheus_builtin_bulk_deinterleave_State split_state={0};
    void* blocks[]={&join_state,&split_state};
    for(unsigned p=0;p<2;++p) {
        config.state_block=blocks[p];
        CHECK(apis[p]->create(states+p,&config)==ORPHEUS_OK);
        CHECK(apis[p]->prepare(states[p],&config)==ORPHEUS_OK);
        CHECK(apis[p]->get_descriptor()->params[0].max_i32==128);
    }
    uint32_t bus[128*5],packed[128*5],mono[128][5];
    const uint32_t bits[]={0,0x80000000u,0x7f800000u,0xff800000u,0x7fc12345u,0x7f812345u,1,0x3f99999au};
    for(unsigned i=0;i<channels*5;++i) bus[i]=bits[i%8]^(i<<8);
    OrpheusBuffer input={.data=bus,.channels=channels,.frame_count=5,.frame_capacity=5,.format=ORPHEUS_FORMAT_F32,.interleaved=true};
    OrpheusBuffer output={.data=packed,.channels=channels,.frame_capacity=5,.format=ORPHEUS_FORMAT_F32,.interleaved=true};
    OrpheusBuffer branches[128];OrpheusBuffer* outputs[128];const OrpheusBuffer* inputs[129]={0}; /* final slot: pure tick */
    for(unsigned c=0;c<channels;++c) {
        branches[c]=(OrpheusBuffer){.data=mono[c],.channels=1,.frame_capacity=5,.format=ORPHEUS_FORMAT_F32,.interleaved=true};
        outputs[c]=branches+c;inputs[c]=branches+channels-1-c;
    }
    const OrpheusBuffer* in[]={&input,NULL};OrpheusBuffer* out[]={&output};
    OrpheusProcessContext context={.inputs=in,.outputs=outputs,.input_count=2,.output_count=channels,.frame_count=32};
    CHECK(apis[1]->process(states[1],&context)==ORPHEUS_OK);
    for(unsigned c=0;c<channels;++c) for(unsigned i=0;i<5;++i) CHECK(mono[c][i]==bus[i*channels+c]);
    context.inputs=inputs;context.input_count=channels+1;context.outputs=out;context.output_count=1;
    CHECK(apis[0]->process(states[0],&context)==ORPHEUS_OK && output.frame_count==5);
    for(unsigned c=0;c<channels;++c) for(unsigned i=0;i<5;++i) CHECK(packed[i*channels+c]==bus[i*channels+channels-1-c]);
    values[0].value.i32=129;
    for(unsigned p=0;p<2;++p) {
        CHECK(apis[p]->prepare(states[p],&config)==ORPHEUS_ERR_INVALID_ARG);
        OrpheusValue got;CHECK(apis[p]->get_parameter(states[p],"channels",&got)==ORPHEUS_OK && got.value.i32==(int32_t)channels);
        CHECK(apis[p]->destroy(states[p])==ORPHEUS_OK);
    }
    return 0;
}
int main(void) {
    const OrpheusComponentInterface* join=native_bulk_join();const OrpheusComponentInterface* split=native_bulk_split();
    const char* ids[]={"channels","elements"};
    OrpheusValue values[]={{.type=ORPHEUS_VALUE_INT,.value.i32=3},{.type=ORPHEUS_VALUE_INT,.value.i32=5}};
    OrpheusConfig config={.sample_rate=48000,.block_size=128,.param_ids=ids,.param_values=values,.param_count=2};
    void* states[2]={NULL,NULL};const OrpheusComponentInterface* apis[]={join,split};
    orpheus_builtin_bulk_interleave_State join_state={0};
    orpheus_builtin_bulk_deinterleave_State split_state={0};
    void* blocks[]={&join_state,&split_state};
    for(unsigned i=0;i<2;++i) {
        config.state_block=blocks[i];
        CHECK(apis[i]->create(states+i,&config)==ORPHEUS_OK);
        CHECK(apis[i]->prepare(states[i],&config)==ORPHEUS_OK);
    }
    uint32_t bus[15],packed[15],mono[3][5],want[15];
    const uint32_t bits[]={0,0x80000000u,0x7f800000u,0xff800000u,0x7fc12345u,0x7f812345u,1,0x3f99999au};
    for(unsigned i=0;i<15;++i) bus[i]=bits[i%8];
    OrpheusBuffer in={.data=bus,.channels=3,.frame_count=5,.frame_capacity=5,.format=ORPHEUS_FORMAT_F32,.interleaved=true};
    OrpheusBuffer out={.data=packed,.channels=3,.frame_capacity=5,.format=ORPHEUS_FORMAT_F32,.interleaved=true};
    OrpheusBuffer m[3];
    for(unsigned i=0;i<3;++i) m[i]=(OrpheusBuffer){.data=mono[i],.channels=1,.frame_capacity=5,.format=ORPHEUS_FORMAT_F32,.interleaved=true};
    const OrpheusBuffer* ins[]={&in,NULL};OrpheusBuffer* outs[]={m,m+1,m+2};
    OrpheusProcessContext context={.inputs=ins,.outputs=outs,.input_count=2,.output_count=3,.frame_count=128};
    /* The tick slot is part of the signature, but must never carry PCM. */
    context.input_count=1;
    CHECK(split->process(states[1],&context)==ORPHEUS_ERR_INVALID_ARG);
    context.input_count=2;ins[1]=&in;
    CHECK(split->process(states[1],&context)==ORPHEUS_ERR_INVALID_ARG);
    ins[1]=NULL;
    memset(mono,0x5a,sizeof(mono));m[2].frame_capacity=4;
    CHECK(split->process(states[1],&context)==ORPHEUS_ERR_INVALID_ARG);
    for(unsigned i=0;i<sizeof(mono);++i) CHECK(((unsigned char*)mono)[i]==0x5a);
    m[2].frame_capacity=5;m[2].data=mono[0];
    CHECK(split->process(states[1],&context)==ORPHEUS_ERR_INVALID_ARG);m[2].data=mono[2];
    m[1].data=bus;CHECK(split->process(states[1],&context)==ORPHEUS_ERR_INVALID_ARG);m[1].data=mono[1];
    context.frame_count=0;CHECK(split->process(states[1],&context)==ORPHEUS_OK);
    for(unsigned i=0;i<sizeof(mono);++i) CHECK(((unsigned char*)mono)[i]==0x5a);
    context.frame_count=128;CHECK(split->process(states[1],&context)==ORPHEUS_OK);
    for(unsigned c=0;c<3;++c) {
        CHECK(m[c].frame_count==5);
        for(unsigned i=0;i<5;++i) CHECK(mono[c][i]==bus[i*3+c]);
    }
    outs[1]=NULL;CHECK(split->process(states[1],&context)==ORPHEUS_OK);outs[1]=m+1;
    const OrpheusBuffer* branches[]={m+2,NULL,m,NULL};OrpheusBuffer* output[]={&out};
    context.inputs=branches;context.input_count=4;context.outputs=output;context.output_count=1;
    out.frame_capacity=4;memset(packed,0x5a,sizeof(packed));
    CHECK(join->process(states[0],&context)==ORPHEUS_ERR_INVALID_ARG);out.frame_capacity=5;
    out.data=mono[0];CHECK(join->process(states[0],&context)==ORPHEUS_ERR_INVALID_ARG);out.data=packed;
    m[2].format=ORPHEUS_FORMAT_I32;CHECK(join->process(states[0],&context)==ORPHEUS_ERR_INVALID_ARG);m[2].format=ORPHEUS_FORMAT_F32;
    context.frame_count=0;CHECK(join->process(states[0],&context)==ORPHEUS_OK);
    for(unsigned i=0;i<sizeof(packed);++i) CHECK(((unsigned char*)packed)[i]==0x5a);
    context.frame_count=128;CHECK(join->process(states[0],&context)==ORPHEUS_OK);
    for(unsigned i=0;i<5;++i) {want[i*3]=bus[i*3+2];want[i*3+1]=0;want[i*3+2]=bus[i*3];}
    CHECK(out.frame_count==5 && !memcmp(want,packed,sizeof(want)));
    output[0]=NULL;CHECK(join->process(states[0],&context)==ORPHEUS_OK);output[0]=&out;
    for(unsigned i=0;i<2;++i) {
        values[0].value.i32=0;CHECK(apis[i]->prepare(states[i],&config)==ORPHEUS_ERR_INVALID_ARG);values[0].value.i32=3;
        OrpheusValue got;CHECK(apis[i]->get_parameter(states[i],"channels",&got)==ORPHEUS_OK && got.value.i32==3);
        CHECK(apis[i]->reset(states[i])==ORPHEUS_OK);
        CHECK(apis[i]->destroy(states[i])==ORPHEUS_OK);
        void* block=calloc(1,apis[i]->get_descriptor()->state_size);CHECK(block);config.state_block=block;
        CHECK(apis[i]->create(states+i,&config)==ORPHEUS_OK && states[i]==block);
        CHECK(apis[i]->prepare(states[i],&config)==ORPHEUS_OK && apis[i]->destroy(states[i])==ORPHEUS_OK);
        free(block);config.state_block=NULL;
    }
    CHECK(wide(80)==0 && wide(128)==0);
    return 0;
}
