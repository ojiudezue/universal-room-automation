# Suite runtime round 2: Review B (runtime / test authority) of `_compile_cache`

Branch `infra/suite-runtime`, commits 5ede48fb1 + f3680e980. Experiments ran in a clean worktree at f3680e980
(`.claude/worktrees/revB-compilecache`, left clean). Reviewer: ura-reviewer, framing B.

## Verdict: SHIP (one MEDIUM to close before merge, LOW doc correction)

## Mechanism check
`_compile_cache.py:38-49` memoises `SourceLoader.source_to_code` on `(path, sha256(source bytes), optimize)`.
Every source-file import route (`import`, `importlib.reload`, `sys.modules.pop` then import,
`spec_from_file_location` + `exec_module`, `runpy.run_path`) reaches `get_code` → `source_to_code` with the bytes
it just read, so a content change can never hit an old entry. `exec(compile(...))` never goes through the loader,
so the cache doesn't touch it. pytest's assertion-rewrite hook compiles test files itself, so they bypass the
cache too.

## Experiments (same process, cache installed)
| Path | Edit between loads | Result |
|---|---|---|
| `import` → write → `importlib.reload` | V=1→2 | new code ran |
| `sys.modules.pop` + re-import | →3 | new code ran |
| `spec_from_file_location` + `exec_module` | →4 | new code ran |
| `runpy.run_path` | →5 | new code ran |
| `exec(compile(read_text))` | →6 | new code ran (not cached) |
| Revert to earlier content (cache HIT) | `L=[]` mutated, then reload | fresh namespace, `L == []` |
| Real production file `const.py`, appended `REVB_MUT=42` between two `spec_from_file_location` loads | | first module lacks it, second has 42; file restored |

Stats for the toy run: 5 misses, 1 hit, so the cache really was exercised.

## Findings
- **MEDIUM: an unexplained `1 error` in a full serial run.** My full run (cache ON) gave
  `23917 passed, 117 skipped, 206 deselected, 2 xfailed, 1 error in 441.81s`. The planning doc says "0 failing"
  for the same pass count. The error line was cut off by my grep, so I can't name the test. It isn't
  `crossing_ledger_wiring`: run alone, that file gives 60 passed both with and without the cache. Before merge,
  re-run with `-rE` and run the erroring test under `URA_NO_COMPILE_CACHE=1` to rule the cache in or out. The
  bug class could be a cache/ordering interaction or a pre-existing flake; it is unattributed.
- **LOW: the runtime claim needs correcting (claim accuracy).** The pass count is not inflated by skips: base
  23,889 vs branch 23,917 passed (+28 new tests), and 0 GONE in the name-diff. On
  `test_optimization_coordinator.py` + `test_compile_cache.py` the counts match: cache ON 164 passed in 4.9 s,
  OFF 162 passed + 2 skipped (only the kill-switch-skipped cache tests) in 42.0 s. But 719→444 s is not all
  the cache. The same branch also carries 2cb46fe65 (−136 s of tail) and e2dbb6f01 (ledger replay 36 s → 0.15 s).
  The doc should split the attribution.
- **Cleared: memory.** Full suite with the cache had a max RSS of 3.83 GB. On the hot file, RSS was lower with
  the cache (303 MB) than without (352 MB), because one shared code object replaces many recompiles. The cache
  has no eviction, but it only grows by one entry per distinct (path, content), so mutation drills add a handful.
- **Cleared: xdist.** The cache is per process. Each worker loads conftest `pytest_plugins` (`conftest.py:139`),
  and `_compile_cache` is listed first there. No cross-process state.
- **Cleared: SUITE-HYGIENE-1 snapshot.** The `sys.modules` snapshot/restore (`conftest.py:67-101`) works on
  module objects. The cache works on code objects below the loader. `_compile_cache` doesn't match a poison
  prefix, so it isn't restored away. The two don't interact.
- **Cleared: stale .pyc.** If a `__pycache__` .pyc exists and bytecode writing is on, `get_code` uses the .pyc
  without calling `source_to_code`. That hazard is unchanged and pre-existing, still contained by
  PYTHONDONTWRITEBYTECODE + purge. The cache never writes to disk.
- **Cleared: lifecycle.** `pytest_unconfigure` restores `_ORIG` and clears the cache. The kill switch was
  checked: under `=1` the behaviour tests skip and the loader is stock.

## Must-fix before merge
1. Identify the 1 full-suite error and attribute it (cache vs not).

Optional: correct the 719→444 attribution in `docs/planning/PLANNING_suite_runtime.md`.
