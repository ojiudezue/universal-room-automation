# CENSUS-AWARENESS-SERIES-1 ship 1 (29f0aebc7) - Review C (test authority, per-site source mutation)

Method: one production-source edit per run, `__pycache__` cleared, PYTHONDONTWRITEBYTECODE=1, targets =
test_census_awareness_series, test_crossing_ledger_diagnostics, test_census_trust_golden, test_census_awareness_surface
(baseline 57 passed / 1 skipped). Run in a PRIVATE worktree (agent-c-census-drill @ 29f0aebc7) because the shared
worktree was contaminated by concurrent agents mid-run (first pass discarded; stray mutations in crossing_vision.py /
nightly_maintenance.py there were restored from HEAD; `git status` clean afterwards except reviewer A's untracked doc).

| Site | Mutation | Result (named test) |
|---|---|---|
| series wire-in call in _compute_awareness | call replaced by no-op | RED test_series_writes_on_change_only |
| throttle | `if True:` | RED test_series_throttle_discharges_latest_tuple |
| heartbeat | disabled / always-due | RED test_series_heartbeat_boundary / test_series_writes_on_change_only |
| on-change compare | `elif False` | RED test_series_writes_on_change_only |
| ledger-state skip-throttle | branch removed | RED test_series_state_transition_bypasses_throttle |
| isolation try | `raise` in except | RED test_census_trust_golden (accessor boom) |
| task cancel / torn-down flag | cancel -> no-op; flag unset | RED test_series_task_cancelled_on_teardown (both) |
| kill switch | ENABLED check removed | RED test_series_kill_switch_writes_nothing |
| one-in-flight pending replace | pending store removed | RED test_series_one_in_flight_pending_replaced |
| holders only on first/transition | removed | RED (KeyError 'holders') |
| window_dedup=False | True | RED test_series_writes_on_change_only |
| raw guest_vis pre-healthy | gated on healthy | RED test_series_guest_vis_raw_is_pre_healthy_gate |
| row anchor fields | forced None | RED |
| trust identical (series must not alter awareness result) | result tampered | RED test_series_trust_identical_differential |
| ledger_diagnostics never raises | except narrowed | RED |
| diagnostics L / known_kind / R keys | each neutered | RED test_ledger_diagnostics_known / _known_kind_only_while_known |
| holders sorted set / ranking (dead first) | unsorted / ranking changed | RED test_holders_sorted_set_not_ranking |
| holders slice (3 sites: _ranked_holders, _holders_text, snapshot + knob pass-through) | literal 5 | RED test_holders_shown_knob_bounds_both_slices |
| ledger_diag merge of holders | removed | RED |
| people_around keys + unrecorded set | removed | RED test_awareness_sensor_quantized_ledger_attrs / trust differential |
| prune: type filter | removed (and binding-preserving variant) | RED test_series_retention_prunes_only_its_type |
| prune: retention_days<=0 | guard removed | RED |
| nightly op registration / args | removed / `{}` | RED nightly test |
| episode-type registered / writer-backed | removed | RED test_series_type_registered_writer_backed |

## GREEN (untested) sites - findings

| Sev | Site | Mutation left GREEN | Note |
|---|---|---|---|
| MEDIUM | database.py prune cutoff direction | `started_at < ?` -> `>` | test_series_retention_prunes_only_its_type is symmetric: 401d-row and 399d-row are both series type, so deleting the 399d row instead leaves the identical `left` list and `deleted == 1`. Retention could delete NEW rows in production and the suite passes. Fix: assert which started_at survives (select started_at, not just episode_type). Class #62/#63 (coincidental equality). |
| MEDIUM | _series_note change key: L, R, unknown_reason | each dropped individually and all three together | no test changes only L, only R or only unknown_reason while the rest of the tuple holds, so a ledger L/R/reason change would not produce a row. Fix: add a test varying each field alone. |
| LOW | prune batching loop | loop forced to single batch | only <1000 rows seeded; batch continuation untested. |
| LOW | row `at` / started_at | set to None | log_memory_episode evidently defaults it; effectively untested, low impact (but prune compares started_at). |
| LOW | `guest_vis, healthy, cv = None, False, None` pre-try init | removed | the NameError path is swallowed by the isolation try (series silently skipped on a _ledger_tick failure); no test. |
| INFO | diag `unknown_reason` while known | always led.unknown_reason | likely equivalent (reason None while known); not counted. |

Verdict: **FIX-REQUIRED** - two MEDIUM untested sites (prune cutoff direction; L/R/unknown_reason in the change key). Both are test-only fixes (production code is correct as read). LOWs optional.
