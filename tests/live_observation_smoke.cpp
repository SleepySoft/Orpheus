#include "orpheus_runtime/live_observation.h"
#include <atomic>
#include <chrono>
#include <cmath>
#include <fstream>
#include <iostream>
#include <thread>

static uint32_t get32(const unsigned char* b) {
    uint32_t result=0;
    for (unsigned i=0;i<4;++i) result |= uint32_t(b[i])<<(8*i);
    return result;
}
static uint64_t get64(const unsigned char* b) {
    uint64_t result=0;
    for (unsigned i=0;i<8;++i) result |= uint64_t(b[i])<<(8*i);
    return result;
}
int main(int argc,char** argv) {
    // Executed by test_live_native_observation.py with a real compiled plan,
    // independent component build and fresh temporary recording directory.
    if (argc!=5) return 1;
    const auto plan=orpheus::Plan::load_from_file(argv[1]);
    orpheus::Runtime runtime;
    if (runtime.load_plan(plan,argv[2])!=ORPHEUS_OK) return 2;
    std::atomic<bool> permit{false};
    orpheus::LiveRecording recorder(runtime,plan,argv[3],argv[4],[&] {
        while (!permit.load(std::memory_order_acquire))
            std::this_thread::sleep_for(std::chrono::milliseconds(1));
    });
    float pcm[48]{};
    OrpheusBuffer buf{};
    buf.data=pcm; buf.format=ORPHEUS_FORMAT_F32; buf.channels=2;
    buf.frame_capacity=buf.frame_count=24; buf.interleaved=true;
    OrpheusDelivery delivery{};
    delivery.buffer=&buf; delivery.epoch=1;
    const auto start=std::chrono::steady_clock::now();
    for (uint64_t i=0;i<257;++i) {
        delivery.frame_index=i*24;
        delivery.timeline_flags=i?0:ORPHEUS_TIMELINE_DISCONTINUITY;
        pcm[6]=i==5?.9875f:0.f;  // one sample at real index 123
        recorder.publication("osc","out",delivery,48000,i*24,i);
    }
    const auto elapsed=std::chrono::steady_clock::now()-start;
    // Consumer was intentionally unable to run; producer must return.
    permit.store(true,std::memory_order_release);
    if (elapsed>std::chrono::seconds(2)) return 3;
    // Wait for all 256 complete records to commit, then retain a sample after
    // the exactly one dropped 24-frame publication. No guessed time index.
    std::ifstream initial(argv[4],std::ios::binary);
    std::string first;
    std::getline(initial,first);
    const uint64_t expected=first.size()+1+256*(72+sizeof(pcm));
    bool drained=false;
    for (int i=0;i<400;++i) {
        std::ifstream read(argv[4],std::ios::binary|std::ios::ate);
        if (read && uint64_t(read.tellg())>=expected) { drained=true; break; }
        std::this_thread::sleep_for(std::chrono::milliseconds(5));
    }
    if (!drained) return 4;
    delivery.frame_index=257*24; delivery.timeline_flags=0;
    recorder.publication("osc","out",delivery,48000,257*24,257);
    if (!recorder.finish(258*24,false,ORPHEUS_OK)) return 5;
    std::ifstream in(argv[4],std::ios::binary);
    std::getline(in,first);
    auto header=nlohmann::json::parse(first);
    if (header["tracks"][0]["rate"]!=48000 || header["tracks"].size()!=1) return 6;
    uint64_t rows=0, gaps=0, peaks=0;
    while (true) {
        unsigned char h[72]{};
        if (!in.read(reinterpret_cast<char*>(h),sizeof h)) return 7;
        if (std::memcmp(h,"OLV1",4)) return 8;
        const auto type=get32(h+4), size=get32(h+68);
        const auto seq=get64(h+8), frame=get64(h+16);
        std::vector<char> payload(size);
        if (size && !in.read(payload.data(),size)) return 9;
        if (type==1) {
            ++rows;
            if (size!=sizeof(pcm) || get32(h+60)!=24 ||
                frame!=(seq-1)*24 || seq==257) return 10;
            float values[48]; std::memcpy(values,payload.data(),size);
            for (uint32_t i=0;i<48;i+=2) if (values[i]!=0) {
                if (frame+i/2!=123 || std::fabs(values[i]-.9875f)>1e-6f) return 11;
                ++peaks;
            }
        } else if (type==2) {
            ++gaps;
            if (seq!=257 || frame!=UINT64_MAX || get32(h+60)!=1 || size!=0) return 12;
        } else if (type==3) {
            const auto footer=nlohmann::json::parse(std::string(payload.begin(),payload.end()));
            const auto summary=footer.at("track_summary").at(0);
            if (footer["status"]!="interrupted" || rows!=257 || gaps!=1 || peaks!=1 ||
                summary["observed_boundaries"]!=258 || summary["dropped_queue"]!=1 ||
                summary["dropped_invalid"]!=0 || summary["dropped_budget"]!=0 ||
                summary["gap_rows"]!=1 || summary["rows"]!=rows) return 13;
            break;
        } else return 14;
    }
    std::cout<<"Verified nonblocking overflow, exact impulse, 24-frame gap and interrupted footer\n";
    return 0;
}
