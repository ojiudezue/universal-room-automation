# Plan review (Tier 3, framing 1: COMPLETENESS) — garage arrive/depart + decision training mode

**Date:** 2026-12-20. **Plans:** `docs/planning/PLANNING_garage_arrive_depart.md` (rev 1),
`docs/planning/PLANNING_decision_training_mode.md` (rev 1). **Cards:** GARAGE-ARRIVE-DEPART-AUTO-1,
DECISION-TRAINING-MODE-1 (`kanban.data.yaml:977-978`). **Base:** develop, main checkout. Read-only, uncommitted.

**Reads.** Both plans in full; both cards (refinement, constraints, signals_2026_12_20, knobs); SC-SWEEP-CLOSES-OPEN-GARAGE-1
card; `SENSOR_FLEET_CLASSES.md` in full; `URA_ARCHITECTURE_MAP.md` skimmed. The four long docs
(`PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md` 1268 lines, `IDENTITY_FUSION_CAMERAS_MANUAL.md` 1174, `SECURITY_COORDINATOR.md`
964, the HVAC state of play) were **grep-targeted** (garage / arrival / vehicle / proximity / F5 / lockout / chatter
blocks, plus the corrections ledger §10 #29-35), **not read cover to cover**. The orchestrator should treat item 5 as
partially discharged: the contradictions below were found in the targeted sections; others may exist. The HA MCP and the
Samba mount were both down, so nothing live was verified.

**Verdict: ❌ FIX-PLAN before build.** The seam has 14 mismatches and needs one contract (§4). The garage plan's INV-G1
writer list misses one live surface class, two of its REUSE citations are wrong, and three presence-doc facts break D1/D2
as written. Scope verdict: garage FOCUSED-but-BROAD (five deliverables, three tiers; the D-split is right); training FOCUSED.

---

## 1. Garage-door writers and readers (re-enumerated)

Grep: `open_cover|close_cover|set_cover_position|stop_cover|toggle` + every `hass.services.async_call` file that mentions
`cover`, + `is_security_owned_cover*` callers.

| Site | Kind | Covered by the plan? |
|---|---|---|
| `security.py:1890-1900` lockdown `cover.close_cover` (via `ServiceCallAction` → `manager.py:1062`) | closer | yes (Q3) |
| `security.py:2026-2047` sweep close (same CM path) | closer | yes (D1) |
| `automation.py:2877/2974/3022/3106` room covers, filtered at `automation.py:1268` (registry-only) and `:2794` (device class) | both | yes |
| `hvac_covers.py:665/693`, filtered at `:234/:258` via `_is_garage_cover` → `cover_ownership` | both | yes |
| **`coordinator.py:1717-1870` room-rule executor `_execute_rule_action`** (AI rules + room rules UI; `cover` is in `AI_RULE_ALLOWED_DOMAINS`, `const.py:5189-5194`); garage block at `coordinator.py:1790-1796` | both | **mislabelled** (see H2) |
| Room-rule **chained** routes: `automation`, `scene` targets are allowed on ANY entity (`rule_compiler.py:70`, `:312-314`); `button`, `switch` are allowed domains | indirect opener | **NO** (H1) |
| Optimizer dispatch `optimization.py:5027` blocked by `optimization.py:4597` + SC veto `security.py:2287` (both `is_security_owned_or_configured_cover`) | both | yes, but cited at the wrong line (H2) |
| `security_lock_regime.py:898/2238/2435/2829/2975` lock/unlock of the opener's remote lockout | not a cover move; gates D4 | yes (release-first) |
| `security.py:2512` hazard egress unlock (locks only) | no | n/a |

### H1 (HIGH) — INV-G1 is falsifiable today through room-rule chained routes and non-cover opener entities
INV-G1 says "in the whole integration the only reachable call that raises a garage cover is `_fire_open()`" and lists only
`cover.*` services. Repros:
1. A room rule (garage room or any room) with action `automation.trigger` / `scene.turn_on` targeting an HA automation or
   scene that opens the garage. `_ANY_ENTITY_DOMAINS = {"automation","scene"}` (`rule_compiler.py:70`) skips the room
   check; `_execute_rule_action` only blocks `domain == "cover"` (`coordinator.py:1790`). The HVAC honesty note at
   `coordinator.py:1758-1768` already admits this hole for climate.
2. A `button.press` / `switch.turn_on` on an opener-side entity (ratgdo-class firmware commonly exposes door-toggle
   buttons; a relay opener at Wigton would be a `switch`). These domains are in `AI_RULE_ALLOWED_DOMAINS` and are only
   room-scoped, not ownership-scoped. **Unverified live** (registry mount down): whether the Madrone ratgdo/Konnected
   devices expose such entities and whether they are in any room's entity set.

Plan edit: restate INV-G1 as "no URA-originated **direct** call on a garage cover entity, or on any entity of a garage
cover's DEVICE (registry `device_id`), other than `_fire_open()`", add the room-rule executor to the falsify list, add
a test `test_room_rule_cannot_move_garage_device_entity`, and name the chained route (automation/scene/script) as a
documented residual exactly like the climate honesty note, or block rule actions whose target is an automation/scene
that references a garage device (parked with a trigger). Extend the `coordinator.py:1790` block to the device of an
SC-owned cover (registry lookup, never names).

### H2 (HIGH, citation) — "Optimizer cannot move a garage: `coordinator.py:1793-1796`" is wrong
`coordinator.py:1793` is the room-rule cover block (`_execute_rule_action`), not the optimizer veto. The optimizer is
blocked at `optimization.py:4597-4600` (`_check_safety_denylist`) and vetoed at `security.py:2287-2290`
(`honor_optimizer_intent`), both via `is_security_owned_or_configured_cover`. Plan edit: fix §1.3 row and §4.5; add both
real sites to the INV-G1 falsify list.

### M1 (MEDIUM) — the room-rule and room-cover garage blocks fail OPEN on device class only
`coordinator.py:1793` and `automation.py:2794` call `is_security_owned_cover` (device class; docstring
`cover_ownership.py:93-97` "fail open"), and `automation.py:1268` the registry-only variant. Only the optimizer uses the
configured-list-first `is_security_owned_or_configured_cover` (`cover_ownership.py:127-145`). The lockout plan made
INV-1 conditional on both covers reading `device_class: garage` (its D0 Q12). The garage plan drops that dependency.
Plan edit: either switch those three callers to `is_security_owned_or_configured_cover` inside D1 (small, same file
family) or restate the Q12 dependency in INV-G1 and have D0 re-read it. Portability: at Wigton a non-`garage` device class
would silently re-open INV-G1.

### M2 (MEDIUM) — lockdown after an auto-open is not gated
INV-G4's hold-off binds only the sweep. INV-1A blocks an open after a lockdown, but nothing blocks a lockdown close
(`security.py:1896`) right after an auto-open while the car is in the door. Q3-B covers occupancy, but the car-in-motion
leg of INV-G3 needs the vehicle detection to be live at that moment. Plan edit: make Q3 explicitly cover "lockdown reads
`garage_close_holdoff_until[D]` too, unless the trigger is a security alert", or record it as an accepted residual.

---

## 2. Arrival / F5 producers and consumers

`SIGNAL_PERSON_ARRIVING` producers: `presence.py:5720` (geofence), `person_coordinator.py:1219` (ble),
`presence.py:5981` (camera_face). Subscribers: `security.py:949` (→ lock regime P2, expected-arrival), `hvac.py:1558`
(pre-arrival). `connect_person_arriving` helper (`signals.py:~188-206`) has no other caller. The plan's claim that D3
stays off the signal is consistent with the code; `test_no_emit_on_signal_person_arriving` is the right guard.

Consumers the plan forgets or misdescribes:

### H3 (HIGH) — the iPad/second-tracker blips break D2 and contaminate D3
Presence ledger §10 #33 (`PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md:1118-1124`): 78 sub-second `not_home -> home` blips in 7
days from a second GPS device becoming the person's `source`, **49 of them also proximity crossings to 0 ft**. Each blip
is also a `home -> not_home` edge on its way back.
- D2 says it reuses `stale_source_arrival` "for symmetry". `arrival_edges.stale_source_arrival` (`arrival_edges.py:73-95`)
  returns True only when the person reads `home` or a named zone; it does nothing for a departure edge. A departure
  guard is a **BUILD**, not a REUSE. Repro: iPad blip at 14:00 with Garage A open and the garage motion quiet for 120 s
  → D2 closes the door after 60 s on a person who never left.
- D3's phone-GPS group via proximity re-reads whatever tracker is `person.source`; a stationary iPad at home feeds a
  0-distance, "approaching" fix. INV-G5 groups by person; they must group by **physical device** (registry `device_id` of
  the tracker), and the proximity sensor belongs to whichever device is `source` at that instant.

Plan edit: D2 gets a new `stale_source_departure` helper in `arrival_edges.py` (mirror of the arrival one, tested on the
78-blip fixture), D3 resolves trackers to devices through the registry, and D0 counts blips per resident.

### M3 (MEDIUM) — HVAC pre-arrival and the lock regime P5 already consume proximity
`security_lock_regime.py:432/669/2456` read `CONF_SECURITY_LOCKOUT_DISTANCE_SENSORS` for the P5 release. D4 says
"release the lockout first when engaged (existing regime release path)". The plan does not say which release trigger D4
calls (P2 needs a `SIGNAL_PERSON_ARRIVING`, P5 a radius crossing). If D4 fires at the BLE edge (Q1-A), P2 has already
released; if it fires earlier (Q1-B), only P5 can have. Plan edit: name the regime public method D4 calls and its
re-check (lockout reads unlocked after `await`), and add a test where P5 has not crossed yet.

### M4 (MEDIUM) — no producer for training's `confirm` label
Training S2 defines garage confirm as "house entry from the garage". The garage plan names no producer for that. Candidates
exist (garage→house interior door contact, `door_groups`, the garage-hallway room's occupancy, the egress crossing for
the garage door group — manual §5 `door_groups`, `IDENTITY_FUSION_CAMERAS_MANUAL.md:648-657`), but none is chosen and none is
fire-checked. Without it every acted episode ends "no confirm by window end" = FALSE (training S3), so the post-graduation
drift alarm fires on correct opens. Plan edit: the garage plan picks the confirm producer per door (registry-resolved),
D0 fire-checks it, and D4 calls `note_outcome(confirm)`.

---

## 3. Parked-plan triggers either cycle fires

| Parked item | Where | Fired by | Plan says |
|---|---|---|---|
| Lockout INV-1B "no code added by this cycle calls `cover.close_cover` on a garage" | `PLANNING_sc_garage_remote_lockout.md:178` | D1, D2, D4 auto-close | **silent** (H4) |
| Lockout "Auto-close after the no-entry timer: parked (rev 2 trigger)" | same, `:442` | D4 no-entry auto-close | silent (H4) |
| Lockout Phase 2 "shadow first with a numeric exit bar" (D7) | same, `:85`, `:410-419` | D4 replaces shadow with training graduation | implied, not stated |
| Lockout §2.2 marginal verdict "release-only wins on margins" | same, `:85` | D4 | stated as superseded (good) |
| SC-SWEEP-CLOSES-OPEN-GARAGE-1, card **PICK A/B unresolved** (`kanban.data.yaml:543-555`, "A keep sweep-close + hold-off + occupancy, or B make sweep-close opt-in") | card | D1 absorbs it | D1 silently picks A |
| Lockout plan step 3a sequencing: sweep card "cut only after SECURITY-LOCK-SWEEP-RETRY-CAP-1 merges" | same, `:363` | D1 | retry cap shipped v5.108.6 (`kanban.data.yaml:35333`), so satisfied; say so |
| Lockout "auto-open for others than the operator: parked" | same, `:451` | `CONF_SECURITY_AUTO_OPEN_PERSONS` | default `[oji]`, consistent |
| Lockout M6 residual "whoever holds the operator's phone in a moving car opens the garage" | same, `:296` | D3/D4 | the in-car group narrows it; restate as a residual for reviewer D |
| JEV spike label leakage | `PLANNING_jev_decision_classifier_spike.md` | training | addressed (human labels) |
| HVAC-GARAGE-GUARD-STAGED-SUNSET-1: Garage B moved with no HA call | card | training labels | training T0 measures it (good) |

### H4 (HIGH) — the garage plan must explicitly supersede lockout INV-1B and un-park the no-entry auto-close
Otherwise the lockout plan (still the design of record for Phase 2, rev 5) and this plan state contradicting invariants,
and a reviewer holding INV-1B fails D1. Plan edit: add a §1.4 row "Supersedes lockout INV-1B (no new garage closer) and
its parked no-entry auto-close; trigger = operator ask 12-20; replaced by INV-G3", and a one-line pointer in the lockout
plan header (one clean doc per scope). Put the SC-SWEEP PICK into §10 as Q5 with A recommended, or mark it answered by
the operator if he did.

---

## 4. The SEAM — mismatches and one reconciled contract

| # | Garage plan §9 | Training plan §4 | Problem |
|---|---|---|---|
| S-1 | push: dispatcher `SIGNAL_DECISION_EVALUATED` with `DecisionEvaluation` | pull/call: `evaluate(decision_id, now, signals, acted)` direct method | two transports |
| S-2 | `get_decision_threshold(decision, house) -> ThresholdInfo(threshold, graduated, source)` | `result(decision_id) -> CalibrationResult(state, graduated, threshold, lr_table, ...)` | two read APIs |
| S-3 | `register_decision("garage_open", target_false_actions_per_month=...)` | `register(DecisionSpec)` with `score_fn`, signals, windows, `label_entities`, `seed_prior` | garage gives none of the spec fields |
| S-4 | `decision_id` = episode uuid | `decision_id` = decision name (`"garage_open"`) | same name, two meanings |
| S-5 | episodes defined by D3 (approach radius, `really_away`, home edge + 120 s) | episodes defined by calibrator (`record_floor`, `episode_gap_s`) | two episode boundaries; label windows misalign |
| S-6 | per person (`subject = person.*`) | "No per-person thresholds"; episodes not keyed by subject | two residents arriving together collapse into one episode; one manual open labels both or one arbitrarily |
| S-7 | per door (`target`) | `label_entities` = a list | a manual open of Garage B labels an episode predicted for Garage A as a HIT |
| S-8 | LR table: `ARRIVAL_APPROACH_LR_TABLE` rung 1, "overridden per house by training priors" | LR table derived by calibrator, seed `DECISION_PRIOR_GARAGE_OPEN_V1` rung 1 | two constants for one thing; who scores at runtime is ambiguous |
| S-9 | persistence: "training ... writes through the DB `_write_queue`, batched" | HA Store, no DB (Q1-A) | contradiction |
| S-10 | URA command marking: `action_context_id` field | S4: consumer passes `context=ura_write_context()`; calibrator drops `is_ura_context` transitions | garage plan never says `_issue_garage_command` passes the context; and see H5 |
| S-11 | minimum-signal rule (`in_car` required) is a consumer gate | threshold derived from `score_fn` only | calibrator counts false episodes the gate would block → biased false rate, wrong threshold |
| S-12 | not graduated → `graduated=False`, log `would_open` | states `training/graduated/declined/unavailable`; Q3 "one-tap enable for garage" | garage has no `declined` behaviour, no restart-training path, and its own `CONF_SECURITY_AUTO_OPEN_ENABLED` switch overlaps Q3's one-tap |
| S-13 | `garage_close` decisions emitted for D1/D2 | no registration, no consumer, non-goal "no consumer other than the garage" (open) | orphan records |
| S-14 | card knob `TRAINING_MIN_LABELLED_EVENTS` (garage §7 says it moves there) | `TRAINING_MIN_POSITIVES` | name drift |

### H5 (HIGH) — URA's own garage closes are not marked today, and the marking cannot be measured from history
`manager.py:1049-1067` executes SC `ServiceCallAction`s with `ura_ctx_kwargs(domain)`, which returns `{}` for `cover`
(`ura_context.py:73, 80-84`: only light/switch/scene are marked). So every sweep and lockdown close today is context-less
and indistinguishable from a wall-button close. Under training S3 (acted), "a manual action opposite to the action within
`reversal_window_s`" = FALSE: an unmarked URA close (sweep, D1, D2, D4 auto-close) inside the window books a correct open
as a false open. Separately, the lock regime's `_ctx_kwargs()` (`security_lock_regime.py:3176-3182`) calls
`ura_ctx_kwargs("lock")`, which returns `{}`: its lock writes are unmarked despite the helper's intent (latent; card it).
And HA keeps a service call's context on the entity only for a few seconds (`const.py:5235-5237` comment, review B1); a
cover that reports `opening` from the device later may arrive context-less. Zero marked cover writes exist in history,
so T0 **cannot** measure propagation.
Plan edit: every URA garage command (new D1/D2/D4 sites AND the pre-existing sweep and lockdown) passes
`context=ura_write_context()` explicitly; training records URA commands by **call-site notification** (the consumer calls
`note_action(...)` at issue time, matched to the next transition by door + time window), not by context alone; T0 adds one
operator-approved live test write per door to measure context propagation to `opening`.

### Reconciled contract (training names win, per garage §9's own rule)
1. **Transport:** direct calls on `hass.data[DOMAIN]["decision_calibrator"]`, no dispatcher. Drop `SIGNAL_DECISION_EVALUATED`.
   Garage's in-memory 50-record ring stays as its own diagnostic.
2. **`register(DecisionSpec)`** adds: `subject_key` (person) and `target_key` (door) as first-class episode keys;
   `gate_fn(signals) -> bool` (the minimum-signal rule) applied before false-rate counting; `label_entities` mapped per
   target; `confirm_entities` per target (M4). Garage supplies values for `record_floor`, `episode_gap_s`,
   `label_window_s`, `reversal_window_s` as named rung-1 constants in its own const block.
3. **Episodes:** owned by the calibrator, keyed `(decision, subject, target)`; the consumer passes its own `episode_hint`
   (D3's uuid) for traceability only. Rename the garage field to `episode_id`; `decision_id` = the decision name.
4. **`evaluate(decision_id, subject, target, now, signals, acted)`**, **`note_action(decision_id, subject, target, now,
   service)`** at every URA command issue, **`note_outcome(..., kind=confirm|reversal)`**.
5. **`result(decision_id) -> CalibrationResult`**; garage D4 opens only when `state == "graduated"` and `threshold is not
   None`; anything else (training, declined, unavailable, None calibrator, exception) = no open, `would_open` logged.
   `declined` → NM once and D4 stays inert until the operator presses a "restart training" button (new, CM device; the
   reset path a hash change already has).
6. **LR table:** single owner = calibrator; `DECISION_PRIOR_GARAGE_OPEN_V1` is the only rung-1 table (fitted from D0).
   Delete `ARRIVAL_APPROACH_LR_TABLE` from the garage plan; `arrival_approach.score` takes `lr_table` as an argument
   (it is the registered `score_fn`).
7. **Persistence:** HA Store (training Q1-A). Garage §9 text about `_write_queue` deleted.
8. **Close decisions:** not registered in v1; D1/D2 log to their own diagnostics only. Drop `garage_close` from the seam.
9. **Graduation effect:** garage Q3 answered once: graduation does not flip `CONF_SECURITY_AUTO_OPEN_ENABLED`; it pages a
   one-tap enable (training Q3-B). State it in both plans.

---

## 5. Mandatory docs — contradictions found (targeted reads)

### H6 (HIGH) — chatter quarantine can make the garage read "clear"
`PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md:545-550`: "chattering inputs (**Garage A/B ratgdo**, ...) are excluded from room
fusion while they chatter" (chatter quarantine, `chatter_mode` select). D1's "garage clear" reads the garage room's URA
occupancy. A quarantined motion input drops out of fusion, so the room can read vacant while the sensor is the only
witness. The plan's dead-sensor rule covers `unavailable`, not quarantined. Repro: Garage A ratgdo motion chatters →
quarantined → room vacant → door open 5 min → D1 closes with a person at the workbench. Plan edit: D1 reads each
configured garage occupancy input's own state plus its quarantine status; quarantined = not clear (hold), and D0 reports
quarantine time per garage input.

### M5 (MEDIUM) — "garage motion providers `const.py:6993-7005`" is the chatter allowlist, not an occupancy source
Those lines are `CHATTER_PROVENANCE_ALLOWLIST` entries (`const.py:6981` header). Plan §1.3 row "Garage occupancy" cites
them as REUSE for occupancy. Plan edit: cite the garage room's configured `motion_sensors` / `presence_sensors` /
`occupancy_sensors` and `binary_sensor.<garage>_occupied`, and note the ratgdo motion bit is motion-class (does not hold
a still person, `SENSOR_FLEET_CLASSES.md` rule 3 logic): the D1 dwell must not treat a still person as clear. The only
still holder candidate is a camera person; see M6.

### M6 (MEDIUM) — Garage A has no room cameras configured
`IDENTITY_FUSION_CAMERAS_MANUAL.md:891-893`: "Garage A's fused pick is `room_cameras_empty` until the operator sets its
room cameras." The "camera person in the garage via census" leg of INV-G3 is absent for Garage A today. Combined with
motion-class-only sensors, a person standing still in Garage A for > `GARAGE_CLOSE_CLEAR_S` (120 s) reads clear. Plan edit:
D0 go/no-go requires a still-capable input (camera person or radar) per door, or D1's dwell for that door is raised and
the residual stated; config-first: operator sets Garage A room cameras.

### L1 (LOW) — `SECURITY_COORDINATOR.md` §7b still says "NOT deployed" (`:552`)
Lockout Phase 1 shipped in v5.108.1 (presence doc row 109). Doc drift, not a plan issue; fix the doc in the build commit.

### L2 (LOW) — ARRIVING release is retired (§10 #35)
The garage plan does not re-assert it. Good; D4's house-state gates must reuse INV-1A as amended by
LOCK-RELEASE-ON-ARRIVING, not the rev-2 list. Cite the current regime code, not the lockout plan text.

No contradiction found with `SENSOR_FLEET_CLASSES.md` beyond M5's motion-class point, or with `URA_ARCHITECTURE_MAP.md`.

---

## 6. Institutional-context greps re-run

| Claim | Re-run | Result |
|---|---|---|
| Garage: "`grep close_cover` = 2 sites, both SC" | `close_cover` across the package | **Incomplete**: 2 SC sites + `automation.py:3022/3106` + `hvac_covers.py:665` + the room-rule executor's generic dispatch (`coordinator.py:1861`). The plan's §4.5 lists most; §1.3 row "Departure fast-close" is wrong as written. |
| Garage: "Optimizer veto `coordinator.py:1793`" | `is_security_owned_or_configured_cover` callers | **Wrong site** (H2). |
| Garage: "`stale_source_arrival` reused for departure" | `arrival_edges.py:73-95` | **Wrong REUSE**; BUILD a departure variant (H3). |
| Garage: "garage motion providers `const.py:6993-7005`" | read lines | **Wrong REUSE** (M5). |
| Training: "calibration/training/graduation = NEW (grep training/calibrat/graduat)" | `reversal`, `RULE_REVERSAL` | **Missed prior art**: room rules already learn accuracy from implicit human reversal: `coordinator.py:1284-1430` (`_start_rule_reversal_watch`, `note_rule_reversal_candidate`, `_record_rule_reversal`), knobs `RULE_REVERSAL_WINDOW_S`, `RULE_REVERSAL_IGNORED_STATES`, `RULE_REVERSAL_TARGET_STATE` (`const.py:5227-5250`, which already includes `("cover","open_cover"): "open"`). It solves the same "was this a person undoing URA?" problem, by **state, not context**, precisely because HA drops context after 5 s (review B1). Verdict should be REUSE the reversal-watch pattern and its state tables for S3 acted labels. |
| Training: "`ura_ctx_kwargs` marks only light/switch/scene" | `ura_context.py:73-84` | correct; consequence H5 not drawn. |
| Training: "`parameter_beliefs`/`parameter_history` zero readers" | not re-run (out of budget) | unverified |

### H7 (HIGH) — training S3 acted-label design ignores the shipped reversal-watch lesson
Because of RULE_REVERSAL's documented 5-s context drop, the training plan's context-only INV-T2 can both miss URA marks
(H5) and mislabel. Plan edit: §1.2 adds the REUSE row above; S3/S4 judge URA-vs-human by (a) call-site `note_action`
plus (b) `RULE_REVERSAL_IGNORED_STATES` / target-state tables, with context as a third, confirming signal. INV-T2 restated:
"no transition within `note_action` window of a URA command on that door, or carrying a URA context, is counted as manual".

---

## 7. Knob ladder, acceptance criteria, non-goals, portability

### M7 (MEDIUM) — unnamed numbers
Garage: trip-wire "≥3 garage arrivals in 7 days", "sweep closed ≥2" (§4.3); D0 windows "[-600 s, +60 s]", "1.5 km",
"10 min", "2 km"; diagnostic ring "50"; D4 live "within 3 s"; D2's vehicle-exit freshness window (none given); the
consumer-side training windows (`record_floor`, `episode_gap_s`, `label_window_s`, `reversal_window_s`) have no values
or rung in the garage plan. Training: graduation clock "hourly"; T0 gate "30 positives / 21 days / <10 %" (gate numbers,
fine as probe constants but name them in the audit). Plan edit: name each with a rung.
Also: `GARAGE_EMPTY_CLOSE_MIN` 0 = "D1 off" and the Switch `CONF_GARAGE_AUTO_CLOSE_ENABLED` are two kill switches for
one feature; keep one.

### M8 (MEDIUM) — training's label entity assumes `opening`
T0 / S1 hard-code "the cover entering `opening`". Whether the Konnected Garage A cover reports `opening` (versus jumping
`closed -> open`) is unverified. T0 must report the observed transition set per door and the label rule must accept
`closed -> opening|open`.

### Acceptance criteria
Mostly discriminating. Gaps: D1 has no live check for the quarantine case (H6); D2's live check is "one controlled
departure", which cannot discriminate a blip-triggered close (H3), so add an in-suite `test_ipad_blip_departure_no_close`
on the recorded blip shape; training T2's live INV-T2 check ("URA-context test write leaves hits flat") is the right
discriminator but depends on H5's propagation measurement.

### Non-goals
Explicit in both. Add to garage: "room-rule chained routes to a garage (automation/scene/script) are a documented residual"
(H1); add to training: "no labelling of `garage_close` decisions in v1" (S-13).

### Portability
Garage plan resolves doors by `CONF_SECURITY_GARAGE_ENTITIES` / device class: good. Gaps: (a) a Wigton relay opener as a
`switch` or `button` is not a `cover` and is invisible to every guard (H1, M1); state that v1 supports cover-class
openers only and D0/setup logs an INFO for a configured garage with no cover; (b) in-car entities and the confirm producer
must be registry-resolved per person/door (the plan says so for in-car; extend to M4); (c) training's T0 names Madrone
entity ids literally, which is fine for a probe but the runtime `label_entities` must come from the consumer's config.

---

## Summary of findings

| Sev | ID | One line |
|---|---|---|
| HIGH | H1 | INV-G1 falsifiable via room-rule chained routes and opener button/switch entities |
| HIGH | H2 | optimizer veto cited at the room-rule block; real sites `optimization.py:4597`, `security.py:2287` |
| HIGH | H3 | iPad blips: D2 has no departure stale-source guard (wrong REUSE); D3 groups must be per device |
| HIGH | H4 | garage plan must supersede lockout INV-1B + un-park no-entry auto-close; SC-SWEEP PICK unresolved |
| HIGH | H5 | URA cover writes carry no URA context today; acted labels will book correct opens as false |
| HIGH | H6 | chatter quarantine of Garage A/B ratgdo can make the garage read clear → D1 closes on a person |
| HIGH | H7 | training missed the RULE_REVERSAL prior art (state-based reversal, 5-s context drop) |
| MED | M1-M8 | fail-open device-class guards; lockdown after auto-open; lock-regime release method unnamed; no confirm producer; chatter allowlist mis-cited; Garage A has no room cameras; unnamed numbers; `opening` assumption |
| LOW | L1-L2 | SC doc stale marker; ARRIVING-release retirement to cite |
| SEAM | S-1..S-14 | 14 mismatches; reconciled contract in §4 |
