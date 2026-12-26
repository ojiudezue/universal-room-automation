# PLANNING: Enphase write resilience (outcome witness, re-send backoff, outcome-aware paging)

Card: EC-ENPHASE-CONNECTIVITY-RESILIENCE-1. Written 2026-12-25 by ura-planner. Status: DRAFT, needs two Tier-3 plan
reviews and operator go before build.

Operator direction (verbatim, 2026-12-25): "Ok and make sure #4 is right #2 needs a backoff for sure and the paging
needs to be curbed depending on the severity and whether the solution materializes eventually".
- #4 = the outcome witness (R3 in `PLANNING_ec_enphase_resilience_and_p1_adjust.md` §6), never built.
- #2 = the fixed 5-min re-send with no backoff (CFG self-heal, `energy_battery.py:8715-8835`).
- Paging = audit gap G1 (7-25 CRITICAL rows per episode, 119 CRITICAL "Envoy write" rows in 30 days).

HVAC and presence state-of-play docs: not read, not touched (energy only).

---

## 0. Answer first

1. **Probes ran (§2).** The native Envoy battery-power sensor is a good outcome witness for charge-from-grid (CFG).
   When a CFG `on` lands at night the battery charges at about 16 kW within 0.5-1.2 min (9 of 9 landed edges).
   The stream witness the old R3 assumed has zero recorder points this window (unavailable since 12-23), so R3 uses
   the native sensor, not the stream.
2. **CFG only charges up to the reserve.** In every window, charging stopped at the reserve level. So a CFG `on`
   with SOC at or within 1 point of the reserve produces no physics, and the witness must abstain there. This
   also re-explains two of the nine "rollbacks" in the audit: 12-19 02:49 (SOC 48, reserve 49) and 12-25 03:28
   (SOC 46, reserve 47) reached the reserve in one tick, so the next tick's `off` was probably URA's own, not
   Enphase. D0 confirms this against URA's ledger before the rollback count drives anything.
3. **Off lags physics by up to 6 min at night.** On 12-22 the cloud switch read `off` at 02:41:49, but the battery
   kept charging at 16 kW for 6 more minutes. That is a measured breaker exposure: an EV resumed in that gap
   stacks 16 + 7.4 + base kW. D4 adds a tighten-only physics leg to the breaker chokepoint.
4. **Config-first (§1.4):** no URA knob fixes rollbacks or 502s. There is one Enphase-side hypothesis worth an
   operator look before build (CFG schedule count is 0 while CFG is used as a manual toggle). It does not block
   the build: backoff and paging are needed whatever the rollback cause is.

---

## 1. Institutional context verified

### 1.1 Documents read
| Doc | Use |
|---|---|
| `docs/planning/AUDIT_enphase_cloud_prior_art.md` (full) | A1-A15 inventory, G1-G8 gaps, rollback table, 502 census |
| `docs/planning/PLANNING_ec_enphase_resilience_and_p1_adjust.md` §0 F8, §2, §6 R0-R6, §9 knobs | P1/P2 definitions, R3 design, knob names `DEFAULT_CFG_OUTCOME_WINDOW_S` / `_CHARGE_W` |
| `docs/readmes/README_v5.109.17.md` (gentle life-safety repeats) | Repeat conventions; energy is NOT life-safety, CRITICAL still repeats in the generic engine |
| Card `EC-ENPHASE-CONNECTIVITY-RESILIENCE-1` (`kanban.data.yaml:2068+`): `operator_2026_12_25_direction`, `refinement_2026_12_25`, `prior_art_2026_12_25`, `INSTANCE_2026_12_25_overnight`, `INSTANCE_2026_12_23_cloud_502`, `INSTANCE_2026_11_14_real_revert`, `INSTANCE_2026_10_23_reserve_stuck_98`, `INSTANCE_2026_10_22..10_31` (stale-cloud false CRITICALs), `INSTANCE_2026_10_14_reserve_pending_episode`, `operator_guidance_2026_10_04` ("stream must make commanding STRONGER ... never weaker"; extend, never replace), `operator_fact_2026_10_05` | Episode history and constraints |
| Memory index lines: `reference_ec_reserve_verifiable_backout_knob`, `project_battery_soc_envoy_not_span`, `project_charge_onset_correct_site`, `feedback_suppression_needs_discharge`, `feedback_alert_latency_over_precision` | Constraints; suppression needs a discharge (here: the episode close page) |

Skills `ura-energy-strategy-reference` / `ura-energy-invariants-campaign`: not loaded in this pass; their rules that
apply (route through `_result`, never a second reserve emitter, `_floor_reserve` untouched) are honored by design:
this cycle emits no new reserve or CFG values. Reviewers should load both.

### 1.2 Code surveyed (file:line on develop @ 568a14e32)
| Site | What |
|---|---|
| `energy_battery.py:8715-8800` | CFG ON self-heal: `current_cfg is not True` with intent ON appends `switch.turn_on` every tick; degraded-telemetry suppression at :8733 |
| `energy_battery.py:8800-8835` | CFG OFF self-heal: appends `switch.turn_off` every tick while cloud reads ON |
| `energy_battery.py:7484` | Inclement de-escalate `switch.turn_off` on CFG |
| `energy_battery.py:8494`, `:9174` | Reserve `number.set_value` (strategy path; `force_redispatch` from the pending ladder) |
| `energy_battery.py:2559-2600` | `battery_power` / `battery_power_w` (sign: + charging; freshness gate `DEFAULT_BATTERY_POWER_MAX_AGE_S`; kW to W) |
| `energy.py:8691` | `_execute_breaker_safe_dispatch` (breaker chokepoint) |
| `energy.py:11840-11905` | Dispatch tap: reserve row + `_note_battery_dispatch_outcome` + `verifier.schedule`; CFG branch :11881, intent ledger `_stamp_cfg_ledger` (fail-closed) |
| `energy_write_verify.py:54-83` | STATUS_* incl. `DISPATCH_FAILED`, `CLOUD_STALE`, `DISPATCH_DEFERRED` |
| `energy_write_verify.py:297, 1665-1740` | `_deferred_episode_open` latch, `record_dispatch_failed` |
| `energy_write_verify.py:740-800` | `cloud_write_leg_unavailable` 3-cycle trip + 6-cycle backoff idiom |
| `energy_write_verify.py:1392-1425` | HIGH first alert, then one CRITICAL `persistent_mismatch` after `WRITE_VERIFY_NM_CRITICAL_AFTER_S` |
| `energy_write_verify.py:1742-1775` | Churn trip-wire |
| `energy_write_verify.py:2830-2960` | Pending-write ladder (reserve only) and `force_redispatch` |
| `energy_const.py:481-483, 614, 747-749` | Verify window 900 s, CRITICAL-after 3600 s, churn 12/h |

### 1.3 REUSE / BUILD per proposed piece
| Piece | Verdict | Evidence |
|---|---|---|
| Outcome physics feed | **REUSE** `BatteryStrategy.battery_power_w` (`energy_battery.py:2576`) and `solar_production` (:2547), SOC resolver, local reserve witness `sensor.envoy_*_reserve_battery_level` (already the reserve witness, A10) | Stream path NO-GO: `sensor.envoy_stream_battery_power` 0 recorder points 12-18..12-25 |
| Outcome classifier `_classify_cfg_outcome` | **BUILD** (no `outcome_witness` symbol in code; audit "Not built" grep) | Lives in `energy_write_verify.py` beside the existing CFG verify record |
| Episode record (surface, value, opened_at, attempts, outcome, paged_level) | **EXTEND** `_deferred_episode_open` (`energy_write_verify.py:297`) from a set to a per-surface record; same latch semantics | G1 recommendation |
| Re-send backoff | **EXTEND** the `cloud_write_leg_unavailable` backoff idiom (`:740-800`) into a per-(surface, value) stepped gate; one gate site at the dispatch tap | G2 recommendation; no existing per-value resend gate (grep `backoff` in `energy*.py`: only `:740-800` and pending-ladder cool-off) |
| Severity classification | **BUILD** small pure function `_episode_severity(surface, value, ctx)`; context REUSES TOU period (`energy_tou`), inclement floor, EVSE hold state already on the strategy | No severity-by-context helper in `energy_write_verify.py` (grep `severity` hits are literal strings) |
| Page dispatch | **REUSE** the verifier's existing NM call path and the `severity="high"` / `"critical"` strings; no new NM API | `energy_write_verify.py:795, 1091, 1392, 1422` |
| "Landed late" summary line | **REUSE** existing daily-digest / summary channel used by NM `held_for_summary` (README_v5.109.17 counts) | Exact NM entry point to be cited by builder (verify; do not invent) |
| Cloud-health sensor `sensor.enphase_cloud_hacs_service_status` | **NOT USED as a gate** (audit: flaps ok/degraded every 15 min; `cloud_reachable` stayed on through the 502s). Recorded as an advisory attribute on the episode only | §1.4 |
| Strategy sensor attributes | **EXTEND** existing `last_verified_write_charge_from_grid` attribute family on `sensor.ura_energy_coordinator_battery_strategy` with `cfg_outcome`, `write_episode` | Named in old R3 Live criterion |
| New CONF_* fields | **NONE.** All numbers are rung-1 module constants (§6) | Config-flow minimization |

### 1.4 Config-first check (live values read 2026-12-25 ~18:04 CST, read-only ssh ha recorder)
| Setting | Live value | Bearing |
|---|---|---|
| `sensor.iq_battery_hacs_battery_mode` | `Self-Consumption`, `hide_charge_from_grid: true`, `charge_from_grid_allowed: null` | Enphase hides the CFG control in the app payload; `enphase_ev` decides availability from `cfgControl.show` first (`enphase_ev/coordinator.py:8046-8080`). Unknown whether this relates to rollbacks. |
| `sensor.iq_battery_hacs_battery_cfg_schedules` | `0` schedules | URA drives CFG as a bare toggle with no CFG schedule window. **Hypothesis H-SCHED (unverified):** the gateway/cloud re-asserts "no CFG window" a few minutes after a bare toggle. Operator check O1. |
| `sensor.iq_battery_hacs_battery_dtg_schedules` | 1 schedule 16:00-20:00, `enabled: false` | Disabled; not a rollback source unless re-enabled |
| `sensor.envoy_482543015950_battery_scheduler_mode` | `Zero Net` | Local gateway scheduler mode; informational |
| `sensor.enphase_cloud_hacs_service_status` | `ok` (flapped 12-22..12-24 per audit) | Advisory only |
| `switch.envoy_482543015950_battery_maintenance` | `off` | Not a source today |
| URA knobs | Only `DEFAULT_BATTERY_WRITE_CHURN_MAX_PER_H` (alert), `WRITE_VERIFY_NM_CRITICAL_AFTER_S`; nothing governs re-send cadence or paging per episode | Code needed |

Operator actions (no code; do these whatever the build decision):
- **O1:** In the Enphase app, look at Battery > Charge from grid: is a schedule required or shown, and does the
  installer profile allow CFG without one? If a CFG window covering 00:00-06:00 is allowed while URA still toggles
  the switch, test it for 2 nights. Falsifier: rollbacks continue with a window set.
- **O2:** Confirm the gateway reports to Enphase (it has since 12-24 00:11 per the card) and leave it alone.
Why code is still needed: even with zero rollbacks, a 502 episode (12-23: 21 blind re-sends, 105 min) and the
paging volume are URA-side behavior that no setting changes.

### 1.5 Prior planning docs consulted
`PLANNING_ec_enphase_resilience_and_p1_adjust.md` (R0/R3/R2/R6, knobs), `AUDIT_enphase_cloud_prior_art.md`,
`PLANNING_nm_repeat_schedule_gentle.md` (via its README). Filenames skimmed: `PLANNING_envoy_write_verification_and_redundancy`,
`PLANNING_enphase_cloud_reliance`, `PLANNING_ec_source_failover_class`.

---

## 2. Measure before build: probes run (read-only recorder, `mode=ro`, 2026-12-18 04:12 to 12-25 18:04)

### P1 (stream sign/scale): NOT RUNNABLE, stream path NO-GO
`sensor.envoy_stream_battery_power` has 0 numeric points in the recorder window (unavailable since 12-23; the card
already marked the stream NO-GO). P1 is retired for this cycle. The witness uses the native sensor
`sensor.envoy_482543015950_current_battery_discharge` (unit `kW`, positive = discharging; URA negates it, so
`battery_power_w` is + charging). Sign confirmed by physics: during landed CFG windows the raw value goes to
-16.1 kW while SOC rises (12-22 02:31 SOC 30 to 36 in 10 min).

### P2 (time to effect after CFG on/off): RUN
66 edges on `switch.iq_battery_hacs_charge_battery_from_grid` (the local Enpower switch has 0 edges: it is dead, as
expected on fw 8.x).

| Measure | Result |
|---|---|
| CFG `on` landed (SOC below reserve by > 1 pt), time to raw ≤ -1.0 kW | 0.0-1.2 min, n=9 (night and afternoon) |
| Charge power once landed | -15.9 to -16.2 kW (min over window), every case |
| Idle noise with CFG on but no charge | -0.05 to -0.18 kW |
| CFG `on` with SOC within 1 pt of reserve | no charge (12-19 02:49 SOC 48/res 49; 12-25 03:28 SOC 46/res 47; 12-23 03:02 SOC 48/res 48) |
| CFG `off`, time until charging stops (night, solar 0) | 0.1 / 0.2 / 6.0 min (12-22 02:41: 16 kW for 6 min after the cloud read off) |
| CFG `off` with solar present | 0.4-11.9 min, confounded by solar; witness abstains there |
| Charging stops on its own at the reserve | every landed night window (12-23 02:31 charged until SOC 48 = reserve, 02:58) |

Implications:
- Landed threshold `DEFAULT_CFG_OUTCOME_CHARGE_W = 3000` W: 15x above idle noise, 5x below landed power.
- Landed window `DEFAULT_CFG_OUTCOME_WINDOW_S = 300` (max observed 1.2 min + one 5-min tick of poll lag margin is
  inside it; the Envoy poll is ~60 s).
- Late window `DEFAULT_CFG_OUTCOME_LATE_S = 1800` (matches the 900 s verify window x2; a write that lands after
  this is treated as never landed for paging, and closes as late if it lands later anyway).
- Abstain when reserve - SOC < `DEFAULT_CFG_OUTCOME_MIN_HEADROOM_PCT = 2`, when `battery_power_w` is None (stale or
  unavailable), or when solar > `DEFAULT_CFG_OUTCOME_SOLAR_EPS_W = 500` for the `off` leg.

### P2b (rollback attribution): PARTIAL, finished in D0
- 12-22 02:31-02:41: URA intent ON confirmed (the 08:46Z page says "Commanded charge_from_grid=True ... cloud reports
  off"). Physics: charged 16 kW for 10 min, then stopped 6 min after the cloud `off`. A real rollback.
- 12-19 02:49 and 12-25 03:28: SOC reached reserve within the 5-min hold, so URA's own `off` at the next tick is the
  simplest explanation. URA does not log CFG writes in `ura_activity_log` (only reserve writes), so this is not
  proven. D0 resolves it.

---

## 3. Falsifiable invariants

- **INV-W1 (no lost first write):** for any surface, a write whose (surface, value) differs from the last dispatched
  value for that surface is dispatched on the tick the strategy produces it. Backoff never delays it.
  Falsify: any reachable path where an intent change (ON to OFF, reserve 30 to 48) is held by the backoff gate.
- **INV-W2 (bounded re-sends):** within one episode, the number of re-sends of the same (surface, value) in the first
  hour is at most `len(DEFAULT_WRITE_RESEND_BACKOFF_S)` + 1 TOU-boundary bypass. Falsify: 12-23 replay (21 failed
  `turn_off` sends in 101 min) produces more than 6 sends.
- **INV-W3 (one page per episode):** one episode (same surface, same commanded value, from first non-landed signal
  to close) produces at most one escalation page and at most one close notice; landed-late produces zero pages.
  Falsify: replay of 12-22 or 12-23 produces two or more page rows (any channel set counts once) for one episode.
- **INV-W4 (tighten only):** the physics leg can only add grid-charge intent at the breaker chokepoint (EVs stay
  held); it can never release an EV hold, clear the CFG intent ledger, or change any reserve or CFG value.
  Falsify: any input combination where the physics leg flips `grid_charge_intent` from True to False, or emits.
- **INV-W5 (byte-identical when off):** with every new knob at its kill value, dispatch actions, verifier records and
  NM calls equal develop's for the same inputs.

---

## 4. Producer and consumer checks

| Value | Producer (arithmetic, health) | Consumers (file:line to be added; trust vs display) |
|---|---|---|
| `battery_power_w` | native Envoy kW x1000, negated, freshness-gated (`energy_battery.py:2576-2600`). Healthy: 8,443 points in 7.5 days; goes None during the nightly Envoy drop (audit: ~20 min 12-25) | Existing: breaker `_effective_import_kw`, drain, conduct check. New: outcome classifier (trust), breaker physics leg (trust, tighten-only) |
| SOC, reserve (local) | SOC resolver; `sensor.envoy_*_reserve_battery_level` (local witness, A10) | New: abstain rule (headroom) |
| CFG outcome (`landed` / `landed_late` / `never_landed` / `rolled_back` / `abstain_*`) | New classifier | Episode paging (trust), backoff reset (trust), strategy attribute (display) |
| Episode record | Extended `_deferred_episode_open` | Paging, backoff, close notice; restart: in memory, rebuilt as "no episode" at boot (a fresh failure opens a new one; accepted, §8) |
| Backoff state | New gate keyed (surface, value) | Dispatch tap only |

Fire check (has it ever fired?): `write_reverted` 26 rows, `write_verification_failed` 21, `battery_write_failed` 26,
`cloud_write_leg_unavailable` **0 in 60 days** (finding: the only existing backoff has never fired; 12-23 did not trip
it because the oracle stayed readable). New producers each get a zero-fire trip-wire: if CFG was dispatched ON on
≥ 3 nights in 7 days and the classifier produced 0 outcomes (all `abstain_no_power`), raise anomaly
`cfg_outcome_witness_silent` (HIGH, once per week). Forward trace: classifier → paging + backoff reset + breaker
leg; each has a test that the action happens.

---

## 5. Deliverables

### D0: Rollback attribution and fixture build (read-only, first; go/no-go)
Hand-build the episode fixture once from the recorder + URA DB for 12-19..12-25: for each CFG edge, URA intent
(ledger, decision_log, notification rows), cloud switch, native battery power, SOC, reserve, outcome label by hand.
Commit as `docs/planning/AUDIT_cfg_outcome_fixture.md` (the table the classifier is diffed against).
**Gate:** if fewer than 3 of the 9 "rollbacks" are Enphase-side (URA intent ON at the off edge), D2's rolled-back
page class is still built but the card's framing is corrected on the board.
- **Verify:** every row has a URA-intent column sourced from a DB row or log line, not inference.
- **Live:** n/a (read-only).

### D1: CFG outcome classifier (R3 done right)
`_classify_cfg_outcome(record, now)` in `energy_write_verify.py`, called from the existing verify sweep for the CFG
surface. Definitions (all at the battery, by physics):
- **landed:** commanded ON, headroom ≥ 2 pt, `battery_power_w ≥ +3000` within 300 s of dispatch. Commanded OFF:
  `battery_power_w < 1000` within 300 s with solar < 500 W.
- **landed late:** same test first met between 300 s and 1800 s.
- **never landed:** not met by 1800 s, and intent unchanged the whole time.
- **rolled back:** landed (physics or cloud read matched), then the cloud switch reads the opposite value AND physics
  agrees (charging stops for ON) with no URA dispatch of the opposite value in between (checked against the CFG
  intent ledger `_stamp_cfg_ledger`).
- **abstain_headroom / abstain_no_power / abstain_solar:** physics cannot speak; fall back to the existing cloud
  verifier result, unchanged.
- **Test:** `test_cfg_outcome_landed_night`, `test_cfg_outcome_late`, `test_cfg_outcome_never`,
  `test_cfg_outcome_rollback_vs_own_off` (12-25 shape: SOC hits reserve, URA turns off → NOT rolled back),
  `test_cfg_outcome_abstain_headroom`, `test_cfg_outcome_abstain_stale_power`, replay of each D0 fixture row.
- **Verify (discriminating):** the 12-22 fixture row classifies `rolled_back`; the 12-25 row classifies `landed`
  then closed by URA's own off. A classifier that only reads the cloud switch labels both "rolled back".
- **Live:** next night with a CFG charge: strategy attribute `cfg_outcome` = `landed` within 5 min of the ON
  dispatch. `abstain_no_power` while `battery_power_w` is non-None means the wiring is broken.

### D2: One episode, one page, severity by stakes and outcome
Episode = (surface, commanded value), opened by the first non-OK signal (dispatch failed, not applied, reverted,
`never_landed`, `rolled_back`), closed by landed / intent change / 6 h cap.

Stakes class (pure function of surface + context at open, re-evaluated at each TOU boundary):
| Class | Examples |
|---|---|
| **S1 cost-and-safety** | reserve below an active inclement floor or EVSE-hold floor; CFG stuck ON (physics charging) into mid-peak or peak; CFG ON never landed while an inclement pre-onset floor is active |
| **S2 cost** | off-peak top-up (CFG ON) never landed or rolled back with SOC more than 10 pt below target; arbitrage reserve raise not landed |
| **S3 low** | CFG ON with headroom < 2 pt; CFG OFF not landed with solar covering; a write that failed but the next attempt landed |

Page matrix (replaces today's per-signal pages for these surfaces):
| Outcome | S1 | S2 | S3 |
|---|---|---|---|
| landed late | summary line | summary line | log only |
| never landed (at 1800 s) | one CRITICAL | one HIGH | summary line |
| rolled back | one CRITICAL | one HIGH (names the rollback time and that URA re-sent) | summary line |
| dispatch failed (502/503, DNS) | no page until never-landed fires | same | same |
| close after a page | one INFO "landed at HH:MM" on the channels paged | same | none |

- HIGH does not enter the CRITICAL repeat engine (A15). S1 CRITICAL uses the existing ack/repeat machinery
  unchanged; it is the only energy write page that can repeat (operator Q1).
- Existing per-signal NM calls for CFG and reserve (`:795`, `:1091`, `:1392`, `:1422`, the self-heal-loop page,
  `record_dispatch_failed` HIGH) route through the episode: anomaly rows stay as today (one per signal; the anomaly
  log is the evidence trail), only NM is collapsed. Builder enumerates every NM site in `energy_write_verify.py`
  and `energy.py` with `alert_type` in the envoy-write family and routes each, or documents why not (Bug Class #53).
- The pending reserve ladder's own STAND-DOWN CRITICAL (`:2843-2880`) is S1 by definition and stays.
- **Test:** `test_episode_one_page_12_23_replay` (21 failures → 0 pages if OFF landed before mid-peak; 1 HIGH if not),
  `test_episode_late_is_summary`, `test_episode_rollback_one_page`, `test_episode_s1_peak_escalates_once`,
  `test_episode_close_notice`, `test_episode_intent_change_closes`.
- **Verify (discriminating):** the 12-22 replay yields exactly 1 HIGH + 1 close INFO. Today's code yields 4+ CRITICAL
  rows x4 channels. A fix that only dedups by day would yield 1 CRITICAL, not HIGH.
- **Live:** `notification_log` over the 7 days after deploy: energy `envoy_write_verification` CRITICAL rows ≤ the
  number of S1 episodes (expected 0-1); baseline 119 in 30 d.

### D3: Re-send backoff (#2)
One gate at the dispatch tap, before the service call, for CFG and reserve writes:
- Key (surface, value). If value differs from the last dispatched value for the surface: **dispatch, reset the
  schedule** (INV-W1).
- Same value while the episode is open: allow re-sends at `DEFAULT_WRITE_RESEND_BACKOFF_S = (300, 600, 1200, 2400,
  3600)` after the episode opened, then every 3600 s. Reset on landed (D1) or cloud-verified OK.
- **TOU-boundary bypass:** one immediate re-send when the stakes class rises (S2 → S1, e.g. CFG stuck ON at 05:00
  mid-peak). This is the case that costs money.
- **Rollback:** the first re-send after a rollback is immediate (the 11-14 re-dispatch landed in 37 s). A second
  rollback in the same episode enters the backoff schedule.
- The pending reserve ladder's `force_redispatch` (900/1800/3600) is EXEMPT (already a backoff); the gate must not
  double-count it. The CFG intent ledger is stamped exactly as today whether or not the gate suppresses the call
  (INV-W4; EV hold stays fail-closed).
- Degraded-telemetry suppression at `energy_battery.py:8733` is unchanged and runs first.
- **Test:** `test_backoff_first_write_immediate`, `test_backoff_intent_change_immediate`,
  `test_backoff_schedule_12_23_replay` (≤ 6 sends in 101 min), `test_backoff_tou_bypass_once`,
  `test_backoff_rollback_immediate_then_schedule`, `test_backoff_ledger_still_stamped`,
  `test_backoff_force_redispatch_exempt`, `test_backoff_kill_switch_byte_identical`.
- **Verify (discriminating):** under a 502 episode the churn trip-wire (A3) stays silent; today it fires at 12/h.
- **Live:** the next failed CFG write shows re-send times at +5/+10/+20/+40 min in the HA log, not every 5 min.

### D4: Breaker physics leg, tighten-only
In `_execute_breaker_safe_dispatch` (`energy.py:8691`): if `battery_power_w ≥ DEFAULT_CFG_OUTCOME_CHARGE_W` and solar
< eps, treat grid charge as ON for the EV-resume guard, whatever the cloud switch or ledger says. Covers the measured
6-min post-OFF charging (12-22) and any Enphase-autonomous grid charge.
- **Test:** `test_breaker_physics_holds_ev_after_cfg_off`, `test_breaker_physics_never_releases`,
  `test_breaker_physics_none_power_no_effect`, config extremes (threshold 0 = off, threshold huge = never).
- **Verify (discriminating):** EV resume is blocked during the 6-min tail; with the leg off it resumes at the next tick.
- **Live:** strategy attribute `breaker_physics_hold` true during the tail after the next CFG OFF at night with SOC
  below reserve.

### D5: Episode and outcome surfaced (display)
Strategy sensor attributes `cfg_outcome`, `cfg_outcome_at`, `write_episode` {surface, value, opened_at, attempts,
next_resend_at, stakes, outcome, paged}. Episode open/close as one anomaly row each (`write_episode_open`,
`write_episode_close`), batched through the existing write queue (no per-tick rows).
- **Live:** attributes present and non-null after the first CFG dispatch post-restart.

---

## 6. Knobs (all rung 1, module constants in `energy_const.py`; review-gated because they are protocol and physics
thresholds against an external API)

| Name | Value | Why | Kill |
|---|---|---|---|
| `DEFAULT_CFG_OUTCOME_CHARGE_W` | 3000 | P2: idle ≤ 180 W, landed ~16,000 W | `<= 0` disables D1 and D4 |
| `DEFAULT_CFG_OUTCOME_WINDOW_S` | 300 | P2: max 1.2 min | — |
| `DEFAULT_CFG_OUTCOME_LATE_S` | 1800 | 2x verify window | — |
| `DEFAULT_CFG_OUTCOME_MIN_HEADROOM_PCT` | 2 | P2: 1-pt headroom produced no charge | — |
| `DEFAULT_CFG_OUTCOME_SOLAR_EPS_W` | 500 | OFF leg confounded by solar | — |
| `DEFAULT_CFG_OFF_LANDED_W` | 1000 | charging below this = stopped | — |
| `DEFAULT_WRITE_RESEND_BACKOFF_S` | (300, 600, 1200, 2400, 3600) | 12-23: 21 sends in 101 min | empty tuple = today's every-tick re-send |
| `DEFAULT_WRITE_RESEND_MAX_INTERVAL_S` | 3600 | cap | — |
| `DEFAULT_WRITE_EPISODE_MAX_S` | 21600 | 6 h close cap | — |
| `WRITE_EPISODE_PAGING_ENABLED` | True | D2 switch | False = today's per-signal paging |
| `DEFAULT_TOPUP_S2_GAP_PCT` | 10 | S2 vs S3 boundary | — |
| `DEFAULT_CFG_WITNESS_SILENT_NIGHTS` | 3 | zero-fire trip-wire | `<= 0` off |

---

## 7. Emission and decision sites (builder re-greps; this list is a hypothesis)
- CFG writes: `energy_battery.py:7484` (de-escalate off), `:8788` (ON), `:8828` (OFF). EV switch writes in
  `energy.py:10866-11068` target `switch_entity` / `entity_id` of chargers, not CFG; builder confirms.
- Reserve writes: `energy_battery.py:8494`, `:9174` (`force_redispatch`, exempt), timer path into `energy.py:11840`.
- Dispatch tap (single gate site for D3): `energy.py:11840-11905`; the gate must sit before the service call, so the
  builder finds the call site that produces `dispatch_result` and anchors there (wire-in anchor mandatory).
- NM sites to route through D2: `energy_write_verify.py:795, 1091, 1392, 1422, 1731, 1783, 1859, 2278, 2843-2880`
  and the self-heal-loop page (grep `self-heal loop`). Each gets a decision row: ROUTED or KEPT (with reason).

---

## 8. Non-goals
- No HTTP-status mapping (G3), no repair-issue listener (R2 follow-up), no token alert (R5), no R4 reads, no R6
  retirement. Cards stay as they are.
- No use of `cloud_reachable` / `cloud_error_code` / `service_status` as gates (falsified by the audit).
- No change to any reserve or CFG value, `_floor_reserve`, `_result`, `is_reserve_verifiable`,
  `CONF_RESERVE_VERIFIABLE_MAX_AGE_S`, or the intent ledger semantics.
- No stream re-enable; no second command path.
- No persistence of episodes across restart (a restart mid-episode can produce one extra page; accepted, same posture
  as v5.109.17 known limits).
- No reserve physics witness (the local reserve witness already covers it).

## 9. Tier
**Tier 3.** Triggers: battery write path, the breaker chokepoint (D4), a shared verifier primitive with many NM and
dispatch sites (Bug Class #53 risk), cost-and-safety surface. Two plan reviews (completeness; adversarial build
prediction) plus framing G (goal fidelity vs the operator's three asks). Build: `ura-super-builder`. Code review:
A/B/C(mutation per site: gate, classifier, each routed NM site, breaker leg)/D, orchestrator mutation re-run,
operator checkpoint before deploy. D4 can split into its own Tier-3 cycle if review finds the chokepoint change
grows; D0-D3 + D5 still ship together.

## 10. Open operator questions
1. **Q1:** Should an S1 energy CRITICAL repeat until acked (today's engine), or page once like S2? Default in this
   plan: repeat (existing machinery), S2 never repeats.
2. **Q2:** Do the S1 examples match your sense of "severe"? In particular: CFG stuck ON into mid-peak with the
   battery charging (S1) vs SOC already at reserve (S3, no cost, as on 12-23).
3. **Q3:** O1, the Enphase app CFG schedule look. Can you check it before the build, or should D0 note it as
   unverified?
4. **Q4:** Landed-late summary: daily digest line is the default. Want it at all?

## 11. Plan completion
Carried from the prior plan and NOT in this cycle: R2 follow-up, R4, R5, R6, P3, P4 (all on their existing cards).
P1 retired for now (stream NO-GO); revival trigger: the stream is back with > 24 h of data, then compare against the
native witness as a second witness.
