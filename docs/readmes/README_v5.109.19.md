# URA v5.109.18: Enphase write resilience (battery witness, one page per episode, CFG backoff)

Card: EC-ENPHASE-CONNECTIVITY-RESILIENCE-1

Plan (contract): `docs/planning/PLANNING_ec_enphase_write_resilience.md` (D0 results amended). Acceptance fixture:
`docs/planning/AUDIT_cfg_outcome_fixture.md`. Tier 3. Scope D1, D2, D3, D5; D4 parked as EC-BREAKER-PHYSICS-HOLD-1;
DTG and `force_redispatch` out of scope; strategy flap is a non-goal (carded separately).

Operator direction (2026-12-25): "make sure #4 is right, #2 needs a backoff for sure and the paging needs to be curbed
depending on the severity and whether the solution materializes eventually"; "Page once. Page when resolved";
"Choose a reliable and appropriate backoff algorithm".

## Invariants
- **INV-W1:** a change of commanded CFG value is always sent on the tick it is decided (no backoff, no cloud hold).
- **INV-W2:** same-value CFG re-sends per episode follow +5/+15/+35/+75 min then hourly; at most 4 in the first hour.
- **INV-W3:** per write episode at most one first page, one S2-to-S1 escalation, one close notice, one summary line.
- **INV-W4:** the gate only suppresses; a suppressed re-send stamps the CFG intent ledger and records no dispatch
  outcome, churn count or verify schedule.
- **INV-W5:** no `never_landed` while any sample in the window is missing or undecided.
- **INV-W6:** all kill knobs at kill = pre-cycle behaviour (legacy test files run pinned to the kill knobs).

## What changes
- **D1 battery witness for charge-from-grid.** `cfg_outcome` from Envoy B/N/S each verify sweep (grid-charging at
  max(0, B-S) >= 3 kW; not grid-charging at max(0, min(B, N)) < 1 kW). Rollback = cloud switch flips after the
  landing with no URA send, plus two battery samples; URA's own `off` supersedes the episode and can never read as a
  rollback. Reserve headroom is judged at verdict time.
- **D2 episodes and bounded paging.** Hazard `envoy_write_episode`. Stakes S1 (peak/mid-peak OFF stuck, storm
  pre-charge ON, protected reserve floor) page CRITICAL; S2 (top-up > 10 pts short, reserve raise) page HIGH; S3
  silent. Close notice is quiet. Landed-late is a summary-only line (new `summary_only` argument on NM
  `async_notify`). Episode CRITICALs do not run the repeat engine. Cloud-verifier signals on CFG/reserve feed the
  episode; `write_churn`, `ev_toggle_tripwire`, `hardware_noncompliance` and `storage_mode` page as before.
- **D3 CFG re-send backoff.** Gate in `_execute_service_action` (covers every caller). Capped exponential
  (BASE 300 s, FACTOR 2, CAP 3600 s), no jitter, reset on landed. Held while `enphase_ev` reports cloud unreachable
  or a future `cloud_backoff_ends` (entities resolved by registry platform + translation_key). Precedence: value change
  > cloud hold > rollback re-send > stakes-rise bypass > slot > suppress. `battery_settings_update_debounced` is a wait.
- **D5 display.** Strategy attributes `cfg_outcome`, `cfg_outcome_at`, `write_episode`; anomaly rows
  `write_episode_open` / `write_episode_close`; trip-wire `cfg_outcome_witness_silent` (ON on 3 nights in 7 with no
  decisive outcome).

## Knobs (rung 1, `energy_const.py`)
See plan §6. Kill values: `DEFAULT_CFG_RESEND_BASE_S <= 0`, `WRITE_EPISODE_PAGING_ENABLED = False`,
`DEFAULT_CFG_OUTCOME_CHARGE_W <= 0`, `CFG_RESEND_RESPECT_CLOUD_BACKOFF = False`, `CFG_ROLLBACK_IMMEDIATE_RESEND =
False`, `CFG_STAKES_RISE_BYPASS = False`, `WRITE_EPISODE_S1_REPEAT_UNTIL_ACK = True`,
`DEFAULT_CFG_WITNESS_SILENT_NIGHTS <= 0`.

## Build notes (interpretations reviewers should check)
- Samples come from the 5-min verify sweep, so the 240 s OFF window is shorter than the cadence: `landed_late` needs
  positive evidence (an opposite sample after the window); otherwise the first pass is `landed`.
- The verdict window starts at the episode's latest send (plan D1), so under the backoff `never_landed` for a
  stuck write arrives 30 min after the latest slot send (about +65 min from open), not +30 min.
- Slots have no tick-jitter tolerance (plan specifies none). With a 300 s strategy tick, a tick at +297 s misses
  slot 1 and the re-send happens on the following tick.
- A landed verdict resets the schedule, so a self-heal re-send after a rollback may land without paging.
- The close notice is the paged severity with `quiet=True` (NM has no INFO severity on this path).

## Live Validation (prospective)
- **D1:** next CFG charge: `cfg_outcome` = `landed` within 8 min of the ON dispatch. `undecided_no_power` while all
  three Envoy inputs are fresh means the wiring is broken.
- **D2:** one-shot `notification_log` query at disposition: CRITICAL rows with hazard `envoy_write_verification` or
  `envoy_write_episode` <= count of S1 episodes in the anomaly log; baseline 119 in 30 d.
- **D3:** next failed CFG write: HA log `Energy: executed switch.turn_*` lines at +0/+5/+15/+35 min, DEBUG
  suppression lines between.
- **D5:** attributes `cfg_outcome`, `cfg_outcome_at`, `write_episode` present and non-null after the first CFG
  dispatch post-restart.
