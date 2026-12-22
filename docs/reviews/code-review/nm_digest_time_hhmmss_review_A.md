# NM-DIGEST-TIME-HHMMSS-1 — Tier-1 review A (local correctness + blast radius)

Branch `fix/overnight-1220-nm-digest-time` @ 33d0ea05b. Diff base verified: merge-base == develop == 3809b325e (three-dot).
Not HVAC or presence work, so those state-of-play docs were not required.

## Verdict: SHIP

## Findings
| Sev | Where | Finding | Bug class |
|---|---|---|---|
| LOW (pre-existing, out of diff) | domain_coordinators/notification_manager.py:5462-5469 | `_is_quiet_hours` compares `strftime("%H:%M")` against the stored `"HH:MM:SS"` from TimeSelector (config_flow.py:9390-9397). Lexicographic order still works because values are zero-padded, but `"22:00" < "22:00:00"` so manual quiet hours start one minute late (22:01). The end bound stays correct. Not the same failure as the digest, so no scope change needed. Optional follow-up card: slice to `[:5]` or reuse `_parse_hhmm`. | Format mismatch at the TimeSelector boundary |
| LOW (nit) | notification_manager.py:180 | Imports a private `_parse_hhmm` across modules. No import cycle: energy_pool.py imports only stdlib, HA core, `.energy_const`, `.energy_pool_owners` (lines 9-61) and never notification_manager. Coupling is acceptable for a Tier-1 fix. The package now has three copies of the parser (energy_pool.py:83, time.py:53 `_parse_hhmm_to_time`, lighting/resolver.py:404). Suggested follow-up: promote one public helper to a neutral util module. Do not rewrite in this cycle. | Duplicated primitive |

## 1. Behaviour equivalence (old `map(int, t.split(":"))` vs new)
| Input | Old | New |
|---|---|---|
| "08:00", "8:00", " 08:00" | schedules | schedules (same h/m) |
| "08:00:00" | ValueError, skipped (the bug) | schedules 08:00 |
| None / non-str | AttributeError, warn+skip | None -> ValueError, warn+skip (same log) |
| "abc", "", "08" | ValueError, warn+skip | warn+skip |
| out of range, e.g. "25:00" or "-1:30" | passed to async_track_time_change, a trigger that never fires and gives no warning | warn+skip (stricter, an improvement) |
| "08:00:99" | skipped | skipped (seconds range-checked) |
No input that used to fire correctly is now dropped. The only newly accepted shape is HH:MM:SS.

## 2. Import graph
No cycle (see the LOW nit above). notification_manager already imports sibling domain_coordinators modules at top level (`.base`, `._nm_cycle_a`, `.signals`). Load order is unchanged in risk.

## 3. Other readers
`CONF_NM_PERSON_DIGEST_MORNING/EVENING` are read only at notification_manager.py:6256 and :6282 (config_flow only writes them). Both sites are fixed. Other NM HH:MM config is quiet hours (see the LOW finding). The other NM parses are `datetime.fromisoformat` on stored timestamps, which is not this shape. rule_compiler.py:334 already uses `split(":")[:2]`, and room_dwell_model.py:380 parses a constant.

## 4. Test authority
The tests drive the real `NotificationManager._setup_digest_timers`. Only `async_track_time_change` is patched, and the scheduled hour/minute/second and `_digest_unsubs` are asserted. This is a real behaviour test, not a source grep.
Mutation drill (reviewer-run): reverted the morning site to `tuple(map(int, morning_time.split(':')))` with PYTHONDONTWRITEBYTECODE=1 and `__pycache__` cleared. Result: `test_morning_hhmmss_schedules` RED (`[] == [(8,0,0)]`, warning logged), 1 failed / 3 passed. Restored: 4 passed, `git status` clean.

## 5. Bug classes
Format mismatch between the HA selector and the parser, which is the same class as the energy_pool Rev-6 A-HIGH-1 fix. Observation-gap / silent-skip: the warning existed but nothing tripped on it. Consider the digest-never-scheduled case for a zero-fire trip-wire if digests matter (fire-check rule).
