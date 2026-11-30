# Suite runtime round 2: Review A (local correctness)

Range: `2cb46fe65..a221e306a` (e8eb13bbe, e2dbb6f01, 5ede48fb1, f3680e980, 797ee5811, 88fb368ea, 682865b38).
Targeted run: test_compile_cache, test_ledger_golden_replay, test_select_tests, test_suite_namediff_cache: 31 passed (venv-ha, Python 3.13.14).

**Verdict: SHIP.** No CRITICAL/HIGH/MEDIUM findings.

| # | Sev | Site | Finding / why it holds |
|---|---|---|---|
| 1 | clear | quality/tests/_compile_cache.py:29-36 | Key = (path, sha256(source bytes), optimize). An edited source always misses, so stale bytecode is impossible. The stock caller passes raw bytes (`get_code` -> `source_to_code(source_bytes, path)`), so the encoding cookie and `from __future__` flags are part of the hashed bytes. `compile` runs with `dont_inherit=True`, so no ambient future flags leak in. Signature `(self, data, path, *, _optimize=-1)` matches 3.13. |
| 2 | clear | _compile_cache.py:39-49 | Import semantics unchanged. `__file__`/`__spec__` are set by the loader, not by source_to_code. co_filename = path, so tracebacks, line numbers, coverage and `inspect.getsource`/linecache (which read the file on disk) are identical. Code objects are immutable, and each exec creates fresh functions. A compile error raises before the store, so failures are never cached. |
| 3 | clear | _compile_cache.py:52-55, 62-69 | Kill switch: `URA_NO_COMPILE_CACHE` in {1,true,yes} leaves the stock loader in place. The tests skip under it (f3680e980). It is registered first in conftest.py:139, so it is installed before production imports. |
| 4 | LOW | _compile_cache.py:23 | The cache is unbounded for the life of the session. The memory cost is bounded by distinct (path, content) pairs. It only matters for long drill loops with many mutants, so this is informational. |
| 5 | clear | test_ledger_golden_replay.py:70-72, 157-160 | The window end is pinned to `--generation-date` (tools/ledger_golden_replay.py:695-701, UTC), so the window is 2026-08-05 to 2026-08-12. Every synthetic event falls between 08-09 23:59 and 08-10 06:00 (base 1786320000 = 2026-08-10 00:00 UTC). The P22 assertions and the determinism check are unchanged, so the test checks the same invariant with fewer replay ticks. |
| 6 | clear | scripts/suite_namediff.py:86-93, 160-163 | Exit 2 counts as complete only when a summary line exists, "N error(s) during collection" is present, there is no KeyboardInterrupt, and at least one ERROR id was named. A Ctrl-C run is still PARTIAL and is never cached. In isolated mode, rc is collapsed to 0/1, so the aggregate stays in COMPLETE_RCS. |
| 7 | clear | suite_namediff.py:51-57 | The venv fallback uses the parent of `git --git-common-dir`, which is the main checkout. If git fails or the main checkout has no venv, PY is a nonexistent path and the run fails loudly. It cannot silently fall back to bare python3. |
| 8 | LOW | scripts/hooks/pytest_serialize.sh:54, suite_namediff.py:119 | `-i` adds no over-match class: the pattern still requires `python[0-9.]* -m pytest`. Editors don't match. The PreToolUse hook runs before the candidate command spawns, so it cannot match itself. There is a pre-existing residual that `-i` neither causes nor worsens: `wait_for_turn` excludes only its own pid, so a parent `zsh -c '... python -m pytest ...'` wrapper of the namediff invocation would self-block it. |
| 9 | clear | scripts/select_tests.py | No gate wiring: grep of scripts/deploy.sh, scripts/hooks, .claude/settings.json and .github finds no reference. It is advisory only (docstring line 25). |

Must-fix: none.
