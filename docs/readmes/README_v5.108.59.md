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

## Live validation (prospective)

- **Number knobs:** no `Unable to remove unknown dispatcher` line in Loki after the restart.
- **Outage ledger:** the boot sweep ~5 min after restart logs no `outage sweep failed ... TimeoutError()`.
- **Music following:** next Spotify Connect room move logs `source_not_transferable` reason `app=spotify`, with zero
  `ma:HomeAssistantError` rows (organic).
