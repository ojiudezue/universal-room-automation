# URA v5.109.14: NM alerts cycle 1 (life-safety floor, no void, page once, quiet home-awake security)

Card: NM-ALERTS-SIMPLICITY-1 (cycle 1 of 3; follow-up NM-MULTI-ALARM-REPEAT-1 ships as v5.109.15). Plan: `docs/planning/PLANNING_nm_alerts_cycle1_noise_and_no_void.md` (the contract). Tier 3. Probe:
`docs/planning/AUDIT_envoy_write_verify_convergence.md` (D7a answer NO: ladder only, no settle timer).

## What
- **D1 life-safety floor (INV-LS, INV-LS-OWNER).** Smoke / CO / water leak / freeze / any operator-added life-safety
  hazard at HIGH or above is never rate-limited by the token bucket (production, single-shot and dry-run sites), never
  silenced, and, on the legacy routing branch, reaches the first enabled channel with a handle even when every channel
  floor is above it (`route_reason=ls_floor_fallback`). If no recipient fired at all, the owner's phone gets it
  (`ls_owner_fallback`), a WARNING is logged and the Repairs issue `nm_no_life_safety_recipient` is raised. The issue
  clears on the next normal life-safety route or an options save that adds one. The owner joins the repeat/ack episode
  for CRITICAL and is dropped on ack.
- **D2 no void.** A non-life-safety alert that would have reached nobody (quiet hours, every channel closed or failed)
  is held for the recipient's morning summary (`bucket_outcome=held_for_summary`) instead of vanishing. Every
  recipient except a life-safety-only resident gets a morning summary timer; a non-digest recipient's summary carries
  held rows only and is silent when nothing is held. Failed sends (Pushover / Companion / iMessage now return a bool)
  no longer count as fired. A trip-wire (`stuck_signal` kind `nm_held_not_summarised`) fires if held rows are left
  unsummarised past 30 h.
- **D3 page once.** Only life safety takes the repeat/ack slot. Other CRITICAL alerts are sent once and acked.
  A restored non-life-safety slot is dropped at boot.
- **D4 home-awake security.** Security hazards while the house is home and awake (home_day, home_evening, waking,
  arriving, guest) go as one quiet push (first of companion, pushover) with no panel / TTS / lights / repeat
  (`matrix_branch=home_awake_quiet`).
- **D5 grouped summary.** Summary lines grouped by hazard and place, `×N (HH:MM–HH:MM)`, urgent first, house health last.
- **D6 out-of-box recipients.** A house that never saved the notifications form derives recipients from the registry
  (owner first; residents life-safety only; phone by mobile_app user_id + OS). A saved list (even empty) is used
  verbatim. Status attributes: `recipients_source`, `derived_recipients`, `derive_misses`, `derive_generation`,
  `derivation_suggestion`.
- **D7b re-grade.** Write-verification mismatch / reverted now HIGH; the same surface still diverged 3600 s after the
  first alert gives one CRITICAL `persistent_mismatch`; the self-heal loop stays CRITICAL. Generator running graded by
  grid state and the weekly exercise window (Tue/Wed 11:30-13:30 local).

## Options steps that write `nm_*` keys
`coordinator_notifications` (channel enables and floors), `coordinator_notifications_persons`,
`coordinator_notifications_quiet`, `coordinator_notifications_routing`, `coordinator_notifications_cooldowns`,
`coordinator_notifications_volume`. Once `nm_persons` is saved it is authoritative (INV-EXPLICIT); a channel enable
key absent from options uses the derived default (companion only).

## Knobs (rung 1, `notification_manager.py` / `energy_const.py`; kill-switch semantics)
`NM_HOLD_FOR_SUMMARY_ENABLED`, `NM_HELD_SUMMARY_DEFAULT_TIME`, `NM_HELD_LOOKBACK_H`, `NM_HELD_ROW_MAX_AGE_H`,
`NM_LS_FLOOR_FALLBACK_ORDER`, `NM_LS_OWNER_FALLBACK_ENABLED`, `NM_REPEAT_LIFE_SAFETY_ONLY`, `NM_HOME_AWAKE_STATES`
(empty = off), `NM_HOME_AWAKE_PUSH_ORDER` (empty = quiet without cap), `NM_DIGEST_GROUPING_ENABLED`,
`NM_DERIVE_DEFAULTS_ENABLED`, `NM_DERIVE_DEBOUNCE_S`, `WRITE_VERIFY_NM_CRITICAL_AFTER_S` (0 = never escalate),
`GENERATOR_EXERCISE_WINDOW`.

## Live criteria (prospective, from the plan)
- D0: the two read-only queries in plan §5 D0.
- D1: both houses show no `ls_floor_fallback` and no owner-fallback rows after deploy (both have companion at HIGH).
  A row there means a stored config is weaker than read. **The fresh-install / never-saved path is proven in-suite
  only** (`test_nm_out_of_box.py`, `test_nm_ls_floor.py`).
- D2: after the first night, `bucket_outcome='quiet_hours_suppressed' AND route_reason != 'pref_off'` since deploy = 0
  at both houses. Every `held_for_summary` audit row has a fallback row marked `delivered=2` by the next morning summary.
- D3: `[audit]` rows with `route_reason='repeat'` and a non-life-safety hazard since deploy = 0 at both houses.
- D4: the next daytime exterior_person at Madrone has an audit row with `matrix_branch='home_awake_quiet'`, channel
  `companion` only, first-fire rows `acknowledged=1`, no WhatsApp row, no `[audit] repeat` row.
- D5: the next Madrone summary has `×N` lines; rows marked `delivered=2` by that flush = sum of N.
- D6: both houses show `recipients_source=stored` and `derive_misses` = N_house (validator computes N_house before
  deploy from `.storage/person`, `.storage/auth`, `.storage/core.config_entries` and writes it here); routing
  unchanged (post-deploy companion share of HIGH rows matches pre-deploy).
- D7: over the first two weeks every write-verification CRITICAL row is a self-heal loop, a stand-down,
  `persistent_mismatch`, `hardware_noncompliance` (the battery proven to ignore the commanded reserve) or
  `pending_write_stuck_final` (the last rung of the pending ladder); `cloud_write_leg_unavailable` is HIGH. The next
  weekly generator exercise with the grid up produces one LOW summary row and no push.

## Known limits
- `test_nm_cycle_c2_fixup` remains a call-site count (16→25, each site named with its anchor test in the docstring),
  not a behavioural test. (The generator tick wire-in is now driven by `test_generator_regrade_tick.py`.)
- A second unacked life-safety CRITICAL takes the single repeat slot (pre-existing, review D-LOW-3): fixed by
  NM-MULTI-ALARM-REPEAT-1 (v5.109.15).
- New HA deprecation logged: `DeviceEntry.config_entries` read at notification_manager.py ~1747 (stops in HA 2027.10);
  fixed in v5.109.15.

## Validated
Partial, 2026-12-23 02:57 (Madrone restarted 02:52 on v5.109.14; Wigton installed, restart held until morning because
the house is asleep).

| Criterion | Result | Evidence |
|---|---|---|
| Install | PASS | `update.universal_room_automation_update` installed_version v5.109.14 at both houses; manifest v5.109.14 |
| Boot | PASS | No URA ERROR or traceback in the Madrone log after restart; only the usual boot transients (sensors unavailable for 60 s, camera resolver, HomeKit device limit) |
| D1 | PASS (so far) | 0 `ls_floor_fallback` / `ls_owner_fallback` rows since restart; Repairs `nm_*` issues: none |
| D3 | PASS (so far) | 0 `route_reason='repeat'` rows since restart |
| D6 | PASS, partly | `sensor.ura_notification_manager_notification_diagnostics` recipients_source=`stored`, derive_misses=2 (N_house not precomputed; recorded as observed) |
| D2, D4, D5, D7, Wigton | PENDING | need the first night, the next summary, a daytime exterior person and the Wigton restart; due on NM-ALERTS-SIMPLICITY-1 |
| D2 Madrone, first day (2026-12-24 02:00) | PASS (so far) | `quiet_hours_suppressed` non-pref_off = 0; 67 held rows `delivered=2`; 45 newer rows (from 12-23 23:58Z) wait for the next summary |
| D3 Madrone, first day | PASS | 0 `route_reason='repeat'` rows since the 12-23 02:57 restart |
| D4 | PENDING | Madrone away; needs a daytime exterior person with someone home |
| D5 | PENDING | line grouping (`×N`) not checked |
| Wigton | NOT RUNNING | installed, not restarted since 12-22 22:04 |
| Wigton (2026-12-25 09:32 restart) | PASS | restarted with the house awake (home_day since 06:01); manifest v5.109.16 (carries .14-.16); no URA ERROR/traceback in the error log; NM diagnostics `healthy`, recipients_source=`stored`, derive_misses=3; first 2 min after boot: 2 NM rows (1 `force_immediate_security_image`, 1 unrouted), no `ls_floor_fallback`/`ls_owner_fallback`; 12 URA sensors unavailable, all of them unavailable before the restart too (DPM off: dynamic-preset sensors; no generator; 85-reset outcome never fired) |
