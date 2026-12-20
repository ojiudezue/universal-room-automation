# PLANNING: Decision training mode (per-house learned thresholds)

**Card:** DECISION-TRAINING-MODE-1 (thread `coordinator_manager`, approval explicit 2026-12-20). **Sibling arc:**
GARAGE-ARRIVE-DEPART-AUTO-1, planned in `docs/planning/PLANNING_garage_arrive_depart.md` (consumer #1; blocked by this
card). **Status:** plan, unreviewed. Tier 3, so it needs two plan reviews (completeness, adversarial build-prediction)
plus framing G (goal fidelity) before build.

## 0. Charter: what the operator asked for

- "We have to set a reasonable default. Maybe measured per house during training mode. We don't want operators to have
  to guess." (2026-12-20)
- "Training mode is a feature by itself. Linked. But has its own purpose... a key feature of the coordination manager."
  (2026-12-20)
- Card constraints: training must graduate on its own (event count or time cap) and say so. Labels come from actions
  people already take. Policy stays in the consumer. New houses start from a measured prior, never a guess.
- Standing constraint: no open-ended shadow modes (memory `feedback_no_shadow_mode_day1_correct`).

Every deliverable below serves one of three goals. **G1:** no operator-typed threshold. **G2:** calibration ends
(graduate or decline). **G3:** reusable by more than the garage.

## 1. Institutional context verified

### 1.1 Placement: CM-hosted primitive, not the Optimization Coordinator

| Question | Evidence | Verdict |
|---|---|---|
| What does the CM host today besides coordinator sequencing? | `manager.py:175-221` constructs the `FanPolicyOracle` singleton in `CoordinatorManager.__init__`, publishes it at `hass.data[DOMAIN]["fan_oracle"]`, and documents that callers must tolerate `None` (`:403-409`). The CM also owns `DecisionLogger` and `ComplianceTracker` (`:263-264`, classes at `coordinator_diagnostics.py:257,390`), a setup `AnomalyDetector`, and anomaly-baseline persistence with a periodic save plus a Stage-1 `async_add_shutdown_job` flush (`:545-575`). | The CM already hosts cross-coordinator services. A calibration service fits this pattern. |
| Should it live inside the Optimization Coordinator? | The OC is a switchable coordinator (CM_MANUAL §4.4) with its own kill switch (`CONF_OPTIMIZER_KILL_SWITCH`, `optimization.py:5662`) on a 5-minute cycle. Its shadow machinery answers a different question: was an optimizer *finding's* predicted effect observed (`_run_shadow_accuracy_validator`, `optimization.py:1504`, comfort and occupancy-accuracy only), with L1-to-L2 promotion gated at 20 samples and 0.60 accuracy (`const.py:6309-6313`, `optimization.py:5642`). | **No.** A threshold for an access decision must not depend on the optimizer being on, and "finding accuracy" is not threshold derivation. **REUSE the shape** of `_compute_promotion_readiness`: a `ready` flag plus a canonical `blocked_by` reason list plus evidence. |
| Should it be a coordinator (`BaseCoordinator`)? | `base.py` coordinators emit intents through the CM batch (`manager.py:927-1022`). Calibration emits no actions. | **No.** It is a plain service object. |

**Verdict:** a new pure module, `domain_coordinators/decision_calibration.py`. It is **owned by the CM**: the CM
constructs it, publishes it at `hass.data[DOMAIN]["decision_calibrator"]`, persists it, drives its clock, and tears it
down, exactly as it does for `fan_oracle`. This matches what the operator meant by a CM feature. Consumers call it and
must tolerate its absence.

### 1.2 REUSE-or-BUILD per piece (scan covered code, plans and memory)

| Piece | Verdict | Evidence |
|---|---|---|
| Open a sample, wait a forward window, finalise it as an outcome (pure state, caller passes `now`) | **REUSE pattern** | `AgreementTracker` (`perimeter_fp_gates.py:149-220`: `open_sample`, `note_fire`, `finalize_due`, `to_dict`/`load_dict`). Not reused as a class: its outcome is "corroborated", and ours is a labelled hit or false alarm. |
| Persist small learned state in an HA Store; a failed or corrupt load means empty and not eligible | **REUSE pattern** | `perimeter_alert.py:5183-5195` (`Store(hass, 1, f"{DOMAIN}.perimeter_agreement")`, sets `_agreement_load_ok=False` on failure). |
| Tell a URA write apart from a human one | **REUSE** | `ura_context.ura_write_context()` / `is_ura_context()` (`ura_context.py:60-95`). Note: `ura_ctx_kwargs` marks only light, switch and scene writes (`:77-82`). A consumer's action must therefore pass `context=ura_write_context()` explicitly (seam item S4). |
| Readiness report (`ready` + `blocked_by` + evidence) | **REUSE shape** | `optimization.py:5642` (`_compute_promotion_readiness`). |
| Zero-fire and drift trip-wire to NM | **REUSE** | `AnomalyDetector` (`coordinator_diagnostics.py:981`), wired to NM per URA_ARCHITECTURE_MAP §5. |
| Periodic save plus shutdown flush | **REUSE** | `manager.py:545-575`. |
| Shipped fitted coefficients as a reviewed module constant | **REUSE precedent** | `CONSUMPTION_REGRESSION_V1` (`energy_const.py:143`). The seed prior uses the same rung-1 rule. |
| Persisted evaluation rows in the DB | **NOT reused; Store instead (Q1)** | Candidates checked: `prediction_results` (`database.py:1790`) is read with `prediction_type='next_room'` filters by regime_detector `:402,:419`, optimizer `:4023` and sensor `:16840-17098`. A new type would not leak into those reads, but its columns (single predicted/actual) cannot hold a signal vector. `outcome_log` (`:1434`) is period aggregates. `parameter_beliefs` / `parameter_history` (`:1455,:1468`) have **zero readers or writers** (grep over the integration, excluding `database.py`). They stay as they are (supersession: KEEP + DOCUMENT): wrong shape, no reason to delete them here. |
| Learned threshold persisted as a Number knob | **NOT used** | The learned value lives in the calibrator's Store and is shown as a sensor attribute. The *override* knob (`GARAGE_OPEN_MIN_CONFIDENCE`, a rung-3 entity) belongs to the consumer, per the garage card. |
| Calibration, training or graduation service | **NEW** | `grep -rniE "training|calibrat|likelihood_ratio|graduat"` over the integration finds only unrelated hits: `room_dwell_model.training_window`, LLM prompt text, inclement's "graduated hold-depth", and anomaly baseline docstrings. |
| JEV decision-classifier spike | **Informs, not reused** | `PLANNING_jev_decision_classifier_spike.md`, card FINDINGS_2026_09_20: the spike was INCONCLUSIVE because of **label leakage**, and the bottleneck was *independent labels*. This plan's whole label design (§4) exists to avoid that: labels come from human actions, never from the signals being scored. |
| NVR witness agreement record | **Informs, not reused** | `PLANNING_nvr_witness_layer.md` §7. It is a per-camera agreement ledger between two families, with no labelled outcome. Same lesson: learned state is persisted, consumers fetch it lazily and fall back when it is absent. |

**Docs read:** `docs/Coordinator/CM_MANUAL.md` (§1, 4, 5), `docs/reviews/URA_ARCHITECTURE_MAP.md` (§2, 5),
`PLANNING_sc_garage_remote_lockout.md` (INV-1 one garage-raising writer, Phase 2 P5), `AUDIT_arrival_to_garage_open_gap.md`
(27 person-door pairs and 42 Garage A opens in 7 days), the JEV spike plan, and NVR witness plan §7. **HVAC and presence
state-of-play docs: not read.** This plan owns no HVAC or presence producer. The garage plan owns the BLE and location
signals and must read them. **F1-F5:** the calibrator produces and consumes no identity fact. It is a meta-layer over a
consumer's decision. The garage consumer consumes F5 (arriving) and must state that in its own plan.

## 2. Falsifiable invariants

- **INV-T1 (no unearned threshold).** For every registered decision, `result(decision_id)` returns `graduated=True`
  with a non-None `threshold` only when the held evidence (local labelled episodes plus the seeded prior) gives
  P(false-action rate at that threshold ≤ the consumer's `target_false_per_month`) ≥ `GRAD_CONFIDENCE[safety_class]`.
  In every other reachable state the consumer gets `graduated=False, threshold=None`: training, declined, Store load
  failure, a changed registration hash, `target <= 0`, or a missing calibrator. **Falsify:** any path that hands out a
  threshold without that posterior test, or with a stale or pre-reset episode set.
- **INV-T2 (labels are human).** No episode whose triggering action carries a URA context (`is_ura_context`) is ever
  counted as a manual-action (positive) label. **Falsify:** a URA-issued `open_cover` producing a HIT through the
  passive label path.
- **INV-T3 (training always ends).** Any decision registered at T is `graduated` or `declined` by T +
  `TRAINING_MAX_DAYS` + one clock tick. The clock is the CM's interval timer, not the evaluation stream. **Falsify:** a
  decision with zero evaluations, or with only below-floor evaluations, that is still `training` on day 22.
- **INV-T4 (never actuates).** `decision_calibration.py` and its CM wiring call no `hass.services` method.
  Grep-checkable.

## 3. Producer and consumer checks

**Producers (this plan):** the learned threshold, the LR table, graduation state, and episode labels.
- *Arithmetic.* LR per signal state is (hits with the state + prior pseudo-count) / (falses with the state + prior
  pseudo-count), Laplace-smoothed. The false-action rate at a threshold t follows a Gamma-Poisson model: false episodes
  with score ≥ t, over exposure in months, with the Gamma prior from the seed. The threshold is the lowest observed
  score t that passes INV-T1. Recall at t is reported, not gated.
- *Dependency health.* The label source is the garage cover entity's `opening` transitions with their context. The
  health of this source is **unmeasured**: T0 fire-checks it (§5). The 11-12 audit already flags Garage B's contact as
  suspect, and Garage B once moved with no HA call (2026-10-11, card HVAC-GARAGE-GUARD-STAGED-SUNSET-1). Those moves
  arrive context-less and count as manual, which is correct for remote and wall buttons but wrong for opener-side
  schedules. T0 measures the share.
- *Fire check.* There is nothing to measure yet; the producer is new. It ships with a zero-fire trip-wire (T2).
- *Forward trace.* The threshold flows to the consumer's gate (the garage auto-open), and the graduated flag flows to
  the consumer's go-live policy. Without a registered consumer the calibrator is inert, which is checked in tests.

**Consumers:**

| Reader | Reads | Class |
|---|---|---|
| Garage auto-open (garage plan) | `threshold`, `graduated`, `lr_table` | trust decision (access) |
| `sensor.ura_decision_training` (T2) | full result | display |
| Anomaly trip-wires (T2) | evaluation and label counters, post-graduation false count | diagnostic, routes to NM |

## 4. Seam with consumers (the generic contract)

**The consumer owns:** the signal producers, the fusion (`score_fn`), the action, the target rate, the go-live policy,
the operator override, and its safety floors. **This plan owns:** episodes, labels, the reliability ledger, threshold
derivation, graduation and decline, the prior, drift, persistence, and the training sensor.

**S1. `register(DecisionSpec)`**, called at consumer setup and again whenever its options change:
- `decision_id` (str), `safety_class` (`access` | `comfort`)
- `signals`: names, the discrete states each can take, and `evidence_source` (documentation only in v1)
- `score_fn(signals, lr_table) -> float`, a pure function. The calibrator re-scores stored episodes with it, so the
  threshold always matches the scoring the consumer actually uses.
- `record_floor` (the lowest score worth an episode), `episode_gap_s`, `label_window_s`, `reversal_window_s`
- `label_entities`: entity ids plus the states that mark a manual action (garage: the cover entering `opening`)
- `target_false_per_month`, read from the consumer's own knob
- `seed_prior`: the name of a rung-1 prior constant, or None

The spec's registration hash covers signals, `score_fn` version, entities and windows. A changed hash resets the ledger
and restarts training. A changed target only re-derives the threshold.

**S2. Emissions:**
- `evaluate(decision_id, now, signals, acted: bool)` on every consumer tick. It is cheap and in-memory. Evaluations
  collapse into episodes: an episode opens at the first evaluation ≥ `record_floor` and closes after `episode_gap_s` of
  quiet, keeping the peak-score snapshot. The last `label_window_s` of below-floor evaluations stay in a memory ring so
  that a miss still gets a signal snapshot.
- `note_outcome(decision_id, now, kind)`, where `kind` is `confirm` or `reversal`. This is for acted episodes. Garage:
  confirm = house entry from the garage; reversal = the consumer's own no-entry auto-close.

**S3. Labels** (no human labelling):
- **Passive** (any time): a manual action on a label entity within `label_window_s` after an episode makes the episode
  a HIT. An episode with no such action is a FALSE alarm. A manual action with no episode is a MISS, recorded with the
  ring's best snapshot.
- **Acted** (after graduation; this is the answer to label starvation): an acted episode is a HIT on `confirm` with no
  `reversal`. It is FALSE on `reversal`, on a manual action on the label entity *opposite* to the action within
  `reversal_window_s` (garage: a manual close), or on no confirm by the window's end. Misses keep flowing through the
  passive path, because people still open the door when the consumer stays silent. A consumer that is already acting
  therefore keeps learning both precision and recall.

**S4. Actions are marked.** The consumer issues its action with `context=ura_write_context()`. Under INV-T2 the
calibrator drops URA-context transitions from the passive path.

**S5. Return value, `result(decision_id) -> CalibrationResult`:** `state`
(`training`/`graduated`/`declined`/`unavailable`), `graduated`, `threshold`, `p_meets_target`,
`false_per_month_ucb95` (shown, not gated), `recall_at_threshold`, `lr_table`, the counts (`hits`, `falses`,
`misses`), `days`, `blocked_by[]` (`positives_below_min`, `days_below_min`, `target_unattainable`, `no_evidence`,
`store_load_failed`), and `confidence` (= `p_meets_target`).

**Generality check (named only, not built):** (a) occupancy-trust lone-sensor distrust, as in the JEV finding. Its
reversal label is a manual light-on after URA declared the room empty. (b) A pre-arrival HVAC or fan "arriving"
prediction. Its confirm label is the person home within the window. Both fit S1-S5 without changing the spec.

## 5. Deliverables

### T0: label-source fire check (read-only probe, now; go/no-go gate)
Run a 30-day recorder query against the garage label entities (A `cover.konnected_f0f5bd523b00_garage_door`, B
`cover.ratgdov25i_dbfe2a_door`). It reports: opens per day; how `context_user_id` / `context_parent_id` split (no
context = remote or wall, user = app, URA parent = none expected under INV-1); clustered opener-side or scheduled moves;
and the projected days to reach `TRAINING_MIN_POSITIVES` per door.
- **Verify:** the report is in `docs/planning/AUDIT_decision_training_label_sources.md`.
- **Gate:** GO if Garage A reaches ≥ 30 positives in ≤ 21 days *and* scheduled or opener-side moves are < 10% of
  opens. Otherwise re-plan the label source before build. The two outcomes look different: a healthy source shows
  arrival-time clustering, while a scheduled automation shows fixed-time clusters.

### T1: `decision_calibration.py` core (Tier 3, ships with T2)
A pure-state module: episodes, passive and acted labels, LR table, Gamma-Poisson threshold derivation, graduation and
decline, prior blending, re-scoring through `score_fn`, `to_dict`/`load_dict`. No HA imports in the math. The caller
supplies `now`.
- **Test:** `test_threshold_meets_target_posterior`, `test_unattainable_target_declines_at_max_days`,
  `test_zero_evaluations_declines_no_evidence` (INV-T3), `test_ura_context_open_never_positive` (INV-T2),
  `test_acted_episode_confirm_reversal_labels`, `test_miss_recorded_with_ring_snapshot`,
  `test_registration_hash_change_resets`, `test_target_change_rederives_only`, `test_prior_dominated_then_local`,
  `test_corrupt_load_unavailable`. Config extremes: target 0, target 1000, `MIN_POSITIVES` greater than the events
  reachable within `MAX_DAYS`, `record_floor` above every score.
- **Verify (discriminating):** on a synthetic stream with 2 false episodes per month above t=0.7, target 1/month gives
  `blocked_by=[target_unattainable]` at t=0.7 and graduates at the higher t where the false episodes fall below. A
  calibrator that ignored exposure would graduate at 0.7. That is the observation that tells the two apart.

### T2: CM hosting, sensor and trip-wires (Tier 3, with T1)
- Construction in `CoordinatorManager.__init__` next to `fan_oracle`, with the same `None` tolerance. Store
  `f"{DOMAIN}.decision_calibration"` is loaded in `async_start`, saved with `async_delay_save` on label finalisation,
  and flushed through the existing shutdown-job path. The graduation clock is `async_track_time_interval` (hourly).
  Label listeners use `async_track_state_change_event` on registered label entities, with unsubscribes in `async_stop`.
- `sensor.ura_decision_training` on the CM device. Its state is the number of decisions in training; its attributes
  hold the per-decision `CalibrationResult`.
- Trip-wires via `AnomalyDetector` to NM: zero evaluations or zero labels for `ZERO_FIRE_H` while in training;
  graduated, then recent false actions > `DRIFT_FACTOR` × the expected count over `DRIFT_WINDOW_DAYS` (drift); and a
  decline (an exit is announced, never silent).
- **Test:** `test_cm_constructs_calibrator_before_coordinators`, `test_inert_without_consumers_byte_identical`,
  `test_listeners_unsubscribed_on_stop`, `test_clock_declines_without_evaluations`, `test_no_service_calls` (INV-T4, a
  source grep plus a hass.services spy).
- **Live:** after restart, `sensor.ura_decision_training` = 0 with no errors in the log; `.storage/universal_room_automation.decision_calibration`
  exists. Once the garage registers in its training phase: `state=training` and the `hits` attribute rises after a
  manual garage open, while it stays flat after a URA-context test write. That last check proves INV-T2 live.

### T3: seed prior constant (Tier 1, data only; lands with the garage D0 output)
`DECISION_PRIOR_GARAGE_OPEN_V1` holds per-signal hit and false counts from Madrone history, the exposure in months, the
fit date, and its source script. It is rung 1. A new house blends it in at `PRIOR_WEIGHT_EVENTS`.
- **Verify:** recomputing it from the committed probe script reproduces the constant.

## 6. Knobs

| Knob | Default | Rung | Why |
|---|---|---|---|
| `TRAINING_MIN_POSITIVES` | 30 | 1 | About 1.5 weeks of Madrone arrivals (audit: 27 pairs in 7 days, with multi-person duplicates). Changing it changes what "trained" means, so changes need review. |
| `TRAINING_MIN_DAYS` | 7 | 1 | Covers one weekday/weekend cycle. |
| `TRAINING_MAX_DAYS` | 21 | 1 | The exit (G2). There is no kill-switch value; it never means "forever". |
| `GRAD_CONFIDENCE_ACCESS` / `_COMFORT` | 0.80 / 0.60 | 1 | Posterior bar per safety class (see Q2). |
| `PRIOR_WEIGHT_EVENTS` | 10 | 1 | How much the seed counts. 0 = local evidence only. |
| `EPISODE_RING_MAX` | 1000 | 1 | Bounds the Store size. |
| `ZERO_FIRE_H` | 72 | 1 | Trip-wire for silence. |
| `DRIFT_FACTOR` / `DRIFT_WINDOW_DAYS` | 3 / 14 | 1 | Drift alarm. |
| `target_false_per_month` | consumer's | 2 (consumer options) | The only number an operator sets (G1). ≤ 0 = never graduates. |
| Threshold override | consumer's | 3 (consumer entity) | Owned by the garage plan. |

## 7. Non-goals

No classifier or ML model. No hand-labelling UI. No cross-house sync (the prior ships as a constant). No actuation. No
learning of signal independence or correlation (the consumer declares its sources). No per-person thresholds. No OC
changes. No DB table in v1 (Q1). No recorder backfill inside URA (the garage D0 probe does that offline). No consumer
other than the garage.

## 8. Tier

**Tier 3.** It is a shared primitive that gates an access action, and its failure mode is a quietly wrong threshold.
Plan reviews: completeness, adversarial build-prediction, and framing G. Build reviews: A, B, C (mutation on
INV-T1/T2/T3 sites) and D. With the Store choice, no DB trigger fires. Picking Q1-B adds the Tier 2-DB triggers.
Builder: `ura-super-builder`.

## 9. Drift check (ura-arc rule 7)

| Operator said | Where it could drift | Correction | Status |
|---|---|---|---|
| "don't want operators to have to guess" | an exposed raw threshold knob | the operator sets only the target rate; the threshold is learned | held |
| training "has its own purpose", CM feature | folding it into the garage code or the OC | separate CM-owned module (§1.1) | held |
| not a shadow mode | an unbounded warm-up | INV-T3 plus an announced decline | held |
| measured per house | a fixed Madrone default | the prior is weighted at 10 events, and local evidence takes over | held |

## 10. Open operator questions

- **Q1. Persistence.** A: HA Store with a bounded episode ring (no DB triggers, simple). B: a new DB table, which is
  queryable and auditable but makes this Tier 2-DB and adds write-queue load. **Recommend A.**
- **Q2. Graduation bar for access decisions.** The arithmetic matters here: with zero false opens in 21 days, the 95%
  upper bound is still about 4 per month. A 95% bar on a 1-per-month target cannot be met inside the cap, so the
  decision would always decline. A: posterior P(rate ≤ target) ≥ 0.80, with the 95% upper bound shown. B: a 95% bar
  with a longer cap (about 3 months), which is effectively a long shadow mode. **Recommend A.**
- **Q3. What graduation does.** A: the consumer turns auto-act on by itself and pages the operator. B: it offers a
  one-tap enable. The consumer owns this choice; the garage plan should ask it. **Recommend A for comfort decisions and
  B for the first access decision (the garage).**
