# Regression-contract follow-up after public snapshot migration

## Scope and why

The general framework's native and browser regression suite contained historical fixtures which no longer matched the declared interface and execution contracts. The goal is to keep assertions meaningful rather than alter component behavior to satisfy a test. All changes in this follow-up are tests and documentation; production implementation, component algorithms, ABI and generated component code are unchanged.

## Findings and implemented changes

| Area | Observed root cause | Resolution and validation |
|---|---|---|
| Five failing native smoke tests | Direct calls used obsolete input counts and descriptor port counts after adding optional control/BULK operands. | Preserve every actual ABI position, using `NULL` for disconnected inputs; retain arithmetic, state, boundary, delivery and memory assertions. First targeted 5/5, then complete CTest 95/95. |
| Scalar conversion recovery | Process faults deliberately latch; a subsequent valid value does not implicitly clear a fault. | Exercise both latched rejection and explicit versioned fault clear using the public fault API. Verify the fault only belongs to its originating component and that later valid input recovers after clear. Dynamic and generated test passed. |
| Drive propagation | Old tests asserted legacy `propagate_drive`, link-level division, and a call graph without source/target ports. | Test the actual `drive_port_no`/`process` contract, explicit data-only barrier, no duplicate calls, ordering, exact port identities, rejection of edge-level division, and pruning beyond a declared boundary. Static 12/12. |
| Clock/rate suite | Buffered `resample`/`downrate` now require explicit payload lengths and tick-driven reads. Legacy inferred divisor tests were modeling a different algorithm. | Construct current `wav_in` output/tick, explicit divider/read paths, preserve data sizes and order. Test 48k→24k→8k, 128→256→768 frames, independent-clock input mismatch, and rejection of invalid explicit input block lengths. Static 22/22. Plan periods describe possible entry calls, not the actual branching component's release cadence; do not mistake the two. |
| Data-port suite | Legacy ABI6 fixtures and implicit read scheduling conflated data shape and clock ownership. | Use actual modern components to verify `latest` is non-driving; independent synchronous source roots require a bridge; declared divided read and fractional rate 144000/13 survive a data-only chain; a scalar payload remains one value; nonintegral SRC block lengths are rejected; composite save/load/flatten maintains a 2×129 latest buffer and explicit read/commit. Latest snapshot does not carry a clock: reconstruction follows the explicitly assigned read entry, not the old source's rate. Static 20/20. |
| Three browser regressions | TODO and data-port UI intentionally collapsed; optional unused output not exposed by default. The direct Node `fs.cpSync` fixture on this environment returned without a usable Unicode target directory, before any editor operation. | Open actual controls and expose the optional output; prepare nested directories via Python copytree and prove discovery through API before exercising UI. Full selected browser set 10/10. |
| Compiler-targeted reference tests | Some tests applied GCC flags to MSVC's cl.exe, and localized diagnostics obscured actual compiler failures. | Test-only MSVC compile branches for bulk-dB oracle DLL and embed boundary harness, UTF-8 source option, preserved strict checking and diagnostics. Bulk-dB selected case and both embed boundary tests passed. |
| Simulated device host | Release `NDEBUG` stripped setup side effects hidden inside assertions, causing an access violation before correct test initialization. | Ensure test assertions remain enabled in Release. Both parameterized simulated host cases now pass (dynamic/generated, global/Task entry). No physical capture/playback device used. |
| Lease expiration | Test hardcoded historical 30s expiry; current API advertises 120s. | Verify renewed expiry using the returned lease duration and exact boundary, stale token denial and restart. Passed. |
| Representative numerical families | Earlier incomplete run missed MSVC SDK environment and test import-library collisions. | Correct MSVC sample cases for bulk-one-pole, frame-energy and channel-gain passed; former bulk-channels and block-stats test harness output fixes remained validated. |

## Verified execution

- Complete CTest: 95/95, 4.25 sec, exit 0.
- Selected editor Playwright: 10/10, 39.9 sec, exit 0. This is the selected migration acceptance set, not the entire E2E catalogue.
- Python static groups: clock 22/22 (4 deselected), data ports 20/20 (4 deselected), drive propagation 12/12 (1 deselected). Scalar recovery 1/1 on both generated and dynamic backends. Representative additional tests listed above passed after environment/fixture fixes. Prior independent migration UI unit/build and offline execution evidence remains unchanged.
- No production code changed, no physical audio devices opened.

## Remaining regression scope (not claimed passing)

The earlier interrupted preliminary Python run recorded 1,619 pass / 244 skip / 81 fail across 28 test files before 65%; this was not a correct complete native toolchain run. This follow-up corrected the named failure families, not every individual historical failure. Eight related real execution/generated fixtures were deliberately not run in the static groups and require separate migration/verification:

- `test_clock_rate.py::test_resample_offline_run_and_generated_match`
- `test_clock_rate.py::test_downrate_offline_run_and_generated_match`
- `test_clock_rate.py::test_gain_float_param_dynamic_generated_match`
- `test_clock_rate.py::test_distilled_downrate_import_runs_dynamic_generated`
- `test_data_ports.py::test_data_ports_dynamic_generated_values_and_timeline[sync]`
- `test_data_ports.py::test_data_ports_dynamic_generated_values_and_timeline[latest]`
- `test_data_ports.py::test_data_ports_dynamic_generated_values_and_timeline[parameter_fallback]`
- `test_data_ports.py::test_data_ports_dynamic_generated_values_and_timeline[data_overrides_parameter]`

The last four retain old ABI6/dataflow execution scaffolding and hardcoded GNU archive filenames; they should be ported to current declaration-driven fixtures and the supported platform toolchain rather than weakening their numerical checks. The four clock execution tests need review of their actual trigger graph under the new read contracts. `test_drive_propagation.py::test_async_buffer_never_pumps_consumer_and_matches_generated` was also deselected from the static group; no claim is made for that runtime test. Other unretested cases include the remainder of the old four-entry tests, full Python suite, all E2E outside the ten selected scenarios, POSIX and physical audio devices. A proper complete rerun with the documented MSVC Developer environment and supervised timeouts is a separate step. Do not infer complete regression acceptance from the selected tests.
