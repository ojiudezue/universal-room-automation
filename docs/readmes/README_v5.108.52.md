# v5.108.52 — Crossing list restore timezone fix (Tier 1)

Card: **EGRESS-CROSSING-RESTORE-TZ-1** (found in the ura-v9 phone screenshot pass, 2026-12-05). Tier 1, one review (SHIP): `docs/reviews/code-review/v5.108.52_crossing_restore_tz.md`.

## What
`sensor.universal_room_automation_persons_entered_today` and `_persons_exited_today` keep an
`entries` list of `{person_id, time, egress_camera}`. Entries rebuilt from the database now carry
the same time format as live entries: a tz-aware local ISO string.

New helper `_db_ts_to_local_iso` in `sensor.py` parses the DB string, attaches UTC when naive,
converts with `dt_util.as_local`, and returns `.isoformat()`. A None or unparseable value returns
None and never raises. It is applied at all three DB-rebuild sites:
- `PersonsEnteredTodaySensor.async_added_to_hass` (boot restore)
- `PersonsExitedTodaySensor.async_added_to_hass` (boot restore)
- `PersonsExitedTodaySensor._async_reread_exits` (re-read after exit-identity backfill)

The DB column and the live append path are unchanged.

## Why
`person_entry_exit_events.timestamp` is naive UTC (`datetime.utcnow().isoformat()`). Live appends
use `egress_timestamp.isoformat()` from transit_validator, which is tz-aware local. After every
restart, and after every exit backfill, the list mixed the two shapes. Displays parsed the naive
strings as local time, five or six hours off. Live example on 2026-12-05: `2026-12-05T23:19:01.741629`
showed as 11:19 PM; the crossing happened at 5:19 PM CST. The old code comment claiming the
restore and live paths produced "byte-identical" dicts was wrong and has been corrected.

Other readers checked: `LastPersonExitSensor`'s backfill re-read reads only `person_id` from the
rows, so no raw DB timestamp reaches an attribute there.

## Acceptance
- Restored naive-UTC row `2026-12-05T23:19:01.741629` yields `2026-12-05T17:19:01.741629-06:00`
  under America/Chicago (same UTC instant).
- Restore followed by a live append gives a list with consistent offsets, in time order.
- Bad/None timestamps yield None.
- Tests: `quality/tests/test_egress_display_reread_and_tz.py`
  (`test_helper_converts_naive_utc_and_tolerates_bad_values`,
  `test_entered_initial_restore_time_is_local_aware`, `test_exited_initial_restore_time_is_local_aware`,
  `test_exited_reread_time_is_local_aware`, `test_entered_restore_then_live_offsets_consistent`).
  Two oracles in `test_person_awareness_layer_ship3a.py` that pinned the old naive shape were updated.
- Mutation: reverting each of the three sites individually turns its named test red.

## Live
After restart, every `entries[].time` on both sensors carries a UTC offset, and the latest entry
time is at or before now.

## Validated 2026-12-05 (restart 18:48 CST, house state guest)

| Criterion | Result | Evidence |
|---|---|---|
| Restored entries carry an offset | PASS | entered 12 of 12 and exited 13 of 13 `time` values end in `-06:00` |
| Same instant, local wall time | PASS | latest entered `2026-12-05T17:19:01.741629-06:00`; it was `2026-12-05T23:19:01.741629` before the fix |
| Latest entry ≤ now | PASS | 17:19 and 16:59 against now 18:49 |
| Display | PASS | ura-v9 Security "Today at the doors" lists 5:50 / 5:19 / 4:59 PM, in order |
