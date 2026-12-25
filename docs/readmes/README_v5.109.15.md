# URA v5.109.15: NM multi-alarm repeat + stop-on-clear

Card: NM-MULTI-ALARM-REPEAT-1 (parent NM-ALERTS-SIMPLICITY-1).

Plan (contract): `docs/planning/PLANNING_nm_multi_alarm_repeat.md`. Tier 3. Plan reviews:
`docs/reviews/REVIEW_plan_nm_multi_alarm_{buildpredict,completeness,rereview,stop_on_clear}.md`.
Probe results (D0 / D0b): the plan's appendix.

## Invariant
INV-LS-MULTI: every unacknowledged life-safety alarm (smoke, CO, water leak, flooding, intruder, fire, freeze risk,
operator-added) is re-paged every round at its own cadence until it is acknowledged, NM is killed, the boot sweep
acks it as stale after Safety verifies its clear, or (smoke / CO / flooding only) Safety verifies it has cleared for the hold.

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
- **D4 boot.** An unacked life-safety alarm older than the recovery window (24 h) is acked with a `stale_on_boot` audit
  row only when Safety verifies it has cleared; if its sensor still reads the hazard, is offline, Safety is not ready
  yet, or the class always latches (water leak, intruder), it is kept and repeats (review D-M1, fail-safe). The newest
  alarm is loaded and the rest ride in the round. Disable/enable and resume reload the same way.
- **D5 trip-wire.** `nm.ls_alarm_unrepeated` (WARNING anomaly + one HIGH notice, re-notify hourly per alarm set) when
  an unacked life-safety alarm older than 120 s exists while NM is not repeating.
- **Message order.** When one alarm clears while another keeps repeating, the round message reads the live alarm
  first and puts the "All clear: ..." line last (review G).
- **Trip-wire notices** (`nm.ls_alarm_unrepeated`, `nm.ls_clear_unknown_persistent`, `nm.ls_alarm_unrouted`,
  `nm.ls_derive_failing`) are HIGH but bypass quiet hours. The "cannot verify its clear" notice names the offline
  sensor. A partial safe-word ack names who can stop the security alarm ("only Oji can stop this one").
- **Dry run** now writes its per-channel rows as `dry_run=1`, so dry-run alarms never join the alarm set.
- **Retention** never prunes an unacked, real CRITICAL row.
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

## Known limits
- A smoke/CO/flood alarm that survives a restart is judged clear by the current sensor-to-room mapping; the moved-detector guard covers only alarms raised since the last setup (plan, Accepted limit).
- **Stop-on-clear covers smoke, CO and flooding only.** Water leak, intruder, fire, freeze risk and operator-added
  hazards latch until ack. At Madrone the Kitchen smoke detector (Heiman) and the Laundry, Jaya Bedroom and Ziri bath
  leak sensors are offline, and the stale `..._ziribathroom_water_leak_2` global leak entry has no states, so Kitchen
  smoke and every house-wide flooding alarm can never stop on clear; they latch and send the "cannot verify" notice
  after 30 min. Fix: replace / re-pair those sensors and remove the `_2` entry from the Coordinator Manager config.
- **Wigton sees almost nothing new.** URA there has no smoke, leak or CO sensors, so stop-on-clear cannot fire;
  multi-alarm only matters if two intruder-class alarms are raised at once (they latch until ack).
- **No all-clear after a restart.** The paged-recipient list is in memory. If HA restarts mid-alarm and the alarm then
  clears, repeats stop with no "All clear" message.
- **Flooding relapse comes back as HIGH first.** After a flooding clear, a re-wet leak sensor raises water_leak HIGH;
  it escalates to flooding CRITICAL only after 15 min sustained or a second sensor (review D-L4).
- **A moved raiser blocks the clear.** If a sensor that raised an alarm is moved or removed mid-alarm, the alarm
  cannot clear on its own (unknown, latch). After a restart the raiser record is gone and the current mapping is used.

## Live validation (prospective)
- **Boot sweep:** D0 found 0 unacked non-audit life-safety keys at both houses, so the first boot writes 0
  `stale_on_boot` rows (`SELECT COUNT(*) FROM notification_log WHERE route_reason='stale_on_boot'` = 0).
- **No surprise auto-clears:** `route_reason='ls_cleared'` rows = 0 until a real alarm clears.
- **Diagnostics:** `sensor.ura_notification_manager_*` alert-state attributes carry `ls_other_count` = 0; NM
  diagnostics show `ls_other_alarms` = [], `ls_clear_verdicts` counters present.
- **Trip-wire silent:** no `nm.ls_alarm_unrepeated` / `nm.ls_derive_failing` anomaly rows after restart.
- **No deprecation warning:** the `DeviceEntry.config_entries` deprecation line from v5.109.14 is gone from the log.
- **Known latch-forever contributors (D0b):** kitchen smoke (Heiman), Laundry / Jaya Bedroom / Ziri bath leak sensors
  are unavailable, so a smoke alarm in Kitchen or any joined flooding alarm would verdict unknown and latch until ack
  (trip-wire after 30 min). Fix the devices; no code change needed.
- **In-suite only:** the multi-alarm path itself (two simultaneous life-safety alarms, promote, clear) is proven in
  `quality/tests/test_nm_multi_alarm.py`; it is not provoked live.

## Validated
Partial, 2026-12-23 04:29 (Madrone restarted 04:26 on v5.109.15; Wigton installed, restart at 08:15 with the house awake).

| Criterion | Result | Evidence |
|---|---|---|
| Install | PASS | manifest v5.109.15 at both houses (Marketplace refresh + update.install) |
| Boot | PASS | no URA ERROR/traceback from NM or Safety after restart; the only URA errors are Energy's charge_from_grid writes failing on Enphase cloud HTTP 502/503 (pre-existing since 03:02, unrelated; carded on EC-ENPHASE-CONNECTIVITY-RESILIENCE-1) |
| Stale sweep at boot | PASS | no unacked life-safety alarms existed (D0); `ls_other_count` 0, `ls_clear_verdicts` all 0, no NM Repairs |
| Diagnostics surface | PASS | `sensor.ura_notification_manager_notification_diagnostics` carries `ls_other_alarms`, `ls_other_count`, `ls_clear_verdicts`, `ls_cleared_total` |
| Deprecation fix | PASS (2026-12-24 02:00) | Loki: last `DeviceEntry.config_entries` warning 12-23 02:53:03 (previous version's boot); 0 since the 04:26 boot (21.5 h) |
| Wigton restart | NOT DONE | 2026-12-24 02:00: last start 12-22 22:04, Repairs `restart_pending_version_mismatch`; still running the older code |
| Wigton restart | DONE (2026-12-25 09:32) | restarted onto v5.109.16 with the house awake; no URA ERROR/traceback; `ls_other_count` 0, `ls_cleared_total` 0 (Wigton has no smoke/leak/CO sensors in URA, so stop-on-clear cannot fire there, as the Known limits say) |
| Two-alarm repeat / stop-on-clear | IN-SUITE ONLY | no live alarm to observe; proven by `test_nm_multi_alarm.py` (176) + mutation drills (review C + orchestrator: `test_slot_exit_with_stale_episode_touches_nothing`, `test_boot_keeps_old_alarm_while_flooding_still_wet` RED on neuter) |
