# TEST-ORDER-LEAK-EC-EXPORT-EGRESS-1 — Tier-1 review A (local correctness + test authority)

Branch `fix/overnight-1220-test-dt-binding`, commit a03f1b5c7, base develop 3ccc8a3df (merge-base verified). Test-only diff.

## Binding coverage
- `_dtg_reconcile_tick` (energy.py:13438) does a function-local `from homeassistant.util import dt as dt_util`, resolved at call time, and reads the clock ONCE (energy.py:13447). `now` is then threaded: TOU calls take `_t` explicitly (13461-13465), `_export_zero_fire_tripwire(now, ...)` (13499) reads no clock. The test's `_live` import resolves the same `sys.modules['homeassistant.util.dt']` entry at the same moment, so it is the object the tick reads in any collection order. Holds.
- Extra energy/energy_tou module-level bindings are patched harmlessly (energy_tou.py:461/471 not on this path).
- Egress: `_db_ts_to_local_iso` (sensor.py:5111-5129) reads only `sensor.py`'s module `dt_util` (parse_datetime, as_local); the context manager now sets TZ on that binding. Holds.

## Restore
- EC: all patches via monkeypatch.setattr; restored at teardown. No leak.
- Egress `_chicago`: when `sensor_mod.dt_util is _dtu`, list has one entry; restore iterates the saved (module, tz) pairs in `finally`. `now` restored. No leak introduced.
- LOW (not blocking): the `set_default_time_zone` loop runs before `try:`; if the 2nd call raised, the 1st would not be restored. Only reachable if a stub lacks `get_time_zone`, which would already fail the test loudly.

## Mutation drills (PYTHONDONTWRITEBYTECODE=1, pycache cleared, file-scoped)
| Site | Mutation | Result |
|---|---|---|
| energy.py `_export_zero_fire_tripwire` day-close `pend < today` | `pend > today` | RED: 12 failed / 3 passed (e.g. test_seven_missed_days_one_nm_with_dominant_reason) |
| sensor.py:5129 `dt_util.as_local(parsed)` | `parsed.isoformat()` | RED: 5 failed (test_helper_converts_naive_utc_and_tolerates_bad_values + 4 local-aware tests) |
Restored: both files 27 passed; `git status` clean.

## opt_health pair
`test_opt_health_sensor_double_unsub.py` x2: different file, no shared fixture with this diff, previously logged as an order flake on develop. Not caused by this change (the diff can only reduce dt pollution: all patches are restored).

## Verdict: SHIP
| Sev | Found | Fixed |
|---|---|---|
| LOW | 1 | 0 (optional) |
Bug class addressed: test order pollution (stub-harness module replacement).

## Addendum: onset wire-in binding (SUITE-ORDER-POLLUTION-1)

Reviewer A (correctness + test authority), commit 17a66a39c, Tier 1, 2026-12-21.

1. **Mechanism: confirmed.** On the venv interpreter, `import a.b.c as m` compiles to `IMPORT_NAME a.b.c; IMPORT_FROM b; IMPORT_FROM c`; IMPORT_FROM is a getattr on the parent package (sys.modules is only the fallback). A stale package attribute left by sys.modules surgery therefore yields the orphan, which matches the probe (`determine_actions.__globals__` is not `_epool_mod.__dict__`).
2. **New binding: holds in any order.** `sys.modules[EVChargerController.__module__]` can itself be a different object from the class's module if a later file re-imports. The two asserts catch that, because they compare against `determine_actions.__globals__`, the function's defining module dict. Both classes define `determine_actions` in energy_pool.py, so the check is correct for both, and it would still be correct if the method were inherited from the same module. The binding is fixed at collection time; a file that does surgery *between* collection and run of this file would not be caught. No such file is known, and the symptom would be a loud wire-in failure, not a false pass. LOW, informational.
3. **Other uses.** All seven `_epool_mod` uses (lines 928, 957, 982, 1010, 1276, 1304, plus the binding) now patch the controllers' module. The `import homeassistant.util.dt as _dt_util_mod` at line 1188 uses the same package-attribute form, but production (`energy_pool.py:77`, plus the extracted `_apply_dp_reversion`) also does `from homeassistant.util import dt`, which resolves through the same attribute. Test and production therefore get the same object. No finding; nothing in the suite swaps `homeassistant.util.dt`.
4. **Re-runs.** The three-file order (garage_completion_form -> ec_charger_only_profile -> evse_charge_onset, `-p no:randomly`) gave 197 passed. The file alone gave 81 passed. I did not re-run the mutation drill; the builder reports 24 RED.

**Verdict: SHIP.** No CRITICAL, HIGH or MEDIUM findings; one LOW (informational, no change needed).
