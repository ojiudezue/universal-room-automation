# URA v5.109.15: NM multi-alarm repeat + stop-on-clear

Plan (contract): `docs/planning/PLANNING_nm_multi_alarm_repeat.md`. Tier 3. Plan reviews:
`docs/reviews/REVIEW_plan_nm_multi_alarm_{buildpredict,completeness,rereview,stop_on_clear}.md`.
Probe results (D0 / D0b): the plan's appendix.

## Invariant
INV-LS-MULTI: every unacknowledged life-safety alarm (smoke, CO, water leak, flooding, intruder, fire, freeze risk,
operator-added) is re-paged every round at its own cadence until it is acknowledged, NM is killed, the boot sweep
acks it as stale, or (smoke / CO / flooding only) Safety verifies it has cleared for the hold.

## What
- **D1 one key, one reader.** Alarm key = (coordinator, hazard lower-case, location). New DAO
  `get_unacked_critical_episodes()` returns one row per key with no row cap (None on error, [] when empty), excluding
  audit and dry-run rows. The slot ack is now location-aware (smoke at Hallway no longer acks smoke at Kitchen).
- **D2 one combined message per round.** The slot's message plus "Also unacked: Smoke, Kitchen (12m); ..." (capped at
  5 names, then "and N more"). One send per channel per recipient, routed per recipient over the union of every
  alarm's routes. Cadence = the fastest cadence among all unacked alarms. All panel leases renewed every round.
- **D3 ack.** A trusted ack clears all (Q2). A conservative ack clears what it may; any remaining life-safety alarm is
  promoted into the slot (new episode) and keeps repeating. A non-security safe word acks smoke etc. and replies
  "Still repeating: Intruder, Hall (needs security authority)". Disarm does not ack intruder (Q4). An alarm logged
  during the ack's awaits keeps repeating.
- **D4 boot.** Unacked life-safety alarms older than the recovery window are acked once with a `stale_on_boot` audit
  row; the newest fresh one is loaded and the rest ride in the round. Disable/enable and resume reload the same way.
- **D5 trip-wire.** `nm.ls_alarm_unrepeated` (WARNING anomaly + one HIGH notice, re-notify hourly per alarm set) when
  an unacked life-safety alarm older than 120 s exists while NM is not repeating.
- **D7 stop on clear (Q1).** Smoke, CO and flooding stop when every contributing sensor reads clear continuously for
  300 s (Q7, D0b kept it). Unavailable sensors never clear (alarm latches; `nm.ls_clear_unknown_persistent` after
  30 min). Water leak and intruder always latch until ack. An all-clear goes only to people that alarm paged this boot,
  through quiet hours (Q6). The clear acks with a cutoff so a relapse logged during the ack stays live.
- **Deprecation fix.** Device-registry listener reads `DeviceEntry.config_entry_id` when present (falls back to
  `config_entries` on older HA); `config_entries` stops working in HA 2027.10.

## Knobs (module constants, review-gated)
`NM_LS_MULTI_ENABLED` (kill switch, False = pre-cycle behaviour), `NM_LS_STOP_ON_CLEAR`, `NM_LS_CLEAR_HOLD_S=300`,
`NM_LS_ALSO_LINE_MAX=5`, `NM_LS_ORPHAN_GRACE_S=120` (0 disables the trip-wire), `NM_LS_ORPHAN_RENOTIFY_S=3600`,
`NM_LS_RELOAD_RETRY_S=30`, `NM_LS_CLEAR_UNKNOWN_WARN_S=1800`, `NM_LS_ALL_CLEAR_NOTIFY`.

## Live validation (prospective)
- **Boot sweep:** D0 found 0 unacked non-audit life-safety keys at both houses, so the first boot writes 0
  `stale_on_boot` rows (`SELECT COUNT(*) FROM notification_log WHERE route_reason='stale_on_boot'` = 0).
- **No surprise auto-clears:** `route_reason='ls_cleared'` rows = 0 until a real alarm clears.
- **Diagnostics:** `sensor.ura_notification_manager_*` alert-state attributes carry `ls_other_count` = 0; NM
  diagnostics show `ls_other_alarms` = [], `ls_clear_verdicts` counters present.
- **Trip-wire silent:** no `nm.ls_alarm_unrepeated` anomaly rows after restart.
- **No deprecation warning:** the `DeviceEntry.config_entries` deprecation line from v5.109.14 is gone from the log.
- **Known latch-forever contributors (D0b):** kitchen smoke (Heiman), Laundry / Jaya Bedroom / Ziri bath leak sensors
  are unavailable, so a smoke alarm in Kitchen or any joined flooding alarm would verdict unknown and latch until ack
  (trip-wire after 30 min). Fix the devices; no code change needed.
- **In-suite only:** the multi-alarm path itself (two simultaneous life-safety alarms, promote, clear) is proven in
  `quality/tests/test_nm_multi_alarm.py`; it is not provoked live.
