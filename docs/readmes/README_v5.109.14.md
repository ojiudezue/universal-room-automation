# URA v5.109.14: NM alerts cycle 1 (life-safety floor, no void, page once, quiet home-awake security)

Plan: `docs/planning/PLANNING_nm_alerts_cycle1_noise_and_no_void.md` (the contract). Tier 3. Probe:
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
- D7: over the first two weeks every write-verification CRITICAL row is a self-heal loop, a stand-down or
  `persistent_mismatch`; the next weekly generator exercise with the grid up produces one LOW summary row and no push.
  See "Known limits" for write-verify alert types this cycle left at CRITICAL.

## Known limits
- Write-verify alert types `cloud_write_leg_unavailable`, `hardware_noncompliance`, `pending_write_stuck` (final) and
  `pending_write_standdown` were not regraded; the D7 Live criterion above may flag the first two (open question).
- The tick-loop call to `_dispatch_generator_alerts()` is not driven by a test (the enclosing tick is too large to
  drive); the method itself and its grading are.
- `test_nm_cycle_c2_fixup` count bump (16→24) was not converted to a behavioural test.

## Validated
(to be written back after live validation)
