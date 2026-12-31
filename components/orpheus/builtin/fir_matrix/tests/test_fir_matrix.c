#include "orpheus_abi.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr,"line %d: %s\n",__LINE__,#x); return 1; } } while (0)

static int process(const OrpheusComponentInterface* api, void* state,
                   float* samples, float* result, uint32_t frames) {
    OrpheusBuffer in = {.data=samples,.format=ORPHEUS_FORMAT_F32,.channels=2,
        .frame_capacity=frames,.frame_count=frames,.interleaved=true};
    OrpheusBuffer out = {.data=result,.format=ORPHEUS_FORMAT_F32,.channels=2,
        .frame_capacity=frames,.interleaved=true};
    const OrpheusBuffer* input[] = {&in,NULL};
    OrpheusBuffer* output[] = {&out};
    OrpheusProcessContext ctx = {.inputs=input,.outputs=output,.input_count=2,
        .output_count=1,.frame_count=frames,.sample_rate=2000,
        .valid_frames=frames,.trigger_input=1};
    return api->process(state,&ctx);
}

int main(void) {
    const OrpheusComponentInterface* api = orpheus_get_interface();
    const OrpheusComponentDescriptor* d = api->get_descriptor();
    const char* ids[] = {"inputs","outputs","taps","coefficients"};
    OrpheusValue values[] = {
        {.type=ORPHEUS_VALUE_INT,.value.i32=2},
        {.type=ORPHEUS_VALUE_INT,.value.i32=2},
        {.type=ORPHEUS_VALUE_INT,.value.i32=2},
        {.type=ORPHEUS_VALUE_STRING,.value.str="1,0.5,0,0,0,1,2,0"}
    };
    void* storage = calloc(1,d->state_size);
    CHECK(storage);
    OrpheusConfig cfg = {.sample_rate=2000,.block_size=3,.channels=2,.param_ids=ids,
        .param_values=values,.param_count=4,.state_block=storage};
    void* state = NULL;
    CHECK(api->create(&state,&cfg)==ORPHEUS_OK);
    CHECK(api->prepare(state,&cfg)==ORPHEUS_OK);
    float in[] = {1,10,2,20,3,30,4,40}, out[8] = {0};
    float expected[] = {1,20,2.5f,41,4,62,5.5f,83};
    CHECK(process(api,state,in,out,1)==ORPHEUS_OK);
    CHECK(process(api,state,in+2,out+2,3)==ORPHEUS_OK);
    for (unsigned k=0;k<8;++k) CHECK(fabsf(out[k]-expected[k])<1e-6f);
    CHECK(api->reset(state)==ORPHEUS_OK);
    CHECK(process(api,state,in,out,1)==ORPHEUS_OK);
    CHECK(out[0]==1 && out[1]==20);
    CHECK(api->destroy(state)==ORPHEUS_OK);

    values[3].value.str="1,2,3";
    CHECK(api->create(&state,&cfg)==ORPHEUS_ERR_INVALID_ARG);
    values[3].value.str="";
    CHECK(api->create(&state,&cfg)==ORPHEUS_OK);
    CHECK(api->prepare(state,&cfg)==ORPHEUS_OK);
    CHECK(process(api,state,in,out,3)==ORPHEUS_OK);
    for (unsigned k=0;k<6;++k) CHECK(out[k]==in[k]);
    CHECK(api->destroy(state)==ORPHEUS_OK);
    free(storage);
    puts("FIR matrix: 2x2 cross-path convolution, block continuity, reset and coefficient validation passed.");
    return 0;
}
