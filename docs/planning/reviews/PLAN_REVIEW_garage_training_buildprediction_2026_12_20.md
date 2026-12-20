# Plan review — framing 2: adversarial build-prediction

**Plans:** `PLANNING_garage_arrive_depart.md` (rev 1) and `PLANNING_decision_training_mode.md` (unreviewed). **Date:** 2026-12-20. **Question:** what will `ura-super-builder` get wrong reading these?

**Reads:** both plans in full. Code: `security.py` 1880-1910 (lockdown close) and 2015-2050 (sweep close), `manager.py` 540-580 (baseline save) and 1036-1075 (`_execute`), `ura_context.py` 55-100, `arrival_edges.py` 73-135, `security_lock_regime.py` (grep for garage, holdoff, remotes). HA core: `.venv-ha/.../helpers/entity.py:82,932-935,1236-1240` (context recency). `SENSOR_FLEET_CLASSES.md` in full. **Not read completely:** `PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md` (only the parts the garage plan cites). The presence findings below rest on code, not on that doc. A completeness reviewer should finish it.

**Verdict: ❌ fix in the plans before build.** I found 3 CRITICAL and 9 HIGH findings. Most come from the seam between the two plans and from the label path, which is the part both plans assume and neither specifies.

---

## CRITICAL

### C1. INV-T2 ("labels are human") cannot be enforced by context alone. URA's own garage writes arrive context-less.
**Sections:** training S3/S4 and INV-T2; garage §9 `action_context_id`.
**Evidence:**
- (a) Every SC garage close goes through `manager.py:1050` `ura_ctx_kwargs(domain)`. Per `ura_context.py:77-82`, that function returns `{}` for `cover`. So today the sweep close (`security.py:2040`) and the lockdown close (`:1896`) carry no URA mark.
- (b) HA hands the service-call context to the state write only when the write lands within `CONTEXT_RECENT_TIME_SECONDS = 5` of `async_set_context` (`entity.py:82,1236-1240`). A Konnected or ratgdo `opening` push that lands later than 5 s, or that comes from a device-initiated update, gets a fresh context.
- (c) The reverse also happens: a wall-button press within 5 s of a URA call inherits URA's context.

**What the builder does wrong:** passes `context=ura_write_context()` on the D4 open as S4 says, writes `test_ura_context_open_never_positive` with `hass.states.async_set(..., context=ura_ctx)`, and gets a green test. In live use:
- Every sweep, lockdown and D1/D2 close is booked as a *manual close*. That is a **reversal → FALSE** for any acted episode inside `reversal_window_s`.
- Any URA open whose `opening` lands after 5 s is booked as a *manual open*, so it counts as a HIT.

**Repro (legal config):** D4 opens at t0 with the URA context. The ratgdo MQTT/ESPHome push of `opening` arrives at t0+6 s with a fresh context. The passive path counts a HIT for the very episode URA acted on. Training then grades its own opens as correct, which is the JEV label-leakage failure again.

**Plan text fix (training S4, replace):** "Labels are attributed by an **action ledger**, not by context alone. Every URA cover command on a label entity, from any writer (D1, D2, D4, sweep, lockdown), records `(entity, service, issued_at)` in the calibrator through `note_ura_action()`. A label transition on that entity within `URA_ACTION_ATTRIBUTION_S` (rung 1, default 30; T0 measures the command→`opening` latency per door and sets it at ≥ p99) after a URA command of the matching direction is URA's and is never a label. A context-marked transition is also URA's. Everything else is manual. The SC sweep and lockdown sites also pass `context=ura_write_context()` (extend `URA_LIGHT_WRITE_DOMAINS` handling for `cover` on garage entities only, or pass context explicitly in `ServiceCallAction.data`)." Add to T0: measure the command→state latency, and how many manual transitions fall within 30 s of a URA command. Add the test `test_late_state_push_after_ura_open_not_hit`, which writes the state 6 s later with a fresh `Context()`.

### C2. The two plans disagree on the seam API, and the builder will derive the threshold on a different score than the live one.
**Sections:** garage §9 vs training S1/S2/S5.

| Garage plan says | Training plan says |
|---|---|
| `decision_id` = episode uuid | `decision_id` = the decision name (`"garage_open"`) |
| emits `SIGNAL_DECISION_EVALUATED` on score-bucket change | consumer calls `evaluate(decision_id, now, signals, acted)` on **every tick**, and the below-floor ring needs every evaluation |
| `get_decision_threshold(...) -> ThresholdInfo(threshold, graduated, source)` and `register_decision(target_false_actions_per_month=)` | `register(DecisionSpec)` and `result() -> CalibrationResult` (no `source` field) |
| LR table = `ARRIVAL_APPROACH_LR_TABLE` rung-1 constant in the person layer, "overridden per house by training priors" | training learns `lr_table` and re-scores stored episodes with `score_fn(signals, lr_table)` |
| episode = approach ring after `really_away`, ending at home edge + 120 s | episode = first evaluation ≥ `record_floor`, ending after `episode_gap_s` of quiet |

**What the builder does wrong:** D3 scores live with the constant table. Training derives t on its learned table. D4 compares a constant-table score against a learned-table threshold, and that is a silent miscalibration in the access direction. The builder also either never feeds the below-floor ring (bucket-change emission), so misses carry no snapshot, or ends up with two episode notions that never join.

**Plan text fix:** add one shared "Seam contract" section, written into **both** plans word for word:
- Names: `decision_key` for the decision (`"garage_open"`) and `episode_id` for the uuid.
- The consumer calls `evaluate()` directly on every input change. The garage `SIGNAL_DECISION_EVALUATED` is display-only or is deleted.
- **D3 scores live with `result().lr_table`** when it exists, otherwise with the seed prior's table. D4 compares only a score produced by the same `score_fn` version and table snapshot id that the threshold came from (`CalibrationResult.table_version`). On a mismatch D4 treats the result as not graduated.
- Episode boundaries are owned by the calibrator. The consumer's approach ring only sets which evaluations are sent.

### C3. A "close" can raise the door: a toggle-pulse opener, a stale contact, or two closers in one tick.
**Sections:** garage INV-G1, INV-G3, D1, §4.1 health row.
**Evidence:** the plan itself says the Garage A contact `openclose_zigbee_garageadoor1_contact` "looks stuck `on`". The plan never verifies whether `cover.konnected_f0f5bd523b00_garage_door` sends discrete open/close commands or pulses a relay (wall-button emulation). On a pulse opener, `close_cover` against a door that is really closed but reads `open`, or a second `close_cover` mid-travel, **opens or reverses** the door.

**What the builder does wrong:** treats `close_cover` as safe-direction by definition. INV-G1 counts only `open_cover`/`toggle`/`set_cover_position` as raising. D1 and the sweep can both emit `close_cover` on the same door in the same minute: the sweep runs through the CM batch and D1 runs in its own controller, and nothing dedupes them.

**Repro:** Garage A reads `open` (stuck contact) while it is physically closed, and the garage is clear for 5 min. D1 sends `close_cover`, the relay pulses, and the door opens with nobody home. The sweep repeats this every interval until the retry cap.

**Plan text fix:**
- (1) D0 adds "per door: command semantics (discrete vs pulse), verified from the integration source/device registry, plus contact health". **D1/D2/D4 are inert on any door whose command semantics are pulse or whose position source is unhealthy.**
- (2) INV-G1 is widened to "no URA command may cause upward travel", including a close against a door whose position is stale.
- (3) A single per-door in-flight lock in `_issue_garage_command`, which the sweep also routes through. No second command while the door is `opening`/`closing` or within `GARAGE_CLOSE_READBACK_S` of the last command.

---

## HIGH

### H1. The Q2 arithmetic is wrong. Access cannot graduate in 21 days on local evidence, so graduation comes entirely from the Madrone prior.
**Section:** training Q2, INV-T1, §9 drift row "measured per house".
With zero falses over 21 days (0.69 month) and a target of 1/month:
- Exponential prior, Gamma(1, 0): P(λ ≤ 1) = 1 − e^(−0.69) = **0.50**.
- Jeffreys, Gamma(0.5, 0): erf(√0.69) = **0.76**.

Both are below 0.80. Clearing 0.80 needs 1.61 months, or 0.82 months under Jeffreys (≈ 25 days). It passes only if the seed adds exposure. For example, at `PRIOR_WEIGHT_EVENTS` = 10 equivalent to ≈ 1 month of Madrone exposure with zero falses, the result is Gamma(1, 1.69) → 0.82 → **graduates**. At Wigton that means "graduated" is decided by Madrone data, which contradicts "measured per house". The builder will pick a prior shape silently, and that choice decides whether anything ever graduates.

**Fix:** state the Gamma prior (shape, rate) explicitly, and state how `PRIOR_WEIGHT_EVENTS` converts to *exposure months* for the rate. Add the requirement that the **local** exposure alone must pass a weaker bar (for example P ≥ 0.5) so that a prior cannot graduate a house on its own. Add the worked table above to Q2 so the operator chooses with the numbers in front of them.

### H2. The threshold choice is degenerate and recall is not gated, so it can "graduate" a useless threshold.
**Section:** training §3 arithmetic.
"Lowest observed score t that passes" combined with an exposure term that does not depend on t means that whenever zero falses sit above the top hit, every high t passes. If falses lie at scores 0.71 and 0.74 and hits at 0.60-0.95, the lowest passing t is 0.75 with recall perhaps 40%. If the only false is at 0.93, then t = 0.94 with recall 1/30 = 3%, and it still graduates. The search also tests every observed t and takes the first that passes: a multiple-comparisons inflation.
**Fix:** "Graduation also requires `recall_at_threshold ≥ TRAINING_MIN_RECALL` (rung 1, default 0.5). Otherwise `blocked_by=[recall_below_min]`. The threshold search is over a fixed grid of `THRESHOLD_GRID` (rung 1), not over observed scores."

### H3. Selection bias from `record_floor`. LRs are learned only from above-floor episodes.
Below-floor non-arrivals never become episodes, so the false counts that feed each LR are truncated. Example: in-car fires on 30 of 30 hits. It fires on 5 recorded falses out of 6, but on 2 of 200 true drive-pasts that stayed below the floor. The learned LR is (30+1)/(5+1) = 5.2. Against the population the evidence is much stronger, and for other signals the bias goes the other way. The signals that put an episode above the floor are inflated in the falses denominator, which is circular through `score_fn(lr_table)`.
**Fix:** "LRs are estimated from every evaluation episode-window, including below-floor windows counted as negatives (stored as per-signal counters, not snapshots). `record_floor` gates snapshot storage only, never the counts."

### H4. Real arrivals get labelled FALSE when the door is already open, and one open is double-counted across people.
**Section:** training S3 passive. Concrete cases:
- (a) Two residents arrive in one car. One manual open produces **two HITs** (two person episodes), which double-weights positives and correlates them.
- (b) A second car arrives 2 min later while the door is still open. There is no `opening` transition, so a real arrival becomes a **FALSE**.
- (c) Someone is working with the door open and a resident drives in: FALSE again.

Each case pushes the threshold upward and blocks graduation.
**Fix:** "An episode is labelable only if every label entity in its target set read `closed` at the episode peak. Otherwise it is `unlabelable` and excluded from counts. One manual action labels at most one episode: the earliest open one by peak time, or, per D3, the episode whose person's BLE edge is nearest. Co-located episodes within `CO_ARRIVAL_S` of each other share one label weight."

### H5. Label leakage in garage D0: BLE is both the arrival definition and a scored signal.
**Section:** garage D0 bullet 1 and §4.2 "House BLE".
D0 defines an arrival as "a resident home edge in [−600 s, +60 s]", and that edge is BLE-led at this house (gap audit). The BLE group's TPR is ≈ 1 by construction and its LR is inflated. The −600 s window also admits people who walked in and opened the door to unload 9 min later.
**Fix:** label arrivals from door + vehicle evidence (door `opening` with no URA command, plus a camera vehicle entering or the car tracker arriving) **independently of BLE**. Report the BLE group's TPR only against that independent set. Tighten the window to [−120 s, +30 s], with the window as a D0 parameter in the report.

### H6. Garage D2: the vehicle-exit trigger contradicts INV-G3, and the departure is not bound to a door.
INV-G3 blocks a close "while a vehicle-in-motion detection at D's camera is active". D2's trigger *is* that detection. The builder will either never fire the vehicle path or exempt it from G3 by hand. Separately, "resident departure edge AND door D open AND clear" closes **any** open clear garage on any resident's departure, including Garage A left open on purpose while someone leaves from Garage B. The perimeter vehicle sensors also do not carry direction as far as this plan shows (unverified), so an *arriving* car looks like an exit.
**Fix:** "D2 fires only on door D whose own `open` transition is within `GARAGE_DEPART_BIND_S` before the departure edge (the door the leaver used). The vehicle path is removed from v1 unless D0 shows a direction-bearing exit signal. Its close waits for the vehicle detection to clear plus `GARAGE_CLOSE_CLEAR_S`, per INV-G3."

### H7. D1 fights intended opens and D4's own early opens. The hold-off gates only the sweep.
**Section:** INV-G4 and D1.
- (a) A person working still in the garage reads clear on motion-class sensors. ZV and PIR cannot hold a still person (`SENSOR_FLEET_CLASSES.md` rule 1), so D1 closes on them after 5 min. That is the same complaint SC-SWEEP-CLOSES-OPEN-GARAGE-1 raised, now every 5 min instead of hourly.
- (b) D4 opens at the BLE edge and the car is still 40 s out. If `GARAGE_EMPTY_CLOSE_MIN` is 1 (a legal Number value), D1 closes in front of the arriving car.
- (c) Nothing in the plan stamps the hold-off on a *manual* open.

**Fix:** "`garage_close_holdoff_until[D]` gates D1, D2 and the sweep (not only the sweep). It is stamped by a D4 open (`AUTO_OPEN_SWEEP_HOLDOFF_S`) and by a manual open (`GARAGE_MANUAL_OPEN_HOLDOFF_MIN`, rung 3, 0 = off). D1 requires a presence-class input (`presence_sensors` or a camera person) for 'clear'. A motion-only garage holds D1 at `GARAGE_EMPTY_CLOSE_MIN_MOTION_ONLY` (longer) or is inert. D0 states which garages have a presence-class input."

### H8. INV-T3's clock resets on every restart if `registered_at` is set in `register()`.
`register()` runs "at consumer setup". A builder who writes `registered_at = now` in `register()` gets a training clock that restarts on every HA restart, and the restart-storm memory records 8 restarts in a day. INV-T3 is then false in live use, while `test_clock_declines_without_evaluations` passes because it never restarts. A registration hash change also resets the ledger, so every options save that touches allowlist, in-car entities or required-signals costs another 21 days. The same happens when D0 is re-run after D5 and the LR constant changes.
**Fix:** "`registered_at` and the hash persist in the Store. `register()` with an unchanged hash is a no-op. A hash change resets the ledger but **not** the decline clock unless the change alters `score_fn` version or label entities; allowlist and target changes never reset. State what happens after `declined`: it stays declined until the hash changes or the operator presses a re-train button." Add the test `test_restart_does_not_reset_training_clock`.

### H9. The acted-label "confirm" has no producer, so starvation returns once D4 is live.
**Sections:** training S2 "confirm = house entry from the garage", garage D4.
No entity, sensor or code site for "house entry from the garage" is named in either plan, and the garage→house door contact is unidentified. With no confirm, every acted episode becomes FALSE ("no confirm by window end"). After graduation the drift trip-wire fires, auto-open is withdrawn, and the loop repeats.
**Fix:** the garage plan names the confirm producer: the garage→house door contact `opening` or the house-side room occupancy rising, resolved by registry or room config, within `AUTO_OPEN_CONFIRM_S`. D0 measures its fire rate on real arrivals (must be ≥ 90%). If no producer qualifies, the acted path uses "door not manually closed within `reversal_window_s` AND D1 later closed it with the garage clear" as the confirm.

---

## MEDIUM

- **M1. Persist-before-open order (garage INV-G2).** "Episode has produced no open (persisted)" does not say *when* the persist happens. **Fix:** "write-ahead: mark `episode.opened = pending` and `await` the Store save before `open_cover`. A pending entry on boot counts as opened."
- **M2. Boot NM spam (D1).** At boot, occupancy inputs read `unavailable` → "dead input → NM once", which fires on every restart. **Fix:** dead-input NM only after `GARAGE_INPUT_DEAD_GRACE_S` (rung 1, 600) past boot, and at most once per input per day.
- **M3. Walk-ups are HITs in training but "below threshold" in D3.** A resident who walks up and uses the keypad produces a manual open and a passive HIT, while the D3 test says walk-ups must stay below. Training will push in-car-negative LRs up. **Fix:** an episode counts toward `garage_open` only if the consumer's required-signal rule held at the episode peak. Otherwise it is `out_of_scope`, not a HIT.
- **M4. Pooled threshold across phones.** Android residents (in-car Bluetooth) and iPhone residents (Activity disabled) share one threshold with no per-person thresholds (training non-goal). The iPhone resident's arrivals become misses forever, and the reported recall is the pooled figure. **Fix:** report recall per person and add a `blocked_by` reason when any allowlisted person's recall is below the minimum. Otherwise state that the allowlist is restricted to persons whose phone class passes D0.
- **M5. Shutdown flush.** `manager.py:545-575` flushes DB baselines through `async_add_shutdown_job`. A Store's `async_delay_save` already flushes on HA's final write. The builder may add a second flush that races the first. **Fix:** "Use `Store.async_delay_save` only; no extra shutdown job."
- **M6. Missing fields.** The D3 Live criterion reads `door_opened_by`, which is not in the §9 schema. `house` is "config entry id" but does not say which entry. **Fix:** add the field, and specify the integration (CM) entry id.
- **M7. Lockdown close (Q3-B) moves behind INV-G3 but stays in the CM path.** If Q3-B is picked, the builder must route `security.py:1896` through `_issue_garage_command`. Otherwise G3 is claimed but not applied. **Fix:** state it explicitly in D1.

## Hollow-test traps (state these in the plans)
- `test_no_service_calls` / INV-T4: a source grep is not a test. Use a real `hass` with a `hass.services.async_call` spy around a full train → graduate run.
- `test_only_one_module_raises_garage`: must drive the **real** `SecurityCoordinator` through the **real** `CoordinatorManager._execute` (`manager.py:1036`). A recording fake CM repeats the v5.8.0 incident.
- `test_cm_constructs_calibrator_before_coordinators`: must run `async_setup_entry` on a real config entry, not instantiate a stub CM.
- INV-T2 tests: must include a state write with a **fresh** `Context()` after a URA call (C1), not only the marked context.
- INV-T3: must include a Store round-trip and a re-`register()` between ticks (H8).
- Config extremes: `TRAINING_MIN_POSITIVES` > reachable, `target ≤ 0`, `GARAGE_EMPTY_CLOSE_MIN = 1` together with a D4 open (H7b), and a door reading `open` while it is physically closed (C3).

## Summary table

| Sev | Count | Ids |
|---|---|---|
| CRITICAL | 3 | C1 labels/context, C2 seam API, C3 close-raises |
| HIGH | 9 | H1-H9 |
| MEDIUM | 7 | M1-M7 |
