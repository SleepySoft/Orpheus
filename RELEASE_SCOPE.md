# Public development snapshot

This repository contains the general-purpose framework, generic component implementations, editor, runtime, compiler, documentation, and example recipe templates. Historical application projects, workspace data, archived model-specific tools, and private compatibility extensions are not distributed here.

The generic `gain_ramper` and `iir_bank` components are included. Reviewed example test signals (including synthetic tones, pulse and wideband signal fixtures), the generic dry-reference tuning preset and reviewed documentation screenshots are included. Screenshots depicting private workspaces and duplicated historical archives are excluded. Supply your own authorized input for other file-based recipes.

## Validation scope

- Independent Windows MSVC/Ninja CLI build and complete CMake build succeeded, including 126 component libraries and native runtime/debug hosts.
- Native CTest: 90/95 passed; five inherited failures (`common_components_delivery_smoke`, `sample_gain_smoke`, `block_stats_smoke`, `gain_observer_smoke`, `n_way_mux_smoke`) reproduced with identical assertions in the previous baseline. These are not claimed as passing.
- Public recipe and project validation: 78/78 definitions succeeded, with one expected placeholder warning. Teaching catalogue validation (import, dual-backend graph compilation, generated C project): all 73 cases passed, covering 113 distinct built-in components. Restored generic component ABI/interface tests: 5/5; CLI validation and tuning package tests: 24/24.
- Independent UI dependency installation, 50 Jest suites (346 tests), and production bundle build succeeded. Real browser acceptance: 7/10 passed after correcting stale example-discovery expectations (both example-series cases passed on retest). The remaining placeholder editor and Unicode nested-project scenarios need further investigation; they are not claimed passing.
- The native and generated offline paths of both the cross-over example (32 blocks) and StereoClarity (751 blocks, 12 observations) executed successfully. StereoClarity produced a nonempty 96,128-frame stereo PCM output.
- A preliminary all-Python regression run (Python 3.13, 2,961 selected; one physical device test excluded) was interrupted after the process stopped progressing. The complete recorded prefix was 1,619 passed, 244 skipped and 81 failed across 28 test files, with 1,017 results not recorded. It ran outside the MSVC developer environment, so the native failure count is not a reliable DSP-quality or migration-failure measure. The missing Windows SDK LIB paths and UTF-8 diagnostic decoding were reproduced, and two test-only static/import-library naming conflicts were corrected. Both affected native four-entry numerical cases and the raw-text resource regression passed on a correct MSVC retest (3/3); three teaching-catalogue contract regressions passed (3/3). A native scalar error-recovery case still failed; three static graph failures were reproduced on the unchanged previous baseline. A complete rerun from the proper environment is outstanding. See [Windows testing environment](docs/HOW/10-testing.md#windows-msvc-test-environment).
- Nineteen hand-constructed generic regression graphs and a pure-tone input are preserved under `examples/test_fixtures/`, not presented as user example projects. Physical audio-device playback and capture, POSIX builds, and full regression acceptance are not claimed.

## Follow-up regression-contract validation

The subsequent follow-up corrected outdated test fixtures; no production algorithm or ABI changed. Complete CTest now passed 95/95, the ten selected editor browser workflows passed 10/10, and the related three Python static groups passed 54/54. Selected native scalar fault recovery, simulated device/embedded boundaries and numerical test representatives also passed. The earlier interrupted full Python run is still not a full regression result. See [the regression-contract audit](docs/HOW/reference/test-contract-regression-audit-2026-12-25.md) for the exact scope, historical causes, and deferred execution fixtures.

## Licensing

The project-wide release license is not yet selected. Public visibility does not grant additional rights to use, copy or redistribute this project. Third-party materials retain their original notices and applicable licenses.
