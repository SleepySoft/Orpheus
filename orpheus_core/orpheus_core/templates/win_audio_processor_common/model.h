#pragma once
#include "orpheus_runtime/tuning_bundle.h"
#include "orpheus_runtime/tuning_switch.h"
#include "graph_shim.h"
#include <memory>
#include <filesystem>
#include <string>
#include <vector>
namespace app {
using namespace orpheus_runtime::tuning;
struct Applied { uint32_t id; std::vector<uint8_t> bytes; };
struct HotTarget {
    uint32_t id=0, bits=0;
    DType dtype=DType::F32;
    bool conditional=false, bulk=false;
    size_t offset=0, bytes=0, count=0;
    AppGraphHotBulkTarget memory{};
};
// Allocated and populated only by the control owner; immutable targets and
// transaction context remain at stable addresses until the scheduler completes.
struct StagedHotTuning {
    std::array<HotTarget, orpheus::HotTuningTransaction::capacity> targets{};
    std::array<uint32_t, orpheus::HotTuningTransaction::capacity> ids{};
    orpheus::HotTuningTransaction transaction;
    size_t count=0;
    uint32_t settle_frames=4800;
};
const char* product();
bool preview_profile(const Bundle& bundle,const std::string& group,CompatibilityMatch& match,std::string& error);
bool read_bundle(const std::filesystem::path& path, Bundle& output, std::string& error);
class Model {
    bool open_=false, bypass_=true;
    std::vector<Applied> applied_;
public:
    Model()=default;
    Model(const Model&)=delete;
    Model& operator=(const Model&)=delete;
    ~Model(){close();}
    // All lifetime and cold tuning operations are called only with audio callbacks stopped.
    bool activate(const Bundle* bundle, const std::string& group, bool bypass, std::string& error);
    // GUI/control thread only. Validate live immutable registration metadata;
    // no parameter value snapshot/write until the muted graph boundary.
    bool stage_hot(const Bundle& bundle,const std::string& group,
                   std::unique_ptr<StagedHotTuning>& staged,std::string& error) const;
    // Scheduler owner only, after the output gate reached zero. Uses the
    // prevalidated live slot set, then invokes the common transaction.
    static orpheus::HotCommitResult commit_hot(void* staged) noexcept;
    // GUI/control thread only, after an applied terminal acknowledgement.
    bool accept_hot(const StagedHotTuning& staged);
    void close() noexcept;
    bool tick(const float* input,float* output) noexcept;
    const std::vector<Applied>& applied() const {return applied_;}
};
}
