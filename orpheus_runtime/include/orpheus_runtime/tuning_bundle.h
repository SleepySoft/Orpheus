#pragma once
#include <array>
#include <cstddef>
#include <cstdint>
#include <string>
#include <vector>

namespace orpheus_runtime {
namespace tuning {
using Fingerprint = std::array<std::uint8_t, 32>;
enum class DType : std::uint8_t { F32=1, I32=2, U32=3, F64=4, I64=5, U64=6, Bool=7 };
struct Entry {
    std::vector<std::string> path;
    std::string slot;
    DType dtype;
    bool vector;
    // Packed canonical little-endian bytes; element_bits widens without sign extension.
    std::vector<std::uint8_t> packed;
    std::size_t count;
    std::uint64_t element_bits(std::size_t index) const;
};
struct Group {
    std::string id, name, metadata_json;
    std::vector<Entry> entries;
};
struct Bundle {
    Fingerprint graph, plan, id_map;
    bool has_plan = false, has_id_map = false;
    std::vector<Group> groups;
};
struct TargetSpec {
    std::vector<std::string> path;
    std::string slot;
    DType dtype;
    bool vector;
    std::size_t count;
    bool limited=false;
    double lo=0,hi=0;
};
// Borrowed view: keep decoded Bundle and allowlist unchanged until packing.
struct Binding {
    const Entry* entry;
    std::size_t target_index;
};
// Validate exact graph and all provided fingerprints, selections, target types/shapes.
// Expected must be supplied by the trusted runtime/model loader, never the incoming package.
bool prepare(const Bundle& bundle, const Bundle& expected_identity,
             const std::vector<std::string>& ids, const std::vector<TargetSpec>& allowlist,
             std::vector<Binding>& output, std::string& error);
struct PackedEntry {
    std::size_t target_index;
    DType dtype;
    bool vector;
    std::size_t count, offset, byte_size;
};
struct PreparedPack {
    // Canonical LE data with zero padding. Offsets are naturally aligned relative
    // to the arena base; caller owns any target native-memory/endian adaptation.
    std::vector<std::uint8_t> arena;
    std::vector<PackedEntry> entries;
    std::vector<std::string> selected_group_ids; // Metadata outside numeric arena
};
// Prepare a contiguous dispatch payload from already verified bindings, outside RT.
// Bound and overflow checked, no pointers stored in the pack, output unchanged on failure.
bool pack_prepared(const std::vector<Binding>& bindings, std::size_t max_bytes,
                   PreparedPack& output, std::string& error);
// Canonical ingress after any loader: use trusted independently resolved model identity
// and allowlist. The low-level pack helper is only for already prepared bindings.
bool prepare_pack(const Bundle& bundle, const Bundle& trusted_identity,
                  const std::vector<std::string>& ids, const std::vector<TargetSpec>& allowlist,
                  std::size_t max_bytes, PreparedPack& output, std::string& error);
// Portable file matching is deliberately distinct from exact runtime ingress.
struct CompatibilityMatch {
    bool fingerprint_matches=false;
    std::size_t matched=0,file_only=0,model_only=0,incompatible=0;
    std::vector<std::string> skipped,empty_groups;
};
bool match_portable(const Bundle& bundle,const Bundle& trusted_identity,
                    const std::vector<std::string>& ids,const std::vector<TargetSpec>& allowlist,
                    std::vector<Binding>& bindings,CompatibilityMatch& match,std::string& error);
bool prepare_portable_pack(const Bundle& bundle,const Bundle& trusted_identity,
                           const std::vector<std::string>& ids,const std::vector<TargetSpec>& allowlist,
                           std::size_t max_bytes,PreparedPack& output,CompatibilityMatch& match,std::string& error);
class DispatchSink {
public:
    virtual ~DispatchSink() = default;
    // Contract: begin/stage must affect only private staging; commit either
    // publishes the complete transaction or fails without touching active state.
    // Any data pointer is borrowed only for the duration of stage(). Abort is idempotent.
    virtual bool begin(std::size_t entries, std::size_t bytes) = 0;
    virtual bool stage(const PackedEntry& descriptor, const std::uint8_t* bytes) = 0;
    virtual bool commit() = 0;
    virtual void abort() noexcept = 0;
};
// For trusted process-internal packs produced by prepare_pack only; not a wire decoder.
// Revalidate complete layout and current trusted allowlist before invoking any sink callback.
bool dispatch_prepared(const PreparedPack& pack, const std::vector<TargetSpec>& allowlist,
                       DispatchSink& sink, std::string& error);
// Failed operations leave output unchanged. No model lookup, parameter writes or RT work.
bool decode(const std::uint8_t* data, std::size_t size, Bundle& output, std::string& error);
// Explicit nonempty group selection required; for all groups, enumerate their IDs.
// Rejects empty/unknown/duplicate IDs and target overlap.
bool select(const Bundle& bundle, const std::vector<std::string>& ids,
            std::vector<const Entry*>& output, std::string& error);
} // namespace tuning
} // namespace orpheus_runtime
