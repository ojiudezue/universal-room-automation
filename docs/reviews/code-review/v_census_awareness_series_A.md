# Review A — CENSUS-AWARENESS-SERIES-1 Ship 1 (D0, D1, D2c)

Branch `feature/census-awareness-series` @ 29f0aebc7. Diff base `git merge-base develop 29f0aebc7` = 416ea0d9d (three-dot).
Framing A: data integrity + local correctness.

Presence domain touched (census inputs): PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md / SENSOR_FLEET_CLASSES.md not re-read in full
for this pass. No sensor-classification claim was made or relied on, so no ledger claim is re-asserted.

**Verdict: SHIP** (no CRITICAL/HIGH/MEDIUM).

## Findings

| Sev | Where | Finding | Class |
|---|---|---|---|
| LOW | camera_census.py `_series_spawn` (diff ~L7183-7189) | A `state_transition` / `first` row (the only rows that carry `holders`) parked as `_series_pending` is silently replaced by a later `change` row if one comes due while the first write is still in flight. `_series_last_state` already advanced, so the transition is never written again. Only reachable when DB write latency exceeds MIN_INTERVAL_S (60 s), so it is rare. Fix: do not replace a pending row whose `write_reason` is first/state_transition, or carry its `holders` and reason forward. | Suppression needs a discharge |
| LOW | camera_census.py `_series_write` | When `db is None`, the failure counter goes up but the key/state/ts were already advanced. The row is lost and the next row waits for a change or the heartbeat. This is acceptable for display-only data. Note it only. | — |
| LOW | ledger_night_anchor_probe.py:104-108 | The person-id rule is re-implemented inline. It is built from URA's own unique_id, which is allowed, but it skips the `person.*` passthrough in `person_ids.tracked_person_entity_id`. Offline probe, so it has no runtime effect. | Registry-not-names (benign) |
| INFO | database.py prune / series `at` | `isoformat()` drops microseconds when they are 0, which makes a lexical compare off by less than 1 s at the cutoff. Negligible. | — |

## Cleared (holds because)

- **Row shape:** node_id `census:house`, type registered in `MEMORY_EPISODE_TYPES` (const.py:7152), so the registry gate passes. `window_dedup=False`, so the 60 s per-node gate cannot drop rows. started_at = ended_at = row `at` (non-null ISO UTC). `attrs` are JSON-serialisable (`default=str`). Ints are cast; `guest_vis_raw` is None-preserving.
- **Write queue:** the writer goes through the existing `log_memory_episode` and nothing else changed there. At most one series write is in flight. There is no await between the final pending swap and task completion, so no pending row is stranded.
- **Prune DAO:** filtered on `episode_type = ?` only. `<= 0` and non-int return 0 (keep). Batched with LIMIT and a 0.1 s yield, max 500 batches. An exception breaks before `deleted` is read. This is the only `DELETE FROM memory_episodes` in the tree, so no other type is touched. Wired in nightly_cleanup_ops.
- **Existing readers:** every `FROM memory_episodes` reader (database.py 10889, 11118, 11162, 11289, 11332, 11364, 11709) filters by type or groups by it, so none is affected. The writer-health set gains the type; the heartbeat makes zero-fire detection meaningful.
- **Throttle arithmetic:** a ledger_state change bypasses the throttle. A key change waits for MIN_INTERVAL and is then written with the latest tuple, so it is discharged on a later evaluation. Heartbeat fires only on an unchanged key, and 0 disables it. The key leaves holders out (only L/R/unknown_reason), so holder churn does not drive rows. Correct per plan.
- **Trust isolation:** the series inputs are initialised before the try, the series call comes after `result` is built inside try/except, and `result` is unchanged (golden tests pass).
- **Accessor:** `ledger_diagnostics` wraps everything in try and returns `{}` with fresh lists. The sensor attribute path guards a None or missing getter. The two attributes are quantized.
- **Query script:** `mode=ro` URI, SELECT only.
- **Tests:** 57 passed and 1 skipped (4 cycle files), plus 22 passed (retention callsites + writer health), run on a clean `git archive` of 29f0aebc7. The shared worktree was mid-mutation from reviewer C (camera_census.py dirty, `drill_c_census.py`), and one RED there (`test_series_heartbeat_boundary`) came from that drill, not from the branch.
