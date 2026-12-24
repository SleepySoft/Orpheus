#pragma once
#include <string>
#include <vector>
#include "orpheus_runtime/runtime.h"
#include <array>
namespace orpheus {
// Control-side ownership; never mutate a prepared transaction while published.
struct PreparedHotTuning {
    std::vector<RuntimeHotScalar> scalar_bindings;
    std::vector<RuntimeHotBulk> bulk_bindings;
    HotTuningTransaction transaction;
    uint32_t settle_frames=0;
};
// Freeze trusted binding bytes before starting callbacks. Runtime admission
// must not depend on a plan file that can be replaced during playback.
bool capture_hot_tuning_plan(Runtime& runtime,const Plan& plan,const std::string& path,
                             std::vector<uint8_t>& launch_bytes,std::string& error);
bool prepare_hot_tuning(Runtime& runtime,const std::vector<uint8_t>& launch_bytes,const std::string& load_path,
                        uint32_t sample_rate,PreparedHotTuning& out,std::string& error);
// Cold startup only: called after load_plan, before task/processing threads. Failure
// requires discarding the private Runtime instance (not a live rollback transaction).
bool startup_tuning(Runtime& runtime,const std::string& plan_path,const std::string& load_path,
                    const std::vector<std::string>& selected_ids,const std::string& dump_path,
                    const std::string& dump_category,std::string& report,std::string& error);
}
