// Runtime control/injection regression for the public EHC teaching example.
#include "orpheus_runtime/runtime.h"
#include <cmath>
#include <cstdio>
#define CHECK(x) do {if (!(x)) {std::fprintf(stderr,"%d: %s\n",__LINE__,#x);return 1;}} while(0)
int main(int argc,char** argv) {
    CHECK(argc==3);
    orpheus::Runtime rt;
    auto plan=orpheus::Plan::load_from_file(argv[1]);
    CHECK(rt.load_plan(plan,argv[2])==ORPHEUS_OK);
    constexpr double tau=6.2831853071795864769;
    auto f=[&](const char* n,const char* k) {
        OrpheusValue v{};
        if(rt.get_parameter(n,k,&v)!=ORPHEUS_OK || v.type!=ORPHEUS_VALUE_FLOAT) return NAN;
        return v.value.f32;
    };
    auto set=[&](const char* n,const char* k,float x) {
        OrpheusValue v{};v.type=ORPHEUS_VALUE_FLOAT;v.value.f32=x;
        return rt.set_parameter(n,k,v);
    };
    auto check_advance=[&](float hz) {
        double old=f("anc__reference","phase_rad");
        if(rt.process_block(24)!=ORPHEUS_OK) return false;
        double current=f("anc__reference","phase_rad");
        double observed=f("anc__reference","frequency_hz");
        return std::abs(observed-hz)<1e-4 &&
               std::abs(std::remainder(current-old-tau*hz*24/48000,tau))<2e-6;
    };
    for (int i=0;i<4000;i++) CHECK(rt.process_block(24)==ORPHEUS_OK);
    CHECK(check_advance(850.f*2/60));
    CHECK(set("rpm","value",3000.f)==ORPHEUS_OK);
    CHECK(check_advance(100));
    CHECK(std::abs(f("rpm","value")-3000)<1e-4);
    for (int i=0;i<4000;i++) CHECK(rt.process_block(24)==ORPHEUS_OK);
    CHECK(set("rpm","value",850.f)==ORPHEUS_OK);
    CHECK(check_advance(850.f*2/60));
    CHECK(set("rpm","value",1200.f)==ORPHEUS_OK);
    CHECK(check_advance(40));
    CHECK(check_advance(40)); // latest state persists; no PCM packet or ready flag
    CHECK(set("rpm","value",850.f)==ORPHEUS_OK);
    CHECK(check_advance(850.f*2/60));
    CHECK(set("disturbance_gain","gain",0.1f)==ORPHEUS_OK);
    CHECK(set("secondary_gain","gain",0.4f)==ORPHEUS_OK);
    CHECK(set("anc__weights","estimated_gain",0.4f)==ORPHEUS_OK);
    CHECK(rt.process_block(24)==ORPHEUS_OK);
    CHECK(std::abs(f("disturbance_gain","gain")-.1f)<1e-6);
    CHECK(std::abs(f("secondary_gain","gain")-.4f)<1e-6);
    CHECK(std::abs(f("anc__weights","estimated_gain")-.4f)<1e-6);
    std::puts("Runtime RPM 850->3000->850, latest state 1200 RPM, phase continuity and gain edits verified.");
    return 0;
}
