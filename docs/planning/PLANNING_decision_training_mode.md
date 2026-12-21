# PLANNING: Setup calibration (was "decision training mode")

**Card:** DECISION-TRAINING-MODE-1 (thread `coordinator_manager`; v5.109.0 shipped the statistical-gate version). **Status:**
plan rev 3, 2026-12-20, one clean doc. Rev 2 (statistical gate, 30 hits / 21-day decline) is archived at
`docs/planning/archive/HISTORY_decision_training_mode_rev2_statistical_gate.md` (NOT A BUILD SPEC). **Sibling:**
`PLANNING_garage_arc_completion.md` rev 2 (consumer #1; its §6 I0 is answered in §5 below). **Candidate source:**
`AUDIT_training_candidates.md`. **Tier:** 2-DB per the card, with an elevation recommendation in §10.

## 0. Charter (operator verbatim, 2026-12-20)

- "Can we reframe training then. It's about getting the house parameters right to turn on URA's magic. And it needs to
  happen fast. It's not about data availability, it's more like setup. It's like the less manual version of tuning the
  presence sensors."
- "If config is simple, no real hard questions, we discard training. No synthetic barriers to the technology working. We
  win no trophies by running training."
- "Let's prioritize the 'training' candidates based on real livable impact."
- Earlier the same day: training runs no more than a week; a small dashboard shows the evidence, graduation speed and
  score. "We have to set a reasonable default... We don't want operators to have to guess."
- Standing doctrine: no shadow mode, day-1 correct; features die when not switched on.

**Goals.** **G1** A decision with a working default runs from day 0. Calibration never stands between a configured
feature and its first action. **G2** Calibration is opt-in per decision, used only where a number really differs by house
and config or a default cannot answer it. **G3** Where it is used it is fast: a fit from existing history on day 0, a few
guided real-world steps where history is missing, done inside 7 days. **G4** After setup the fitted number keeps
re-fitting from outcomes as a guard rail, and the dashboard shows how healthy each fitted number is. **G5** No operator
types a threshold.

**What this replaces.** In v5.109.0 a registered decision could not act until it passed a 30-hit, 7-day, 0.80-posterior
test or the operator accepted an offer at day 21 (`decision_calibration.py:1042-1110`). That is the "synthetic barrier"
the operator rejected. The episode, label and attribution machinery underneath it is correct and stays.

## 1. Institutional context verified

### 1.1 Read for this rewrite
- Card DECISION-TRAINING-MODE-1, every field: `problem_solution`, `constraints`, all 7 `refinement` entries (rev 1;
  fast close / I'm arriving / ask prompt; one-week rule; audit exposure finding; the PIVOT; "discard training"),
  `operator_decision_2026_12_20` (picks at defaults), `operator_decision_2026_12_20_unshard` (built inside the garage arc),
  `residual_dashboard`, `arc_sequence`, `knobs`, `links`. Card TRAINING-CANDIDATES-1 `verdict_2026_12_20` and
  `livable_impact_rank_2026_12_20`.
- `AUDIT_training_candidates.md` (all), `README_v5.109.0.md` (all), `PLANNING_garage_arc_completion.md` §1, §6, §11-12,
  archived rev 2 of this plan (all), `PLANNING_ura_sensor_tuning_phase_a.md` (header + section index: the manual
  presence-tuning precedent the operator compared this to), `RUNBOOK_recorder_excludes.md` lines 1-15.
- Code: `decision_calibration.py` lines 40-92, 213-300, 384-520, 1042-1335; `const.py:4636-4700`;
  `security_garage_auto.py:1385-1420`; `manager.py:226-245, 519, 574-610`; `scripts/ura_training/generate.py` (structure,
  `META`, `RULES`, candidates panel); `const.py:2645-2662` (perimeter demote knobs).
- HVAC and PRESENCE state-of-play docs: **not in scope and not read completely.** This plan changes no HVAC or presence
  producer. Two candidates in §3 (false Away, HVAC pre-arrival) touch those domains; each is ranked but NOT built here,
  and any plan that builds them must read those docs completely first.

### 1.2 Contradictions found (code or runbook wins)
1. **Recorder history is 7 days, not a year.** The audit (§6.1) says "the recorder holds >= 1 year for light/switch/cover
   reversals". `RUNBOOK_recorder_excludes.md:10` says `purge_keep_days` is 7, and the PRESENCE doc (line ~885) says the
   same. Day-0 fits therefore come from the **URA DB** (long retention: `decision_log`, `ura_activity_log`,
   `environmental_data` back to 2025-11-19, `memory_episodes`) or from 7 days of recorder, never a year of recorder. S0
   measures what each candidate can actually reach. The audit should be corrected (§11 lists it).
2. **`operator_accepted` is frozen.** `derive()` returns early for `OPERATOR_ACCEPTED` (`decision_calibration.py:1077-1078`),
   so the garage I0 path (accept a default at setup) would never re-fit. G4 needs the opposite.
3. **A graduated decision never re-fits downward or upward.** `derive()` returns for `GRADUATED` when nothing passes
   (`:1095-1096`); drift only pages (`:1240-1253`). There is no guard-rail action today.

### 1.3 REUSE or BUILD, per piece
| Piece | Verdict | Evidence |
|---|---|---|
| CM-hosted calibrator, Store persistence, hourly tick, listeners | REUSE as-is | `manager.py:226-245, 578-610`; `decision_calibration.py:418-450, 1204` |
| Episodes, co-arrival groups, `unlabelable`, `out_of_scope` | REUSE as-is | `:551-640, 769, 1000` |
| URA-command ledger + attribution (INV-S2 below) | REUSE as-is | `:641-722`; `RULE_REVERSAL_*` `const.py:5237,5243` |
| Outcome kinds (`confirm`, `reversal`, `prompt_yes`, `prompt_no`, `fail_safe_open`, `entry`) | REUSE as-is | `OUTCOME_KINDS :78`, `note_outcome :837` |
| LR table + naive-Bayes score, seed prior | REUSE as-is | `:180, 937, 459`; `DECISION_PRIOR_GARAGE_OPEN_V1` `const.py:4685` |
| Gamma-Poisson rate math, threshold grid, recall per subject | REUSE, demoted from gate to guard-rail input | `:94-150, 968-1040` |
| Accept / Keep / Off actions, NM action prefix, CM buttons | REUSE; `accept` widened | `:1157-1202`; `TRAINING_ACTION_PREFIX` `const.py:4658`; `button.py:1741` |
| Drift trip-wire | REUSE; gains an action (guard rail) | `:1240-1253` |
| Zero-eval / zero-label trip-wires | REUSE as-is | `:1228-1239` |
| `sensor.ura_decision_training` | REUSE, attributes extended | `sensor.py:5722-5750` |
| `/ura-training` dashboard | REUSE generator, rework panels | `scripts/ura_training/generate.py` |
| **Operating point set at setup (`set_operating_point`)** | NEW method on the existing class | nothing reaches an acting state except C7 pass or `accept_offer` from `declined` (`:1157-1165`); grep `accept_default\|set_operating_point\|operating_point` in `custom_components/`: no hits on develop or `garage-completion` (git grep 2026-12-20) |
| **Re-fit step (bounded move of a live threshold)** | NEW logic inside `derive()` | no existing path moves an acting threshold (§1.2 #2-3) |
| **`basis` + `setup_steps` fields on the result** | NEW fields on `CalibrationResult` | grep `basis\|setup_step` in `decision_calibration.py`: none |
| **Day-0 history fit hook (`day0_fit`)** | NEW optional field on `DecisionSpec` | spec has `seed_prior` (a constant) only, `:243` |
| Guided steps | NEW, data only: a tuple of step specs on `DecisionSpec`, completed by existing outcome kinds | no step concept exists; the precedent is the operator-pressed radar re-apply in `PLANNING_ura_sensor_tuning_phase_a.md` (manual) |
| Optimization Coordinator shadow/advise | NOT used | it can be switched off and scores its own findings (archived rev 2 §1.1) |
| DB table | NOT used | Store stays the persistence; no `_write_queue` load |

Grep record (run 2026-12-20 on develop `b51a7afde`): `grep -rn "decision_calibrator\|decision_training" custom_components/`
→ `manager.py`, `sensor.py:5722-5750`, `button.py:1741`, `arrival_approach.py:460,501`,
`security_garage_auto.py:1390-1414,1511,1588`. One consumer (`garage_open`). `TRAINING_BUTTON_DECISIONS = ("garage_open",)`
(`const.py:4660`).

### 1.4 Config-first
Run on every candidate (§3): a candidate whose number is already a per-room option, an entity knob, or a default that is
right in both houses is **discarded from calibration** and ships on config. That removes most of the audit's list. For the
garage, config alone is not enough: the open threshold depends on which evidence a household's phones and cars emit, which
differs by house (Madrone BLE + GPS; Wigton Android car Bluetooth). It stays in.

### 1.5 Identity model (F1-F5)
The calibrator produces no identity fact. For the garage it consumes the consumer's F5-class arrival evaluations and labels
them with manual actions. For the perimeter (S3 below) it consumes alert outcomes (not identity). Consumer class of every
reader: access trust (garage D4), notification severity (perimeter), display (sensor, dashboard).

## 2. Marginal-benefit decomposition

- **Simplest version that delivers the reframe:** let a consumer start acting at a default on day 0
  (`set_operating_point`), stop the decline clock from blocking anything, and let the existing drift trip-wire raise the
  threshold one step instead of only paging. That captures G1 and G4 for the garage and is small.
- **Day-0 history fit:** worth it only where long history of the exact labels exists. For the garage it does not (the
  score's inputs are not in the URA DB, and recorder history is 7 days); the garage keeps its committed seed prior and
  default. For the perimeter the URA DB holds months of alert rows, so a day-0 fit there is real value. Build the hook
  now (a callable on the spec, no shared machinery), implement it in the perimeter cycle.
- **Guided steps:** high value for the garage (one real drive-in per allowlisted person proves the in-car evidence fires
  for that car and phone, which is the exact per-house question), cheap (labels already exist). Build.
- **Parked:** automatic downward moves larger than one grid step; per-subject thresholds; runtime recorder backfill
  inside URA. Revival triggers in §9.

## 3. Candidates: which decisions get setup calibration (ranked by livable impact)

Ranking is the operator-approved livable-impact order (TRAINING-CANDIDATES-1 `livable_impact_rank_2026_12_20`). The
qualify test: (a) the right number really differs by house, (b) config or a default cannot answer it, (c) a wrong number
is felt by residents. Volumes are Madrone, 7 days, from the audit.

| Rank | Decision | Hard per-house question? | Verdict | Day-0 basis | Guided steps | When |
|---|---|---|---|---|---|---|
| 1 | Perimeter person alert, single-source demote (audit S1) | **Yes.** Which cameras' lone alerts are real differs per camera and per house; one global 0.6 / 20-sample rule keeps the demote switched off (`DEFAULT_PERIMETER_SINGLE_SOURCE_DEMOTE = False`, `const.py:2653`); ~655 person alerts/wk | **CALIBRATE** (second consumer) | URA DB alert history (S0 measures) | none; label = a "Real / False alarm" reply on the alert (new signal, uses `prompt_yes/no`) | next cycle after this one |
| 2 | False Away while home (audit P1) | **Yes**, 36 of 61 Away spells < 10 min | **CALIBRATE LATER.** No score exists to calibrate; building one is a Tier-3 presence cycle that must read the PRESENCE doc first | — | — | parked; trigger in §9 |
| 3 | Lights on at entry when dark (audit R1) | **Partly.** Per-room lux threshold is already an option (`CONF_ILLUMINANCE_THRESHOLD`, default 20 lx `const.py:1734`); 8% undone by hand within 10 min | **CONFIG FIRST**, then calibrate only if S0 shows rooms whose fitted lux differs from 20 by more than the noise | URA DB activity + lux history (S0) | none | after S0 |
| 4 | **Garage open on arrival** | **Yes.** Which phone/car evidence exists differs per household | **CALIBRATE, first, this cycle** | seed prior `DECISION_PRIOR_GARAGE_OPEN_V1` + `GARAGE_OPEN_DEFAULT_THRESHOLD` (garage B0) | one drive-in per allowlisted person | this cycle |
| 5 | HVAC pre-arrival banking (audit H2) | No. Window is a knob (`clamp_hvac_pre_arrival_window_minutes`); ~8/wk | **DISCARD** (config) | — | — | — |
| 6 | Egress identity tier floors (audit P5) | Yes in principle, but no consumer acts on the floors yet | **PARK** until a consumer acts on egress names | — | — | §9 |
| 7 | Lights off at vacancy (audit R2) | No, 99% right on the per-room timeout option | **DISCARD** (config) | — | — | — |
| — | Garage empty / departure close (audit S3) | No, timers + photo eye | **DISCARD** (config) | — | — | — |
| — | Zone vacancy sweep, AC ramp, comfort fans, sweeps, lock regime, hazards, energy, notification routing, optimizer gate, room rules, music following | No score, or no checkable outcome, or zero fires (audit §3) | **DISCARD** | — | — | — |

Build order: garage (this cycle) → perimeter → lights-on (if S0 says so) → Away (after its score exists).

## 4. Falsifiable invariants

- **INV-S1 (no barrier).** For a registered decision whose consumer has set an operating point, `result()` returns an
  acting state with a non-None threshold from that moment until the operator turns it off, the consumer re-registers with
  a changed ledger hash, the Store fails to load, or `target_false_per_month <= 0`. No clock, count, posterior or
  re-fit outcome ever moves it to a non-acting state. **Falsify:** any reachable path where a decision with an operating
  point returns `threshold=None` while none of those four hold (for example day 21 of a decision with zero labels, or a
  drift burst).
- **INV-S2 (labels are human).** Carried unchanged from v5.109.0: no state change within the attribution window after a
  same-direction URA command on that target, and none with a URA context, is counted as a manual action; reaching a
  URA-commanded state is never a reversal. **Falsify:** a URA open whose `opening` arrives 6 s later with a fresh
  `Context()` labelled HIT.
- **INV-S3 (bounded, evidence-backed moves).** A re-fit changes an acting threshold by at most `REFIT_MAX_STEP` per
  tick, never below `REFIT_FLOOR[safety_class]`, never downward (more permissive) unless at least `REFIT_MIN_LABELS`
  labelled groups exist since the last move, and never on a tick where the Store loaded with errors. Upward (more
  conservative) moves need one drift trip. **Falsify:** an access threshold that drops two grid steps in one tick, drops
  on zero new labels, or drops below the floor.
- **INV-S4 (never actuates).** The calibrator calls no `hass.services` method. Proven with a service-call spy across
  register → set point → re-fit up → re-fit down → off.
- **INV-S5 (opt-in).** A decision that never registers is byte-identical to today: no Store key, no listener, no
  sensor attribute. **Falsify:** a non-registered decision appearing in `snapshot()`.

## 5. Interface (the answer to garage I0)

### 5.1 `set_operating_point(decision_id, threshold, basis, now) -> bool`
Sets the acting threshold at setup. `basis` is one of `default` (consumer's rung-1 default), `history_fit` (day-0 fit),
`guided` (from setup steps), `operator` (an accepted offer). Works from `training`, `declined`, `graduated` and
`operator_accepted`; refuses (returns False) when the decision is unregistered, `off`, the Store failed to load,
`target_false_per_month <= 0`, or `threshold` is not on `THRESHOLD_GRID` (snapped to the nearest grid value at or above
it, never below). Sets state `operator_accepted` (wire value kept so every existing consumer check,
`state in {graduated, operator_accepted}`, keeps working), stores `basis` and `set_at`, and saves.

`accept_offer` becomes `set_operating_point(did, offer["t"], "operator", now)` and is allowed from any state that holds
an offer.

### 5.2 The garage shim: KEEP, re-pointed
The garage build may add `accept_default(decision_id, threshold)` (garage plan §6 I0, B2h). **Keep it** as a one-line
wrapper: `accept_default(did, t, now=None) -> set_operating_point(did, t, "default", now or utcnow)`. Reason: the garage
options action and its test `test_accept_default_goes_live` call it by name, and it reads well at the call site. Its
semantics change in one way the garage build must know: after this cycle the point it sets **re-fits** (§5.3) instead of
staying frozen. If the garage build lands first with a frozen `accept_default`, this cycle replaces its body, not its name
or signature, and its test keeps passing. If the shim writes `d.state`/`d.threshold` directly, this cycle deletes those
lines in favour of the wrapper; the builder of this cycle greps for any other direct write to `d.state` outside
`decision_calibration.py` and treats one as a defect.

### 5.3 Re-fit (guard rail, inside the hourly tick)
For an acting decision, after the LR table is re-derived:
- **Up (more conservative):** when the drift trip-wire fires (false groups over `DRIFT_WINDOW_DAYS` > `DRIFT_FACTOR` ×
  expected, `:1240-1253`), raise the threshold one grid step (bounded by `REFIT_MAX_STEP`), page once with the numbers and
  an Undo (= back to the previous point) and a Turn off. It never turns the decision off on its own.
- **Down (more permissive):** when the C7 search (existing `_metrics_at` / `_pass_reasons`) finds a lower passing `t`
  with at least `REFIT_MIN_LABELS` labelled groups since the last move, move one step down. No page; shown on the
  dashboard.
- `basis` becomes `refit` after any move; `refit_moves[]` keeps the last 20 (t, direction, reason, at).
- The old graduation path stays for decisions with no operating point: when C7 passes it sets `graduated` (unchanged).
  The old decline at `TRAINING_MAX_DAYS` applies only to decisions with no operating point, and `TRAINING_MAX_DAYS`
  drops 21 → 7 (operator's one-week rule).

### 5.4 Day-0 fit and guided steps (spec fields, both optional)
- `day0_fit: Callable[[HomeAssistant], Awaitable[dict | None]] | None`. Called once after register when the decision has
  no operating point and no Store record. Returns `{"threshold", "evidence": {...}}` or None. A non-None return calls
  `set_operating_point(..., "history_fit")`. Runs in the CM's start path, bounded by `DAY0_FIT_TIMEOUT_S`; a timeout or
  exception logs and leaves the decision where it was. Garage: None (no history source; it uses its default). Perimeter
  cycle implements it over the URA DB.
- `setup_steps: tuple[SetupStep, ...]`. `SetupStep(id, text, per_subject: bool, done_by: frozenset[outcome kinds or
  labels])`. The calibrator marks a step done when a matching label lands (for `per_subject`, once per allowlisted
  subject the consumer lists in `subjects_fn()`), and records the peak score that episode reached. Garage step:
  `drive_in` ("Drive in once with your phone"), per subject, done by `hit`, `prompt_yes`, `confirm` or
  `fail_safe_open`. If a subject's drive-in peaked below the acting threshold, the result says so ("Ezinne's arrival
  scored 0.71; the door opens at 0.80") and the dashboard shows it. It never changes the threshold by itself (a single
  arrival is not evidence for a move; INV-S3).
- Setup is **complete** when every step is done. `setup_deadline` = registered + `SETUP_MAX_DAYS` (7). At the deadline
  with steps open, NM pages once listing the open steps. Nothing is blocked either way.

### 5.5 Result fields added
`basis`, `set_at`, `refit_moves`, `setup_steps` (id, done, per-subject done and peak score), `setup_complete`,
`setup_deadline`, `health` (`ok` | `watch` | `drifting` | `silent`), computed from existing numbers: `silent` = zero-eval
or zero-label trip-wire active; `drifting` = drift trip within the window; `watch` = measured false rate above target but
under the drift factor, or recall below `TRAINING_MIN_RECALL`; else `ok`.

### 5.6 Store
`STORE_VERSION` 1 → 2 with a migration in `_Decision.load` (new fields default: `basis="legacy"`, `refit_moves=[]`,
steps all open). A v1 record with state `operator_accepted` keeps its threshold. Load failure keeps the existing
"unavailable" rule.

## 6. Producer and consumer checks

**Producer: the acting threshold.** Sources in precedence: operator Turn off (none) > `set_operating_point` (last write
wins, `basis` records which) > re-fit step from that point > C7 graduation (only for decisions with no point). The
default's own health: `GARAGE_OPEN_DEFAULT_THRESHOLD` comes from garage B0 #1 (measured after-gate false rate); the seed
prior is a 7.35-day Madrone fit with `false_by_t = {}` (`const.py:4685-4697`), so day-0 re-fit has no prior false counts
and cannot move down until local labels exist (`REFIT_MIN_LABELS`). Ground truth for the label source is the garage
cover's manual transitions; S0 re-uses the garage B0/T0 measurements rather than re-measuring.

**Fire check (measured or required):** `garage_open` today: registered, state `training`, all counts 0 at Madrone
(README_v5.109.0 live table). Allowlist empty, so zero acted episodes is expected, not a defect. New producers this cycle:
re-fit moves (trip-wire: an acting decision with labels and zero `refit` evaluations for `ZERO_FIRE_H` pages via the
existing zero-label path) and setup steps (deadline page).

**Forward trace:** `set_operating_point` → `result().state/threshold` → garage D4 gate (`security_garage_auto.py:1511,
1588`; `arrival_approach.py:505`) → open. Re-fit up → same path, fewer opens. Setup step → dashboard + deadline page
only.

**Consumers.**
| Reader | Reads | Class | Change |
|---|---|---|---|
| Garage D4 open gate (`security_garage_auto.py:1511, 1588`) | `state`, `threshold`, `table_version` | access trust | none; acting states unchanged |
| Arrival approach scoring (`arrival_approach.py:460-505`) | `lr_table`, `table_version` | trust | none |
| Garage options "Turn on auto-open" (garage B2h) | `accept_default` / `set_operating_point` | config action | §5.2 |
| CM buttons (`button.py:1741`) | `handle_action` | operator action | `accept` routes through §5.1 |
| `sensor.ura_decision_training` (`sensor.py:5722`) | `snapshot()` | display | new attributes §5.5 |
| `/ura-training` dashboard | sensor attributes | display | D4 |

**Emission / decision-site enumeration (every place a threshold or acting state is written):** `derive()` graduation
(`:1079-1094`), decline (`:1100-1104`), `accept_offer` (`:1157-1165`), `keep_training` (`:1167-1178`), `turn_off`
(`:1180-1187`), `register` reset (`:486-497`), `result()` clamps (`:1297-1302`), plus the garage shim if it lands. After
this cycle every acting-state write goes through `set_operating_point`, the re-fit step, graduation or `turn_off`; the
build greps `\.state = \|\.threshold = ` in `decision_calibration.py` and outside it and lists each hit in the review
pack.

## 7. Deliverables

### S0: History-reach probe (read-only, `ura-prober`; go/no-go for day-0 fits)
For candidates 1 and 3: which labels exist in the URA DB and recorder, how far back, at what rate. Perimeter: alert rows
per camera per week, how many carry an ack or a later contradiction, oldest row. Lights-on: per room, lux at URA ON and
at manual ON/OFF within 10 min, over the URA DB's full span; does any room's best-fit lux differ from 20 by more than the
spread. Also confirm `purge_keep_days` live. Report `docs/planning/AUDIT_setup_calibration_history_reach.md`.
- **Gate:** perimeter day-0 fit GO if ≥ 4 weeks of per-camera alert history exists in the URA DB; lights-on calibration
  GO only if ≥ 3 rooms differ from 20 lx beyond spread, else lights-on is closed as config (card the per-room values as
  an operator action).
- **Live:** none (read-only).

### S1: Operating point + re-fit in `decision_calibration.py` (with S2)
`set_operating_point`, `accept_default` wrapper (§5.2), re-fit up/down (§5.3), `TRAINING_MAX_DAYS` 21 → 7 for decisions
with no point, Store v2 migration (§5.6).
- **Verify:** a decision set at 0.80 on day 0 returns `operator_accepted`, threshold 0.80, `basis=default`, on day 0, 7,
  21 and 60 with zero labels (INV-S1).
- **Verify:** 3 false groups in 14 days at target 1/month raise 0.80 → 0.81 on the next tick, page once with Undo; no
  state change to a non-acting state.
- **Discriminates:** under the fix, a quiet decision is still acting on day 21. Under the old frozen-accept bug it is also
  acting but never moves on a drift burst, so the drift test (threshold rises) separates them; under a "re-fit turns it
  off" bug the day-21 and drift tests both show `threshold=None`.
- **Tests:** `test_set_point_acts_day0_no_labels`, `test_set_point_survives_day21_and_restart`,
  `test_set_point_refused_off_unregistered_target0_loadfail`, `test_set_point_snaps_up_to_grid`,
  `test_accept_default_is_wrapper_and_refits`, `test_accept_offer_via_set_point_any_state_with_offer`,
  `test_refit_up_one_step_on_drift_pages_once`, `test_refit_never_turns_off`, `test_refit_down_needs_min_labels`,
  `test_refit_down_one_step_max_per_tick`, `test_refit_never_below_floor`, `test_no_point_declines_at_day7_with_offer`,
  `test_store_v1_record_migrates_keeps_threshold`, `test_no_service_calls_full_run` (INV-S4 spy). Config extremes:
  `REFIT_MAX_STEP` 0 (re-fit disabled), floor = 0.99, target 1000, `REFIT_MIN_LABELS` unreachable.
- **Live:** after restart `.storage/universal_room_automation.decision_calibration` carries `version: 2`;
  `sensor.ura_decision_training` attrs `decisions.garage_open.basis` present; no log errors.

### S2: Guided setup steps + day-0 hook + health
`SetupStep`, `setup_steps` and `day0_fit` on `DecisionSpec` (outside the ledger hash, so adding them never resets a
ledger), step completion from labels, deadline page, `health` field. Garage registers one step (`drive_in`, per
subject) and `day0_fit=None`.
- **Verify:** an allowlisted person's manual garage open after an in-scope episode marks their `drive_in` done with the
  peak score; a non-allowlisted resident's does not.
- **Verify:** a drive-in peaking at 0.71 under a 0.80 point is reported and does not move the threshold.
- **Tests:** `test_step_done_by_hit_prompt_yes_confirm_failsafe`, `test_step_per_subject_allowlist_only`,
  `test_low_peak_reported_threshold_unchanged`, `test_setup_deadline_pages_once_blocks_nothing`,
  `test_day0_fit_sets_point_history_fit`, `test_day0_fit_timeout_leaves_state`, `test_steps_outside_ledger_hash`,
  `test_health_silent_watch_drifting_ok`, `test_unregistered_decision_absent_from_snapshot` (INV-S5).
- **Live:** `decisions.garage_open.setup_steps` lists `drive_in` with one entry per allowlisted person (empty until the
  operator adds someone, which is correct today).

### S3: Garage hand-off (only the calibrator side; garage code is the garage arc's)
If the garage build added `accept_default`, re-point it (§5.2). Confirm `TRAINING_BUTTON_DECISIONS` still routes Accept
through §5.1.
- **Test:** `test_accept_default_goes_live` (garage's own) passes unchanged, plus
  `test_garage_turn_on_auto_open_then_refit_moves`.
- **Live:** after the operator uses "Turn on garage auto-open": `state=operator_accepted`, `basis=default`, threshold =
  `GARAGE_OPEN_DEFAULT_THRESHOLD`, and the first manual garage open by an allowlisted person marks their `drive_in`.

### S4: Dashboard rework (`scripts/ura_training/generate.py`, `/ura-training`)
Replace "graduation speed" with two panels. **Setup progress:** per decision, `basis` (default / fitted from history /
guided / re-fitted / accepted), steps done out of total with each person's tick and peak score, days left of
`SETUP_MAX_DAYS`. **Health of each fitted number:** current threshold and where it came from, the last re-fit move and
why, measured false actions per month vs target, recall, `health` chip, and the evidence counts (hits, false alarms,
misses, unlabelable). Candidates panel: the §3 table verdicts (CALIBRATE / CONFIG FIRST / DISCARD / PARK) instead of
"fits a week". `RULES` and `META` read the new constants. Run the modern-web-guidance lookups the global rules require
before editing the card HTML.
- **Verify:** `--dry-run` output contains no "graduation" wording and contains `basis`, steps and `health` bindings.
- **Live:** `/ura-training` at Madrone shows garage_open with basis, steps and health; screenshot at 1280x800.

## 8. Knobs
| Knob | Default | Rung | Why / kill switch |
|---|---|---|---|
| `REFIT_MAX_STEP` | 0.01 (one grid step) | 1 | bound on a live access threshold move per tick; **0 disables re-fit** (point stays where set) |
| `REFIT_MIN_LABELS` | 10 labelled groups since last move | 1 | a downward (more permissive) move needs local evidence |
| `REFIT_FLOOR_ACCESS` / `REFIT_FLOOR_COMFORT` | 0.70 / 0.50 | 1 | an access decision never re-fits below this; review-only because it is a safety bound |
| `SETUP_MAX_DAYS` | 7 | 1 | operator's one-week rule; deadline pages, blocks nothing |
| `TRAINING_MAX_DAYS` | 21 → **7** | 1 | decline-with-offer for decisions with no point (operator's one-week rule) |
| `DAY0_FIT_TIMEOUT_S` | 30 | 1 | bounds the one-shot history fit at start |
| `REFIT_MOVES_KEPT` | 20 | 1 | Store size bound |
| Existing: `TRAINING_MIN_POSITIVES`, `TRAINING_MIN_DAYS`, `GRAD_CONFIDENCE_*`, `TRAINING_LOCAL_MIN_P`, `TRAINING_MIN_RECALL`, `PRIOR_EXPOSURE_MONTHS`, `THRESHOLD_GRID`, `DRIFT_FACTOR`, `DRIFT_WINDOW_DAYS`, `ZERO_FIRE_H` | unchanged | 1 | now inputs to graduation (no-point decisions) and re-fit, not a gate on acting |
| Consumer default threshold (`GARAGE_OPEN_DEFAULT_THRESHOLD`) and target rate | consumer's | consumer's | garage plan §8 |

The card's `TRAINING_MIN_LABELLED_EVENTS` is `TRAINING_MIN_POSITIVES` (one name).

## 9. Non-goals (each with a revival trigger)
- **No statistical gate on acting.** Revival: never for decisions with a default; graduation remains only for decisions
  that register without one.
- **No calibration for config-answerable decisions** (§3 DISCARD rows). Revival: a measured per-house difference config
  cannot express.
- **No Away score** in this cycle. Revival: a presence plan that builds a score for Away entry (Tier 3, PRESENCE doc read
  first).
- **No perimeter registration** in this cycle (only the `day0_fit` hook it will use). Revival: S0 GO + the "Real / False
  alarm" reply card.
- **No egress-floor calibration.** Revival: a consumer acting on egress names at the 0.75/0.9 floors.
- **No multi-step automatic moves, no per-subject thresholds, no recorder backfill inside URA, no DB table, no ML.**
  Revival: drift pages show a one-step move is too slow (multi-step); one person's recall below the floor for 2 weeks with
  the house fine (per-subject).
- **No change to labels, attribution, episodes or the LR math.**
- **No garage code** beyond the shim re-point (garage arc owns it).

## 10. Tier
Card says **Tier 2-DB**: Store schema version change with migration, shared CM primitive, three framing-disjoint reviews
(A correctness and config extremes incl. `REFIT_*` inversions such as floor above the point; B lifecycle, Store
migration, restart, tick ordering, shim landing order; C per-site mutation on `set_operating_point`'s refusal checks, the
re-fit bound and floor, and the INV-S1 "never non-acting" path) plus framing G (goal fidelity against §0) and live
validation. **Recommendation: elevate to Tier 3** (add framing D adversarial completeness) because S1 lets the
calibrator move a live access threshold, which is a Tier-3 trigger in CLAUDE.md (a value threaded through a state machine
gating an access action). Operator decision 1 below. Builder: `ura-super-builder` if elevated, else `ura-builder`.

## 11. Doc and board follow-ups (orchestrator)
- Correct `AUDIT_training_candidates.md` §6.1 (recorder is 7 days; long history is the URA DB).
- Update README_v5.109.0's description at write-back time of the next ship (graduation is no longer the go-live path).
- Card TRAINING-CANDIDATES-1 follow-on `next` → "perimeter after S0 GO; lights-on after S0".

## 12. Operator decisions (recommended default first)
1. **Tier.** Elevate to Tier 3 (recommended: S1 moves a live access threshold) vs keep Tier 2-DB.
2. **Guard rail on a false-open burst.** Raise the threshold one step and page with Undo, never auto-off (recommended:
   the no-entry close already contains each false open; auto-off is a synthetic barrier) vs auto-off on a burst.
3. **Automatic downward moves.** Allow one step down after `REFIT_MIN_LABELS` labelled groups (recommended: "no synthetic
   barriers", bounded by the floor) vs only ever move up automatically and offer downward moves as a tap.
4. **Lights-on.** Let S0 decide (recommended) vs close it now as config.
5. **Day-0 fit source.** URA DB only, in-runtime via the `day0_fit` hook (recommended; portable to every house) vs
   offline scripts producing committed constants per house (the garage precedent; not portable).
