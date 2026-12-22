# URA v5.109.10: notification digests accept the time the settings form saves

Card NM-DIGEST-TIME-HHMMSS-1 (Tier 1). Review: `docs/reviews/code-review/nm_digest_time_hhmmss_review_A.md`.

## Why
The per-person digest time picker stores times as `HH:MM:SS`. The digest scheduler split on `:` and expected exactly two
parts, so a time saved from the form raised `ValueError`, the scheduler logged a warning and no digest was ever
scheduled for that person.

## What
- `notification_manager.py`: the morning and evening digest schedulers parse the time with the existing
  `_parse_hhmm` helper (`energy_pool.py`), which accepts `HH:MM` and `HH:MM:SS`. An unparseable value still logs the
  warning and skips, as before.
- No new settings, entities or stored data.

## Also in this release (tests only, no production change)
- SUITE-ORDER-POLLUTION-1: `quality/tests/_d7_isolation.py` restored a parent package's submodule attribute from the
  `sys.modules` snapshot, which could be a collection-time stub. After `_sighting_rig.import_real_modules` ran, the
  worker's `homeassistant.util.dt` became the stub and 137–238 later tests failed. The scope now snapshots the parent
  attributes on entry and restores those. Two new behavioural tests in `test_d7_donor_hygiene.py`.
- TEST-ORDER-LEAK-EC-EXPORT-EGRESS-1: EC export and egress time-zone tests patch the `dt` module the production code
  holds.
- Full suite on merged develop: 25731 passed, 122 skipped, 2 xfailed, 0 failed, 0 errors (3 min 53 s).

## Validated 2026-12-22 (installed and restarted at both houses ~10:25 CST)

| Criterion | Result | Evidence |
|---|---|---|
| Installed version | PASS | `manifest.json` reads v5.109.10 at Madrone and Wigton; `update.install` returned 200 at both |
| House state after restart | PASS | Madrone `away`, Wigton `home_day` (`sensor.universal_room_automation_house_state`) |
| No digest time-parse warning | PASS | 6000-line core log at each house after restart: zero lines containing "digest" |
| HH:MM:SS path live | in-suite only | Both houses' saved digest times are `08:00` / `18:00` (HH:MM, no seconds), so the new path is not exercised live until someone re-saves the time from the form. Covered by the cycle tests |
| Digest still delivers | pending | Madrone evening digest is enabled for 18:00 today; check `notification_log` after 18:00 (card due) |
