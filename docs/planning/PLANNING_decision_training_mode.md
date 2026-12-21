# PLANNING: Setup calibration (was "decision training mode")

**Card:** DECISION-TRAINING-MODE-1 (thread `coordinator_manager`; v5.109.0 shipped the statistical-gate version). **Status:**
plan rev 4, 2026-12-20, one clean doc, rewritten to fix every finding of three Tier-3 plan reviews (completeness,
build-prediction, goal fidelity) on rev 3. Rev 2 (statistical gate) is archived at
`docs/planning/archive/HISTORY_decision_training_mode_rev2_statistical_gate.md` (NOT A BUILD SPEC); rev 3 is in git
history (`a5e36543b`), not a build spec. **Sibling:** `PLANNING_garage_arc_completion.md` rev 2 (consumer #1; its §6
I0-I3 are answered in §5.8). **Candidate source:** `AUDIT_training_candidates.md`. **Tier:** 3 (operator pick, §10).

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

**Goals.** **G1** A decision acts from the moment its operator opts in, at a default. Calibration never stands between a
configured feature and its first action. **G2** Calibration is opt-in per decision, used only where a number really
differs by house. **G3** Fast: the house's own number is reached inside 7 days, from history on day 0 where it exists and
from a few guided real-world steps where it does not. **G4** After setup the number keeps re-fitting from outcomes as a
bounded guard rail; the dashboard shows setup speed, one score per decision, and the evidence. **G5** No one types a
threshold.

**Operator picks (texted 2026-12-20, standing):** Tier 3; a false-open burst raises one step and pages with Undo, never
auto-off; automatic lowering after 10 labels, floor 0.70; lights-on decided by the probe; day-0 fit at runtime from the URA
DB. None is made unsafe by this rev (§12 confirms each).

## 1. Institutional context verified

### 1.1 Read
- Card DECISION-TRAINING-MODE-1 every field (`problem_solution`, `constraints`, all 7 `refinement` entries,
  `operator_decision_2026_12_20`, `operator_decision_2026_12_20_unshard`, `residual_dashboard`, `arc_sequence`, `knobs`,
  `links`); TRAINING-CANDIDATES-1 `verdict_2026_12_20`, `livable_impact_rank_2026_12_20`.
- `AUDIT_training_candidates.md`, `README_v5.109.0.md`, archived rev 2, rev 3 and its three reviews (as relayed by the
  coordinator), `PLANNING_garage_arc_completion.md` §1, §6, §8, §11-12, `PLANNING_ura_sensor_tuning_phase_a.md` (header),
  `RUNBOOK_recorder_excludes.md:1-15`.
- Code: `decision_calibration.py` 40-92, 213-300, 384-520, 1042-1335; `const.py:4636-4700, 2645-2662, 1730-1736`;
  `security_garage_auto.py:1305-1330, 1385-1420`; `manager.py:226-245, 519, 574-610`;
  `notification_manager.py:4308-4320`; `button.py:1741`; HA `homeassistant/helpers/storage.py:242-264, 405-445`
  (`.venv-ha`); `scripts/ura_training/generate.py`.
- HVAC and PRESENCE state-of-play docs: not in scope, not read completely. This plan changes no HVAC or presence
  producer; candidates in those domains (§3) are ranked, not built, and their own plans must read those docs first.

### 1.2 Contradictions found (code or runbook wins)
1. **Recorder history is 7 days, not a year.** `AUDIT_training_candidates.md` §6.1 and its S1/R1 rows (`:100` area) claim
   ≥ 1 year of recorder history; `RUNBOOK_recorder_excludes.md:10` says `purge_keep_days` 7. Long history lives in the URA
   DB. D6 corrects the audit.
2. **`operator_accepted` is frozen** (`decision_calibration.py:1077-1078`) and **graduation rewrites the threshold every
   tick** (`:1079-1082`). Neither fits a re-fitting operating point.
3. **A Store version bump bricks the calibrator.** HA `Store` calls `_async_migrate_func` when the stored major version
   differs and the base raises `NotImplementedError` (`storage.py:~426-434`); `async_load` then sets `_load_failed` and
   every decision reads `unavailable` forever. Live Madrone store today: version 1, minor 1, `garage_open` training,
   threshold None, 0 episodes. **This plan keeps `STORE_VERSION = 1`**; all new fields are additive and defaulted in
   `_Decision.load` with `raw.get(...)`.
4. **A consumer override bypasses the calibrator.** `open_threshold()` returns `CONF_GARAGE_OPEN_MIN_CONFIDENCE` when set,
   ignoring `res.threshold` (`security_garage_auto.py:1313-1327`). Precedence is decided in §5.7.

### 1.3 REUSE or BUILD
| Piece | Verdict | Evidence |
|---|---|---|
| CM hosting, Store, hourly tick, listeners | REUSE | `manager.py:226-245, 578-610`; `decision_calibration.py:418-450, 1204` |
| Episodes, groups, `unlabelable`, `out_of_scope`, attribution ledger | REUSE unchanged | `:551-722, 769, 1000`; `RULE_REVERSAL_*` `const.py:5237,5243` |
| Outcome kinds | REUSE unchanged | `OUTCOME_KINDS :78`, `note_outcome :837` |
| LR table, naive-Bayes score, seed prior | REUSE unchanged | `:180, 937, 459`; `const.py:4685` |
| Rate math, grid, recall per subject (`_metrics_at`, `_with_ucb`) | REUSE as inputs to re-fit and health | `:968-1000` |
| Action routing (`handle_action`, NM prefix, CM buttons) | REUSE; verbs change | `:1189-1200`; `notification_manager.py:4313-4318`; `button.py:1741` |
| Drift and zero-fire trip-wires | REUSE; drift feeds the raise rule | `:1228-1253` |
| `sensor.ura_decision_training`, `/ura-training` | REUSE; attributes and panels reworked | `sensor.py:5722-5750`; `generate.py` |
| `set_operating_point`, operating-point fields, re-fit, guided fit, `day0_fit`, `subjects_fn`, `point_metrics` | NEW | grep `operating_point\|accept_default\|set_point\|subjects_fn\|day0` in `custom_components/` on develop `8c9763770`: no hits |
| Store migration machinery | NOT built (fields additive, version 1 kept) | §1.2 #3 |
| DB table, OC shadow machinery | NOT used | Store stays; OC can be switched off |

### 1.4 Config-first
Per candidate in §3. The garage open threshold cannot be set by config alone because which phone and car evidence a
household emits differs by house (Madrone BLE + GPS; Wigton Android car Bluetooth). Lights-on per room may be config; S0
decides.

### 1.5 Identity model (F1-F5)
The calibrator produces no identity fact. Garage: consumes the consumer's F5-class arrival evaluations, labelled by manual
actions. Perimeter (later): alert outcomes, not identity. Reader classes: access trust (garage D4), notification severity
(perimeter), display (sensor, dashboard).

## 2. Marginal-benefit decomposition

- **Simplest version that meets the charter:** an operating point set by an explicit opt-in, a one-shot guided per-house
  fit from each allowlisted person's first drive-in, and a bounded re-fit. That is this plan.
- **Day-0 history fit:** real value only where long label history exists (perimeter, maybe lights-on in the URA DB); the
  garage has none (score inputs are not in the URA DB; recorder is 7 days). Build the hook; the garage passes a default
  instead.
- **Parked:** multi-step automatic moves, per-subject thresholds, recorder backfill inside URA (§9 triggers).

## 3. Candidates (ranked by livable impact)

Qualify test: (a) the right number differs by house, (b) config or a default cannot answer it, (c) a wrong number is felt.

| Rank | Decision | Verdict | Day-0 basis | Guided step | When |
|---|---|---|---|---|---|
| 1 | Perimeter person alert, single-source demote (audit S1; demote off, `const.py:2653`; ~655 person alerts/wk) | **CALIBRATE**, second consumer | URA DB alert history (S0); "Real / False alarm" replies are a capped top-up | none | next cycle |
| 2 | False Away while home (audit P1; 36 of 61 Away < 10 min) | **CALIBRATE LATER**: no score exists; building one is a Tier-3 presence cycle | — | — | §9 |
| 3 | Lights on when dark (audit R1; option `CONF_ILLUMINANCE_THRESHOLD`, default 20 lx `const.py:1734`) | **CONFIG FIRST via S0.** If S0 finds rooms whose fitted lux differs, URA proposes each room's value as **one Accept tap per room** (or applies it as that room's default where the room has never been set); never typed | URA DB | none | after S0 |
| 4 | **Garage open on arrival** | **CALIBRATE, this cycle** | `GARAGE_OPEN_DEFAULT_THRESHOLD` + seed prior | one drive-in per allowlisted person | now |
| 5 | HVAC pre-arrival (window knob `clamp_hvac_pre_arrival_window_minutes`, `number.py:645`) | **DISCARD** (config) | — | — | — |
| 6 | Egress name floors (audit P5) | **PARK** until a consumer acts on them | — | — | §9 |
| 7 | Lights off at vacancy (99% right) | **DISCARD** (config) | — | — | — |
| — | Garage closes, sweeps, lock regime, fans, hazards, energy, routing, optimizer gate, room rules, music | **DISCARD** (no score, no checkable outcome, or zero fires; audit §3) | — | — | — |

**Why garage (rank 4) before perimeter (rank 1):** the garage is already registered and its auto-open is being finished
in the parallel arc; the perimeter needs a new reply signal and the S0 history probe first. The perimeter's number comes
mainly from day-0 history; replies only top it up, capped so they cannot outweigh history.

## 4. Falsifiable invariants

- **INV-S1 (no barrier).** Once a decision has an operating point (`point_t is not None`), `result()` returns an acting
  state with that point's threshold until exactly one of: the operator turns it off; the Store fails to load; this
  decision's stored record fails to parse (reset, paged `record_reset`); `target_false_per_month <= 0`. A ledger-hash
  reset is NOT an exit (§5.2). No clock, count, posterior, re-fit, drift or registration moves it to non-acting.
  **Falsify:** any reachable path returning `threshold=None` for a decision with `point_t` set and none of the four exits,
  e.g. day 21 with zero labels, a drift burst, a `SCORE_FN_VERSION` bump, or a restart.
- **INV-S2 (labels are human).** Unchanged from v5.109.0: no state change within the attribution window after a
  same-direction URA command, and none with a URA context, counts as manual; reaching a URA-commanded state is never a
  reversal.
- **INV-S3 (bounded moves).** An automatic move changes `point_t` by exactly one grid step; a raise happens only when a
  false group labelled after the last move exists AND the drift condition holds, at most one raise per such new group;
  a lower happens only per §5.4 (≥ `REFIT_MIN_LABELS` labelled groups since the last move and the lower `t` passes the
  re-fit test); no automatic move goes below `REFIT_FLOOR[safety_class]` or above 0.99; no automatic move while `off` or
  after an Undo until a new false group lands. The guided fit (§5.5) is a one-shot set, also floor-bounded. Statistics
  alone never raise (raises come only from new false groups). **Falsify:** two raises from one false group; 0.80 → 0.99
  within a day on a stale 14-day window; an automatic value below 0.70 for an access decision.
- **INV-S4 (never actuates).** The calibrator calls no `hass.services` method, proven with a service-call spy over a real
  NM notify stub across register → opt-in → guided fit → raise → undo → lower → off → re-opt-in.
- **INV-S5 (opt-in, no deploy-day noise).** Deploying this cycle changes no decision's acting state and sends no page:
  `garage_open` stays `training`, threshold None, until the operator allowlists a person. A decision that never registers
  has no Store key, listener or attribute.
- **INV-S6 (store survives).** The real HA `Store` loads the live v1 file without a migrate call; `_load_failed` stays
  False.

## 5. Design

### 5.1 State and the operating point
New persisted fields on `_Decision` (additive, `raw.get` defaults, `STORE_VERSION` stays 1): `point_t` (float | None),
`basis` (`default` | `history_fit` | `guided` | `refit` | `operator` | `graduated`), `point_set_at`, `refit_moves` (last
`REFIT_MOVES_KEPT`: `{id, from, to, dir, reason, at, group}`), `last_move_group_count`, `undo_hold` (bool),
`day0_attempted_hash`, `setup_steps` (per step, per subject: done, primary episode id, peak score), `guided_applied`.

**Legacy records (v5.109.0).** `_Decision.load` sets `point_t = raw.get("point_t", raw.get("threshold") if raw.get("state") in ACTING_STATES else None)` and, when it took the legacy threshold, `basis = "legacy"`. Without this a stored `graduated`/`operator_accepted` record would load with `point_t` None and `result()` (`:1297-1302`) would report it as `training`, breaking INV-S1. (None exist live today; the rule is still required.)

**"Has an operating point" = `point_t is not None`.** Acting state on the wire stays `operator_accepted` (plus `graduated`
kept for v5.109.0 records), so every consumer check `state in {graduated, operator_accepted}` is unchanged. `result()`
returns `threshold = point_t` for acting states.

### 5.2 Ledger-hash reset carries the point
`register()` with a changed hash (garage B1 bumps `SCORE_FN_VERSION` to `arrival_nb_v2`) resets the episode ledger, the
clock and the LR table only; `state`, `point_t`, `basis`, `refit_moves`, `setup_steps` done flags and `undo_hold` carry
over. The hash-reset page says "<decision>: signals changed, evidence restarted. The door still opens at t=0.80" or "...
Auto-open was not on and stays off", from the carried state. A same-hash register is a no-op as today.

### 5.3 `set_operating_point(decision_id, t, basis, now, *, explicit: bool) -> bool`
The only writer of `point_t` besides the re-fit step (§5.4) and the guided fit (§5.5).
- Refuses (False) when unregistered, Store load failed, `target_false_per_month <= 0`, `t > 0.99`, or `t` below
  `REFIT_FLOOR[safety_class]` unless `basis == "operator"`. Snaps `t` up to the next grid value.
- **Order of checks:** (1) refusals above; (2) if `explicit=True` and the state is `off`, clear `off` (state back to
  `operator_accepted`) FIRST; (3) only then, `basis == "default"` is a **no-op returning True when `point_t` is already
  set** (a default never overwrites a fitted, guided, re-fitted or operator value). So turn off -> `accept_default` makes
  the decision act again at its kept point.
- `off` blocks only automatic writers. Automatic callers (`guided`, `refit`, `graduated`, `history_fit`) pass
  `explicit=False` and are refused while `off`.
- `turn_off` sets state `off` and **keeps `point_t`** (and `basis`, `refit_moves`); `result()` returns `threshold=None`
  while `off`.
- Never called on boot or from `register()`. `day0_fit` runs only after an explicit opt-in (§5.6).
- Sets state `operator_accepted`, clears `d.offer`, `decline_paged`, `reminder_sent`, `declined_at`, records
  `point_set_at`, appends a `refit_moves` entry for non-default bases, and saves with `async_save` (not the delayed save),
  so an operator action survives an immediate restart.
- `accept_offer` = `set_operating_point(did, offer["t"], "operator", now, explicit=True)` from any state holding an offer.

### 5.4 Re-fit (hourly tick, acting decisions only, never while `off`)
- **Point metrics:** `d.point_metrics = _with_ucb(_metrics_at(d, d.point_t, groups, kps, prior))` every tick. Health
  (§5.9) reads this, not `last_metrics` (which is empty at a default point).
- **Raise:** if the count of FALSE groups labelled after the last move's `group` marker is ≥ 1 AND the drift condition
  (`:1240-1253`, false groups over `DRIFT_WINDOW_DAYS` > `DRIFT_FACTOR` × expected) holds, raise one step and advance the
  marker past the newest false group. A stale window with no new false group never raises again. At 0.99: no move, page
  once per move id "at max, still opening at 0.99" with Turn off. Page key = move id (not the day), with **Undo** and
  **Turn off**.
- **Lower:** when ≥ `REFIT_MIN_LABELS` labelled groups (hits + falses) landed since the last move, `undo_hold` is False,
  and `t - 0.01` (not below the floor) has `p_meets ≥ GRAD_CONFIDENCE[safety_class]`, `p_local ≥ TRAINING_LOCAL_MIN_P` and
  recall ≥ `TRAINING_MIN_RECALL`, lower one step. **This test replaces `_pass_reasons` for re-fit**: the 30-positive and
  7-day requirements do not apply to an acting decision (they were graduation gates). No page; dashboard shows it.
- **Undo:** verb `undo|<move_id>`. No-op unless `<move_id>` is the last move. Restores `from`, sets `undo_hold` (blocks
  raises and lowers until a new false group lands), saves with `async_save`. Routed through `handle_action`
  (`:1189-1200`), whose parser today accepts exactly two `|` parts (`:1196-1197`); it is extended to accept
  `<decision_id>|undo|<move_id>` (three parts, verb `undo` only), all other verbs unchanged, the existing NM branch (`notification_manager.py:4313-4318`) and the CM buttons.
- The old per-tick graduation rewrite (`:1079-1082`) is removed for acting decisions (§5.6).

### 5.5 Guided setup: the per-house measurement
`DecisionSpec.setup_steps: tuple[SetupStep, ...]`, `SetupStep(id, text, per_subject=True, done_by=frozenset[str])` where
`done_by` holds **labels only** (`hit`, `prompt_yes`, `confirm`). `fail_safe_open` is a MISS (the model failed to open) and
never completes a step. `DecisionSpec.subjects_fn: Callable[[], list[str]]` returns the allowlisted subjects. A step is
done for a subject when an episode whose **primary** subject is that person (the group's highest-peak member; co-riders
get recall credit as today but no step credit) gets a `done_by` label; its peak score is stored.

**Guided fit (one shot).** When every listed subject's `drive_in` is done and `guided_applied` is False:
`g = highest grid value ≤ min(observed peaks) − GUIDED_MARGIN`, bounded below by `REFIT_FLOOR[safety_class]`.
- Applies only when the current basis is `default`, `history_fit`, `legacy` or `guided` (never over `operator` or
  `refit`; an operator-chosen number is not overridden by one drive-in). `guided` is allowed so the one re-run for a
  new person set can apply (fix-up D-L6). Nothing automatic runs while an Undo hold is set (fix-up D-H1).
- If `g < point_t`: set `point_t = g`, `basis = guided`, page once with the numbers and Undo ("Ezinne's arrival scored 0.71;
  the door now opens at 0.69 for this house"). If `g` would be below the floor, set the floor and page that the person's
  evidence is weak (name the missing signal from the LR table).
- If `g ≥ point_t`: no change (the default already opens for everyone measured).
- `guided_applied = True`. Adding a subject later reopens that subject's step; the fit re-runs once for the new set.
- **Max time to a per-house point:** the first drive-in by the last allowlisted person, and in any case the house is on
  its own number or one Undo away by `SETUP_MAX_DAYS` (7): at the deadline with steps open, the guided fit runs on the
  steps that are done (if any) and NM pages listing the people still missing, with a "set from what we have" tap that is
  the same fit.

Garage step: `drive_in`, "Drive in once with your phone", done by `hit`, `prompt_yes`, `confirm`.

### 5.6 Opt-in, defaults, and no decline for registered decisions
- **`DecisionSpec.default_t` or `DecisionSpec.day0_fit` is required.** `register()` raises `ValueError` without one. The
  no-point graduation and the decline-at-`TRAINING_MAX_DAYS` paths are **removed** (they were the synthetic barrier).
  `keep_training` and `accept` on a decline page remain only to drain v5.109.0 records already `declined` (none at
  Madrone or Wigton today). `TRAINING_MAX_DAYS` stays in const as a documented dead constant for that drain only.
- **Opt-in is the consumer's, persisted in its own options.** For the garage, **allowlisting a person IS the opt-in**:
  the Security options save that adds the first allowlisted person calls `accept_default("garage_open",
  GARAGE_OPEN_DEFAULT_THRESHOLD)` (explicit). No second "turn on" tap. Removing every person from the allowlist leaves the
  point in place (no one can be opened for; nothing to change). The existing `switch.ura_security_garage_auto_open` stays
  as the kill switch.
- **Day-0 fit** (`day0_fit: async (hass) -> {"t", "evidence"} | None`): run once per decision per ledger hash
  (`day0_attempted_hash` persisted) after the explicit opt-in, as a CM-tracked background task cancelled in
  `async_stop`, bounded by `DAY0_FIT_TIMEOUT_S`. After the await it re-reads the decision and applies only if the record
  still exists, the hash is unchanged and the decision is not `off` (check-and-set), via
  `set_operating_point(..., "history_fit", explicit=False)`; a `default` point already set is replaced by a fit (a fit
  outranks a default), any other basis is not. Garage: `day0_fit=None`.
- **Deploy day:** `garage_open` today is `training`, no point. With decline removed it never pages. It acts only after
  allowlisting. Pinned by a test.

### 5.7 Consumer override precedence
`CONF_GARAGE_OPEN_MIN_CONFIDENCE` (`security_garage_auto.py:1313-1327`) wins over the calibrator, as today: it is the
operator's explicit number. The calibrator keeps learning and re-fitting `point_t`, but the result carries
`overridden_by_consumer: true` (the consumer reports it via a new optional `note_override(decision_id, t | None)`), the
dashboard shows "fixed by option at 0.85; the house's own number is 0.78", and health shows `overridden`. No code path
reads the option inside the calibrator.

### 5.8 Garage plan interfaces
- **I0:** answered by §5.3/§5.6. **The `accept_default` shim is KEPT**, re-pointed: `accept_default(did, t, now=None) ->
  set_operating_point(did, t, "default", now or utcnow(), explicit=True)`. If the garage build lands first with a body that
  writes `d.state`/`d.threshold`, this cycle replaces the body (name and signature unchanged). Behavioural test.
- **I1:** unchanged.
- **I2 (absent-state mapping, any-time-in-episode states):** owned by this plan as **D2b**, a scoped change to
  `_derive_table` / episode snapshot, behind the existing ledger hash (bumping it resets evidence, which §5.2 now makes
  safe). It is the one LR-math change; the non-goal below is narrowed accordingly.
- **I3 (`lead_s` per acted episode):** owned by the garage arc (consumer computes it; calibrator stores an optional
  `lead_s` on `note_outcome(kind="confirm")`). One-line field here.

### 5.9 Result fields added and health
`basis`, `point_set_at`, `refit_moves` (last 5 in the sensor, full in Store), `setup_steps`, `setup_complete`,
`setup_deadline`, `days_since_opt_in`, `steps_per_day`, `setup_eta`, `overridden_by_consumer`, `score` (one number per
decision: measured false actions per month at the point vs target, as `target / max(measured, target)` × recall, 0-1),
`health`: `silent` (zero-eval/zero-label trip-wire), `drifting` (raise pending or at max), `overridden`, `watch` (point
metrics above target but under drift, or recall < floor), `ok`. Sensor attributes are capped (5 moves, steps per person,
no episodes) and the sensor is checked against `RUNBOOK_recorder_excludes.md`; if attribute size exceeds
`RECORDER_ATTR_BUDGET_B` the detail goes to the Store only.

## 6. Producer and consumer checks

**Producer: `point_t`.** Precedence: operator Turn off > consumer option override (consumer-side, §5.7) > explicit
`set_operating_point` with basis `operator` (accept, Undo) > guided fit (one-shot; replaces only `default`,
`history_fit`, `legacy`) > day-0 fit (replaces only `default`) > `default` (never overwrites anything) ; the re-fit step
moves whatever basis is current, one step, and is the only automatic writer after setup. Default health: `GARAGE_OPEN_DEFAULT_THRESHOLD` from garage B0 #1; seed prior is a 7.35-day Madrone fit with
`false_by_t = {}`, so early lowering is impossible until local labels exist. Wigton starts on Madrone's default and
reaches its own number at the guided fit (§5.5).

**Silence trip-wires gated on opt-in.** The zero-evaluation and zero-label pages (`_tripwires`, `:1228-1239`) fire only
for decisions with `point_t` set; an un-allowlisted `garage_open` (no point) never pages daily. The dashboard still
shows its silence.

**Fire check:** `garage_open` registered, `training`, all counts 0 at Madrone (README_v5.109.0); allowlist empty, so zero
acted episodes is expected. New producers and their trip-wires: guided fit (setup deadline page), raise/lower (an acting
decision with ≥ `REFIT_MIN_LABELS` labels and no re-fit evaluation for `ZERO_FIRE_H` pages via the zero-label path).

**Forward trace:** allowlist save → `accept_default` → `point_t` → `result()` → garage D4 gate
(`security_garage_auto.py:1511, 1588`; `arrival_approach.py:505`) → open. Raise/guided fit → same path.

**Consumers.**
| Reader | Reads | Class | Change |
|---|---|---|---|
| Garage D4 gate | `state`, `threshold`, `table_version` | access | none |
| `arrival_approach.py:460-505` | `lr_table`, `table_version` | trust | none |
| Security options allowlist save (garage B2h) | `accept_default` | config action | §5.6 |
| Consumer override (`open_threshold`) | its option | access | reports via `note_override` |
| CM buttons, NM actions | `handle_action` | operator | verbs `accept`, `undo|<id>`, `off`, `set_from_steps` |
| `sensor.ura_decision_training`, `/ura-training` | `snapshot()` | display | §5.9, D5 |

**Write-site enumeration (every write of `state`, `threshold`/`point_t`):** today `register` reset (`:486-497`), graduation
(`:1079-1094`), decline (`:1100-1104`), `accept_offer` (`:1157-1165`), `keep_training` (`:1167-1178`), `turn_off`
(`:1180-1187`), `result()` clamps (`:1297-1302`), plus a garage shim if landed. After: `set_operating_point`, re-fit
raise/lower/undo, guided fit, `turn_off`, `register` (ledger fields only), record-reset. The build greps
`\.state = \|\.threshold = \|\.point_t = ` inside and outside the module and lists every hit in the review pack.

## 7. Deliverables

### S0: History-reach probe (read-only, `ura-prober`)
Perimeter: alert rows per camera per week in the URA DB, oldest row, share with an ack or a later contradiction.
Lights-on: per room, lux at URA ON and at manual ON/OFF within 10 min over the URA DB span; per-room fitted lux vs 20 and
spread. Confirm live `purge_keep_days`. Report `docs/planning/AUDIT_setup_calibration_history_reach.md`.
- **Gate:** perimeter day-0 fit GO if ≥ 4 weeks of per-camera history; lights-on GO only if ≥ 3 rooms differ beyond spread
  (then per-room Accept taps, §3), else close as config.

### D1: Operating point, opt-in, ledger carry, Store compatibility
§5.1-5.3, §5.6, §5.8 shim, record-reset page.
- **Verify:** allowlist save → `operator_accepted`, `point_t` = default, on day 0, 7, 21, 60 with zero labels and across a
  restart and a `SCORE_FN_VERSION` bump.
- **Discriminates:** a frozen-accept bug and this fix both act on day 21; the hash-bump test separates "carries the point"
  from "resets to training" (threshold None), and the default-no-op test separates "default overwrote a guided value".
- **Tests:** `test_real_store_loads_v1_file_no_migrate` (real `homeassistant.helpers.storage.Store`, v1 minor 1 file with
  the live shape; `_load_failed` False), `test_new_fields_default_on_v1_record`, `test_point_acts_day0_no_labels`,
  `test_point_survives_day21_restart`, `test_point_survives_ledger_hash_reset_and_page_says_still_opens`,
  `test_default_noop_when_point_set`, `test_set_point_refusals_unregistered_target0_loadfail_above_cap_below_floor`,
  `test_operator_below_floor_allowed`, `test_snap_up_to_grid`, `test_explicit_set_clears_off`,
  `test_automatic_set_refused_while_off`, `test_set_clears_stale_offer`, `test_operator_set_uses_async_save`,
  `test_never_set_on_register_or_boot`, `test_register_without_default_or_day0_raises`,
  `test_garage_open_deploy_day_no_page_no_state_change` (INV-S5), `test_accept_default_wrapper_behaviour` (drives the
  method, asserts state, basis and re-fit afterwards; no source inspection), `test_record_parse_failure_resets_and_pages`, `test_store_v1_record_migrates_keeps_threshold` (a v5.109.0
  `graduated` and an `operator_accepted` record load with `point_t` = stored threshold, basis `legacy`, still acting),
  `test_unregistered_decision_absent_from_snapshot` (INV-S5),
  `test_no_service_calls_full_run` (real NM notify stub, INV-S4).
- **Live:** `.storage/universal_room_automation.decision_calibration` still `version: 1`; no `NotImplementedError` /
  migrate error in the log; `sensor.ura_decision_training` attributes include `decisions.garage_open.basis`; calibrator
  `_load_failed` False (read via the sensor not being `unavailable` for every decision); `garage_open` still `training`,
  no new NM page.

### D2: Re-fit, undo, point metrics, health, override reporting
§5.4, §5.7, §5.9.
- **Verify:** 3 false groups in 14 days at target 1/month → **2 raises** (expected = 1 × 14/30.44 = 0.46; drift needs
  > 3 × 0.46 = 1.38, so the first group alone raises nothing; the 2nd and 3rd each raise once); the stale window on
  following ticks raises nothing.
- **Tests:** `test_raise_once_per_new_false_group`, `test_no_raise_while_window_stale` (24 ticks after one burst → one
  move), `test_burst_across_midnight_one_raise`, `test_raise_at_cap_pages_at_max_no_move`,
  `test_page_keyed_on_move_id`, `test_lower_needs_min_labels_not_30_positives`, `test_lower_one_step_per_tick`,
  `test_lower_never_below_floor`, `test_undo_restores_and_holds_until_new_false`, `test_undo_stale_move_id_noop`,
  `test_undo_routed_nm_and_button`, `test_graduated_refit_not_overwritten_next_tick`,
  `test_point_metrics_present_at_default_point`, `test_health_states`,
  `test_override_reported_and_refit_continues`, `test_refit_never_turns_off`, `test_three_false_groups_two_raises`,
  `test_undo_parser_three_parts`, `test_turn_off_keeps_point_then_accept_default_acts_again`,
  `test_guided_fit_never_overrides_operator_basis`, `test_silence_pages_only_after_optin`. Config extremes: `REFIT_MIN_LABELS` unreachable, floor 0.99, target 1000,
  `GUIDED_MARGIN` 0.
- **Live:** none beyond D1 until someone is allowlisted (the decision is not acting today).

### D2b: LR inputs (garage I2)
Absent prior counts mapped to non-present states; state LRs from "seen at any point in the episode". Behind a ledger-hash
bump (safe under §5.2). **Tests:** `test_prior_absent_maps_to_nonpresent`, `test_early_state_earns_weight`.

### D3: Guided setup and day-0 hook
§5.5, §5.6 day-0.
- **Verify (Wigton-shaped):** default 0.80, one allowlisted person whose drive-in peaks at 0.71 → within that drive-in,
  `point_t ≤ 0.71 − GUIDED_MARGIN` (bounded by 0.70), `basis = guided`, page with Undo. Everyone done before day 7, or the
  day-7 page offers the same fit in one tap.
- **Tests:** `test_wigton_guided_fit_lowers_to_peak_minus_margin`, `test_guided_fit_floor_pages_weak_evidence`,
  `test_guided_no_change_when_default_already_lower`, `test_step_done_by_labels_only`,
  `test_failsafe_open_does_not_complete_step`, `test_primary_subject_only_gets_step_credit`,
  `test_new_subject_reopens_and_refits_once`, `test_setup_deadline_partial_fit_offer`,
  `test_day0_fit_runs_once_per_hash_after_optin`, `test_day0_fit_cancelled_on_stop`,
  `test_day0_fit_check_and_set_after_await`, `test_day0_fit_timeout_leaves_state`, `test_day0_fit_replaces_default_not_guided`.
- **Live:** after the first allowlisted person's drive-in at Madrone, `setup_steps.drive_in.<person>.done` true with a peak
  score; if the peak is below the point, a `guided` move appears with a page.

### D4: Garage hand-off
Re-point the shim if landed; wire "first allowlisted person" to `accept_default`; register `setup_steps`, `subjects_fn`,
`default_t`; call `note_override`. The garage arc owns the files; this deliverable is a named patch list for its builder or
lands here if the arc has shipped. **Test:** the garage's `test_accept_default_goes_live` passes unchanged;
`test_allowlist_save_is_optin_no_second_tap`.

### D5: Dashboard rework
Per decision: **setup speed** (days since opt-in and left of 7, steps done/total with each person's tick and peak, steps
per day, ETA); **one score** (§5.9) with target; **the number** (current point, basis, last move and why, override
notice); **evidence** (hits, false alarms, misses, unlabelable, unconfirmed); health chip. Candidates panel shows the §3
verdicts. Run the modern-web-guidance lookups before editing card HTML.
- **Verify:** `--dry-run` JSON binds `basis`, `setup_steps`, `setup_eta`, `score`, `health`, evidence counts.
- **Live:** `/ura-training` at Madrone renders garage_open; screenshot 1280x800.

### D6: Docs
Correct `AUDIT_training_candidates.md` §6.1 and the S1/R1 recorder-depth claims; README of the shipping version notes
deploy-day behaviour (no state change, no page; acting starts at allowlisting).

## 8. Knobs
| Knob | Default | Rung | Why / kill switch |
|---|---|---|---|
| `REFIT_STEP` | 0.01 | 1 | one grid step; **0 disables automatic re-fit** |
| `REFIT_MIN_LABELS` | 10 | 1 | evidence for a lower (operator pick) |
| `REFIT_FLOOR_ACCESS` / `_COMFORT` | 0.70 / 0.50 | 1 | safety bound; operator may go below by explicit set |
| `REFIT_CAP` | 0.99 | 1 | top of grid |
| `GUIDED_MARGIN` | 0.02 | 1 | point sits just under the weakest measured drive-in; 0 = at the peak |
| `SETUP_MAX_DAYS` | 7 | 1 | one-week rule; pages, blocks nothing |
| `DAY0_FIT_TIMEOUT_S` | 30 | 1 | bounds the history fit |
| `REFIT_MOVES_KEPT` | 20 | 1 | Store size |
| `RECORDER_ATTR_BUDGET_B` | 8000 | 1 | sensor attribute cap |
| `DECLINE_REMINDER_DAYS`, `TRAINING_MAX_DAYS` | 7 / 21 | 1 | legacy decline drain only (no new declines) |
| Existing `GRAD_CONFIDENCE_*`, `TRAINING_LOCAL_MIN_P`, `TRAINING_MIN_RECALL`, `PRIOR_EXPOSURE_MONTHS`, `THRESHOLD_GRID`, `DRIFT_FACTOR`, `DRIFT_WINDOW_DAYS`, `ZERO_FIRE_H` | unchanged | 1 | inputs to re-fit and health |
| `TRAINING_MIN_POSITIVES`, `TRAINING_MIN_SUBJECT_POSITIVES`, `TRAINING_MIN_DAYS` | unchanged | 1 | no longer gate anything (graduation removed); KEEP + DOCUMENT |
| `GARAGE_OPEN_DEFAULT_THRESHOLD`, `CONF_GARAGE_OPEN_MIN_CONFIDENCE`, target rate | consumer's | consumer's | garage plan §8 |

## 9. Non-goals (revival triggers)
- No statistical gate on acting; no decline path for new registrations. Revival: none planned.
- No calibration for config-answerable decisions (§3). Revival: a measured per-house difference config cannot express.
- No Away score here. Revival: a presence plan building one (Tier 3, PRESENCE doc read first).
- No perimeter registration here. Revival: S0 GO + the "Real / False alarm" reply card.
- No egress-floor calibration. Revival: a consumer acting on egress names.
- No multi-step automatic moves, per-subject thresholds, recorder backfill inside URA, DB table or ML. Revival: drift pages
  show one step is too slow; one person's recall under floor for 2 weeks with the house fine.
- No label, attribution or episode change; the only LR-input change is D2b.
- No Store version bump (INV-S6).

## 10. Tier
**Tier 3** (operator pick): the calibrator moves a live access threshold. Reviews: A local correctness and config
extremes (floor/cap/margin inversions, override above the point); B lifecycle (Store v1 load with the real Store, restart
between opt-in and tick, day-0 task cancel, shim landing order, hash reset carry); C per-site mutation on
`set_operating_point` refusals, the default no-op, the new-false-group raise rule, the floor, the guided fit, the hash
carry; D adversarial completeness on INV-S1/S3 across every write site in §6; G goal fidelity against §0. Builder
`ura-super-builder`. Orchestrator re-greps write sites and re-runs one mutation before ship; operator checkpoint before
deploy.

## 11. Doc and board follow-ups (orchestrator)
- Card TRAINING-CANDIDATES-1 `next` → "perimeter after S0 GO; lights-on after S0".
- Garage plan §6 I0-I3 point here (§5.8).

## 12. Operator decisions
Standing picks (all still safe under this rev): Tier 3; burst raises one step with Undo, never auto-off (now one raise per
new false group, capped at 0.99); automatic lowering after 10 labels, floor 0.70 (lowering no longer waits on 30
positives); lights-on via S0 (values become one-tap per room, never typed); day-0 fit at runtime from the URA DB (after
opt-in, once per ledger).

**New decisions (recommended default first):**
1. **Allowlisting is the opt-in.** Adding the first person turns auto-open on at the default (recommended: one act, no
   second tap) vs a separate "Turn on auto-open" tap after allowlisting.
2. **Guided fit applies itself.** When everyone's drive-in is done, lower the point to fit the weakest drive-in and page
   with Undo (recommended: fastest per-house point, bounded by 0.70) vs page an Accept tap and wait.
3. **Option override wins.** `CONF_GARAGE_OPEN_MIN_CONFIDENCE` stays authoritative while set, with the house's own number
   shown beside it (recommended) vs the calibrator's number winning once setup completes.

## 13. Build corrections (ura-super-builder, 2026-12-21, branch `training-setup-calibration`)
1. **Hash-reset page only with a point (INV-S5 vs §5.2).** D2b bumps the ledger hash, so §5.2's "...Auto-open was not on
   and stays off" page would fire on deploy day at both houses, breaking INV-S5. The reset page is sent only when
   `point_t` is set ("still acts at t=..." or, for `off`, "stays off"); a decision with no point resets silently.
2. **Raise marker is a timestamp, not `last_move_group_count`.** A count breaks when the 1000-episode ring drops old
   episodes. `refit_marker` (ISO) = labelled-at of the newest false group consumed by a raise (or the set / Undo time);
   "new" = labelled after it. Lowers count labelled groups after `point_set_at` (updated on every move).
3. **Re-run of the guided fit over `guided`.** §5.5 says the fit never applies over `guided`, but also that a new subject
   "re-runs once for the new set". The re-run is allowed over basis `guided` (still never over `operator` / `refit`).
4. **Deadline behaviour.** At `SETUP_MAX_DAYS` with steps open the fit applies itself on the done steps (operator pick 7)
   and the page carries the "Set from what we have" tap (`set_from_steps`, also usable before the deadline). Missing
   subjects stay open and the fit re-runs once when they finish.
5. **Additive field `opted_in_at`** (first explicit set) for `days_since_opt_in`, the deadline and the silence clock;
   `deadline_paged`, `at_max_paged`, `guided_subjects` also added (all additive, v1).
6. **Basis after an automatic move** is `refit` (raise/lower) or `guided`; Undo restores the move's `from` and its
   `from_basis`. Operator / history-fit sets are recorded in `refit_moves` with `dir: "set"`.
7. **Drift page.** With automatic re-fit on, the raise / at-cap pages replace the old daily drift page; with
   `REFIT_STEP = 0` the plain drift page returns.
8. **Health additions:** `not_opted_in` (no point) and `off`; `silent` uses the opt-in-anchored clock.
9. **Allowlist opt-in keeps the turn-on checkbox** for re-enabling after Turn off (a new allowlist entry is not the first
   any more, so it would not re-opt-in). The allowlist trigger shares the checkbox's error (`garage_turn_on_failed`) when no
   calibrator is loaded (A6: never a silent drop).
10. **`accept_offer` from any state holding an offer** (basis `operator`); `keep_training` refuses any decision with a point.
11. **Undo button** resolves the last move id at press time (`last_move_id`); the NM page carries its own id.
12. **Floor > default inversion:** with `REFIT_FLOOR_ACCESS` above `GARAGE_OPEN_DEFAULT_THRESHOLD` the opt-in is refused
    (form error) — nothing acts below the floor unless the operator sets it explicitly. Pinned by a test.
13. **Defensive duplicates** (drill-GREEN alone, RED together): the cap check behind `_snap_up` returning None; the
    day-0 `off` check behind `set_operating_point`'s refusal of automatic writes while off.

### Fix-up (reviews A/B/D/G, 2026-12-21)
14. **Undo holds the guided fit too** (D-H1/A-M1): `_update_setup` returns while `undo_hold`; only the operator's
    "set from what we have" tap passes.
15. **Implicit allowlist opt-in never blocks the Security save** (A-M2/B-B1/D-L5): on failure the save goes through,
    `garage_auto_open_accepted_at` records the intent and `register_decision` applies it when `garage_open` registers
    with a non-empty allowlist and no point (a turned-off decision keeps its point, so it is never re-enabled there).
16. **"Turn on now" needs a listed person** (D-M2): refused with `garage_turn_on_needs_person`. Chosen over
    record-the-intent because the allowlist is on the same form: the fix is one field away, and a recorded intent with
    nobody listed would be a second, invisible opt-in path.
17. **Per-person setup week** (A-L1): a person listed after the first pass gets `since` and their own SETUP_MAX_DAYS.
18. LOWs: Undo restores the previous basis (set moves record `from_basis`; legacy fallback `default`), Undo is a no-op
    while off and on a corrupt `from`; a raise never ends below the floor; a non-dict stored record resets with a page;
    raise pages name a typed confidence in force; a day-0 fit cancelled by a stop retries at the next register (hash
    marked on completion) and stamps its write after the await; an offer on a point-less record survives a hash reset.
