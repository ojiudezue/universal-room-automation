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
