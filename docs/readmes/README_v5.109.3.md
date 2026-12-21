# URA v5.109.3 — Setup calibration (DECISION-TRAINING-MODE-1 rev 4)

**Card:** DECISION-TRAINING-MODE-1. **Plan:** `docs/planning/PLANNING_decision_training_mode.md` rev 4 (+ §13 Build
corrections). **Tier:** 3 (operator pick). **Branch:** `training-setup-calibration`.

## Why
Operator, 2026-12-20: "Training is about getting the house parameters right to turn on URA's magic. And it needs to happen
fast... it's more like setup." and "No synthetic barriers to the technology working." v5.109.0 shipped a statistical
gate (30 positives, 7 days, decline at 21 days) that stood between a configured feature and its first action. This
release removes the gate: a decision acts from its operator's opt-in at a default, a one-shot guided fit moves it to the
house's own number, and a bounded re-fit keeps it there. False opens are handled by raising quickly with an Undo; false
negatives by the existing fail-safe ("I'm arriving").

## Invariants (plan §4)
- **INV-S1 no barrier.** Once a decision has an operating point (`point_t`), `result()` returns an acting state with that
  threshold until exactly one of: operator Turn off; Store load failure; that decision's stored record fails to parse
  (reset + `record_reset` page); `target_false_per_month <= 0`. A ledger-hash reset is not an exit.
- **INV-S2 labels are human.** Unchanged.
- **INV-S3 bounded moves.** One grid step per automatic move; a raise only for a false group labelled after the last
  move while the drift condition holds (one raise per such group); a lower only after `REFIT_MIN_LABELS` labelled groups
  since the last move and the lower point passes p_meets / p_local / recall; never below `REFIT_FLOOR_*` or above 0.99
  automatically; nothing automatic while `off` or after an Undo until a new false group lands. The guided fit is one shot,
  floor-bounded, lowers only.
- **INV-S4 never actuates.** No `hass.services` call in the calibrator.
- **INV-S5 no deploy-day noise.** A record that is not acting stays not acting with no page (`garage_open` stays
  `training`, threshold None) until a person is allowlisted. A legacy ACTING record keeps its point and gets one
  "evidence restarted" page (§13 item 1). An install whose allowlist is already non-empty is not opted in by deploy;
  the operator ticks "turn on now". Live Store check by the coordinator 2026-12-21: Madrone `garage_open` state
  `training`, threshold None, point None (nothing acting, so no deploy page); Wigton has no decision records.
- **INV-S6 store survives.** `STORE_VERSION` stays 1; every new field is additive with a `raw.get` default.

## What
`domain_coordinators/decision_calibration.py`
- Operating point `point_t` (+ `basis`, `point_set_at`, `opted_in_at`, `refit_moves`, `refit_marker`, `undo_hold`,
  `day0_attempted_hash`, `setup_steps`, `guided_applied`/`guided_subjects`, `deadline_paged`, `at_max_paged`). `threshold`
  is kept as an alias property and is still written to the Store for acting records. Legacy load rule: a v5.109.0
  `graduated` / `operator_accepted` record keeps its threshold as `point_t`, basis `legacy`.
- `set_operating_point(did, t, basis, now, *, explicit)`: refusals (unregistered, load failed, target <= 0, t > 0.99,
  below floor unless `operator`), snap up to the grid, explicit clears `off` first, `default` never overwrites a set point,
  automatic writers never opt a decision in and are refused while off, operator actions saved with `async_save` now.
- `accept_default` shim kept (same name/signature, `now` now optional) = `set_operating_point(..., "default", explicit=True)`.
- `register()` requires `default_t` or `day0_fit` (ValueError), never sets a point, carries the point and its history
  across a ledger-hash reset, pages the reset only when a point exists ("still acts at t=0.80" / "stays off").
- Graduation and decline removed. A stored v5.109.0 `declined` record drains through Accept (now from any state holding
  an offer) / Keep training / its one reminder.
- Re-fit on the hourly tick (`_refit`): raise one step per new false group while drifting (page keyed on the move id with
  Undo + Turn off; at 0.99 one "at the cap" page per move id), lower one step after 10 labelled groups (no page).
- `undo(did, move_id)` via `URA_TRAINING|<did>|undo|<move_id>` (3-part parser, verb `undo` only); `set_from_steps` verb;
  CM button `button.ura_training_garage_open_undo` (undoes the last move).
- Guided setup: `SetupStep`, `DecisionSpec.setup_steps` / `subjects_fn`; a step completes on a `hit` / `prompt_yes` /
  `confirm` label of an episode whose PRIMARY subject is the person (fail-safe opens never count). When every subject is
  done: `g = highest grid <= min(peak) - 0.02`, floor-bounded, lowers only, never over `operator` / `refit`; runs inside
  the drive-in (no tick wait). New subject reopens the fit once. Day 7 from opt-in with steps open: fit on what is done +
  one page listing who is missing.
- Day-0 hook: `DecisionSpec.day0_fit` runs once per ledger hash after an explicit opt-in, bounded by 30 s, cancelled in
  `async_stop`, check-and-set after the await (same record, same hash, not off; replaces only a `default`). Garage: none.
- D2b (garage I2): prior `_other` counts spread over the non-counted states; state LRs from every state seen during the
  episode (`ep["seen"]`). Behind `LR_INPUT_VERSION` in the ledger hash: one silent evidence reset on deploy (no point at
  either house, so no page).
- Point metrics every tick; result adds `basis`, `point_t`, `point_set_at`, `refit_moves` (last 5), `setup_steps`,
  `setup_complete`, `setup_deadline`, `days_since_opt_in`, `steps_per_day`, `setup_eta`, `overridden_by_consumer`,
  `override_t`, `score`, `health` (`not_opted_in` / `off` / `silent` / `drifting` / `overridden` / `watch` / `ok`).
  Snapshot capped at `RECORDER_ATTR_BUDGET_B`; unregistered decisions absent.
- Silence pages (zero evaluations / zero labels) only for an opted-in acting decision, counted from the opt-in.
- Garage I3: `note_outcome(..., lead_s=)` stores `lead_s` on a confirmed episode.

`security_garage_auto.py` (D4): `garage_open` registers with `default_t=GARAGE_OPEN_DEFAULT_THRESHOLD`, step `drive_in`,
`subjects_fn=persons` (the allowlist); `open_threshold` reports `CONF_GARAGE_OPEN_MIN_CONFIDENCE` via `note_override`
(the option still wins).
`config_flow.py` (D4, operator pick 6): the Security save that adds the FIRST allowlisted person calls `accept_default`
(no second tap); no calibrator = `garage_turn_on_failed`. The "turn on now" checkbox stays for re-enabling after Turn off.
`button.py`: Undo button. `const.py`: knobs below.

## Knobs (all rung 1, `const.py`)
| Knob | Default | Why |
|---|---|---|
| `REFIT_STEP` | 0.01 | one grid step; **0 disables automatic re-fit** (the plain drift page returns) |
| `REFIT_MIN_LABELS` | 10 | labelled groups before a lower (operator pick) |
| `REFIT_FLOOR_ACCESS` / `REFIT_FLOOR_COMFORT` | 0.70 / 0.50 | safety bound for every non-operator write |
| `REFIT_CAP` | 0.99 | top of the grid |
| `GUIDED_MARGIN` | 0.02 | point sits just under the weakest drive-in; 0 = at the peak |
| `SETUP_MAX_DAYS` | 7 | one-week rule; pages, blocks nothing |
| `DAY0_FIT_TIMEOUT_S` | 30 | bounds a history fit |
| `REFIT_MOVES_KEPT` / `REFIT_MOVES_SHOWN` | 20 / 5 | Store size / sensor size |
| `RECORDER_ATTR_BUDGET_B` | 8000 | sensor attribute cap |
| `LR_INPUT_VERSION` (module) | `lr_seen_v1` | D2b ledger-hash component |
`TRAINING_MIN_POSITIVES` / `TRAINING_MIN_DAYS` no longer gate anything (kept, documented); `TRAINING_MAX_DAYS`,
`DECLINE_REMINDER_DAYS` drain legacy declines only.

## Tests
- New: `quality/tests/test_setup_calibration.py` (80, incl. parametrised). Changed: `test_decision_calibration.py` (11
  gate/decline tests removed with the gate; hash-reset page and zero-eval tests converted to the opt-in rules; rig gets
  `default_t`), `test_garage_completion.py` (+3: allowlist opt-in, registration, override report), `test_garage_auto_open_d4.py`
  (round-trip form now asserts the opt-in call).
- Targeted run: 21 files (calibrator, garage, every file importing `button` or the Security step): 980 passed after the review fix-up (968 at build).
- Mutation drills: 79 sites, every one RED on neuter except two defensive duplicates (cap check behind the snap's None,
  `off` check behind the set refusal); each pair neutered together goes RED. Table in the build report.
- Full suite: validator (name-diff).

## Review C fix-up (test authority)
Review C (`docs/reviews/code-review/v5.109.3_review_C.md`) mutated 227 sites one at a time; 95 left the cycle tests
green. Tests only, no production change: both "decide" rows were already correct in the code and just had no test.
- **`set_from_steps` while `off`:** refused (INV-S3: nothing writes the point while off, the tap included). The code
  already returned False; now tested, along with the load-failed refusal.
- **`result()` at target 0:** reports `training` with threshold None, never an acting state without a threshold
  (INV-S1 exit 4). The code was already right; the existing test now also asserts the state.
- New file `quality/tests/test_setup_calibration_review_c.py` (23 tests incl. parametrised) plus 2 config-flow tests in
  `test_garage_completion.py` and one assert in `test_decision_calibration.py`. They cover: every hash-reset carry line,
  the to_dict/load round trip of every new field, Undo + restart still holding the lower (INV-S3), the one-shot guided fit
  (no hourly re-page), the Undo guards (load failed, undo of an undo, out-of-range `from`, save-now, marker, raise
  `from_basis`), step credit (unlisted person, no re-complete), the marker fallback, the implicit opt-in that never
  blocks the save and waits for a valid form, and Undo-button creation through `async_setup_entry` pressing the newest move.
- Re-drilled with the review harness: every HIGH/MEDIUM row is now RED, as are the two rows that hit collection errors
  (`lead_s` -> `test_confirm_label_completes_step`; garage `note_override` call ->
  `test_option_override_is_reported_to_the_calibrator`; the harness's `pass` had lost its indent) and both pair drills
  (cap behind the snap, `off` behind the set refusal).
- Accepted gaps (equivalent or not worth a test): `undo: from None` (float(None) is caught, same exit),
  `sfs: no peaks` (`_guided_fit` returns on empty peaks), `btn: move_id guard` (with no move the undo finds no match and
  is a no-op), `health: off` (the next branch returns the state), `refit: lower counts FALSE bucket` (a mixed lower
  needs a false group without drift; not built), `setup_view: eta`, `score`, `silence: max start`, D2b
  `seen only unlabelled` / `saw fallback`, day-0 cancel/stop paths, `derive: refit skipped when guided moved`,
  `derive: decline reminder` (legacy drain).

## Live (prospective)
- `.storage/universal_room_automation.decision_calibration` still `"version": 1`; no migrate / `NotImplementedError` in the log.
- `sensor.ura_decision_training` not unavailable; `decisions.garage_open.state` `training`, `basis` null,
  `health` `not_opted_in`; `hits` 0 (D2b reset); NO new NM page on deploy (INV-S5).
- `button.ura_training_garage_open_undo` exists.
- After the operator allowlists the first person: `garage_open` `operator_accepted`, `point_t` 0.80, `basis` `default`,
  `setup_steps.drive_in.<person>.done` false; after that person's first drive-in: done true with a peak; if the peak is
  under 0.82 a `guided` move and a "Set for this house" page with Undo.
- Wigton: `garage_open` cannot act until its opener is installed; its setup week starts once the opener is installed and
  the first person is allowlisted.

## Not done
- **D5 dashboard** (`scripts/ura_training/`): the next card (operator: "Get to it when you get to finishing training").
- **S0 history-reach probe**: a `ura-prober` task, not a build item; perimeter / lights-on registration waits on it (§9).
- Perimeter registration, Away score, egress floors: plan non-goals (§9).
- Plan §6 "acting decision with >= REFIT_MIN_LABELS labels and no re-fit evaluation for ZERO_FIRE_H" trip-wire: not built
  separately; the re-fit evaluates on every tick, so it can only be silent when the tick is (covered by the zero-eval page).

## Validated 2026-12-21 (post-restart 15:12 CST, both houses on v5.109.5)

| Criterion | Result | Evidence |
|---|---|---|
| Store still version 1, no migrate error | PASS | `.storage/universal_room_automation.decision_calibration` `version: 1`, `migrations: ["a2dp_in_car_v1"]` at both houses; no URA ERROR in `core/logs` after restart (Wigton's only URA errors are 15:11 shutdown-time "DB write skipped"). |
| `sensor.ura_decision_training` live; `garage_open` training / basis null / not_opted_in / hits 0 | PASS (Madrone) | state `1`; `decisions.garage_open` = `{state: training, basis: null, health: not_opted_in, hits: 0, point_t: null}`. Wigton: state `0`, no `garage_open` row (no door configured), as expected. |
| No NM page on deploy (INV-S5) | PASS | `notification_log` since 21:12Z: Madrone 2 rows, none garage/training/setup; Wigton 0. |
| `button.ura_training_garage_open_undo` exists | PASS | present at both houses. |
| Allowlist → `operator_accepted`, drive-in step | PENDING | needs the operator allowlist (Oji guinea pig) and a real drive-in; family away until the new year. |
| Wigton setup week | PENDING | waits for the opener install. |
