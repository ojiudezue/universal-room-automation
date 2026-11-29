# Review B: census awareness series (ship 1: D0, D1, D2c)

Branch `feature/census-awareness-series` @ 29f0aebc7. Diff base: merge-base with develop = 416ea0d9d (three-dot).
Framing B: async, lifecycle, races, restart, and INV-TRUST-IDENTICAL.

Docs read: `SENSOR_FLEET_CLASSES.md` in full. `PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md`: only the first ~49 KB of 198 KB
(the census deconfliction / crossing ledger / stream-health sections). The rest was not read. No finding here depends on it.

Test environment note: the shared worktree had uncommitted drill mutations from the framing-C reviewer
(const.py, crossing_vision.py, nightly_maintenance.py), so tests run there failed at random. I re-ran the targeted
files in a clean detached worktree at 29f0aebc7: `test_census_awareness_series`, `test_census_trust_golden`,
`test_crossing_ledger_diagnostics`, `test_census_awareness_surface`: 57 passed, 1 skipped. That worktree has since been removed.

## INV-TRUST-IDENTICAL (VISION_LEADS False): HOLDS
- `camera_census.py:7024` builds `result` before the series runs. `_series_note` (7037) sits in its own try/except
  and only reads `cv.ledger_diagnostics()` (plain-attribute reads, returns a fresh dict, never raises),
  `_d1_boot_settle_done()` (read only) and locals. It writes only `_series_*` fields that no trust path reads.
- Initialising `guest_vis, healthy, cv` before the try (7003) does not change any value the try or except produces.
- `ledger_diag` / `snapshot(holders_shown=5)` is the same slice at the shipped value. The extra keys go only to
  display attributes. The People Around attributes are display only.
- I found no legal repro that changes the census payload, `census_snapshots`, AWAY inputs, the guest gate or `aware_guests`.

## Async / lifecycle
- Task tracking (7145): owned set plus a done-callback discard, and at most one task in flight. `_series_pending` can
  only be set while the in-flight task is suspended inside its await. The swap
  `current, pending = pending, None` and the loop exit run with no yield, so no pending row is stranded. Holds.
- Cancel on unload without gather (6062, called from `__init__.py:5907`): this is safe. The row is observational, a
  cancelled insert is atomic in SQLite, and the cancel matches the existing `_backfill_tasks` pattern. The torn-down
  flag stops new spawns. Every setup builds a new `PersonCensus` (`__init__.py:2953`), so the permanent flag cannot
  block a reloaded instance.
- No await on the census path: `_apply_enhanced_house_census` runs on the loop inside the async
  `_async_update_census_locked` (1824), and `hass.async_create_task` is called from loop context. Holds.
- Write load: at most one row per 60 s, plus state transitions and an hourly heartbeat. The write goes through
  `log_memory_episode`, the existing direct-connection writer with `window_dedup=False`, the correct choice here.
  There is no per-tick write and no queue pressure (the optimizer-flood shape needs a per-cycle write; this has none).
- Restart: the series state is RAM only, so the first evaluation writes `reason=first` with `in_boot_window` tagged.
  Holds.
- Recorder: `ledger_unknown_reason` and `ledger_last_anchor_kind` change only on ledger state or anchor transitions,
  and they are evaluated only when the sensor writes for other reasons. They add a states row only on those rare
  changes. The volatile fields are on the already-churning, unrecorded `crossing_ledger` attribute. Holds.

## Findings
| SEV | Site | Issue | Class |
|---|---|---|---|
| LOW | `database.py:10728` | The prune predicate `episode_type = ? AND started_at < ?` cannot use `idx_episodes_node_type (node_id, episode_type, started_at)` because its leading column is `node_id`. The result is a full `memory_episodes` scan every night inside a write transaction, which blocks other writers for the length of the scan. Fix: add `node_id = 'census:house'` to the predicate (the row's only writer node). The writer-health COUNT at 11700 already does the same full scan, so this is precedent and not a regression. | DB write-lock duration |
| LOW | `const.py` MEMORY_WRITER_BACKED entry | On an install where the enhanced census is off, or where no camera manager exists, the series writes zero rows, so the writer-health trip-wire raises a false zero-row anomaly. It is not switch-gated, and the reason is documented (R1-L2). Consider gating it on `_is_enhanced_census_enabled`, or accept it. | Observation-mode gating (#23) |
| LOW/info | `camera_census.py:7145` | When a write is in flight, a pending `state_transition` row (the only row carrying `holders`) can be replaced by a later `change` row and is lost from the series. Census ticks are seconds apart and a write takes milliseconds, so this is effectively unreachable. | Suppression needs a discharge |
| LOW/info | `camera_census.py` `_d1_boot_settle_done` | When the CM manager or presence is absent (a mid-reload) the function returns True, so a boot-adjacent row reads `in_boot_window=False`. The error is in a label only. | none |

## Verdict: SHIP
There is no CRITICAL, HIGH or MEDIUM finding. I recommend fixing the prune predicate LOW in-cycle (one line).
