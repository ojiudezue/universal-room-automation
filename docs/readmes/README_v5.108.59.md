# v5.108.59 — Music following skips Spotify Connect on the MA path, number-knob double unsubscribe, outage ledger cloud timeout

**Cards:** MF-SPOTIFY-CONNECT-MA-PATH-1, DP-NUMBER-DOUBLE-UNSUB-1, EC-OUTAGE-LEDGER-CLOUD-SWEEP-TIMEOUT-1 (all Tier 1).
Built and reviewed by the 12-14 overnight pass as `candidate/overnight-1214` (each card: one adversarial review, SHIP,
0 CRIT/HIGH/MED), merged into develop 12-14.

## What

- **Music following no longer fails on Spotify Connect** (MF-SPOTIFY-CONNECT-MA-PATH-1). `_resolve_path` took the
  Music Assistant path whenever an MA twin was merely playing, so a WiiM playing Spotify Connect failed in MA on every
  room move. The MA branch now takes only a qualified twin (`app_id == music_assistant` or a non-empty
  `active_queue`); otherwise it returns `PATH_NOT_TRANSFERABLE` with reason `app=<app_id>`, and
  `_transfer_then_release` stops before any side effect. Covers move and extend.
- **Four number knobs stop double-unsubscribing** (DP-NUMBER-DOUBLE-UNSUB-1). The deferred-push knobs at
  `number.py` 1587, 1850, 3427 and 4214 registered `unsub_holder[0]` with no `_safe_unsub` guard, so every reload logged
  `Unable to remove unknown dispatcher`. The guard their siblings already use is now copied to all four.
- **Outage ledger cloud sweep gets time to finish** (EC-OUTAGE-LEDGER-CLOUD-SWEEP-TIMEOUT-1). `OUTAGE_SWEEP_TIMEOUT_S`
  30 -> 120 s (a cold read measured 27.9 s; 12-13 21:37 still timed out). The sweep is a single-flight background task
  cancelled on unload, so the longer budget never holds reload or stop. Backfill of 12-01/12-04/12-08 not built
  (SIMPLIFY).

## Tests

New `test_dp_number_double_unsub.py` (8, parametrized over the 4 sites, each site mutation-drilled red);
`test_ec_outage_ledger.py` +1 (`test_outage_sweep_survives_cold_read_slower_than_old_30s`, red at 30 s);
`test_music_following_repair.py` +4 (Spotify skip, app_id MA, active_queue qualifies, extend skip; qualifier and caller
check both drilled). Cycle files 274 passed. Overnight full-suite name-diff vs develop: 0 NEW failures.

## Validated 2026-12-14 (restart 17:29:12, up 17:32:21 CST, house home_day throughout)

| Criterion | Result | Evidence |
|---|---|---|
| Release installed | PASS | `update.universal_room_automation_update` installed v5.108.59; config check `valid` (5 pre-existing `fan` yaml warnings) |
| Clean boot | PASS | Loki URA ERROR/Traceback since 17:29:15: 2 lines, both shutdown-time (`write worker is closed`); none after start |
| House state survives restart | PASS | `sensor.universal_room_automation_house_state` home_day before and after |
| Outage sweep no longer times out | PASS | Loki `outage sweep` lines 17:29-17:41 = 0 (covers 300 s delay + 120 s budget). The two prior boots each logged `outage sweep failed (no rows written): TimeoutError()` (12-12 23:03:34, 12-13 21:37:42). The success INFO line is below the log level, so it is not visible |
| Number knobs: no double-unsub warning | PASS, not discriminating | 0 `Unable to remove unknown dispatcher` lines since restart, but Loki (10 days) never held a knob-site line before the fix either; the 12-05 evidence came from HA system_log. Proven in-suite (8 tests, per-site drills) |
| Music following Spotify Connect skip | PENDING (organic) | Needs a Spotify Connect room move; in-suite 4 tests |

**Finding:** all 7 dispatcher warnings in Loki over 10 days name
`RoomOptimizationHealthSensor.async_added_to_hass._on_finding`. The same double-unsubscribe shape sits at two sensor
sites this release did not touch (`sensor.py` ~19514 and ~20083: unsub both in `_signal_unsubs` and `async_on_remove`).
Recorded as a residual on DP-NUMBER-DOUBLE-UNSUB-1 for the next bundle.

## Live validation (prospective, as written pre-deploy)

- **Number knobs:** no `Unable to remove unknown dispatcher` line in Loki after the restart.
- **Outage ledger:** the boot sweep ~5 min after restart logs no `outage sweep failed ... TimeoutError()`.
- **Music following:** next Spotify Connect room move logs `source_not_transferable` reason `app=spotify`, with zero
  `ma:HomeAssistantError` rows (organic).
