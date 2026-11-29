# PLANNING — suite runtime (TEST-STRATEGY-REARCH-1, runtime slice)

Card: TEST-STRATEGY-REARCH-1 (`INSTANCE_2026_11_29_runtime`; scope per `dedupe_2026_09_13`).
Tier: 1-2 infra (test harness + scripts only; no `custom_components/` change).

## Baseline (measured, card entry 2026-11-29)
- Serial full suite: 713-790 s per side, ~23.9k tests.
- Uncached name-diff (base + candidate, serial): ~25 min.
- A base side interrupted before the wrapper finished was lost (census-awareness-series, 11-29).

## Invariant (falsifiable)
For any (base, candidate) pair, the name-diff verdict (the set of NEW failing node ids) produced by any
faster mode adopted as the deploy gate equals the verdict of the serial full run. A speedup that changes
the NEW set on develop-vs-develop or on a known regression pair is rejected for gate use.
Second invariant: a cache entry exists only for a side whose pytest process completed (exit 0 or 1 AND a
final `N passed/failed ... in Xs` summary line). A killed/partial side is never cached.

## Items (order)
### Item 2 — cache hygiene (cheap, first)
- Validate completion before caching: returncode in {0, 1} and the summary line matches
  `^=*\s*\d+ (passed|failed).* in [\d.]+s`. Otherwise do not cache; exit 2 with the tail printed.
- Atomic cache write (tmp + `os.replace`) so a kill during write leaves no truncated JSON.
- Base result is cached the moment the base side finishes (before the candidate side starts), so an
  interrupt during the candidate side keeps the base.
- `--isolate` aggregates the real per-file return codes instead of a hardcoded 0.
- **Accept:** unit tests drive `run_suite` / `cached_or_run` with a fake pytest (killed: rc -9, no summary
  → no cache file; rc 2 → no cache; rc 1 + summary → cached); `--dry-run` unchanged.

### Item 4 — find the real bottleneck (profile)
- `--durations=100` + per-file wall time over file groups (not the whole suite while the gate run is live).
- Classify the cost: setup vs call; per-test fixture (e.g. phcc `hass`) vs import/collection.
- **Accept:** a ranked table (file/fixture, seconds, share of total) in this doc; implement the biggest
  removable cost only if hermetic and Tier ≤ 2, with before/after numbers on the affected files AND a
  name-diff of those files (failure set unchanged).

### Item 1 — xdist
- Measure `-n 8 --dist loadfile` vs serial on develop; list the failure-set diff both ways.
- Fix cheap order-dependence (unrestored stubs). Adopt xdist for the name-diff only when develop's xdist
  failure set equals its serial failure set on two consecutive runs.
- **Accept:** wall-clock target ≤ 4 min per side under xdist; set equality evidence recorded.

### Item 3 — targeted selection
- Small in-repo import-graph selector: changed files (git diff vs base) → test files that import (directly
  or transitively through `custom_components` modules) the changed modules. For pre-review loops only;
  the serial full run stays the deploy gate.
- **Accept:** selector run on a recent single-module change selects the known cycle test files; runs in < 5 s.

## Non-goals
- Changing the deploy gate to anything but the serial full name-diff until Item 1's equality holds.
- Editing kanban files (reported back to the orchestrator).

## Item 4 results (2026-11-29, develop 416ea0d9d, two file groups, serial)
- g1 (420 files, 13,567 tests): 476 s wall; g2 (407 files, 10,453 tests): 290 s wall. Sum 766 s = the
  card's serial figure. Testcase time 685 s; the rest (~80 s) is collection/plugin overhead.
- **The real-HA `hass` fixture hypothesis is refuted:** median test 3 ms; all tests under 50 ms sum to
  100 s. The cost is a long tail: the slowest 10 tests = 156 s (23 %), slowest 100 = 340 s (50 %).
- Top removable costs and disposition:
  | Site | Cost | Cause | Fix |
  |---|---|---|---|
  | `test_crossing_vision_p3_first::test_rehydrate_for_old_day_discarded_after_midnight` | 60 s | dt shim lacked `as_utc`/`start_of_local_day`; the repeat read raised, the test slept the real 60 s retry and passed via the FAILURE path (hollow) | shim completed + assert `_cap_rehydrate_state == "ok"`; 0.9 s; old-day-kept mutation now RED |
  | `test_kanban_ship` + `test_kanban_render` | 106 s | pure-Python `yaml.safe_load` of the 762-card board, 2.0 s per parse | `CSafeLoader` (libyaml) in scripts + tests; 0.13 s per parse; parsed board verified `==` |
  | `test_ledger_golden_replay` | 36 s (3 tests) | not yet analysed | proposed next |
  | `test_optimization_coordinator` | 42 s (161 tests) | not yet analysed | proposed next |
  | `test_person_awareness_layer_guard`, `registry_not_names_guard`, chokepoint lints | ~25 s | whole-tree AST scans repeated per test | proposed: module-scoped scan cache |
- After: the three changed files 171 s -> 35 s (118 passed).

## Round 2 results (2026-11-29, branch infra/suite-runtime vs develop 416ea0d9d)
- **Full serial name-diff (suite_namediff.py): base 718.6 s -> branch 444.0 s (-38 %), 0 NEW, 0 GONE**
  (base 23,889 passed / 0 failing; branch 23,917 passed / 0 failing, +28 new tests).
- Removed costs: hollow 60 s retry sleep; board YAML via libyaml (106 s -> ~10 s); ledger golden replay
  window 3650 -> 7 days (36 s -> 0.15 s); content-keyed compile cache `quality/tests/_compile_cache.py`
  (re-imports under PYTHONDONTWRITEBYTECODE recompiled every time; test_optimization_coordinator 38 s -> 5 s).
- Source-tree guard lints were NOT changed: each is one or two expensive tests (8.7 s, 3.6 s, 2.7 s x2), not a
  scan repeated per test, so a session cache saves little. Left as is.
- **Serialize guard bug fixed:** the framework Python re-execs as `.../Python.app/Contents/MacOS/Python -m
  pytest`; the case-sensitive `pgrep -f 'python[0-9.]* -m pytest'` (hook AND suite_namediff) missed live
  suites. Now `pgrep -if`.

### xdist (--dist loadfile, branch tree, compile cache on unless noted)
| Mode | Wall | Failing |
|---|---|---|
| serial (suite_namediff) | 444 s | 0 |
| `-n 8` | 173 s | 17: music_following_repair x5, person_awareness_read_api_ship2 x4, person_profile x2, arrester_operator_immunity x6 |
| `-n 8`, URA_NO_COMPILE_CACHE=1 | 203 s | 13 + 1 error: music x5, read_api_ship2 x4, person_profile x2, crossing_ledger_wiring (error), compile_cache x2 (expected under the kill switch, now skipped) |
| `-n 6` | 167 s | 12 + 1 error: music x5, read_api_ship2 x4, person_profile x2, exterior_cycle2 x1, crossing_ledger_wiring (error) |
- All failing files pass alone and in the serial run: these are xdist co-residency donors (dynamic file
  assignment, the TEST-SUITE-PARALLEL-1 caveat), not caused by the compile cache (same family with it off).
- Wall time is collection-bound at ~165-175 s for 6-8 workers (each worker collects the whole suite).
- **Proposal (not flipped):** `suite_namediff.py` default to `-n 6 --dist loadfile` with a `--serial` escape
  ONCE the stable family (music_following_repair `test_mf_sensor_listener_removed_on_unload`,
  person_awareness_read_api_ship2, person_profile reload-suppress) is fixed by the PARALLEL-1 triage loop
  and two consecutive xdist runs on develop match serial. Expected gate: ~25 min -> ~6 min per name-diff.

### Targeted selection: `scripts/select_tests.py`
- crossing_vision.py -> 12 files; hvac_preset.py -> 22; energy_battery.py -> 57; const.py -> 576;
  `--transitive` ~620 for most modules (hubs). ~2.3 s per call. Pre-review only; never the gate.

## Round 3 (review 2B)
- **The 1 error:** `test_crossing_ledger_wiring.py::test_g7_own_camera_route_for_unresolved_input`, teardown,
  `Failed: Lingering timer after test <TimerHandle ... Debouncer._on_debounce()>`. The timer is HA's OWN
  device-registry cleanup Debouncer (`homeassistant/helpers/device_registry.py`, `debounced_cleanup`,
  wired by `dr.async_load()`, which this test calls). Timing-dependent: 1 of 2 serial branch runs, and both
  `-n 8` with the cache OFF and `-n 6` with it on; never alone (3/3 clean). **Not the compile cache** (it
  reproduces with URA_NO_COMPILE_CACHE=1). Not seen on the develop base run, but that is one sample of a
  flake, so not evidence that develop is free of it.
- **Why the name-diff missed it:** it did not happen in that run (the branch summary line had no error).
  The parser does count ERROR lines (`NAME_RE`, `-rfE`); now pinned by
  `test_teardown_error_line_is_counted_as_failing`.
- **Fix:** the conftest async leak detector exempts exactly that timer (owner is a `Debouncer` whose
  function is `homeassistant.helpers.device_registry._async_cleanup`; `quality/tests/_leak_exemptions.py`).
  Any other timer, including every URA Debouncer, still fails. Anchored by subprocess probes judged by
  the real conftest (`test_leak_detector_dr_cleanup_exemption.py`); every conjunct and the call site
  mutation-RED.
- **Attribution of 719 -> 444 s (-275 s), by isolated per-file measurements:** hollow 60 s sleep ~60 s;
  board YAML ~95 s; ledger replay ~36 s; compile cache ~33 s on test_optimization_coordinator alone, the
  rest of its share (~50 s) spread across files that re-import production modules. The split is estimated
  from per-file before/after, not from a one-change-at-a-time full run.
