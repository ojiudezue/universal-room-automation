# NOT A BUILD SPEC: archived rev 2 of PLANNING_decision_training_mode.md

Archived 2026-12-20 when the plan was rewritten as setup calibration (operator reframe; ura-arc rule 5). This is history only. The live plan is `docs/planning/PLANNING_decision_training_mode.md`. Nothing below is a requirement.

---

# PLANNING: Decision training mode (per-house learned thresholds)

**Card:** DECISION-TRAINING-MODE-1 (thread `coordinator_manager`, approval explicit 2026-12-20). **Status:** plan **rev 2**,
2026-12-20. Rewritten (not layered) to fix every CRITICAL and HIGH finding, and the plan-text MEDIUMs, from three Tier-3
plan reviews: `docs/planning/reviews/PLAN_REVIEW_garage_training_completeness_2026_12_20.md` (**K-**),
`..._buildprediction_2026_12_20.md` (**B-**), `..._goal_fidelity_2026_12_20.md` (**G-**). Disposition table at the end.
Rev 1 is in git history; not a build spec. **Sibling arc:** GARAGE-ARRIVE-DEPART-AUTO-1
(`PLANNING_garage_arrive_depart.md`, consumer #1). The seam (§4) is word-for-word identical in both plans.

## 0. Charter (operator verbatim)

- "We have to set a reasonable default. Maybe measured per house during training mode. We don't want operators to have
  to guess." (2026-12-20)
- "Training mode is a feature by itself. Linked. But has its own purpose... a key feature of the coordination manager."
  (2026-12-20)
- Card constraints: training must graduate on its own (event count or time cap) and say so; labels come from actions
  people already take; policy stays in the consumer; new houses start from a measured prior, never a guess.
- Standing: no open-ended shadow modes (`feedback_no_shadow_mode_day1_correct`); features die when not switched on.

Goals. **G1:** no operator-typed threshold. **G2:** calibration ends, and an end is never a dead end (graduate, or a
measured offer the operator answers). **G3:** reusable beyond the garage.

## 1. Institutional context verified

### 1.1 Placement: CM-hosted service object
| Question | Evidence | Verdict |
|---|---|---|
| Does the CM host services? | `manager.py:175-221` builds `FanPolicyOracle`, publishes `hass.data[DOMAIN]["fan_oracle"]`, callers tolerate `None` (`:403-409`); CM owns `DecisionLogger`, `ComplianceTracker` (`:263-264`), anomaly-baseline persistence (`:545-575`). | Yes; same pattern. |
| Optimization Coordinator? | switchable (`CONF_OPTIMIZER_KILL_SWITCH`, `optimization.py:5662`); its shadow validator scores finding accuracy (`optimization.py:1504`). | No. REUSE the readiness shape of `_compute_promotion_readiness` (`optimization.py:5642`): flag + `blocked_by` + evidence. |
| A `BaseCoordinator`? | coordinators emit intents through the CM batch (`manager.py:927-1022`); calibration emits none. | No; plain service object. |

**Verdict:** `domain_coordinators/decision_calibration.py`, constructed by the CM, published at
`hass.data[DOMAIN]["decision_calibrator"]`, persisted, clocked and torn down by the CM.

### 1.2 REUSE-or-BUILD
| Piece | Verdict | Evidence |
|---|---|---|
| **Was this a person undoing / doing it, or URA?** | **REUSE pattern + tables** | Room rules already learn accuracy from implicit reversal: `coordinator.py:1297-1400` (`_start_rule_reversal_watch`), `:1402` (`note_rule_reversal_candidate`), `:1422` (`_record_rule_reversal`). They judge **by state, not context**, because HA keeps a call's context on the entity only `CONTEXT_RECENT_TIME_SECONDS = 5` (`homeassistant/helpers/entity.py:82,1237`; review B1 comment at `coordinator.py:1373-1376`). Tables `RULE_REVERSAL_IGNORED_STATES` (`const.py:5237`) and `RULE_REVERSAL_TARGET_STATE` (`const.py:5243`, includes `("cover","open_cover"): "open"`, `("cover","close_cover"): "closed"`) are reused as-is. What is new is a call-site **command ledger** (seam C4) because the calibrator must attribute transitions from many URA writers, not one rule fire. |
| URA context marker | REUSE as a confirming signal only | `ura_write_context()` / `is_ura_context()` (`ura_context.py:62,87`). `ura_ctx_kwargs` marks only light/switch/scene (`ura_context.py:71,80-84`): SC's garage closes through `manager.py:1049-1067` carry no mark today, and the lock regime's `_ctx_kwargs()` (`security_lock_regime.py:3176-3182`) gets `{}` for `lock` (latent; proposed card LOCK-REGIME-CONTEXT-UNMARKED-1 for the orchestrator, not created here). |
| Open sample → forward window → outcome | REUSE pattern | `AgreementTracker` (`perimeter_fp_gates.py:149-220`) |
| Store with load-failure = not eligible | REUSE pattern | `perimeter_alert.py:5183-5195` |
| Readiness report | REUSE shape | `optimization.py:5642` |
| Trip-wires to NM | REUSE | `AnomalyDetector` (`coordinator_diagnostics.py:981`) |
| Persistence | REUSE `Store.async_delay_save` only | no extra shutdown job (HA flushes delayed saves on stop); the CM's DB baseline flush (`manager.py:545-575`) is not touched |
| Fitted coefficients as a rung-1 constant | REUSE precedent | `CONSUMPTION_REGRESSION_V1` (`energy_const.py:143`) |
| DB tables | NOT used (Q1) | `prediction_results` (`database.py:1790`) single-valued columns; `outcome_log` (`:1434`) aggregates; `parameter_beliefs`/`parameter_history` (`:1455,:1468`) zero readers per rev-1 grep (not re-run for rev 2; KEEP + DOCUMENT, untouched) |
| Calibration service | NEW | grep `training|calibrat|likelihood_ratio|graduat`: only unrelated hits |
| JEV spike | Informs | label leakage killed it; labels here come from human actions, and D0 scores each group only on arrivals it did not define (garage plan D0) |

### 1.3 Docs read
`CM_MANUAL.md` (§1, 4, 5), `URA_ARCHITECTURE_MAP.md` (§2, 5), lockout plan (INV-1, Phase 2), the arrival-gap audit, JEV
spike plan, NVR witness plan §7, both rev-1 plans, the three reviews. For rev 2, `PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md`,
`IDENTITY_FUSION_CAMERAS_MANUAL.md` and `SECURITY_COORDINATOR.md` were read in full by a read-only prober; what changes
this plan: (a) egress direction is biased to `exit` (manual lines 1093-1095), so it cannot be a confirm source (the
consumer names confirm entities, seam C2/C6); (b) Store and context facts above; (c) nothing in the presence ledger is
re-asserted here (this plan owns no presence producer). **F1-F5:** the calibrator produces no identity fact; it consumes
the consumer's F5-class evaluations and labels them with manual actions (not an identity fact).

## 2. Falsifiable invariants

- **INV-T1 (no unearned threshold).** `result()` returns `state in {graduated, operator_accepted}` with a non-None
  `threshold` only when (graduated) every seam-C7 condition holds at that threshold on the current episode set and
  `table_version`, or (operator_accepted) the operator accepted that exact measured offer. Every other reachable state
  — training, declined, off, Store load failure, ledger-hash change, `target <= 0`, recall below floor, missing
  calibrator — yields no threshold. **Falsify:** any path that hands out a threshold without C7 or an accept, or with a
  stale `table_version`, or graduated by the prior alone (`p_local` below floor).
- **INV-T2 (labels are human).** No state change within `ura_attribution_s` after a same-direction `note_ura_command` on
  that target, and none carrying a URA context, is ever counted as a manual action (HIT or MISS); no reaching of a
  URA-commanded state is ever a reversal. **Falsify:** a URA open whose `opening` lands 6 s later with a fresh `Context()`
  producing a HIT; a URA sweep close counted as a manual close (reversal) of an acted episode.
- **INV-T3 (training always ends, and restarts never reset it).** A decision registered at T is in `graduated`,
  `declined`, `operator_accepted` or `off` by T + `TRAINING_MAX_DAYS` (+ any operator extensions) + one clock tick, with
  T read from the Store. Re-registering with an unchanged ledger hash, a restart, or a reload never moves T. **Falsify:**
  a decision still `training` on day 22 after N restarts and re-registers; or a decision with zero evaluations not
  declined.
- **INV-T4 (never actuates).** The calibrator and its CM wiring call no `hass.services` method. Proven behaviourally
  (a `hass.services.async_call` spy across a full train → graduate → decline → accept run), not by grep.

## 3. Producer and consumer checks

**Producers (this plan):** episodes, labels, LR table, threshold, state.
- *LR arithmetic.* Per signal state s: LR(s) = [(hits with s + 1 + prior_hits(s)) / (hits + n_states + prior_hits)] ÷
  [(falses with s + 1 + prior_falses(s)) / (falses + n_states + prior_falses)], counts from every in-scope labelable
  episode (record_floor gates snapshot storage, never counts, seam C3), prior counts scaled to
  `PRIOR_EXPOSURE_MONTHS`.
- *Rate arithmetic* (seam C7): Gamma-Poisson with a Jeffreys base. Worked numbers, target 1 false open/month, 30.44-day
  months, zero local false groups above the chosen `t` unless stated:

  | Case | Local only (Jeffreys) | With prior 1.0 month, 0 prior falses at t | With prior 1.0 month, 1 prior false at t |
  |---|---|---|---|
  | day 7 (0.23 mo), 0 local falses | 0.50 | 0.88 | 0.52 |
  | day 14, 0 local falses | 0.66 | 0.91 | 0.60 |
  | **day 21, 0 local falses (clean Madrone-like stream)** | **0.76** | **0.934** | **0.66** |
  | day 21, 1 local false above t | 0.29 | 0.66 | 0.36 |
  | day 28, 0 local falses | 0.83 | 0.95 | 0.72 |
  | day 42, 0 local falses | 0.90 | 0.97 | 0.81 |

  (Regularized incomplete gamma, computed exactly; e.g. P(Gamma(0.5,
  1.69) ≤ 1) = 0.934; P(Gamma(0.5, 0.69) ≤ 1) = 0.76; P(Gamma(1.5, 1.69) ≤ 1) = 0.66.) Consequences: (1) **a clean
  Madrone-like stream graduates at day 21 under the defaults** (0.934 ≥ 0.80, local 0.76 ≥ 0.5); (2) a single local
  false above `t` pushes `t` up until that false sits below it, paid for in recall, which the recall floor bounds; (3) the
  prior alone cannot graduate a house: `p_local ≥ 0.5` needs ~7 days with zero falses above `t`.
- *Prior exposure.* `PRIOR_EXPOSURE_MONTHS` = 1.0: the seed comes from 30 days of Madrone recorder history (garage D0). At
  Madrone that history predates `registered_at`, so prior and local never overlap. At another house it is a foreign
  prior, weighted as one month, and the local floor forces that house's own week first.
- *Selection bias.* LRs counted over every episode (garage `record_floor = 0`); `record_floor` only limits stored
  snapshots (B-H3).
- *Threshold search.* Fixed `THRESHOLD_GRID` (0.50 to 0.99, step 0.01), lowest passing value; recall gated overall and per
  subject, so a 3 %-recall threshold cannot graduate (B-H2).
- *Dependency health.* Label source = the garage cover's manual transitions. T0 measures: opens/day per door, emitted
  state set, URA command→state latency, share of opener-side/scheduled moves (Garage B moved with no HA call 2026-10-11,
  card HVAC-GARAGE-GUARD-STAGED-SUNSET-1), share of arrivals at an already-open door (`unlabelable`), share of co-arrivals.
- *Fire check.* New producer; ships zero-evaluation and zero-label trip-wires (T2).
- *Forward trace.* `result()` → consumer gate (garage D4); graduation → C9 act + page; decline → C7 offer → operator.

**Consumers.**
| Reader | Reads | Class |
|---|---|---|
| Garage D4 | `state`, `threshold`, `lr_table`, `table_version` | access trust |
| Garage D3 | `lr_table`, `table_version` (scoring) | trust |
| `sensor.ura_decision_training` | full result | display |
| Trip-wires | counters, post-graduation false groups | diagnostic → NM |

## 4. Seam with consumers

### SEAM CONTRACT (seam-v2) — identical text in `PLANNING_garage_arrive_depart.md` and `PLANNING_decision_training_mode.md`

This block is copied byte-for-byte into both plans. A change to one is a change to both in the same commit; a reviewer
diffs the two blocks. Base: completeness review §4, training plan's names.

**C0. Owners.** The **calibrator** (`domain_coordinators/decision_calibration.py`, built and held by the Coordinator
Manager at `hass.data[DOMAIN]["decision_calibrator"]`) owns: episodes, labels, the URA-command ledger and its matching,
the likelihood-ratio (LR) table, the threshold, graduation / decline / operator acceptance, the training clock, and
persistence (one HA Store, `f"{DOMAIN}.decision_calibration"`; no DB table, no `_write_queue`). The **consumer** (garage:
`GarageAutoController`, Security Coordinator) owns: the signals and their independence groups, `score_fn`, `gate_fn`
(the minimum-signal rule), the action, the target false-action rate, who is allowed (allowlist), the operator override,
the safety floors, and reporting every URA command it issues. Transport is direct method calls; there is no dispatcher
signal (`SIGNAL_DECISION_EVALUATED` is not built). A missing calibrator, an exception, or a Store load failure = the
consumer does not act.

**C1. Names.** `decision_id` is the decision's name and only that (`"garage_open"`). `episode_id` is the calibrator's
uuid for one episode. `subject` is a `person.*` entity id. `target` is the label entity the action moves (garage: the
door's cover entity id). `episode_hint` is the consumer's own id (D3's approach-ring id), stored for traceability only.

**C2. `register(spec: DecisionSpec) -> None`.** Fields: `decision_id`; `safety_class` (`access` | `comfort`);
`signals` (name → allowed discrete states, independence `group`); `score_fn(signals, lr_table) -> float` and
`score_fn_version`; `gate_fn(signals) -> bool` and `gate_fn_version` (the minimum-signal rule); `targets`: per target,
`label_entity`, `manual_open_transitions` (garage: `closed -> opening` or `closed -> open`; T0 reports which each door
emits), `confirm_entities` (may be empty, see C6); windows `episode_gap_s`, `label_window_s`, `reversal_window_s`,
`confirm_window_s`, `co_subject_s`, `ura_attribution_s`; `record_floor` (garage: 0.0, every episode stored);
`target_false_per_month`; `seed_prior` (name of a rung-1 constant or None). The consumer supplies every number from its
own named rung-1 constants. **Idempotent:** the **ledger hash** covers `score_fn_version`, the signal schema, label and
confirm entities and the windows. Same hash = no-op (the clock and ledger are untouched, so restarts and re-registers
never reset training). A changed ledger hash resets the ledger and the clock and pages NM once. `gate_fn_version`,
`target_false_per_month` and `seed_prior` are outside the hash: a change re-derives from the stored episodes (the gate is
re-applied to stored peak snapshots), nothing resets. `registered_at` and accrued exposure persist in the Store.

**C3. `evaluate(decision_id, subject, target, now, signals, *, table_version, acted=False, episode_hint=None)`.** The
consumer calls it on every input change for every `(subject, target)` pair inside its approach ring; the consumer decides
WHICH evaluations exist, the calibrator decides episode boundaries. Episode key = `(decision_id, subject, target)`. An
episode opens at the first evaluation for its key and closes after `episode_gap_s` with no evaluation for that key, or
on `end_episode(decision_id, subject, target, now)`. The calibrator keeps the peak-score snapshot (signals, score,
`gate_fn` result, whether the target read `closed`, `table_version`) for every episode at or above `record_floor`, and
per-signal state counters for every episode regardless of `record_floor` (the floor gates snapshot storage only, never
the counts the LRs are estimated from). `acted=True` marks the evaluation the consumer acted on.

**C4. `note_ura_command(target, service, now, source)`.** Called by the consumer for **every** URA command on a label
entity, from every URA path (garage: D1 empty close, D2 departure close, D4 open, D4 no-entry close, SC sweep close,
SC lockdown close), **before** the service call. `source` is a short reason string. This is the attribution ledger. It
does not depend on HA context (HA keeps a call's context on the entity only ~5 s, `homeassistant/helpers/entity.py`
`CONTEXT_RECENT_TIME_SECONDS`; URA's room rules hit the same wall and judge by state, `coordinator.py:1297-1400`,
`RULE_REVERSAL_*` at `const.py:5230-5260`).

**C5. Attribution rule (calibrator).** A state change on a target is **URA's** if (a) a `note_ura_command` on that target
in the same direction (open: → `opening`/`open`; close: → `closing`/`closed`) was issued within `ura_attribution_s`
before it, or (b) its context passes `is_ura_context` (`ura_context.py:87`), a confirming signal only. Otherwise it is
**manual**. Transitional and unknown states (`RULE_REVERSAL_IGNORED_STATES`, `const.py:5237`) are never a manual action;
reaching the commanded state (`RULE_REVERSAL_TARGET_STATE`, `const.py:5243`) is never a reversal. A manual change in the
direction **opposite** to a URA command on that target within `reversal_window_s` is a **reversal** only if no entry
evidence was seen since that command (garage occupancy, a vehicle, a confirm entity, or the subject's house BLE turning
home, reported by the consumer as `note_outcome(kind="entry")`); with entry evidence it is the driver closing the door
behind them: no label, and a later confirm still labels HIT (Tier-3 review A-H2). For a **close** command the
attribution window is `ura_attribution_s` plus the target's own pre-close delay (`DecisionTarget.close_extra_s`, the
opener's Closing Delay; review A-M1), so a delayed URA close is never booked as human.

**C6. Labels (calibrator).**
- *In scope:* an episode counts only if `gate_fn` held at its peak. Otherwise it is `out_of_scope` (walk-ups with no
  in-car evidence are neither hits nor falses nor misses).
- *Labelable:* the target read `closed` at the episode peak. Otherwise `unlabelable` (a door already open for another
  car or for someone working is no evidence either way).
- *Passive HIT:* a manual open of the target within `label_window_s` after the peak. One manual open labels at most one
  **co-arrival group**: in-scope labelable episodes on the same target whose peaks are within `co_subject_s` of each
  other (people in one car). The group counts as ONE hit for the threshold and false-rate math; each subject in it gets
  recall credit. The same subject's episodes on other targets in that window become `unlabelable`.
- *Passive FALSE:* an in-scope labelable group with no manual open of the target within `label_window_s`. Counted once
  per group.
- *MISS:* a manual open with no in-scope episode on that target in the preceding `label_window_s`; stored with the best
  recent below-floor snapshot (if any).
- *Acted* (after graduation): HIT on `note_outcome(kind="confirm")` within `confirm_window_s` with no reversal; FALSE on
  a reversal (C5) or on `note_outcome(kind="reversal")` (garage: the no-entry auto-close, which runs ONLY when a confirm
  entity is configured: without one "no entry" is unknowable, so a person who walked in and left the door open would
  become a FALSE + page; review A-H1). If `confirm_entities` is empty
  or the confirm producer is unhealthy, an acted episode with neither confirm nor reversal is `unconfirmed`: excluded
  from both counts, and if `unconfirmed` exceeds `TRAINING_UNCONFIRMED_PAGE_SHARE` of acted episodes over 14 days, NM
  pages "set a confirm entity for <target>". Misses keep flowing through the passive path after graduation.

**C7. Threshold, graduation, decline (calibrator).** Over a fixed grid `THRESHOLD_GRID`, per candidate `t`: `k` = local
FALSE groups with peak score ≥ `t`; `E` = local exposure in months (accrued only while the calibrator was loaded and the
consumer registered; persisted). Prior: Gamma(`0.5 + k_prior(t)`, `PRIOR_EXPOSURE_MONTHS`), where `k_prior(t)` is the
seed's false count at `t` scaled to `PRIOR_EXPOSURE_MONTHS`. Posterior Gamma(`0.5 + k_prior(t) + k`,
`PRIOR_EXPOSURE_MONTHS + E`); `p_meets(t)` = P(rate ≤ `target_false_per_month`). `p_local(t)` = the same with no prior
(Jeffreys Gamma(`0.5 + k`, `E`)). `t` passes when ALL hold: `p_meets ≥ GRAD_CONFIDENCE[safety_class]`;
`p_local ≥ TRAINING_LOCAL_MIN_P` (a prior can never graduate a house on its own); recall at `t` ≥ `TRAINING_MIN_RECALL`
overall AND for every subject with ≥ `TRAINING_MIN_SUBJECT_POSITIVES` positives; hits ≥ `TRAINING_MIN_POSITIVES`;
days ≥ `TRAINING_MIN_DAYS`. The threshold is the lowest passing grid `t`. Scores are recomputed with the current
`lr_table` (one `table_version`, re-derived only on the hourly clock tick). At `registered_at + TRAINING_MAX_DAYS`
with no pass: state `declined`, and NM pages once with the best measured operating point ("at t=0.83: 1.4 false
opens/month measured, 95% bound 4.1, recall 82%, 34 arrivals") and three actions: **Accept** (state
`operator_accepted` at that `t`, frozen until re-derived by a new accept), **Keep training** (clock extended by
`TRAINING_MAX_DAYS`, repeatable), **Turn off** (state `off`). The same three are buttons on the CM device. No answer =
stays `declined`, one reminder after 7 days, then quiet.

**C8. `result(decision_id) -> CalibrationResult`.** `state` (`training` | `graduated` | `operator_accepted` |
`declined` | `off` | `unavailable`), `threshold`, `lr_table`, `table_version`, `p_meets_target`, `p_local`,
`false_per_month_ucb95` (display), `recall_at_threshold`, `recall_by_subject`, counts (`hits`, `falses`, `misses`,
`out_of_scope`, `unlabelable`, `unconfirmed`), `days`, `exposure_months`, `blocked_by[]`, `declined_offer` (the C7
operating point). The consumer acts only when `state in {graduated, operator_accepted}`, `threshold is not None`, and its
live score was computed with `lr_table` at the same `table_version`; anything else = no act, logged `would_act`.

**C9. Graduation effect.** Graduation turns acting on for subjects already on the consumer's allowlist, and NM pages the
operator with the numbers and a one-tap **Undo** (= Turn off, C7). The allowlist is the opt-in; graduation is not a second
switch. `operator_accepted` behaves the same.

**C10. Not in v1.** No close decisions are registered (the garage's D1/D2 closes are logged by the consumer only; they
are reported through `note_ura_command` purely for attribution). No per-subject thresholds (recall is reported and gated
per subject; the threshold is one per decision).

**Generality check (named, not built):** occupancy-trust lone-sensor distrust (reversal = manual light-on after URA
declared empty); pre-arrival HVAC "arriving" prediction (confirm = person home in window). Both fit C2-C8 with no spec
change.

## 5. Deliverables

### T0: label-source probe (read-only; go/no-go) — run with garage D0
30-day recorder query over each consumer-configured label entity (Madrone: the two garage covers, named here for the probe
only; the runtime reads them from the consumer). Reports: manual opens/day per door; emitted transition set
(`closed -> opening` vs `closed -> open`); URA command→state latency (p50/p99, sets `ura_attribution_s`); manual changes
within 30 s of a URA command; opener-side/scheduled clusters; share of arrivals at an already-open door; co-arrival share;
projected days to `TRAINING_MIN_POSITIVES`; and a **replay of C6/C7 over the 30 days** giving the would-be day-21 state.
Report `docs/planning/AUDIT_decision_training_label_sources.md`. HA keeps no cover context for URA closes today, so
context propagation is not measurable from history; one operator-approved test write per door measures it (optional,
confirming signal only).
- **Gate:** GO if Garage A projects ≥ `TRAINING_MIN_POSITIVES` in ≤ `TRAINING_MAX_DAYS`, scheduled/opener-side moves are
  < 10 % of opens, and the replay graduates or produces an offer the operator would accept. Otherwise the numbers go to the
  operator before build (no silent re-plan). Gate numbers are probe constants named in the audit (`T0_MIN_POSITIVES` 30,
  `T0_MAX_DAYS` 21, `T0_MAX_SCHEDULED_SHARE` 0.10).

### T1: `decision_calibration.py` core (Tier 3, ships with T2)
Pure state: episodes (C3), ledger and attribution (C4/C5), labels (C6), LR table, threshold/graduation/decline/accept (C7),
re-scoring through `score_fn`, re-gating through `gate_fn`, `to_dict`/`load_dict`. Caller passes `now`.
- **Tests (behavioural, driving the module's public API with recorded-shape streams; no greps):**
  `test_clean_stream_graduates_day21_default_knobs` (0 falses, 30+ hits → `graduated`, p_meets ≈ 0.934),
  `test_prior_alone_cannot_graduate` (local falses present, prior clean → blocked `local_below_min`),
  `test_low_recall_threshold_blocked` (only false at 0.93 → no 3 %-recall graduation),
  `test_per_subject_recall_blocks`, `test_unattainable_declines_with_offer`, `test_accept_offer_sets_operator_accepted`,
  `test_keep_training_extends_clock`, `test_zero_evaluations_declines_no_evidence`,
  `test_late_state_push_after_ura_open_not_hit` (URA open noted, `opening` 6 s later with fresh `Context()`),
  `test_ura_sweep_close_not_reversal`, `test_manual_close_after_auto_open_is_reversal`,
  `test_two_people_one_car_one_hit`, `test_second_car_at_open_door_unlabelable`, `test_walkup_out_of_scope`,
  `test_sibling_door_episode_unlabelable`, `test_below_floor_episodes_still_counted`,
  `test_miss_recorded_with_snapshot`, `test_unconfirmed_excluded_and_pages`, `test_ledger_hash_change_resets`,
  `test_gate_or_target_change_rederives_only`, `test_table_version_increments_on_tick_only`,
  `test_corrupt_load_unavailable`. Config extremes: target 0, target 1000, `TRAINING_MIN_POSITIVES` unreachable,
  `record_floor` above every score, `GRAD_CONFIDENCE_ACCESS` 0.99.
- **Discriminating check:** synthetic stream with 2 false groups/month above t=0.70: `blocked_by` includes the rate at
  0.70 and graduation lands at the higher grid `t` where they fall below, if recall there ≥ floor; else decline with
  offer. A calibrator that ignored exposure graduates at 0.70; one that ignored recall graduates at 0.94.

### T2: CM hosting, sensor, buttons, trip-wires (Tier 3, with T1)
- Constructed in `CoordinatorManager.__init__` beside `fan_oracle`; `None`-tolerant. Store loaded in `async_start` before
  any consumer registers; saved with `async_delay_save` on label finalisation and clock ticks; no extra shutdown job.
  Hourly `async_track_time_interval` clock (accrues exposure, re-derives the table, checks graduation/decline).
  `async_track_state_change_event` on registered label/confirm entities; unsubscribes in `async_stop`.
- `sensor.ura_decision_training` on the CM device (state = decisions in training; attributes = per-decision result).
  Buttons on the CM device per decision: **Accept measured**, **Keep training**, **Turn off** (also as NM actions on the
  decline page and as **Undo** on the graduation page).
- Trip-wires (AnomalyDetector → NM): zero evaluations or zero labels for `ZERO_FIRE_H` while training; post-graduation
  false groups > `DRIFT_FACTOR` × expected over `DRIFT_WINDOW_DAYS`; decline (announced); unconfirmed share (C6).
- **Tests:** `test_cm_constructs_calibrator_before_coordinators` (runs `async_setup_entry` on a real config entry),
  `test_inert_without_consumers_byte_identical`, `test_listeners_unsubscribed_on_stop`,
  `test_restart_does_not_reset_training_clock` (Store round-trip + re-`register()` between ticks),
  `test_clock_declines_without_evaluations`, `test_no_service_calls_full_run` (INV-T4 spy),
  `test_buttons_route_to_accept_keep_off`.
- **Live:** after restart `sensor.ura_decision_training` = 0, no log errors, `.storage/universal_room_automation.decision_calibration`
  exists. After garage D4 registers: `state=training`; `hits` rises after a manual garage open; after the next SC sweep
  close of an open garage, `hits`/`falses` unchanged and the ledger shows the command (INV-T2 live).

### T3: seed prior constant (Tier 1, data; lands with garage D0)
`DECISION_PRIOR_GARAGE_OPEN_V1`: per-signal hit/false counts, false counts per grid `t`, exposure months, fit date, source
script. Rung 1. **Verify:** re-running the committed script reproduces it.

## 6. Knobs
| Knob | Default | Rung | Why |
|---|---|---|---|
| `TRAINING_MIN_POSITIVES` | 30 | 1 | ~1.5 weeks of Madrone arrivals (counted after co-arrival dedup) |
| `TRAINING_MIN_SUBJECT_POSITIVES` | 8 | 1 | a subject's recall is gated once it has this many |
| `TRAINING_MIN_DAYS` | 7 | 1 | one weekday/weekend cycle |
| `TRAINING_MAX_DAYS` | 21 | 1 | the exit; extended only by the operator's Keep training |
| `GRAD_CONFIDENCE_ACCESS` / `_COMFORT` | 0.80 / 0.60 | 1 | posterior bar (Q2) |
| `TRAINING_LOCAL_MIN_P` | 0.5 | 1 | the prior cannot graduate a house alone |
| `TRAINING_MIN_RECALL` | 0.5 | 1 | no useless threshold |
| `PRIOR_EXPOSURE_MONTHS` | 1.0 | 1 | how much the seed counts; 0 = local only |
| `THRESHOLD_GRID` | 0.50..0.99 step 0.01 | 1 | fixed search grid |
| `TRAINING_UNCONFIRMED_PAGE_SHARE` | 0.5 | 1 | confirm-entity nag |
| `EPISODE_RING_MAX` | 1000 | 1 | Store size bound |
| `ZERO_FIRE_H` | 72 | 1 | silence trip-wire |
| `DRIFT_FACTOR` / `DRIFT_WINDOW_DAYS` | 3 / 14 | 1 | drift alarm |
| `DECLINE_REMINDER_DAYS` | 7 | 1 | one reminder then quiet |
| `CLOCK_INTERVAL_MIN` | 60 | 1 | clock tick |
| Consumer windows, target, override | consumer's | consumer's rungs | seam C2 |

Card knob name `TRAINING_MIN_LABELLED_EVENTS` = `TRAINING_MIN_POSITIVES` (one name; the card is corrected at the next
board reconcile by the orchestrator).

## 7. Non-goals
No classifier or ML. No hand-labelling UI. No cross-house sync (the prior is a constant). No actuation. No learned signal
independence. No per-subject thresholds (recall is gated per subject). No OC changes. No DB table in v1. No recorder
backfill inside URA. No consumer other than the garage `garage_open`; **no labelling of close decisions in v1** (closes are
reported only for attribution).

## 8. Tier
Tier 3: shared primitive gating an access action; failure = a quietly wrong threshold. Build reviews A, B, C (mutation on
the INV-T1/T2/T3 sites: the C7 pass test, the C5 attribution check, the Store-read `registered_at`), D, and framing G.
Builder `ura-super-builder`. No DB triggers (Store).

## 9. Drift check (ura-arc rule 7)
| Operator said | Where it drifted (rev 1) | Correction (rev 2) | Status |
|---|---|---|---|
| "don't want operators to have to guess" | — | operator sets only the target; on decline they answer a measured offer | held |
| training must graduate; no shadow mode | rev 1 math could not graduate at day 21 (G-1) | explicit prior exposure; day-21 clean stream = 0.934 | fixed |
| an end is not a dead end | `declined` had no exit (G-2) | Accept / Keep training / Off | fixed |
| features die when not switched on | graduation offered a one-tap enable on top of a default-off switch (G-9) | graduation acts for allowlisted subjects with page + Undo | fixed |
| measured per house | prior could graduate a house alone (B-H1) | `TRAINING_LOCAL_MIN_P` | fixed |
| CM feature, own purpose | — | CM-owned module | held |

## 10. Operator picks
- **Q1. Persistence.** A (rec): HA Store. B: DB table (Tier 2-DB, write-queue load).
- **Q2. Graduation bar for access (`GRAD_CONFIDENCE_ACCESS`).** With target 1 false open/month and the defaults
  (`PRIOR_EXPOSURE_MONTHS` 1.0, local floor 0.5), a clean stream reaches: 0.88 at day 7, 0.91 at day 14, 0.934 at day 21.
  **A (rec): 0.80** — a clean Madrone stream graduates once `TRAINING_MIN_DAYS` and `TRAINING_MIN_POSITIVES` are met
  (~day 10-11 on 27 arrivals/week), Wigton after its own clean week. **B: 0.90** — graduates by day ~14 on a clean stream;
  any local false above `t` usually means a higher `t`. **C: 0.70** — local evidence alone (0.76) would pass at day 21; the
  prior adds little. The 95 % bound is shown, not gated (at day 21 with zero falses it is still ~4/month; a 95 % gate
  needs ~3 months and would be a shadow mode).
- **Q3. What graduation does.** **Recommend: act for subjects already on the consumer's allowlist, page with the numbers
  and one-tap Undo** (G-9). Safety check: the allowlist is an explicit per-person opt-in, D4 keeps every access gate
  (INV-G2), and D4's first deploy already has a Tier-3 operator checkpoint; no safety reason found to require a second tap.

## Review disposition
| Finding | Disposition |
|---|---|
| K-H5 / B-C1 context-only labels | Fixed seam C4/C5 (command ledger by time window + state tables; context confirming only); INV-T2; tests |
| K-H7 RULE_REVERSAL prior art | Fixed §1.2 REUSE row, seam C4/C5 |
| K-S1..S14 / B-C2 / G-4 seam | Fixed §4 (one contract, identical in both plans); `decision_id` one meaning; episodes keyed by subject AND target; gate in the math; LR table owner = calibrator; Store not DB; close decisions dropped |
| G-1 / B-H1 cannot graduate; prior dominates | Fixed §3 worked table, seam C7 (prior exposure, local floor), test |
| B-H2 degenerate threshold | Fixed seam C7 (grid, recall floor overall + per subject) |
| B-H3 selection bias | Fixed seam C3, §3 |
| B-H4 / G-10 co-arrival, open door | Fixed seam C6 (co-arrival group, `unlabelable`) |
| B-H8 clock resets on restart | Fixed seam C2, INV-T3, T2 test |
| B-H9 / K-M4 confirm starvation | Fixed seam C6 `unconfirmed` path + page; garage plan names the confirm entities |
| G-2 declined dead end | Fixed seam C7, T2 buttons |
| G-9 stacked switches | Fixed seam C9, Q3 |
| B-M3 walk-ups | Fixed seam C6 `out_of_scope` |
| B-M4 pooled recall | Fixed seam C7 |
| B-M5 shutdown flush race | Fixed §1.2, T2 (`async_delay_save` only) |
| K-M8 `opening` assumption | Fixed seam C2, T0 |
| K-M7 unnamed numbers | Fixed §6, T0 constants |
| Hollow tests (INV-T4 grep, CM stub, context-only, no restart) | Fixed T1/T2 test lists |
| Garage-only findings (K-H1-H4, H6, B-C3, B-H5-H7, G-3, G-5-G-8) | In the garage plan's table |

No finding rejected.

## Operator amendment 2026-12-20 (binding; supersedes conflicting text above)

Operator, verbatim: "we solve this through detecting false opens and closing quickly. False negatives we deal with by having a fail safe ie a button that says, I'm arriving. We could even send a text equivalent of 'I think you're arriving. True?'" Then: "I want to get building."

1. **False opens are contained, not prevented by statistics alone.** The no-entry close (D4) is the primary false-open control: a URA open with no garage-to-house entry or car-in-garage within the window closes the door and pages. Every such close is a labelled false open. Graduation bar stays 0.80 (pick A) because the cost of a false open is bounded by this fast close.
2. **False negatives get a fail-safe.** An "I'm arriving" action (phone app actionable notification / dashboard button, per person) that opens through the same `_fire_open()` gates minus the confidence threshold (person on the allowlist, in-car or near-home evidence present, door state known). Its use is a labelled MISS (the model should have opened).
3. **"I think you're arriving. True?" prompt.** When the score crosses a lower ASK threshold but not the OPEN threshold, send an actionable notification to that person: Yes (open now) / No. Yes = labelled HIT + open; No = labelled false alarm; no answer = unlabelled. This is a label source the calibrator consumes (seam-v2 label kinds: add `prompt_yes`, `prompt_no`, `fail_safe_open`), and it ends label starvation once auto-open is live. Knob: `GARAGE_ASK_MIN_CONFIDENCE` (entity knob, rung 3; default learned as a fraction of the open threshold; 0 disables prompts). Prompt latency over precision: send at once, never wait.
4. **Picks taken (operator "get building", recommended defaults):** garage Q1 A (in-car evidence + score; house Bluetooth not required), Q2 A (empty-garage close on at ship), Q3 A, Q4 skip iCloud3, Q5 keep sweep behind new checks; training Q2 A (0.80), Q3 A (auto-enable for allowlisted people with page + one-tap Undo). Q6 (Garage A room cameras) is an operator action, still open.
5. **Sequencing unchanged:** D0+T0 probes → D1+D2 (Tier 2-DB) → D3 + T1/T2 → D4 with fast close, ask prompt and fail-safe (Tier 3). The ask prompt and fail-safe ship with D4, not before.
6. **Notification channel at Wigton:** Oji's own phone (companion app) for now; WhatsApp on a consumer-side second number later (see WIGTON card). Channel choice lives in NM config, not in this arc.
