// Runtime parameter update and learning freeze on the public RNC example.
#include "orpheus_runtime/runtime.h"
#include <cmath>
#include <cstdio>
#include <vector>
#define CHECK(x) do {if (!(x)) {std::fprintf(stderr,"%d: %s\n",__LINE__,#x);return 1;}} while(0)
int main(int argc,char** argv) {
    CHECK(argc==3);
    orpheus::Runtime rt;
    auto plan=orpheus::Plan::load_from_file(argv[1]);
    CHECK(rt.load_plan(plan,argv[2])==ORPHEUS_OK);
    auto f=[&](const char* n,const char* k) {
        OrpheusValue v{};
        if(rt.get_parameter(n,k,&v)!=ORPHEUS_OK || v.type!=ORPHEUS_VALUE_FLOAT) return NAN;
        return v.value.f32;
    };
    auto i=[&](const char* n,const char* k) {
        OrpheusValue v{};
        if(rt.get_parameter(n,k,&v)!=ORPHEUS_OK || v.type!=ORPHEUS_VALUE_INT) return -1;
        return v.value.i32;
    };
    auto set=[&](const char* n,const char* k,float x) {
        OrpheusValue v{};v.type=ORPHEUS_VALUE_FLOAT;v.value.f32=x;
        return rt.set_parameter(n,k,v);
    };
    for(int n=0;n<4000;n++) CHECK(rt.process_block(1)==ORPHEUS_OK);
    CHECK(i("anc__weights","updates")>0);
    float norm=f("anc__weights","weight_norm");
    int updates=i("anc__weights","updates");
    CHECK(std::isfinite(norm)&&norm>0);
    OrpheusValue enabled{};enabled.type=ORPHEUS_VALUE_BOOL;enabled.value.b=false;
    CHECK(rt.set_parameter("anc__weights","learning_enabled",enabled)==ORPHEUS_OK);
    CHECK(set("acc","amplitude",.1f)==ORPHEUS_OK);
    CHECK(set("unrelated","amplitude",.025f)==ORPHEUS_OK);
    CHECK(set("anc__q_scale","gain",-1.f)==ORPHEUS_OK);
    CHECK(set("anc__weights","step_size",.2f)==ORPHEUS_OK);
    for(int n=0;n<20;n++) CHECK(rt.process_block(1)==ORPHEUS_OK);
    CHECK(f("anc__weights","weight_norm")==norm&&i("anc__weights","updates")==updates);
    CHECK(std::abs(f("acc","amplitude")-.1f)<1e-6);
    CHECK(std::abs(f("unrelated","amplitude")-.025f)<1e-6);
    CHECK(std::abs(f("anc__q_scale","gain")+1.f)<1e-6);
    CHECK(std::abs(f("anc__weights","step_size")-.2f)<1e-6);
    enabled.value.b=true;
    CHECK(rt.set_parameter("anc__weights","learning_enabled",enabled)==ORPHEUS_OK);
    for(int n=0;n<20;n++) CHECK(rt.process_block(1)==ORPHEUS_OK);
    CHECK(i("anc__weights","updates")>updates);
    // Standard shape-preserving tuning slots modify actual environmental paths.
    enabled.value.b=false;
    CHECK(rt.set_parameter("anc__weights","learning_enabled",enabled)==ORPHEUS_OK);
    CHECK(set("unrelated","amplitude",0.f)==ORPHEUS_OK);
    std::vector<float> disabled_secondary(12,0.f);
    CHECK(rt.write_bulk("secondary","coefficients",disabled_secondary.data(),disabled_secondary.size())==ORPHEUS_OK);
    for(int n=0;n<20;n++) {
        CHECK(rt.process_block(1)==ORPHEUS_OK);
        CHECK(std::abs(f("mic_rms","rms")-f("dry_rms","rms"))<1e-7);
    }
    std::vector<float> disabled_primary(40,0.f);
    CHECK(rt.write_bulk("primary","coefficients",disabled_primary.data(),disabled_primary.size())==ORPHEUS_OK);
    for(int n=0;n<20;n++) {
        CHECK(rt.process_block(1)==ORPHEUS_OK);
        CHECK(f("mic_rms","rms")==0.f&&f("dry_rms","rms")==0.f);
    }
    std::puts("Runtime scalar edits, exact learning freeze/restart, and actual P/S bulk writes verified.");
    return 0;
}
