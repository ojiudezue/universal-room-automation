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
