# PLANNING: Enphase write resilience (outcome witness, CFG re-send backoff, outcome-aware paging)

Card: EC-ENPHASE-CONNECTIVITY-RESILIENCE-1. Written 2026-12-25 by ura-planner, revised the same day after two Tier-3
plan reviews (`review_plan_ec_write_resilience_completeness.md`, `review_plan_ec_write_resilience_buildpred.md`).
Status: BUILD GO (operator 2026-12-25). Revised after the two plan reviews, the operator answers, and D0 results
(`AUDIT_cfg_outcome_fixture.md`, commit 17e541ccb, §2A). This cycle = D0, D1, D2, D3, D5. The breaker physics leg (old D4)
is split out to §12, PARKED to a separate cycle.

Operator direction (verbatim, 2026-12-25): "Ok and make sure #4 is right #2 needs a backoff for sure and the paging
needs to be curbed depending on the severity and whether the solution materializes eventually".
- #4 = the outcome witness (R3 in `PLANNING_ec_enphase_resilience_and_p1_adjust.md` §6), never built. "Right" means it
  must speak where money is lost, including daytime peak with solar (§5 D1).
- #2 = the fixed 5-min CFG re-send with no backoff (self-heal, `energy_battery.py:8715-8835`).
- Paging = audit gap G1 (7-25 CRITICAL rows per episode, 119 CRITICAL "Envoy write" rows in 30 days).

HVAC and presence state-of-play docs: not read, not touched (energy only; no HVAC or presence surface).

---

## 0. Answer first

1. **Witness.** The native Envoy battery-power sensor shows a landed CFG `on` within 0.0-1.2 min at about 16 kW
   (9 of 9 landed edges). The stream sensor has zero recorder points since 12-23, so it is not used.
2. **Solar.** Battery power alone cannot tell grid charging from solar charging. D1 uses the meter balance
   (`net_power_w`, `solar_production_w`, `battery_power_w`) to bound grid-sourced battery charge from both sides.
   That gives a sound verdict at night and in most daytime states. The remaining blind band (daytime, net import
   small, battery charging) is measured in D0 and reported as Q2, not silently dropped.
3. **Most "rollbacks" were URA's own offs (D0).** Of the 9 audit "rollbacks", 7 were URA `turn_off` calls 0-13 s
   before the edge; only 2 (12-20 15:54:11, 12-22 02:41:49) were Enphase-side. D2 is still built: the 502 storm
   (12-23), never-landed writes and false oracle CRITICALs (11-24) are real, and so are the 2 rollbacks.
4. **Backoff is CFG only**, capped exponential from episode open (5, 10, 20, 40 min steps, cap 60 min), reset on
   landed, no jitter, and never sent while the Enphase integration itself is backing off or unreachable. Reserve
   re-sends are already gated three ways. D3 sits inside `_execute_service_action`. enphase_ev error keys map to
   plain text; `battery_settings_update_debounced` is wait, not fail.
5. **Paging (operator: "Page once. Page when resolved").** One episode: at most one page, one S2→S1 escalation, and
   one close notice. Repeat-until-ack is an opt-in knob, default off. Landed-late goes to the next summary without a
   push, via a small `summary_only` hook on `async_notify` (§D2).
6. **Config-first:** no URA knob fixes rollbacks or 502s. One Enphase-side check (O1) is worth doing but does not block.

---

## 1. Institutional context verified

### 1.1 Documents read
| Doc | Use |
|---|---|
| `docs/planning/AUDIT_enphase_cloud_prior_art.md` (full) | A1-A15 inventory, G1-G8 gaps, rollback table, 502 census |
| `docs/planning/PLANNING_ec_enphase_resilience_and_p1_adjust.md` §0 F8, §2 (A3 at :131, A11 at :139), §6 R0-R6, §9 | R3 design; A3 "stale off read is not provably off" deferral; knob names |
| `docs/readmes/README_v5.109.17.md` | Gentle repeats; energy is NOT life-safety |
| Card `EC-ENPHASE-CONNECTIVITY-RESILIENCE-1` (`kanban.data.yaml:2068+`), incl. `operator_2026_12_25_direction`, `INSTANCE_2026_12_25_overnight`, `INSTANCE_2026_12_23_cloud_502`, `INSTANCE_2026_11_14_real_revert`, `INSTANCE_2026_10_23_reserve_stuck_98`, `operator_guidance_2026_10_04` ("stream must make commanding STRONGER ... never weaker"; extend, never replace) | Episode history and constraints |
| Both plan reviews (2026-12-25) | Every finding resolved, §13 |
| Memory index lines: `reference_ec_reserve_verifiable_backout_knob`, `project_battery_soc_envoy_not_span`, `feedback_suppression_needs_discharge`, `feedback_alert_latency_over_precision` | Constraints |

Skills `ura-energy-strategy-reference` / `ura-energy-invariants-campaign`: code reviewers load both. This cycle emits
no new reserve or CFG value; `_result`, `_floor_reserve` and the intent ledger are untouched.

### 1.2 Code surveyed (verified by this revision on develop @ c3372cdd1)
| Site | What |
|---|---|
| `energy_battery.py:8715-8835` | CFG self-heal: ON branch appends `switch.turn_on` (`:8788`), OFF branch `switch.turn_off` (`:8828`) every tick while the cloud disagrees; degraded-telemetry suppression `:8733` |
| `energy_battery.py:7484` | Inclement de-escalate `switch.turn_off` on CFG (same action list) |
| `energy_battery.py:2547, 2552, 2576-2600, 2693, 2731` | `solar_production`, `net_power` (+ = importing), `battery_power_w` (+ = charging, fresh-gated by `DEFAULT_BATTERY_POWER_MAX_AGE_S` at :2594), `solar_production_w`, `net_power_w` (NOT freshness-gated, by design, comment :81). `solar_production_w` IS gated (`:2709-2722`, `DEFAULT_SOLAR_PRODUCTION_MAX_AGE_S` = 180) |
| `energy_battery.py:403`, `:9149`, `:9155` | `_reserve_emit_value` same-value drop; `force_redispatch` calls the service directly |
| `energy.py:6555, 6716, 6833-6835` | `_overlay_should_send` (EVSE-hold reserve overlay send/skip gate) and its two emission sites |
| `energy.py:8691-8887` | `_execute_breaker_safe_dispatch`; battery action loop `:8866-8884` calls `_execute_service_action` (:8873) then `_tap_write_verifier` (:8880) |
| `energy.py:9215-9268` | `_execute_service_action`: the single pre-call site for every service call; backstop drop returns `None` = nothing dispatched |
| `energy.py:11780-11934` | `_tap_write_verifier` (post-dispatch): reserve branch; CFG branch `:11881-11905` stamps `_stamp_cfg_ledger` (:11889), `_note_battery_dispatch_outcome` (:11893), `verifier.schedule` (:11905) |
| `energy.py:12025-12050` | `_send_nm_alert(title, message, severity, hazard_type, location)` → `nm.async_notify` |
| `energy_write_verify.py:225, 818-916` | `_self_heal_consecutive` (self-heal starvation counter) |
| `energy_write_verify.py:297, 1665-1740` | `_deferred_episode_open` (D5 `control_change_pending` anomaly coalescer), `record_dispatch_failed` |
| `energy_write_verify.py:302` | `is_reserve_verifiable` |
| `energy_write_verify.py:1867-1916` | `_maybe_fire_nm`: once per (surface, alert_type) per calendar day latch, then `_send_nm_alert` |
| `energy_write_verify.py` NM call sites | `:783` cloud_write_leg_unavailable, `:895` self_heal_starvation, `:1081` mismatch, `:1381` reverted, `:1412` persistent_mismatch, `:1721` dispatch_failed, `:1774` write_churn, `:1848` ev_toggle_tripwire, `:2269` reserve_enforced_divergence, `:2665` hardware_noncompliance (default CRITICAL), `:2857` pending_write_stuck / _final, `:2909` pending_write_standdown (12 total) |
| `notification_manager.py:4225-4242` | `_exterior_person_no_repeat`: hazard-keyed "CRITICAL keeps the slot, never starts a repeat chain" precedent |
| `energy_dtg.py:154-180, 308, 336, 418` | DTG `_call` writes Enphase entities with its own `_safe_notify` |

### 1.3 REUSE / BUILD per proposed piece
| Piece | Verdict | Evidence |
|---|---|---|
| Witness inputs | **REUSE** `battery_power_w` (:2576), `solar_production_w` (:2693), `net_power_w` (:2731), SOC resolver, local reserve witness (A10), commanded reserve `_last_reserve_level` | Stream: NO-GO (0 points 12-18..12-25) |
| Freshness inside the classifier | Battery power and solar: **REUSE** their existing gates (`battery_power_w` :2594-2600; `solar_production_w` :2709-2722). Net power: **BUILD** one classifier-local read via the same `_read_fresh_power_w(..., stamp="last_reported")` helper with `DEFAULT_NET_POWER_MAX_AGE_S` (180, `energy_const.py:585`, exists but unapplied). `net_power_w` itself is NOT changed (breaker reads it as develop does) | D0 §5; comment `energy_battery.py:81` |
| Local reserve witness | **REUSE** the registry-resolved Envoy sensor the verifier already uses (`energy_write_verify.py:443-470`; live `sensor.envoy_482543015950_reserve_battery_level`, unique_id `482543015950_reserve_soc`). NOT `number.enpower_*_reserve_battery_level` (constant 10.0 per D0) | D0 §1 |
| URA dispatch record (rollback attribution) | **REUSE** `_stamp_cfg_ledger` (`energy.py:11935-11945`, writes `_last_charge_from_grid_command`) for intent, plus the episode's own `sends` list written at the D3 pre-call site (actual sends with timestamps). NOT the recorder `call_service` events (D0's offline source only) | D0 §2 |
| Outcome classifier `_classify_cfg_outcome` | **BUILD** in `energy_write_verify.py` (grep `outcome_witness`, `_classify_cfg_outcome`: 0 hits) | — |
| Episode record | **BUILD** sibling dict `_write_episodes: dict[str, WriteEpisode]` in the verifier. `_deferred_episode_open` is NOT touched (completeness M2) | `:297, 1694-1739` |
| CFG re-send gate | **BUILD** `_cfg_resend_gate` called from `_execute_service_action`; backoff idiom modeled on `:740-800`. No per-value CFG gate exists (grep `backoff`, `resend` in `energy*.py`). Reserve: **REUSE** existing gates, no new gate | `energy.py:6555`, `energy_battery.py:403`, pending ladder |
| Stakes function | **BUILD** pure `_episode_stakes(surface, value, ctx)`; context REUSES TOU period, inclement floor, EVSE-hold state | grep `severity` in verifier: literals only |
| Page-once CRITICAL | **EXTEND** NM's hazard-keyed no-repeat check (`notification_manager.py:4225`) with one more hazard, `envoy_write_episode`, gated by a knob | Precedent: exterior_person D3 |
| Page dispatch | **REUSE** `_send_nm_alert` via `_maybe_fire_nm` | — |
| Landed-late summary line | **EXTEND** NM: `_queue_summary_row` (`notification_manager.py:9182`) already holds one item per recipient for the next summary (`bucket_outcome=held_for_summary`, `:501`, `:9251`) and `_fire_held_summary` (`:9896`) delivers it. Today it is reached only via quiet-hours/DND branches (`:2696-2712`, `:2858`, `:3133`). Minimal hook: keyword `summary_only: bool = False` on `async_notify` (`:2338`); when True, run the same per-person loop as `:2699-2712` (respecting `_v1_explicit_stop` and the row guards) and return, regardless of quiet hours. `_send_nm_alert` (`energy.py:12025`) passes it through. Default False = byte-identical | Operator wants it ("Sure") |
| Enphase integration backoff state | **REUSE, as a send-deferral input only** (D3): `binary_sensor.*cloud_reachable` (translation_key `cloud_reachable`), `sensor.*cloud_backoff_ends` (`cloud_backoff_ends`, device_class TIMESTAMP, `enphase_ev/sensor.py:3588`), `sensor.*service_status` (`site_service_status`); all platform `enphase_ev`. Resolved via the entity registry by (platform, translation_key), never by entity_id. Not used for verdicts or paging (they flap and stayed `ok` through 502s) | Live registry read 2026-12-25; audit: nothing reads them today |
| enphase_ev error keys | **REUSE** `dispatch_result.translation_key` (already threaded, `energy.py:9262-9267`); keys verified in `enphase_ev/translations/en.json:208, 265, 268` | R2 follow-up folded in |
| Strategy attributes | **EXTEND** `last_verified_write_charge_from_grid` family on `sensor.ura_energy_coordinator_battery_strategy` | Old R3 Live criterion |
| New CONF_* | **NONE.** All numbers rung 1 (§6) | — |

### 1.4 Config-first check (live values read 2026-12-25 ~18:04 CST, read-only recorder)
| Setting | Live value | Bearing |
|---|---|---|
| `sensor.iq_battery_hacs_battery_mode` | `Self-Consumption`, `hide_charge_from_grid: true` | Unknown relation to rollbacks |
| `sensor.iq_battery_hacs_battery_cfg_schedules` | 0 schedules | Hypothesis H-SCHED (unverified): cloud re-asserts "no CFG window" after a bare toggle. O1 |
| `sensor.iq_battery_hacs_battery_dtg_schedules` | 1, 16:00-20:00, disabled | Not a source unless re-enabled |
| `sensor.enphase_cloud_hacs_service_status` | `ok` (flapped 12-22..12-24) | Advisory only |
| URA knobs | `DEFAULT_BATTERY_WRITE_CHURN_MAX_PER_H`, `WRITE_VERIFY_NM_CRITICAL_AFTER_S` only | Nothing governs re-send cadence or per-episode paging: code needed |

Operator actions (no code): **O1** check Enphase app Battery > Charge from grid for a schedule requirement; if a
00:00-06:00 window is allowed, try it 2 nights (falsifier: rollbacks continue). **O2** leave gateway reporting alone.
Code is needed regardless: 502 episodes (12-23: 21 blind re-sends in 101 min) and page volume are URA behavior.

### 1.5 Prior planning docs consulted
`PLANNING_ec_enphase_resilience_and_p1_adjust.md`, `AUDIT_enphase_cloud_prior_art.md`, `PLANNING_nm_repeat_schedule_gentle.md`
(via README). Skimmed: `PLANNING_envoy_write_verification_and_redundancy`, `PLANNING_enphase_cloud_reliance`,
`PLANNING_ec_source_failover_class`.

---

## 2. Measure before build: probes run (read-only recorder, 2026-12-18 04:12 to 12-25 18:04)

**P1 (stream):** not runnable; stream NO-GO. Witness = native `sensor.envoy_482543015950_current_battery_discharge`
(kW, + discharging; URA negates, so `battery_power_w` is + charging). Sign confirmed: landed windows read -16.1 kW
while SOC rises.

**P2 (time to effect):** 66 edges on `switch.iq_battery_hacs_charge_battery_from_grid`.
| Measure | Result |
|---|---|
| CFG `on` landed (headroom > 1 pt), time to ≥ 1 kW charge | 0.0-1.2 min, n=9 |
| Charge power once landed | 15.9-16.2 kW every case |
| Idle noise, CFG on, no charge | 0.05-0.18 kW |
| CFG `on`, SOC within 1 pt of reserve | no charge (3 cases) |
| CFG `off` at night, time to stop | 0.1 / 0.2 / 6.0 min (12-22 02:41: 16 kW for 6 min after cloud `off`) |
| CFG `off` with solar | 0.4-11.9 min, confounded by solar (this is why D1 uses the meter balance) |
| Charging stops at reserve | every landed night window |

**P2b (rollback attribution):** 12-22 02:31-02:41 is a real rollback (URA intent ON confirmed). 12-19 and 12-25 are
probably URA's own `off`. URA does not log CFG writes in `ura_activity_log`; D0 resolves it.

**Not yet measured (D0 does it):** `net_power_w` freshness and cadence; share of daytime peak minutes where D1's OFF
verdict is undecided.

### 2A. D0 results (`AUDIT_cfg_outcome_fixture.md`)
| Gate | Measured | Verdict |
|---|---|---|
| (a) rollback attribution | 2 of 9 Enphase-side; 7 URA's own `turn_off` | TRIGGERED: framing corrected (§0 item 3); D2 still built |
| (b) net power staleness | median 67 s; 0.16 % of ticks > 180 s; 2.8 % unavailable (mostly nightly Envoy drop 23:05-23:40, 25-47 min) | not triggered |
| (c) peak OFF undecided | 1.4 % (worst day 9.6 %), December only | not triggered; Q2 non-blocking |
Other measurements the plan now uses: ON with headroom landed in 45-75 s on 9 of 10 edges, 375 s on one (row 14, reserve
churn); URA-sent offs stop charging in 30-75 s; cloud-initiated offs show on the switch 300-375 s before the battery
stops; the local reserve sensor differs from commanded at the ON edge on 6 of 10 edges (URA writes reserve and CFG in
the same tick) and catches up in 1-55 s (one case churned 6 min); the debounce refusal at 12-21 14:30:20 was
`battery_settings_update_debounced`. O1 (Enphase app CFG schedule) is pending operator.
**New finding, out of scope:** URA flipped CFG 7 times in 70 min on 12-20 and 4 times on 12-21; `battery_write_churn`
did not fire. Carded by the orchestrator as EC-CFG-STRATEGY-FLAP-1 (§8).

---

## 3. Falsifiable invariants

- **INV-W1 (no lost first write):** a CFG write whose value differs from the last value dispatched for CFG is sent on
  the tick the strategy produces it. Falsify: any path where the gate holds an ON→OFF or OFF→ON change.
- **INV-W2 (bounded same-value re-sends):** within one CFG episode with no landed verdict, sends of the same value in
  the first 3600 s after open are at most 1 (opening send) + 3 (slots at +5/+15/+35 min) + 1 (rollback re-send) + 1
  (stakes-rise bypass) = 6, and no send occurs while the integration's backoff end is in the future (except an intent
  change).
  Falsify: the 12-23 replay (21 failed `turn_off` in 101 min) produces more than 6 sends in 101 min. Value flapping
  is outside W2 (non-goal, §8) and is caught by the existing churn trip-wire.
- **INV-W3 (bounded pages per episode):** one episode produces at most one first page, at most one escalation page
  (only S2→S1), and at most one close notice, across all 12 NM sites. Landed-late produces zero pushes (summary line only). Falsify: replay of
  12-22 or 12-23 produces more NM rows for one episode id than that.
- **INV-W4 (gate only suppresses):** the gate never changes a value, never drops a write whose value differs, and
  never skips the CFG intent-ledger stamp. Falsify: any suppressed CFG action after which `_cfg_ledger_says_on()`
  differs from develop's for the same inputs.
- **INV-W5 (no never-landed without evidence):** `never_landed` is only emitted when every witness sample in the
  window was present and fresh and none passed. Falsify: a window with one None/stale sample that yields `never_landed`.
- **INV-W6 (byte-identical when off):** with every kill knob at its kill value, dispatch actions, verifier records and
  NM calls equal develop's for the same inputs.

---

## 4. Producer and consumer checks

| Value | Producer (arithmetic, health) | Consumers (trust vs display) |
|---|---|---|
| `battery_power_w` | native kW ×1000, negated, fresh-gated (:2576-2600). Healthy: 8,443 points in 7.5 d; None during nightly Envoy drop (~20 min) | Existing: breaker `_effective_import_kw`, drain, conduct check (`:2665` path). New: classifier (trust) |
| `net_power_w`, `solar_production_w` | Envoy meter, W-normalized. `net_power_w` not fresh-gated; the classifier applies its own age check | Existing: breaker, billing. New: classifier only |
| SOC, reserve | SOC resolver; local reserve witness; commanded `_last_reserve_level` | New: headroom rule |
| CFG outcome | New classifier | Episode paging (trust), rollback re-send flag (trust), attribute (display) |
| Episode record (`episode_id`, surface, value, opened_at, sends, offsets_used, outcome, stakes, pages) | New `_write_episodes`; `episode_id` stamped by the producer at open | Gate (trust), paging (trust), anomaly rows and NM text (carry the id), attribute (display). Restart: in memory; first post-boot tick sends and may page once (§8) |
| `is_reserve_verifiable` | unchanged | D3 does not touch reserve, so no change in reserve verifiability |

Fire check: `write_reverted` 26 rows, `write_verification_failed` 21, `battery_write_failed` 26 in 30 d;
`cloud_write_leg_unavailable` **0 in 60 d** (the only existing backoff never fired; 12-23 left the oracle readable).
New-producer trip-wire: if CFG was dispatched ON on ≥ `DEFAULT_CFG_WITNESS_SILENT_NIGHTS` nights within
`DEFAULT_CFG_WITNESS_SILENT_WINDOW_D` days and the classifier produced no non-abstain outcome, emit anomaly
`cfg_outcome_witness_silent` (HIGH, at most once per `DEFAULT_CFG_WITNESS_SILENT_WINDOW_D`).
Forward trace: classifier → episode outcome → (page, close notice, rollback re-send flag); each has a test proving the
action happens.

---

## 5. Deliverables

### D0: Rollback attribution, fixture, and witness coverage (read-only, first; go/no-go)
Hand-build `docs/planning/AUDIT_cfg_outcome_fixture.md` from recorder + URA DB for 12-19..12-25: per CFG edge, URA
intent (ledger/decision_log/notification rows), cloud switch, `battery_power_w`, `net_power_w`, `solar_production_w`,
SOC, commanded and local reserve, hand-labeled outcome. Also report:
- `net_power_w` update cadence and the share of samples older than `DEFAULT_BATTERY_POWER_MAX_AGE_S`;
- for 16:00-20:00 on each day, the share of minutes where D1's OFF verdict is `undecided` (§D1 band).
**Gates:** (a) fewer than 3 of 9 "rollbacks" Enphase-side → card framing corrected, D2 still built. (b) `net_power_w`
stale > 20 % of samples → D1 daytime leg replaced by the night-only rule and Q2 becomes blocking. (c) undecided share
in peak > 25 % → Q2 becomes blocking.
- **Verify:** every row's URA-intent column cites a DB row or log line.
- **Live:** n/a.

### D1: CFG outcome classifier (R3, physics at the meter and battery)
`_classify_cfg_outcome(episode, samples, now)` in `energy_write_verify.py`, fed from the existing verify sweep for the
CFG surface. Every evaluation takes injected `now`.

**Inputs per sample (all W):** `B = battery_power_w` (+ charging), `N = net_power_w` (+ importing), `S =
solar_production_w`. A sample is valid only if all three are non-None and fresh: `B` and `S` through
their existing gated properties, `N` through the new classifier-local gated read (180 s, `last_reported`). Otherwise
the sample is `missing`. The nightly Envoy drop (25-47 min unavailable) is therefore `missing`, never evidence of
not landing.

**Grid-to-battery bounds** (meter balance `N = L + B - S`, house load `L ≥ 0` unknown):
- lower bound `G_lo = max(0, B - S)` (grid must supply any charge solar cannot; sound with `L ≥ 0`);
- upper bound `G_hi = max(0, min(B, N))` (grid charge cannot exceed charge or import).

**Verdicts per valid sample:**
- grid-charging: `G_lo ≥ DEFAULT_CFG_OUTCOME_CHARGE_W` (3000);
- not grid-charging: `G_hi < DEFAULT_CFG_OFF_LANDED_W` (1000);
- otherwise `undecided` (daytime with solar and moderate import).
At night `S ≈ 0` so `G_lo = B` and the rule reduces to the measured P2 rule.

**Headroom (ON leg only), evaluated at VERDICT time, not send time:** a landed sample wins at any point in the
window, whatever the reserve state (D0: 5 of the 6 edges where local ≠ commanded at the send landed within 75 s;
row 14 landed at 375 s). Only when the window ends with no pass is headroom checked: `R` = the local reserve witness
(registry-resolved Envoy sensor, §1.3) if fresh, else commanded `_last_reserve_level`. If local ≠ commanded at that
moment, or the pending ladder is active, outcome `abstain_reserve_pending`. If `R - SOC <
DEFAULT_CFG_OUTCOME_MIN_HEADROOM_PCT`, outcome `abstain_headroom`. A send-time rule would have abstained on 6 of 10
real landings.

**Outcomes** (window starts at the episode's latest send):
- **landed:** a valid sample with the target verdict within the leg's window: ON `DEFAULT_CFG_ON_WINDOW_S` = 480
  (worst measured 375 s + one 67 s poll + margin; 420 s left only 45 s); OFF `DEFAULT_CFG_OFF_WINDOW_S` = 240
  (URA-sent offs stop in 30-75 s + poll + margin).
- **landed_late:** first met between the leg's window and `DEFAULT_CFG_OUTCOME_LATE_S` (1800).
- **never_landed:** at 1800 s, intent unchanged, and EVERY sample in the window valid and decided and none passed.
  Any `missing` or `undecided` sample before a pass makes the outcome `undecided_*` instead (INV-W5).
- **rolled_back:** after landed, the cloud switch reads the opposite value with no URA send of the opposite value
  (source: the episode's `sends` list from the D3 pre-call site and `_stamp_cfg_ledger` /
  `_last_charge_from_grid_command`, `energy.py:11935-11945`; a URA send of the opposite value is an intent change and
  has already closed this episode as `superseded`, so URA's own offs can never reach this rule), AND two consecutive
  valid samples show the opposite verdict within `DEFAULT_CFG_ROLLBACK_CONFIRM_S` = 600 of the cloud flip (D0:
  battery kept charging 300-375 s after a cloud-initiated off). Sets `episode.rollback_resend_due = True` the first
  time only. If the cloud reads opposite but physics still shows the commanded state at 600 s, the outcome is
  `cloud_disagrees` (oracle wrong, battery fine; 11-24 shape): no page, anomaly row only.
- **undecided_no_power / undecided_band / abstain_headroom / abstain_reserve_pending:** physics cannot speak; the
  episode uses the cloud-fallback outcome (D2 §fallback).

- **Test:** `test_cfg_outcome_landed_night`, `test_cfg_outcome_landed_day_solar` (B=8 kW, S=6 kW, N=3 kW → G_lo=2 kW,
  undecided; B=12, S=4, N=9 → landed), `test_cfg_outcome_off_landed_peak_solar` (B=5, S=7, N=-2 → G_hi=0, landed),
  `test_cfg_outcome_off_stuck_peak` (B=16, S=3, N=14 → G_lo=13 kW, grid-charging), `test_cfg_outcome_late`,
  `test_cfg_outcome_never`, `test_cfg_outcome_none_sample_blocks_never` (INV-W5), `test_cfg_outcome_stale_net_power`,
  `test_cfg_outcome_rollback_vs_own_off` (D0 rows 4/6/8 → superseded, not rolled back), `test_cfg_outcome_rollback_confirm_after_cloud_lag` (rows 10/19), `test_cfg_outcome_cloud_disagrees_no_page`, `test_cfg_outcome_reserve_pending_verdict_time` (rows 7/11/14/16/20/22 → landed), `test_cfg_outcome_envoy_nightly_drop_missing`, `test_cfg_outcome_abstain_headroom`,
  `test_cfg_outcome_abstain_reserve_pending`, plus one parametrized test over every D0 fixture row.
- **Fixture rule:** recorder rows carry only changes, so fixture samples get synthesized ages: the three Envoy
  values share one poll, so the net-power row time is the bundle age; repeated night solar zeros and idle battery
  values are fresh, not stale (D0 §2 item 5).
- **Verify (discriminating):** D0 rows 10 and 19 → `rolled_back`; rows 2, 4, 6, 8, 12, 15, 25 → superseded by URA's own `off`. A
  cloud-only classifier labels both rolled back. A peak OFF with solar export → `landed`; a battery-only classifier
  that abstains on solar returns no verdict there.
- **Live:** next CFG charge: `cfg_outcome` = `landed` within 8 min of the ON dispatch. `undecided_no_power` while all
  three inputs are fresh means the wiring is broken.

### D2: One episode, bounded pages, severity by stakes and outcome
**Episode** (`WriteEpisode`, verifier dict `_write_episodes[surface]`): opened by the first send of a new value on the
surface (CFG) or the first non-OK signal (reserve). `episode_id = f"{surface}:{value}:{opened_at_iso}"`, stamped at
open by the producer and carried on every anomaly row payload and in every NM message tail. Pagers never infer episode
boundaries from row timing (Bug Class #67). Close reasons: `landed` (outcome landed or cloud-verified OK),
`superseded` (intent change), `expired` (`DEFAULT_WRITE_EPISODE_MAX_S`).

**Stakes** (pure function at open, re-evaluated at each TOU boundary and at each outcome change):
| Class | CFG | Reserve |
|---|---|---|
| **S1 cost-and-safety** | OFF not landed (grid-charging verdict) in mid-peak or peak; ON never landed while an inclement pre-onset floor is active | Commanded value is an inclement floor or EVSE-hold floor and the local witness reads below it |
| **S2 cost** | ON never landed or rolled back with `commanded_reserve - SOC > DEFAULT_TOPUP_S2_GAP_PCT` | Any other reserve raise not landed by `WRITE_VERIFY_NM_CRITICAL_AFTER_S` |
| **S3 low** | ON with headroom below the S2 gap; OFF not landed off-peak; any write that failed then landed | Reserve lower not landed |
"Target" in S2 is the commanded reserve (`_last_reserve_level`), because CFG charges to the reserve.

**Outcome sources per surface:**
- CFG: D1 outcome. **Fallback** when D1 is undecided/abstain: the cloud verifier's signals map onto the same
  classes (`persistent_mismatch` → never_landed, `reverted` → rolled_back, verify OK → landed), the page text says
  "not confirmed at the battery", and it routes through the episode exactly like a physics outcome (one page).
- Reserve: the existing local reserve witness verifier (A10): verify OK → landed; `persistent_mismatch` at
  `WRITE_VERIFY_NM_CRITICAL_AFTER_S` → never_landed; `reverted` → rolled_back; pending ladder standdown → never_landed.

**Page matrix:**
| Outcome | S1 | S2 | S3 |
|---|---|---|---|
| landed late | one summary line (`summary_only=True`) | one summary line | none |
| never landed | one CRITICAL | one HIGH | none |
| rolled back | one CRITICAL | one HIGH (names rollback time and that URA re-sent) | none |
| dispatch failed (502/503/DNS) | no page until never_landed/rolled_back | same | same |
| S2 episode already paged HIGH, stakes rise to S1 | one CRITICAL escalation (the only second page) | — | — |
| close after a page | one INFO on the channels paged, text by reason (below) | same | none |

Close notice text: `landed` → "landed at HH:MM (battery charging N kW)" or "(reserve reads R)"; `superseded` → "URA
changed the command at HH:MM; the earlier write is no longer needed"; `expired` → "still not confirmed after 6 h; URA
stopped re-sending; next decision takes over".

**Repeat (operator: page once, page when resolved):** S1 CRITICAL pages once; the close notice is the "resolved" page. It uses hazard `envoy_write_episode`, added to NM's no-repeat check beside
`_exterior_person_no_repeat` (`notification_manager.py:4225`); the slot and ack still work. Knob
`WRITE_EPISODE_S1_REPEAT_UNTIL_ACK = False`; True removes the hazard from the no-repeat check (today's engine).

**Composition with `_maybe_fire_nm`:** the episode gate WRAPS the daily latch. At the top of `_maybe_fire_nm`, when
`WRITE_EPISODE_PAGING_ENABLED` and `(surface, alert_type)` is ROUTED below, the call is recorded on the open episode as
evidence and returns without sending. Episode pages are sent by `_fire_episode_page(episode, kind)`, which calls
`_send_nm_alert` directly with hazard `envoy_write_episode` (no daily latch; the episode bounds it). KEPT alert types
go through the daily latch unchanged.

| Site | alert_type | Decision | Reason |
|---|---|---|---|
| `:783` | cloud_write_leg_unavailable | ROUTED | write-landing signal |
| `:895` | self_heal_starvation | ROUTED | write-landing signal |
| `:1081` | mismatch | ROUTED | write-landing signal |
| `:1381` | reverted | ROUTED | rolled_back source |
| `:1412` | persistent_mismatch | ROUTED | never_landed source |
| `:1721` | dispatch_failed | ROUTED | no page on failure alone |
| `:1774` | write_churn | KEPT | trip-wire on URA's own behavior; must stay loud (flap backstop) |
| `:1848` | ev_toggle_tripwire | KEPT | not a battery write |
| `:2269` | reserve_enforced_divergence | ROUTED (reserve) | write-landing signal for reserve |
| `:2665` | hardware_noncompliance | KEPT (CRITICAL, own per-episode latch `:2644-2647`) | physical fault (discharging below commanded floor), not a write-landing event |
| `:2857` | pending_write_stuck / _final | ROUTED (reserve) | ladder attempts are evidence |
| `:2909` | pending_write_standdown | ROUTED (reserve) as never_landed | becomes the reserve episode's one page; no second page |
Anomaly rows are unchanged at every site (evidence trail); they gain `episode_id` in the payload. Builder re-greps
`_maybe_fire_nm(` and `_send_nm_alert(` across `energy*.py`; any site not in this table is a build blocker.

- **Test:** `test_episode_12_23_replay_pages` (21 failures; OFF landed before mid-peak → 0 pages; not landed into
  mid-peak with grid-charging → 1 CRITICAL), `test_episode_12_22_replay_one_high_one_close`,
  `test_episode_landed_late_summary_only` (row held, no push), `test_nm_summary_only_outside_quiet_hours`, `test_nm_summary_only_default_byte_identical`, `test_episode_s2_to_s1_escalates_once`, `test_episode_close_text_by_reason`,
  `test_episode_fallback_routes_once`, `test_episode_reserve_standdown_single_page`,
  `test_episode_kept_sites_unchanged` (churn, ev_toggle, hardware_noncompliance), `test_episode_s1_no_repeat`,
  `test_episode_id_on_anomaly_and_nm`, `test_episode_paging_kill_byte_identical`.
- **Verify (discriminating):** 12-22 replay → exactly 1 HIGH + 1 close INFO, and distinct ROUTED alert_types for the
  episode reach NM 0 times. Today it yields 4+ CRITICAL across distinct alert_types × channels. A day-dedup-only fix
  yields 1 CRITICAL, not HIGH.
- **Live:** one-shot `notification_log` query at disposition: CRITICAL rows with hazard `envoy_write_verification`
  or `envoy_write_episode` ≤ count of S1 episodes in the anomaly log; baseline 119 in 30 d.

### D3: CFG re-send backoff (#2)
**Scope:** CFG only. Reserve re-sends are already gated by `_overlay_should_send` (`energy.py:6555`, sites :6716,
:6835), `_reserve_emit_value` (`energy_battery.py:403`) and the pending ladder; `force_redispatch` is reserve and
out of scope.

**Site:** `_cfg_resend_gate(action_spec, now)` is called inside `_execute_service_action` (`energy.py:9215`) right
after the backstop drop (:9239) and before `async_call`. Every caller of the function is covered, so no CFG write can
bypass it. It acts only when `target` equals the CFG write entity (`_get_entity("charge_from_grid", role="write")`).

**Algorithm: capped exponential backoff, measured from episode open, no jitter.**
Slot k (k = 1, 2, ...) opens at `opened_at + sum_{i<k} min(BASE × FACTOR^i, CAP)`: with BASE = 300 s, FACTOR = 2,
CAP = 3600 s the slots are +5, +15, +35, +75 min, then every 60 min until the episode closes. Overdue slots collapse to
one send. A **landed** verdict (D1 or cloud-verified OK) resets the schedule: the episode stays open, `k` returns to 1
and the clock restarts at the landed time, so a later rollback starts the ladder fresh. No jitter: URA is one client
writing one account's one setting; jitter de-synchronizes many clients hitting a shared server, and here it would only
make send times harder to read in the log and test. Revisit if URA runs more than one battery site per account.

**Cloud-state hold (reliability against the integration's own backoff):** before any send that steps 3-7 below
would allow, read the three enphase_ev entities resolved by registry (§1.3). If `cloud_reachable` is `off`, or
`cloud_backoff_ends` is a timestamp in the future, the send is deferred: next send = max(schedule slot,
`cloud_backoff_ends`), or the next tick after `cloud_reachable` returns `on`. `service_status` is recorded on the
episode (advisory) but does not gate, because the audit showed it flapping. Entities missing, `unknown` or
`unavailable` → no hold (fail-open to the schedule; the schedule already bounds sends). Exception: step 3
(intent change) is never held by the cloud-state hold either, so INV-W1 holds; if the integration is backing off,
the call will raise and the result is recorded as today.

**enphase_ev error handling (R2 follow-up, folded in):** in the CFG tap branch, `dispatch_result.translation_key`:
| Key | Treatment | Page text (when the episode pages) |
|---|---|---|
| `battery_settings_update_debounced` | **wait, not fail**: recorded as `STATUS_DISPATCH_DEFERRED` like `control_change_pending` (`energy_write_verify.py:80-84`); no `dispatch_failed`; does not consume a slot; next send at the next slot | "Enphase asked URA to wait before changing battery settings again" |
| `charge_from_grid_toggle_not_applied` | fail; evidence for never_landed | "Enphase did not apply the charge-from-grid change" |
| `charge_from_grid_unavailable` | fail; evidence; stakes unchanged | "Enphase reports charge-from-grid is unavailable on this system right now" |
| any other / None | as today | "Enphase cloud rejected the write (<error class>)" |
Repair-issue listener: out (not trivial; needs an issue-registry subscription).

**Precedence for one tick** (first match wins):
1. Upstream: degraded-telemetry suppression (`energy_battery.py:8733`) already removed the action.
2. Kill: `DEFAULT_CFG_RESEND_BASE_S <= 0` → send (today's behavior).
3. Value differs from the last CFG value dispatched → send; close the prior episode `superseded`; open a new one.
4. No open episode for this value (expired or none) → send; open a new one.
5. Cloud-state hold active → suppress (reason `cloud_backoff`). A `battery_settings_update_debounced` refusal on the
   last send (12-21 14:30:20 in D0) sets the same wait: deferred to the next slot, not failed.
6. `episode.rollback_resend_due` and `CFG_ROLLBACK_IMMEDIATE_RESEND` → send; clear the flag; no slot consumed.
   The flag is set by D1 in the verify sweep and consumed on the next strategy tick (≤ 300 s later).
7. Stakes rose since the last send, bypass unused, and `CFG_STAKES_RISE_BYPASS` → send; mark used; no slot consumed.
8. Slot k open → send; k += 1.
9. Else suppress (reason `backoff`).

**A suppressed send:** returns `None` from `_execute_service_action` and sets `action_spec["_resend_suppressed"] = True`.
In `_tap_write_verifier`'s CFG branch (`energy.py:11881`): the ledger IS stamped (`_stamp_cfg_ledger`, same value);
`_note_battery_dispatch_outcome` is NOT called (no new dispatch result, no `record_dispatch_failed`, no churn count);
`verifier.schedule` is NOT called (the record from the last real send stays live); `episode.suppressed += 1`; one
DEBUG log line. `_self_heal_consecutive` (:831) therefore grows slower, so `self_heal_starvation` fires later; that
site is ROUTED, so the episode governs paging either way.

- **Test:** `test_backoff_first_write_immediate`, `test_backoff_intent_change_immediate`,
  `test_backoff_offsets_12_23_replay` (≤ 6 sends in 101 min, sends at +0/+5/+15/+35/+75),
  `test_backoff_reset_on_landed`, `test_cloud_hold_backoff_ends_future`, `test_cloud_hold_unreachable`,
  `test_cloud_hold_missing_entities_fail_open`, `test_cloud_hold_never_blocks_intent_change`,
  `test_cloud_entities_resolved_by_registry` (renamed entity_id still found), `test_debounced_is_deferred_not_failed`,
  `test_translation_key_page_text`,
  `test_backoff_rollback_flag_once`, `test_backoff_stakes_bypass_once`, `test_backoff_precedence_same_tick` (rollback
  flag and slot both due → one send, slot not consumed), `test_backoff_suppressed_stamps_ledger_skips_schedule`,
  `test_backoff_reserve_untouched`, `test_backoff_covers_all_callers` (CFG action via a non-battery caller is gated),
  `test_backoff_kill_byte_identical`, config extremes (single offset; offsets beyond the episode cap).
- **Verify (discriminating):** in the 12-23 replay the churn trip-wire stays silent (5 sends), where today it fires at
  12/h. A gate placed in the strategy instead of the pre-call site fails `test_backoff_suppressed_stamps_ledger_skips_schedule`.
- **Live:** next failed CFG write: HA log `Energy: executed switch.turn_*` lines at +0/+5/+15/+35 min, DEBUG
  suppression lines between.

### D5: Episode and outcome surfaced (display)
Strategy attributes `cfg_outcome`, `cfg_outcome_at`, `write_episode` {episode_id, surface, value, opened_at, sends,
suppressed, next_resend_at, stakes, outcome, pages}. Anomaly rows `write_episode_open` / `write_episode_close` (one each
per episode) through the existing write queue; `cfg_outcome_witness_silent` trip-wire (§4).
- **Test:** `test_episode_attributes_shape`, `test_witness_silent_tripwire` (fires at threshold, not below).
- **Live:** attributes present and non-null after the first CFG dispatch post-restart.

### Test discipline (all deliverables)
Every test injects `now`. Tests drive the real `BatteryStrategy` and the real `WriteVerifier` with stubbed HA state,
never a fake coordinator (v5.8.0 incident). One end-to-end replay, `test_e2e_d0_fixture_replay`, feeds each D0 fixture
day through strategy tick → `_execute_service_action` gate → tap → verifier → classifier → NM, and asserts send count,
outcome, and NM rows per episode against the fixture. Tier-3 mutation targets: the gate call in
`_execute_service_action`, the tap's suppressed branch, the classifier bounds, `_maybe_fire_nm` wrap, each ROUTED site,
the NM no-repeat hazard.

---

## 6. Knobs (all rung 1, `energy_const.py`; protocol and physics thresholds against an external API, change needs review)

| Name | Value | Why | Kill |
|---|---|---|---|
| `DEFAULT_CFG_OUTCOME_CHARGE_W` | 3000 | idle ≤ 180 W, landed ~16 kW | `<= 0` disables D1 (all outcomes fall back to cloud) |
| `DEFAULT_CFG_OFF_LANDED_W` | 1000 | below this, not grid-charging | — |
| `DEFAULT_CFG_ON_WINDOW_S` | 480 | D0 worst ON 375 s + poll + margin | — |
| `DEFAULT_CFG_OFF_WINDOW_S` | 240 | D0 URA-sent offs 30-75 s + poll + margin | — |
| `DEFAULT_CFG_ROLLBACK_CONFIRM_S` | 600 | D0 cloud-initiated offs lag the battery 300-375 s | — |
| `DEFAULT_NET_POWER_MAX_AGE_S` (existing, `energy_const.py:585`) | 180 | now applied in the classifier only | — |
| `DEFAULT_CFG_OUTCOME_LATE_S` | 1800 | 2× verify window | — |
| `DEFAULT_CFG_OUTCOME_MIN_HEADROOM_PCT` | 2 | 1-pt headroom produced no charge | — |
| `DEFAULT_CFG_RESEND_BASE_S` | 300 | one strategy tick; 12-23: 21 sends in 101 min | `<= 0` = today's every-tick re-send |
| `DEFAULT_CFG_RESEND_FACTOR` | 2 | standard doubling | — |
| `DEFAULT_CFG_RESEND_CAP_S` | 3600 | hourly ceiling | — |
| `CFG_RESEND_RESPECT_CLOUD_BACKOFF` | True | never send into the integration's own backoff | False = schedule only |
| `NM summary_only` (call argument, not a knob) | False | — | — |
| `CFG_ROLLBACK_IMMEDIATE_RESEND` | True | 11-14 re-dispatch landed in 37 s | False = rollback waits for the schedule |
| `CFG_STAKES_RISE_BYPASS` | True | stuck ON into peak costs money now | False = no bypass |
| `DEFAULT_WRITE_EPISODE_MAX_S` | 21600 | 6 h close cap | — |
| `WRITE_EPISODE_PAGING_ENABLED` | True | D2 switch | False = today's per-signal paging (byte-identical) |
| `WRITE_EPISODE_S1_REPEAT_UNTIL_ACK` | False | energy is not life-safety; operator opt-in | True = today's repeat engine for S1 |
| `DEFAULT_TOPUP_S2_GAP_PCT` | 10 | S2 vs S3 | — |
| `DEFAULT_CFG_WITNESS_SILENT_NIGHTS` | 3 | zero-fire trip-wire threshold | `<= 0` off |
| `DEFAULT_CFG_WITNESS_SILENT_WINDOW_D` | 7 | trip-wire window and re-fire spacing | — |
D0 gate thresholds (20 %, 25 %) are one-shot audit criteria, not runtime numbers.

---

## 7. Emission and decision sites (builder re-greps; the list is a hypothesis)
- CFG writes: `energy_battery.py:7484`, `:8788`, `:8828`, all dispatched through `_execute_service_action`. Builder
  greps every `_execute_service_action(` caller (`energy.py:5150, 8089-8420, 8873, 11096`, ...) and the backstop
  confirms CFG cannot be reached another way (`test_backoff_covers_all_callers`).
- Reserve writes (not gated by D3): `energy_battery.py:8494`, `:9155` (`force_redispatch`), `energy.py:6716`, `:6835`.
- D3 gate: `energy.py` `_execute_service_action` after the backstop (:9239), before `async_call` (:9255). Suppressed
  branch: `_tap_write_verifier` CFG branch (:11881-11905).
- NM: the 12 `_maybe_fire_nm` sites in the D2 table; wrap at `_maybe_fire_nm` (:1867); episode pages via
  `_send_nm_alert` (`energy.py:12025`); NM no-repeat check `notification_manager.py:4225`.
- Classifier inputs: `energy_battery.py:2576`, `:2693`, `:2731`; freshness helper at `:2594`.

---

## 8. Non-goals
- **Breaker physics leg (old D4):** split out, §12.
- **Value flapping** (ON/OFF/ON): every value change sends (INV-W1). The KEPT `write_churn` trip-wire (`:1774`) is
  **NOT an effective backstop**: D0 found 7 flips in 70 min (12-20) and 4 (12-21) with no churn row. Strategy-side flap
  is carded EC-CFG-STRATEGY-FLAP-1; this cycle does not change it.
- **Reserve re-send backoff:** already gated three ways.
- **`force_redispatch`:** out of scope (reserve, has its own 900/1800/3600 ladder).
- **DTG reconciler (`energy_dtg.py`):** out of scope. It writes Enphase DTG entities with its own `_safe_notify`. A DTG
  502 is the same failure class; carded as EC-DTG-WRITE-EPISODE-1 (revival trigger: a DTG write-failure page storm,
  or DTG schedule re-enabled).
- No HTTP-status mapping (G3), repair-issue listener, token alert (R5), R4 reads, R6 retirement.
- No `cloud_reachable` / `service_status` gates. No stream re-enable; no second command path.
- No change to any reserve or CFG value, `_floor_reserve`, `_result`, `is_reserve_verifiable`, the intent ledger, or
  `_deferred_episode_open`.
- No persistence of episodes or backoff across restart. After a restart the first tick sends (no backoff state) and a
  still-failing write may page once more.

## 9. Tier
**Tier 3.** Triggers: battery write path, a shared verifier primitive with 12 NM sites (Bug Class #53), a shared
pre-call site used by every service call, an NM repeat-engine touch, cost-and-safety surface. Build:
`ura-super-builder`. Code review A/B/C (per-site mutation: gate call, suppressed tap branch, classifier bounds,
`_maybe_fire_nm` wrap, each ROUTED site, no-repeat hazard)/D + framing G, orchestrator mutation re-run, operator
checkpoint before deploy.

## 10. Open operator questions
1. **Q2 (non-blocking after D0: 1.4 % undecided in December peak; house-load input stays a later option; summer unmeasured):** D1 covers night CFG fully and daytime where the meter balance is decisive. In the undecided band (daytime,
   battery charging, import moderate), #4 falls back to the cloud, labeled "not confirmed at the battery". D0
   measures how often that happens in 16:00-20:00. Accept that limit, or should a house-load sensor be added as a
   fourth input to narrow it (a follow-up)?
(Q1 answered 2026-12-25: page once, page when resolved; repeat opt-in default off. Q3 answered "Ok". Q4 answered: operator will check O1; D0 marks O1 "pending operator".)

## 11. Plan completion
Folded in: R2 follow-up (translation-key mapping, debounced = wait; repair-issue listener left out). P3 (cloud-health
signals) is covered by D3's cloud-state hold, which reads `cloud_reachable` and `cloud_backoff_ends`; what remains of
P3 is using `service_status` as anything but an advisory field, which the audit argues against.
Not in this cycle: breaker physics leg (§12, carded as EC-BREAKER-PHYSICS-HOLD-1), DTG episodes (carded as
EC-DTG-WRITE-EPISODE-1), R5 + P4 (carded as EC-ENPHASE-TOKEN-AUTH-ALERT-1), R6 (carded as
EC-ENPHASE-RETIRE-OBSOLETE-PATHS-1), R4 (folded into ENPHASE-REALTIME-TRIAL-1), repair-issue listener (stays on the
main card).
On ship, A11 (`p1_adjust.md:139`, R3 Live criterion) closes via D1's Live criterion. Prior-plan A3 moves to §12. P1
retired (stream NO-GO); revival: stream back with > 24 h data, then compare as a second witness.

---

## 12. PARKED to a separate cycle: breaker physics leg (card EC-BREAKER-PHYSICS-HOLD-1)
Measured exposure: 12-22 the battery charged 16 kW for 6 min after the cloud read `off`; an EV resumed in that gap
stacks 16 + 7.4 kW + base.

**Invariant (INV-B1, tighten only and narrow):** the physics hold can only add an EV pause/start-block. It never
changes `grid_charge_intent`, any `grid_charge_on=` argument, the R2-8 page, the intent ledger, or any reserve/CFG
value, and it never releases an existing hold. Falsify: any input where a downstream `grid_charge_on` consumer sees a
different value than develop.

**Requirements carried from review:**
- **Both consumers** (completeness H1): `_execute_breaker_safe_dispatch` (`energy.py:8691`, `pause_reason` at
  :8825-8835) AND the EV-start gate `_cfg_breaker_blocks_ev_start()` (:9156, used at :9013). One helper, two call sites,
  test `test_breaker_physics_blocks_ev_start_path`.
- **Separate local** (build-prediction HIGH-1): a local `physics_charge_hold` feeds only `pause_reason`; it must not
  OR into `grid_charge_intent` (:8807), which flows to `energy.py:8324, 8338, 8387, 8411, 8420, 8939, 8967` and
  `_note_cfg_unknown_forced`. Test: every one of those receives develop's value.
- **Input:** D1's grid-charging verdict (`G_lo ≥ CHARGE_W`), so solar charging never holds EVs.
- **Discharge:** the hold releases when the verdict is not grid-charging for 2 consecutive valid samples, or a sample
  goes missing (then the existing ledger/cloud rules govern). If Enphase grid-charges with no URA intent for >
  30 min, one HIGH page (autonomous grid charge), no repeat.
- **Prior-plan A3** (stale `off` read is not provably off, `p1_adjust.md:131`): in scope for that cycle.
Revival trigger: this cycle ships with D1 live-validated (the verdict it consumes exists).

---

## 13. Review resolution
| Finding | Change |
|---|---|
| Completeness H1 (second breaker consumer) | D4 split out; §12 requires both sites + test |
| Completeness H2 (reserve gates missed) | D3 CFG only; reserve gates cited §1.2/§1.3; :6716/:6835 in §7 |
| Completeness M1 (post-dispatch site) | Gate in `_execute_service_action`; suppressed-send semantics specified (D3) |
| Completeness M2 (`_deferred_episode_open`) | Sibling `_write_episodes`; non-goal not to touch it |
| Completeness M3 (12 NM sites, daily latch) | Full 12-site table incl. :2665 KEPT and :2909 ROUTED; gate wraps the latch; criterion counts alert_types |
| Completeness M4 (flap) | Non-goal with churn trip-wire backstop; INV-W2 scoped to same value |
| Completeness M5 (summary channel) | Entry point verified and named: `summary_only` hook reusing `_queue_summary_row` (`notification_manager.py:9182`) |
| Completeness M6 (DTG, force_redispatch) | Both explicitly out of scope (§8), DTG carded |
| Completeness LOWs | Trip-wire window knob; kill knobs for rollback and bypass; `is_reserve_verifiable` unchanged (§4); A11 closes on ship (§11) |
| Build-pred HIGH-1 (D4 widening) | §12 separate local, consumer list, discharge rule |
| Build-pred HIGH-2 (backoff ambiguity) | Offsets from open, precedence list, D1→gate flag crossing, slot accounting, gate site fixed |
| Build-pred G1 (witness abstains at peak) | Meter-balance bounds in D1; residual band measured in D0; Q2 |
| Build-pred M1 (escalation) | At most one S2→S1 escalation page; INV-W3 restated |
| Build-pred M2 (reserve never-landed) | Reserve outcome sources from the local witness verifier (D2) |
| Build-pred M3 (abstain fallback) | Fallback routes through the episode, one page, labeled |
| Build-pred M4 (close text, #67) | Close text per reason; `episode_id` stamped by producer |
| Build-pred M5 (headroom input, target) | `R` defined (local if fresh and equal, else commanded; pending → abstain); target = commanded reserve |
| Build-pred M6 (None in window) | INV-W5; any missing sample forbids never_landed |
| Build-pred M7 (repeat default) | S1 pages once; opt-in knob; NM no-repeat hazard |
| Build-pred LOWs | Injected `now`, real strategy + verifier, e2e D0 replay; windows ON 480 s / OFF 240 s; S2 reserve threshold defined; restart behavior stated |
| Framing G (D4 over-build) | D4 parked to §12 (operator confirmed "card this only") |
| Operator Q1 | S1 page once + close notice; `WRITE_EPISODE_S1_REPEAT_UNTIL_ACK` default False |
| Operator Q3, Q4 | S1 table accepted; O1 pending operator in D0 |
| Operator: landed-late summary | Restored via `summary_only` hook on `async_notify`, reusing `_queue_summary_row` |
| Operator: backoff algorithm | Named capped exponential, reset on landed, no jitter (why), cloud-state hold via registry |
| D0 (a) framing | §0 item 3 and §2A: 7 of 9 were URA's own offs; D2 kept |
| D0 intent source | Rollback attribution from the episode `sends` list + `_stamp_cfg_ledger`; URA offs supersede the episode |
| D0 reserve witness | Envoy `reserve_battery_level` sensor via registry; enpower number excluded |
| D0 reserve pending | Checked at verdict time; a landed sample wins |
| D0 freshness | Only net power gets a new gate (classifier-local); nightly drop = missing |
| D0 windows | ON 480 s, OFF 240 s, rollback confirm 600 s |
| D0 debounce | Wait, next slot (D3 step 5) |
| D0 fixture ages | Synthesized ages rule in D1 |
| D0 flap finding | Non-goal; churn backstop stated ineffective; EC-CFG-STRATEGY-FLAP-1 |
| Operator: R2 follow-up, leftovers | Translation keys mapped, debounced = wait; R4/R5/R6/P3/P4 dispositioned in §11 |
