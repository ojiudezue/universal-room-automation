# AUDIT: which decisions should learn their own threshold in training mode (TRAINING-CANDIDATES-1)

Read-only audit, 2026-12-20 ~17:30-18:15 CST (`date` = Sun Dec 20 17:25:28 CST 2026 at start). Madrone only; Wigton not measured.
Card: TRAINING-CANDIDATES-1 (`docs/planning/kanban.data.yaml:982`). Parent: DECISION-TRAINING-MODE-1.

**What I read, honestly:** `decision_calibration.py` (all 1335 lines), `README_v5.109.0.md` (all), `SENSOR_FLEET_CLASSES.md` (all).
The PRESENCE state-of-play doc: lines 1-200 plus the heading index only (1268 lines; NOT read completely). The HVAC state-of-play doc:
headings plus lines 169-218 only (773 lines; NOT read completely). Presence/HVAC verdicts below lean on measured data and code sites, not on
the full docs; treat any presence/HVAC "doesn't fit" as measurement-backed, not doctrine-checked.

## 1. Bottom line

30 candidate decisions found across every coordinator. **FITS-1-WEEK: 3** (one needs a new label signal), **FITS-SLOW: 5**, **DOESN'T-FIT: 22**.
Most of the house is rule/timer/price driven (no score), tiny in weekly volume, or has no checkable outcome. Four producers fired ZERO times
in the window (room rules, music following, optimizer shadow samples, arrival-blip hold): zero is a finding, not a candidate.

**The binding constraint is not label count, it is exposure.** See section 2: with no seed prior and the default target of 1 false/month,
7 days of exposure cannot graduate a decision even with zero falses. Every candidate below needs either a recorder-built seed prior (as garage
got, `const.py:4662+`) or a per-month false target of roughly 2-6. A week of labels alone does not graduate anything.

## 2. What the calibrator actually requires (code, not README)

| Rule | Value | Source |
|---|---|---|
| Hit groups to graduate | >= 30 | `const.py:4638` `TRAINING_MIN_POSITIVES`, checked `decision_calibration.py:1036` |
| Hits per subject (recall by subject) | >= 8 per subject with >= 8 hits | `const.py:4639`, `decision_calibration.py:984,1034` |
| Min days | 7 (decline at 21, then NM offer) | `const.py:4640-4641`, `:1038`, `:1097-1105` |
| Recall at threshold | >= 0.5 | `const.py:4645`, `:1032` |
| Evidence the false rate meets the target | access 0.80, comfort 0.60; plus local-only >= 0.5 | `const.py:4642-4644`, `:1028-1031` |
| Score scale | probabilities; threshold grid 0.50..0.99 | `const.py:4647`; so a lux or minutes score must be mapped to [0,1] by the consumer's `score_fn` |
| Episode ring | 1000 per decision (oldest evicted) | `const.py:4650`; a decision above ~140 episodes/day loses early labels inside the week |
| Prior | `PRIOR_EXPOSURE_MONTHS` = 1.0 only if `seed_prior` is set | `const.py:4646`, `decision_calibration.py:977` |
| Acting while training | supported: an `acted` episode is labelled by reversal / confirm / unconfirmed | `:596-599`, `:837-884`, `:902-908` |

Label machinery that is garage-specific and would need a per-domain adapter: `attribute()` (`:693-721`, cover open/closed states),
`_label_manual_open` (`:775`), `_label_manual_close` (`:822`), passive FALSE sweep `_sweep_labels` (`:886-929`, "no manual open"). Reusable as-is
by any consumer: `note_outcome` kinds `confirm / reversal / prompt_yes / prompt_no` (`:837-884`, `OUTCOME_KINDS :78`).

**Evidence budget** (formula from `decision_calibration.py:978-979`, computed with exposure E = 7 d = 0.23 months; k = false groups scoring >= t;
minimum target false/month that lets a 7-day-old decision pass):

| k falses at t | local rule (>= 0.5) | with seed prior: comfort 0.6 / access 0.8 | no prior: comfort 0.6 / access 0.8 |
|---|---|---|---|
| 0 | 0.99 | 0.29 / 0.67 | 1.54 / 3.57 |
| 1 | 5.1 | 1.2 / 1.9 | 6.4 / 10.1 |
| 3 | 13.8 | 3.0 / 4.0 | 15.8 / 21.3 |
| 10 | 44 | 8.9 / 10.6 | 48 / 57 |

Reading: at the default target 1/month, one false at the chosen threshold blocks day-7 graduation even with a prior (the local rule needs
5.1). A decision with realistic false rates must set a per-decision target in the single digits to tens and ship a recorder-derived prior.

## 3. Candidate inventory

Columns: **Score** = what gates today; **K** = constant (C), per-room option (O), entity knob (N). Counts are Madrone, last 7 days unless stated.
Light/switch/fan counts are from the HA recorder (`states`, URA writes identified by the URA parent-context mark, `ura_context.py:44`); a device
echo later than 5 s loses the mark (`ura_context.py:12-20`), so URA writes are undercounted and reversals counted only after a marked write.

### 3.1 Room level (`coordinator.py`, `automation.py`)

| ID | Decision | Site | Score / K | Outcome label | Weekly count (Madrone) | Verdict |
|---|---|---|---|---|---|---|
| R1 | Turn lights ON at entry when dark | `automation.py:1448-1462` `is_dark`, entry `:1755`; fallback `lighting/darkness.py:128-145` | lux < threshold; default 20 lx `const.py:1734`, per-room option `CONF_ILLUMINANCE_THRESHOLD` (O) | Manual OFF within 120 s of a URA ON (false); URA skipped "not dark" then a person turns it on (miss). Cheap: `ura_context` mark | URA ON 527 light + 790 switch = 1317; manual OFF within 120 s: 16+10 = 26 (2.0%); within 600 s: 70+37 = 107 (8.1%). Per room: only 3 of 30 rooms >= 30/wk (activity log, 14 d) | **FITS-1-WEEK, house-pooled only.** Per-room not feasible. Ring (1000) overflows at 1317/wk. |
| R2 | Turn lights OFF at vacancy (occupancy timeout) | `coordinator.py:674` timeout read, `const.py:1732` default 300 s (O); `automation.py:1965` `_control_lights_exit` | timer, no score; would need score = f(time since last evidence) | Manual ON within 120 s of a URA OFF | URA OFF 564 light + 789 switch = 1353; manual ON within 120 s: 9 (0.7%); within 600 s: 26 (1.9%). Room exits 2933, re-entry within 120 s: 279 (9.5%), 60 s: 147. 15 of 33 rooms >= 30 OFF/wk | **FITS-1-WEEK mechanically, low value:** already ~99% right; learning could only shorten timeouts (energy), which is not what the calibrator optimizes. |
| R3 | Shared-space night failsafe off | `automation.py:4978`; `const.py:148-149` hours 23-5 (O) | schedule + room vacant | none independent | 91/wk (activity log 182/14 d) | DOESN'T-FIT (time rule, no score) |
| R4 | Comfort/humidity fan on/off | `automation.py:3485` (80 F, `const.py:1745`), `:4015` (60%, `const.py:1749`) (O) | sensor threshold | manual flip within window | 47 URA fan-ON over 31 fans; 0 manual reversals within 600 s | DOESN'T-FIT (no falses, volume spread over fans) |
| R5 | Fan recheck VACATED/OCCUPIED | `presence_fan_recheck.py` | rule | its own outcome | arm 19 / outcome 43 per 14 d | DOESN'T-FIT (~21/wk, the outcome is the decision) |
| R6 | mmWave-sole demotion under fan | `coordinator.py:5990-6070` (phantom row `:6065`), `SIGNAL_MMWAVE_FAN_DEMOTED` | corroboration rule | retro `phantom_retro` (fan release within ~22 s) | 28 `occupancy_phantom` + 9 `phantom_retro` = 37; **27 of 28 are one room (Ziri Bedroom)**; 222 in 28 d | DOESN'T-FIT as a house calibrator: a one-room sensor-class problem (pending `sensor_capabilities` override, PRESENCE doc line 58) |
| R7 | Night/sleep lights | `automation.py:2301` | sleep-hours rule | none | folded in R1 volume | DOESN'T-FIT (schedule rule) |
| R8 | Solar blinds close | `hvac_covers.py:536` `_should_hvac_close` | outdoor temp + solar window | manual reopen | 0 URA cover actions in 28 d (winter) | DOESN'T-FIT now (zero fires); revisit in summer |
| R9 | Chatter / stuck-sensor quarantine | `chatter_detector.py`, `const.py:7153` | physics rule | none external: quarantine removes the evidence that would label it | 124 chatter + 45 duty-cycle + 13 continuous anomaly rows | DOESN'T-FIT |
| R10 | Room rules | `coordinator.py` rule executor | rule | `room_rule_reversal` (`const.py:5458` 120 s) | 121 decisions, ALL `automation_off`, 0 fires | DOESN'T-FIT (zero-fire producer: finding) |
| R11 | Music following | `domain_coordinators/music_following.py:96`, `const.py:4811` 0.6 | confidence >= 0.6 | `music_follow_reversal` | 119 decisions / 14 d: 74 `source_has_others`, 36 `source_not_transferable`, 9 failed, 0 success; 0 reversals | DOESN'T-FIT (zero-fire producer: finding) |

### 3.2 Presence / house state

| ID | Decision | Site | Score / K | Label | Weekly count | Verdict |
|---|---|---|---|---|---|---|
| P1 | Enter AWAY (and flap back) | `presence.py:1134` `infer`; alpha `:1227-1232` per doc; confidences hard-coded per branch `:1246-1507` (C) | **no score**: a ladder with fixed 0.7-0.95 | Dwell and whether a resident departure edge preceded it (`person_departure` rows) | AWAY entries 61 / 14 d (19 last 7 d, 42 the week before). Dwell <10 min: 36 of 61; of those 31 had no resident departure within 30 min before. 46 of 61 had no departure edge at all | **FITS-SLOW**: needs a derived score (rebuild of the ladder, Tier 3) and ~19-42/wk is borderline. High value (flapping AWAY drives HVAC/locks). Short dwell is a proxy, not proof (guest to away has no resident departure). |
| P2 | Enter GUEST | `presence.py:6731` `_compose_guest_gate`, `:6813`; `const.py:509,558` | stay-latch over 35 nights | none quick | 27 entries / 14 d, **0 in last 7 d** | DOESN'T-FIT |
| P3 | SLEEP / WAKING | `presence.py` sleep path | schedule + occupancy | none | 8-15/wk | DOESN'T-FIT |
| P4 | Arrival-blip hold (lock regime) | `security_lock_regime.py` `_held_edges` | rule | n/a | fires 0 times (PRESENCE doc line 117) | DOESN'T-FIT (zero fires) |
| P5 | **Egress identity attach: tier 0.6 / 0.75 / 0.9 and consumer floors** | `transit_validator.py:145-180` `egress_identity_tier_labelled`, attach `:2451-2470`; floors `const.py:7764` (security 0.9, notify 0.75, display 0); `const.py:2691,2742` | tier = discrete (single leg 0.6, boosted 0.75, two independent cameras 0.9) (C) | F1 residency edge for the same slug within 15 min (agree); `vetoed` outcome where trust state contradicts the face (false) | 232 crossings/wk, 121 with person_id. `egress_identity_outcome` 339 rows: attached 91 (54 single 0.6, 31 both 0.9, 5 BLE-corroborated), vetoed 28, no_leg 69, ambiguous direction 118. **Edge-matched attaches: 29/wk** (exit 15 of 39, entry 14 of 52). Residency edges per person/wk: oji 49, ziri 31, jaya 20, ezinne 11 | **FITS-SLOW (~10 days to 30 hits; ezinne is the limiting subject at 11/wk).** Label join already exists; high value (6.0.0 gate is recognition RATE). |

### 3.3 HVAC

| ID | Decision | Site | Score / K | Label | Weekly count | Verdict |
|---|---|---|---|---|---|---|
| H1 | Preset change per house state | `hvac.py` cycle (5 min tick `hvac_const.py:13`) | none (mapping) | `compliance_log.override_detected` | 349 preset writes; 13 override rows (3.7%) | DOESN'T-FIT (no score) |
| H2 | Pre-arrival banking (start/stand down) | `hvac.py:7222` `_handle_person_arriving`; window `clamp_hvac_pre_arrival_window_minutes` | event + window | `pre_arrival_arrived` vs `pre_arrival_timeout` in `hvac_excursion_events` | 97 activity rows (BLE+geofence duplicate each arrival); banking excursions 26 arrived + 8 timeout in 28 d = **~8.5/wk**; stand-downs 3/wk | **FITS-SLOW** (~3.5 weeks to 30) |
| H3 | Zone vacancy sweep | `hvac.py` `vacancy_sweep` | gates | override / re-occupancy | 15/wk | **FITS-SLOW** (2 weeks), gates not a score |
| H4 | AC ramp nudge | `ac_ramp_events` | rule | `effective`, `durable` (already recorded) | 0 in 7 d, 8 nudges in 28 d (winter) | DOESN'T-FIT |
| H5 | Comfort fans | `hvac_fans.py` | rule | none | `fan_off` 6/wk | DOESN'T-FIT |

### 3.4 Security / safety / energy / notification / optimizer

| ID | Decision | Site | Score / K | Label | Weekly count | Verdict |
|---|---|---|---|---|---|---|
| S1 | **Perimeter person alert: single-source demote and severity** | `perimeter_alert.py:5052` `_apply_single_source_gate`; `const.py:2657-2660` agreement >= 0.6, min samples 20 (C); demote switch default OFF `const.py:2649` (N) | per-camera agreement rate vs the second NVR (`perimeter_fp_gates.py:212`) | None for truth. Proxies today: second-NVR agreement, ack. **Needs a new signal**: "Real / False alarm" action on the alert (calibrator already has `prompt_yes/no`) | 827 perimeter notifications; person-detected CRITICAL 391 (345 acked, 88%), HIGH 264; gate rows 406 (single_nvr 67, classification exemption 34, night 30, `would_demote` fired 12) | **FITS-1-WEEK once a label button exists** (volume ample). Access/security class: graduation bar 0.8. |
| S2 | Egress mute (identity mutes alert) | `perimeter_alert.py:5403-5549`; `const.py:2691` 0.9 | derived from P5 tier | same as P5 | 153 gate rows (no_record 87, vetoed_unknown 41, ambiguous 25) | DOESN'T-FIT on its own: consumer of P5 |
| S3 | Garage empty-close / departure-close | `security_garage_auto.py:1054` `_maybe_empty_close`, `:1009`; `const.py:4484-4490` 5 min / 20 min / 60 s (C) | timers + photo-eye | manual re-open within N min of a URA close | **UNKNOWN**: shipped today, no baseline. Garage A door: 48 openings / 49 closings last 7 d (recorder, 14 d: 52/53, so a quiet prior week) | **FITS-SLOW** (volume unknown) |
| S4 | Periodic lock sweep (garage close, front lock) | security sweep, 26 `service_call` / 28 d | schedule | n/a | ~6/wk | DOESN'T-FIT |
| S5 | Lock regime (away lock, lockout release) | `security_lock_regime.py` | 300 s dwell, edges | lock state changes 18/wk total | DOESN'T-FIT |
| Sf1 | Hazard notify vs log-only | `safety.py`; `decision_log` safety log_only 273, notification 198 | physical thresholds (low_humidity LOW = 292 of rows) | no ground truth for a physical reading | DOESN'T-FIT |
| E1 | DP planner, arbitrage, EVSE pool, reserve, inclement | `energy*.py`; `dp_eval` 1078/wk, charger on/off ~100/wk, `arbitrage_cycles` 731 rows/wk | price/SOC optimizer (continuous $) | no yes/no outcome | DOESN'T-FIT |
| N1 | Notification routing/suppression | `notification_manager.py` | severity matrix | ack only on CRITICAL perimeter/energy (ack != right) | 2,100+ rows/wk | DOESN'T-FIT (S1 is the useful slice) |
| O1 | Optimizer confidence gate 0.7 | `const.py:6038` | confidence >= 0.7 | `optimizer_shadow_samples` | **0 rows ever** | DOESN'T-FIT (zero-fire producer: finding; shadow table empty while `shadow_cycle_summary` fires 2005/14 d) |

## 4. Ranked top 5 (expected value of a learned threshold)

| # | Candidate | Fit | What goes wrong today with the fixed threshold | Label | Why it ranks here |
|---|---|---|---|---|---|
| 1 | **S1 perimeter person alert (single-source demote)** | FITS-1-WEEK after a "Real / False alarm" action ships | ~655 person alerts/wk (391 CRITICAL + 264 HIGH); the demote that would cut ghost alerts is OFF (`const.py:2649`) because 0.6 agreement / 20 samples are one global guess for 20+ cameras; `would_demote` fired only 12 times | NEW signal (calibrator `prompt_yes/no`, no new math) | Highest alert-fatigue cost and the only candidate where training turns a switched-off feature on. Caveat: second-NVR agreement is not truth. |
| 2 | **P5 egress identity tier / consumer floors** | FITS-SLOW (~10 days; ezinne limits) | Attach rate 44% (121 of 232); single-leg 0.6 attaches (54/wk) and 28 vetoes/wk, and the consumer floors (0.75 / 0.9) are constants that never saw a measured wrong-name rate | CHEAP: residency-edge join exists (29 matched/wk) | The 6.0.0 identity milestone is limited by recognition rate (CLAUDE.md); learning the wrong-name rate per tier lets floors drop where safe. |
| 3 | **R1 light ON dark gate (house-pooled)** | FITS-1-WEEK | Fixed 20 lx for every room: 26 of 1317 URA ONs undone within 2 min (2.0%), 107 within 10 min (8.1%) | CHEAP: `ura_context` mark | Only mechanically clean 1-week fit with real volume; value is modest and per-room tuning is impossible (3 of 30 rooms reach 30/wk), so it learns ONE house-wide darkness mapping. |
| 4 | **P1 AWAY entry** | FITS-SLOW; needs a score built first (Tier 3) | 61 AWAY entries in 14 d, 36 under 10 min; 31 of those without a resident departure edge: the ladder's fixed confidences cannot say "this one is a flap" | CHEAP-ish: `house_state_log` dwell + residency edges | High cost per false AWAY (HVAC setback, lights), but no score exists and trust-hierarchy risk is the highest of the five. |
| 5 | **R2 light OFF at vacancy** | FITS-1-WEEK, low value | Already 0.7% reversed within 2 min (9 of 1353) | CHEAP | Included because it is a clean fit in 15 rooms; do not build for correctness. Garage empty-close (S3) is the better 5th once it has a baseline. |

## 5. Label cost: cheap vs new signal

| Cheap (signal already exists) | Needs a new signal |
|---|---|
| R1/R2 light reversals (`ura_context` mark, `ura_context.py:44`; 5 s echo caveat) | S1 perimeter truth ("Real / False alarm" action; ack is not truth) |
| P5 residency edges (`memory_episodes` `person_arrival/departure`) | R9 chatter (no external truth exists) |
| H2 `pre_arrival_arrived` vs `timeout` | Sf1 hazards (physical, no ground truth) |
| P1 `house_state_log` dwell + residency edges | E1 energy (continuous regret, not yes/no) |
| S3 garage re-open (calibrator ledger already tracks URA cover commands) | |

## 6. Findings that are not candidates but matter

1. **Exposure, not labels, gates a 7-day graduation** (section 2). A recorder-derived `seed_prior` per candidate (as `DECISION_PRIOR_GARAGE_OPEN_V1`, `const.py:4662`) is the mechanism that makes "transition to value quickly" real. ~~The recorder holds >=1 year for light/switch/cover reversals, so priors for R1/R2 can be built offline.~~ **Correction (training plan rev 4 §1.2 #1, D6):** the HA recorder keeps 7 days (`purge_keep_days` 7, `RUNBOOK_recorder_excludes.md:10`); long history lives in the URA DB, so any day-0 fit for R1/S1 reads the URA DB (probe S0, `AUDIT_setup_calibration_history_reach.md`), not the recorder.
2. **Zero-fire producers (measure-first result):** room rules (0 fires, all `automation_off`), music following (0 successes), optimizer shadow samples (0 rows ever), arrival-blip hold (0). None of these can train.
3. **Train-while-acting is already supported** (`decision_calibration.py:596-599`, `:902-908`): comfort decisions need not go silent during training (no-shadow doctrine); they keep the legacy threshold and the calibrator labels the acted episodes by reversal.
4. The calibrator is **per decision with a 1000-episode ring and one subject axis**: it cannot host per-room thresholds for low-volume rooms.

## 7. Method, and what would disprove this

Sources: URA DB `decision_log`, `ura_activity_log`, `memory_episodes`, `house_state_log`, `occupancy_events`, `notification_log`, `compliance_log`, `ac_ramp_events`, `hvac_excursion_events`, `person_entry_exit_events`, `optimizer_shadow_samples` (read-only `sqlite3 -readonly` over `ssh ha`); recorder `/config/home-assistant_v2.db` `mode=ro` (probes run from the session scratchpad, `probe1-4.py`). Windows: `datetime('now','-7 days')` string comparison on UTC/mixed-format ISO timestamps (error up to a few hours at the boundary). Light/switch/fan reversal counts = a non-URA-marked change within 120/600 s after a URA-marked opposite change on the same entity.

Would disprove: (a) R1/R2 low value: a per-room view showing a few rooms with reversal >10%; I only measured house totals. (b) P5 hit count: a longer window with more edge matches than 29/wk (one week, edges within +-15 min, `LIKE '%slug%'` on `node_id`). (c) P1: the short-dwell proxy; a join to BLE/census truth was not done. (d) S1: any per-camera corroboration data showing `would_demote` rates differ strongly by camera (then per-camera, not house, calibration).

Unknown / not measured: Wigton volumes; S3 garage close baseline; per-room R1/R2 reversal rates; overnight vs daytime split; light.* vs switch.* lights in rooms where URA does not drive the device.
