# PLANNING — Sleep-gated vacancy turns main lights off (+ quick-return restore, + exit-verify sight)

Card: **SLEEP-GATE-LEAVES-MAIN-LIGHTS-ON-1** (`docs/planning/kanban.data.yaml`). Operator chose option **A** on
2026-12-17, after asking: "What if someone is there? And if they are, how do you handle it?"
Tier: **2** (behaviour change in every sleep-protected room + new RAM state). Status: plan, revised after one
adversarial plan review (changes listed in §11).

Read before planning: `docs/Coordinator/PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md` (complete) and
`docs/architecture/SENSOR_FLEET_CLASSES.md` (complete), because the cycle touches room occupancy. Nothing here
re-asserts a claim in either doc's corrections ledger. HVAC code is not touched (Master Bathroom
`hvac_coordination_enabled=False`; the HVAC zone vacancy sweep is out of scope).

---

## 0. Institutional context verified

### 0.1 Code read for scoping (develop, 2026-12-17)

| Location | What it does today |
|---|---|
| `automation.py:1368-1426` `handle_occupancy_change` | releases ON holds on vacancy (`:1380-1381`), then the sleep gate (`:1383-1418`): occupied → `_turn_on_night_lights("sleep")`; vacant → `_sleep_gate_turn_off_night_lights()` **only when the room has night lights**, then `reset_sleep_bypass()`; returns. Non-gated: `_handle_entry` / `_handle_exit` + `reset_sleep_bypass`. |
| `automation.py:1440-1453` `_handle_exit` | `_control_lights_exit`, `_control_auto_switches(False)`, `_control_manual_switches_off`, covers. |
| `automation.py:1484-1497` `_control_lights_entry` sleep branch | with house Sleep lighting active: night lights on, then `_turn_off_non_night_lights()`. |
| `automation.py:1663-1736` `_control_lights_exit` | `effective_exit_set(config)`; if `exit_light_action != turn_off` it narrows to the night-light subset; light.* off with transition (`blocking=False`), switch.* off. |
| `automation.py:1951-1987` `_sleep_gate_turn_off_night_lights` | night-light subset of `effective_exit_set`; strict subset of `_control_lights_exit` for every exit action. |
| `automation.py:1297-1364` | `is_sleep_mode_active` (per-room clock), `can_bypass_sleep_mode` (increments `_sleep_motion_count` on motion), `should_execute_automation`. |
| `automation.py:801-845` | `light_hold_allowed`, `note_manual_light`, `release_light_holds_on_vacancy`. |
| `automation.py:942-985` `_safe_service_call` | every room-tier write carries a URA context. |
| `lighting/resolver.py:272-290` `effective_exit_set` | lights ∪ night lights minus `CONF_LIGHTS_LEAVE_ON_WHEN_EMPTY`. |
| `actuator_reconciler.py:461-467` | reconciles only on an `unavailable → available` edge. Not a sweep. |
| `actuator_reconciler.py:500-537` | manual-change listener: skips URA context; records only while the room is occupied (`:528-529`). |
| `actuator_reconciler.py:825-876` | sleep branch: applies only while sleep lighting is active AND the room has night lights; then non-night light → OFF (`sleep_non_night_off`). |
| `coordinator.py:6370-6390` | `handle_occupancy_change(occupied, data)` on an occupancy edge, only when automation is enabled. |
| `coordinator.py:6416-6427` | RESILIENCE-003 verify scheduled on every vacancy edge of a `turn_off` room. |
| `coordinator.py:~6440-6455` | v3.16 source re-trigger: room already occupied, source `ble → <real sensor>` → `handle_occupancy_change(True, data)` (60 s cooldown). Not an edge. |
| `coordinator.py:6901-6940` `_delayed_exit_verify` | 3 s sleep; skips if re-occupied / paused; counts `_calculate_device_counts(area_id)`; retries `handle_occupancy_change(False, …)` once. |
| `coordinator.py:4142-4200` | `_get_entities_in_area` (entity `area_id` only, full registry scan) / `_calculate_device_counts`. |

### 0.2 Prior-art scan (REUSE / BUILD per piece)

| Piece | Verdict | Evidence |
|---|---|---|
| Main-light vacancy OFF under the gate | **REUSE** `_control_lights_exit` (`automation.py:1663`) | honours exit action + leave-on; superset of the night-light helper |
| `_sleep_gate_turn_off_night_lights` | **KEEP + DOCUMENT** | the kill-switch-off path; delete only after live validation |
| Quick-return record | **BUILD** (one tuple on `RoomAutomation`) | grep `quick_return`, `restore_after`, `sleep_gate.*restore` in `const.py`, `automation.py`, `actuator_reconciler.py`, `lighting/*`, `light_policy_oracle.py`: none. `HVAC_QUICK_RETURN_NM_PER_DAY` (`const.py:1787`) is an unrelated HVAC wire |
| "Did anything change this light since URA's off?" | **REUSE** HA `State.last_changed` (moves only on a state change, not attribute-only writes); `ura_context.is_ura_context` (`ura_context.py:87`) only as a positive shortcut | see D2 for why context alone is fragile |
| Respect a person's OFF cooldown | **REUSE** `light_hold_allowed(..., "on")` | same filter as `_turn_on_night_lights` |
| Window expiry | **BUILD nothing**: lazy compare at re-entry | no timer |
| Area lookup | **REUSE** HA indexed helpers `er.async_entries_for_area` (`entity_registry.py:1963`), `dr.async_entries_for_area` (`device_registry.py:1716`), `er.async_entries_for_device` (`entity_registry.py:1953`) (verified in `.venv-ha`); precedence = `camera_resolver.resolve_area_id_for_entity` (`camera_resolver.py:474`) | replaces a full registry scan per tick |
| Exit-verify target set | **REUSE** `effective_exit_set` | |
| Lights-only retry | **REUSE** `_control_lights_exit` / `_sleep_gate_turn_off_night_lights` | |
| Regression trip-wire | **REUSE** `_stuck_signal_nm.fire_stuck_signal` (`:173`) | per-key, per-day dedup |
| Counters | **REUSE** Automation Health attributes (`sensor.py:2695-2700`) | no new entity |
| Constants | **NEW** (§6) | grep `SLEEP_GATE`, `QUICK_RETURN`, `EXIT_VERIFY` in `const.py`: none |

### 0.3 Plans, rulings, memory

- `PLANNING_night_light_action_selector.md` (REV 3, ruling 2026-10-08/09): the rule table covers ENTER; its vacant
  row is "OFF via existing exit / reconciler vacant branch (unchanged)". The gate comment (`automation.py:1385-1397`)
  records the ruling as suppressing MAIN lights / covers / fans; its purpose is keeping mains from coming ON in the
  sleep window.
- `PLANNING_night_light_off_path.md` (operator correction 2026-09-01): OFF on vacancy always, including under sleep.
- `PLANNING_paused_room_occupancy_lights_fans.md` §7 (verify re-reads the pause switch); `AUDIT_paused_rooms_light_fan_paths_2026_10_18.md`.
- `PLANNING_ble_extend_not_create.md` (BLE cannot create room occupancy).
- Memory: parsimonious room config, suppression needs discharge, wire-in anchors, registry not names, fire check +
  forward trace.

**Consistency with the 10-09 ruling.** Entry is unchanged: during the sleep window mains, covers, fans and
switches never turn ON because of occupancy. Only the gated VACANCY changes, toward the OFF-when-vacant direction
both rulings take. Reading "suppress main lights" as "never touch them" produced the 450-minute case, which no
ruling asked for. The README says this explicitly.

### 0.4 Presence and registry facts

- BLE extends room occupancy but cannot create it (presence doc §4.6). Bermuda flapping alone cannot re-occupy a
  vacated room; the ~160 flips on 12-16 did not hold Master Bathroom.
- Master Bathroom's InvisOutlet A788 occupancy is motion-class (`SENSOR_FLEET_CLASSES.md`): a still bather past the
  timeout is a real false-vacancy shape, which is what D2 is for.
- **Device area on live (coordinator, 2026-12-17, live HA 2026.12.2 REST templates):**
  `area_id('switch.shelly2pmg3_34cdb07765dc_switch_0')` = `master_bathroom`; its `device_id` =
  `16e5014ae73d0c60aa6cbe9bd5e26068` (a child-device record); `device_attr(..., 'area_id')` = `master_bathroom`;
  `area_entities('master_bathroom')` includes both switches. So entity area, else `dr.async_get(entity.device_id).area_id`,
  is sufficient; no parent / `via_device` walk. (`.venv-ha` is HA 2026.2, which has no child devices; tests use a
  normal device fixture.)

### 0.5 Measurement (done 2026-12-17 by the coordinator; replaces a D0 deliverable)

30 days of `ura_activity_log`, sleep-protected rooms with lights: 176 sleep-window vacancies followed by a re-entry.
Re-entry within 5 min 14 %, 10 min 22 %, 15 min 27 %, 20 min 34 %, 30 min 41 %. The curve is smooth; nothing
clusters just past 10 min. **Keep the 600 s default.**

---

## 1. Falsifiable invariants

**INV-SG (D1).** In a room with sleep protection on, automation enabled and `SLEEP_GATE_MAIN_LIGHTS_OFF_ENABLED`:
when a real vacancy edge reaches `handle_occupancy_change(False, …)` inside the room's sleep window below the bypass
threshold, every entity in `effective_exit_set(config)` gets a turn_off in that call if `exit_light_action ==
turn_off` (the night-light subset otherwise). No `CONF_LIGHTS_LEAVE_ON_WHEN_EMPTY` member gets one. No cover, fan,
auto switch or manual switch gets any command from that call.

**INV-QR (D2).** URA turns a main light ON during the sleep gate only if all hold: (a) URA turned that entity off at a
real sleep-gated vacancy edge of this room at time t; (b) a real vacant → occupied edge of the room arrives within
`SLEEP_GATE_QUICK_RETURN_WINDOW_S` of t; (c) the entity reads `off` and its `last_changed` ≤ t + its off transition +
`SLEEP_GATE_RESTORE_SLACK_S` (mandatory; no context shortcut, Review A M1); (d) `light_hold_allowed([e], "on")` keeps it. At most
one restore per record. Only a real vacancy edge writes the record; the exit-verify retry never does. Window 0 → no
gated-path main-light ON ever.

**INV-EV (D3).** `_delayed_exit_verify` reports `confirmed` only if no entity in `effective_exit_set` reads `on`; it
never counts an entity outside that set; it retries at most once per vacancy edge, and the retry sends light
commands only.

Break list for reviewers: leave-on member; `leave_on` exit action; room with no night lights; light already off at
vacancy; a person cycling the light in the window; attribute-only update after URA's off; late off report from a
cloud light; re-entry at window + 1 s; two vacancies in one window; verify retry between vacancy and re-entry; the
v3.16 source re-trigger while occupied; restart between vacancy and re-entry; daytime exit with an area switch on.

---

## 2. Producer and consumer checks

| Value | Producer (arithmetic, health) | Consumers |
|---|---|---|
| Room vacancy / occupancy edge | `coordinator._async_update_data`; real for the incident (operator in Master Bedroom). False vacancies exist for still bathers (§0.4) | `handle_occupancy_change` (trust: actuation); verify scheduler |
| Sleep gate | per-room clock + bypass count. **Finding F1:** `handle_occupancy_change` calls `should_execute_automation` twice per event (inside `_LOGGER.debug` arguments at `:1374`, evaluated even with debug off, and at `:1383`), so a motion-bearing gated event adds 2; with `CONF_SLEEP_BYPASS_MOTION` 3 the bypass passes on the 2nd such entry | gate branch (trust) |
| `effective_exit_set` | config | `_control_lights_exit`, night-light helper, reconciler vacant branch, D3 verify |
| Quick-return record (NEW) | D1 at a real vacancy edge: non-night members of the turn_off target reading `on` just before the call, + vacancy time t (monotonic and wall-clock for the `last_changed` compare) | D2 at a real occupied edge (trust); counters (display) |
| `_calculate_device_counts` | `_get_entities_in_area` (entity area only). **Unhealthy:** 87 of 89 configured main lights have no entity-level area (card), so counts read 0 | `_delayed_exit_verify` (trust; moves to the exit set); `sensor.<room>_lights_on` / `_fans_on` / `_switches_on` / `_covers_open` / covers position avg (`sensor.py:1159-1235`, display); `energy_snapshots` 5-min row (`coordinator.py:6633-6643` → `database.py:2902`), read only by `get_recent_data` → export button (`button.py:389`, display) |

**Fire check.** Verify retry: 0 "Exit automation may have failed" lines in Loki 12-10..12-17 (blind, not healthy).
Gated main-left-on: 6 instances in 10 days. Restore: rare by design, so counters, not a zero-fire wire; the
regression wire is D4.

**Forward trace.** Vacancy edge → D1 off + record → verify (exit set) → lights-only retry (record untouched) → still
on on ≥ 2 vacancies in a day → D4 page. Real re-entry edge within window → D2 restore.

---

## 3. Emission / decision-site enumeration (main lights in the sleep window)

| Site | Today | After |
|---|---|---|
| `automation.py:1383-1418` gated, vacant (from `coordinator.py:6382` edge) | night lights only, only if the room has night lights | D1: `_control_lights_exit` + record |
| same, occupied, real edge (`coordinator.py:6382`) | night lights ON | unchanged + D2 restore |
| same, occupied, v3.16 source re-trigger (`coordinator.py:~6452`, room already occupied) | night lights ON | night lights ON; **no restore, record untouched** (not an edge) |
| `coordinator._delayed_exit_verify` retry (`:6933`) | `handle_occupancy_change(False)`: full exit, gated branch, bypass reset, hold release | D3: lights-only call, gated/non-gated choice for lights; no record write, no bypass reset, no hold release, no covers/switches |
| `_control_lights_entry` sleep branch (`:1484-1497`) | reached only when bypass passes; turns non-night lights off under house Sleep | unchanged (README note: can turn restored mains off, pre-existing) |
| `_handle_exit` (non-gated) | full exit | unchanged; clears the record |
| `actuator_reconciler` availability edge | sleep branch only while sleep lighting is active AND the room has night lights (`:825-876`) | unchanged (R1) |
| HVAC zone vacancy sweep | per HVAC-coordinated room | not touched |
| `switch.py:6100/6127` Room lights switch | person write | unchanged; moves `last_changed`, so D2 skips it |
| Away leave-on sweep | house AWAY | unchanged |

---

## 4. Deliverables

### D1 — Gated vacancy runs the main-light exit path

`handle_occupancy_change` gains a keyword `edge: bool = True`; every existing caller is an edge except the v3.16
re-trigger, which passes `edge=False`. (The verify retry stops calling it, D3.)

In the gated branch, `not occupied`, switch on:
1. Before any await: if `edge` and `exit_light_action == turn_off`, record = (non-night members of
   `effective_exit_set` whose state reads `on`, t). Otherwise leave any record alone.
2. `await self._control_lights_exit(state_data)` in the existing try/except.
3. `reset_sleep_bypass()` as today.
Switch off → today's branch, byte-identical.

Covers, fans, auto/manual switches stay suppressed: only lights were approved; covers are a noisy motorised action
at night with their own switch; comfort and humidity fans have their own controllers; switches carry unknown loads
(heaters, pumps) and there is no evidence of a problem. Revival trigger: a sweep finds a gated-vacancy room with an
auto/manual switch left on > 60 min in the window.

**Acceptance**
- **Verify:** sleep-gated vacancy of a `turn_off` room with mains on → turn_off for every exit-set member, including
  a room with no night lights.
- **Verify:** leave-on member gets no call; a `leave_on` room turns off night lights only.
- **Verify:** no cover / fan / auto-switch / manual-switch call on the gated path.
- **Verify:** switch False → today's calls exactly (golden).
- **Test:** `test_sleep_gate_vacancy_turns_off_main_lights`, `test_sleep_gate_vacancy_no_night_lights_room`,
  `test_sleep_gate_vacancy_respects_leave_on_when_empty`, `test_sleep_gate_vacancy_leave_on_action_night_only`,
  `test_sleep_gate_vacancy_no_covers_fans_switches`, `test_sleep_gate_vacancy_kill_switch_byte_identical`. All drive
  `RoomAutomation.handle_occupancy_change(False, state_data)` inside the window.
- **Live:** the first Master Bathroom / Butler Pantry vacancy after 22:00: both Shelly switches `off` within 5 s
  (recorder) and Automation Health `last_exit_verify_result` = `confirmed`. Discriminator: old behaviour leaves them
  `on`; a D3-only fix turns them off later with `retried`.

### D2 — Quick-return restore

State: `_sg_restore = (entities, t_mono, t_wall) | None` on `RoomAutomation` (RAM). Written only by D1 at a real
vacancy edge. Read only by the gated occupied branch with `edge=True`.

On a gated `occupied` event with `edge=True`, after the night-light ON (unchanged):
1. If a record exists and `t_mono_now − t_mono ≤ SLEEP_GATE_QUICK_RETURN_WINDOW_S` (> 0): candidates = record
   entities whose state is `off` and (`state.last_changed ≤ t_wall + off
   transition + SLEEP_GATE_RESTORE_SLACK_S`), then `light_hold_allowed(candidates, "on")`.
2. Turn them on (light/switch split, plain `turn_on`).
3. Clear the record whether or not anything turned on.

Why `last_changed`, not context alone: HA keeps a service context on the entity only `CONTEXT_RECENT_TIME_SECONDS`
(5 s, `helpers/entity.py:82, 1235-1240`); an attribute-only update, a late off report from a cloud light, a 3 s fade
or `blocking=False` gives a fresh context and would silently drop the restore. `last_changed` does not move on
attribute-only writes, and a person's on → off cycle moves it past the bound. The slack covers late reports.

**Clears:** use at the first real gated entry; expiry (lazy at that entry); any non-gated `_handle_entry` /
`_handle_exit`; a new real gated vacancy overwrites it; reload. Never the verify retry, never the v3.16 re-trigger.
**Restart:** lost; the light stays off and the night light comes on (option B). Accepted.
**Manual holds:** ON holds are released before the gate (unchanged); a person's OFF cooldown set while occupied is
honoured by `light_hold_allowed`. A person's change while the room is vacant is not recorded by the listener
(`actuator_reconciler.py:528-529`), and is caught by the `last_changed` test.
**Reconciler:** acts only on availability edges, so no steady-state fight (R1).
**Paused room:** never reaches `handle_occupancy_change`; the record expires.
**BLE flapping:** cannot re-occupy a vacated room (§0.4); a phantom body sensor gets one restore at most, and the
next vacancy turns the light off again.
**Bypass:** a re-entry that passes bypass runs the normal entry path and clears the record.

**Acceptance**
- **Verify:** vacancy at t (mains on → off), real gated re-entry at t + 5 min → same mains on; night lights on.
- **Verify:** re-entry at t + window + 1 s → no main-light ON.
- **Verify:** light already off at vacancy → not turned on.
- **Verify:** a person's on → off after t (`last_changed` past the bound, non-URA context) → skipped; others restored.
- **Verify:** attribute-only update after URA's off (fresh non-URA context, `last_changed` unchanged) → still restored.
- **Verify:** second gated entry in the same window → no second restore.
- **Verify:** v3.16 re-trigger (`edge=False`) inside the window → no restore, record kept; the following real edge restores.
- **Verify:** window 0 → no main-light ON on any gated entry.
- **Test:** `test_quick_return_restores_only_ura_turned_off_mains`, `test_quick_return_window_expired`,
  `test_quick_return_skips_already_off_light`, `test_quick_return_skips_manual_cycle`,
  `test_quick_return_survives_attribute_only_update`, `test_quick_return_once_per_vacancy`,
  `test_quick_return_not_on_source_retrigger`, `test_quick_return_window_zero_disabled`,
  `test_quick_return_cleared_by_nongated_exit`, `test_quick_return_respects_off_cooldown_hold`,
  `test_exit_verify_retry_preserves_quick_return_record`. Each drives `handle_occupancy_change` (False then True) on
  a real `RoomAutomation`; the retry and re-trigger tests drive the coordinator paths that call it.
- **Live:** on a night with a gated vacancy and re-entry within 10 min, the recorder shows mains `off` then `on`, and
  `sleep_gate_restores_today` increments. If no such night occurs before close, the README says it is proven
  in-suite only.

### D3 — Exit verify sees what the room controls; lights-only retry

1. Count `on` entities in `effective_exit_set(config)`; unavailable/unknown are not `on`. The `not area_id →
   confirmed` return goes away.
2. Delay = `EXIT_VERIFY_DELAY_S` + the room's `CONF_LIGHT_TRANSITION_OFF`.
3. Retry once, lights only: a new `RoomAutomation.retry_exit_lights()` that calls `_control_lights_exit` if the
   room is outside the sleep gate or D1's switch is on, else `_sleep_gate_turn_off_night_lights`. It reads the gate
   with `is_sleep_mode_active()` plus the current bypass count without incrementing it. No record write, no bypass
   reset, no hold release, no covers / auto / manual switches.
4. Re-read once after the same delay; anything still `on` → result `still_on_after_retry` and D4 input.
5. `_get_entities_in_area(area_id, domain)` = entities from `er.async_entries_for_area(area_id)` plus, for each
   device in `dr.async_entries_for_area(area_id)`, `er.async_entries_for_device(...)` entries whose own `area_id`
   is None; filtered by domain; skipping `platform == DOMAIN`. Same precedence as HA (entity area wins), sufficient
   on live (§0.4).

**Why the verify does not use area:** area counting would see leave-on members, always-on plugs, URA's own switches
and other entries' lights in the area, and would retry on every exit there.

**Consumers of `_calculate_device_counts` after D3:**

| Consumer | Decision |
|---|---|
| `_delayed_exit_verify` | moves to the exit set |
| `sensor.<room>_lights_on` / `_fans_on` / `_switches_on` / `_covers_open` / position avg | keep, now correct (0 → real counts; README note) |
| `energy_snapshots` row | same values; series steps up at deploy (export-button reader only; README note) |

**Acceptance**
- **Verify:** a main light still `on` after delay → one retry, `retried`; `off` → `confirmed`.
- **Verify:** retry issues no cover / auto-switch / manual-switch call, does not reset the bypass count, does not
  touch the D2 record (daytime and sleep-window cases).
- **Verify:** leave-on member, always-on area switch, URA's own switch `on` → `confirmed`, no retry.
- **Verify:** device counts include a light whose area is only on its device, exclude a `universal_room_automation`
  platform switch, exclude an entity whose own area is another room.
- **Test:** `test_exit_verify_counts_exit_set_not_area`, `test_exit_verify_ignores_leave_on_and_area_switches`,
  `test_exit_verify_delay_includes_transition`, `test_exit_verify_retry_lights_only`,
  `test_exit_verify_retry_under_sleep_gate`, `test_exit_verify_retry_preserves_quick_return_record`,
  `test_device_counts_device_area_fallback`, `test_device_counts_skips_ura_platform`. Verify tests drive the
  coordinator vacancy edge (`coordinator.py:6416`). `test_paused_room_gates.py` stays green.
- **Live:** `sensor.master_bathroom_lights_on` reads the real count; `last_exit_verify_result` = `confirmed` after
  normal exits; any `Exit automation may have failed` line in the first 24 h checked against the recorder.

### D4 — Counters and the regression trip-wire

- Automation Health attributes (unrecorded): `sleep_gate_main_off_today`, `sleep_gate_restores_today`,
  `exit_still_on_after_retry_today` (local-midnight reset).
- Page: `fire_stuck_signal` HIGH, kind `exit_lights_still_on`, key `(entry_id,)`, when the same room ends
  `still_on_after_retry` on ≥ `EXIT_STILL_ON_PAGE_MIN_PER_DAY` (2) vacancies in one local day, counting only
  entities whose `on` state was not set after the vacancy by a non-URA context (a person turned it on). Once per
  room per day. HIGH (fix-up, both reviews M2): a light left on all night is exactly the operator's complaint, and
  MEDIUM reaches no channel under the live NM config (`_stuck_signal_nm.py:186-190`).

**Acceptance**
- **Test:** `test_still_on_after_retry_pages_on_second_in_day`, `test_still_on_after_retry_ignores_person_turned_on`,
  `test_counters_increment_on_gated_off_and_restore`.
- **Live:** attributes present on the Master Bathroom Automation Health sensor; no page unless a light really stayed on.

### D5 — Bypass double count (F1), per the operator's answer to Q2

Evaluate `should_execute_automation` once per `handle_occupancy_change` call and log the local. If the operator
chooses "keep today's feel", the builder also lowers each affected room's `sleep_bypass_motion_count` option to 2
(options edit, not code). **Test:** `test_bypass_counts_one_per_event`.

---

## 5. Tier and reviews

**Tier 2.** No DB schema, no shared primitive, no cost/safety coupling. Two framing-disjoint code reviews + live
validation; plan reviewed once (§11).

- **Review A, correctness and edge cases:** INV-SG / INV-QR / INV-EV against the §1 break list; exit-action variants;
  record contents; the `last_changed` bound and slack; window boundaries; device-count precedence; F1.
- **Review B, lifecycle, timers, races:** capture-before-await in D1; edge flag at every caller; verify delay vs
  transition and the lights-only retry (record untouched); vacancy → re-entry → vacancy inside one window; overlapping
  verify tasks on rapid edges; reload/unload (record dropped, verify task cancelled as today); restart; reconciler
  availability edge after a restore; paused room.

---

## 6. Knobs

| Knob | Rung | Default | Why | Kill-switch semantics |
|---|---|---|---|---|
| `SLEEP_GATE_MAIN_LIGHTS_OFF_ENABLED` | 1 | True | operator-ruled behaviour; change needs review | False = today's night-light-only gated vacancy |
| `SLEEP_GATE_QUICK_RETURN_WINDOW_S` | 1 | 600 (§0.5) | no evidence rooms differ; promotion path = the Advanced-only per-room lighting override pattern (`CONF_LIGHT_MANUAL_ON_HOLD_S`, `automation.py:819-838`) | 0 = no restore |
| `SLEEP_GATE_RESTORE_SLACK_S` | 1 | 30 | covers late off reports from cloud lights; protocol timing | none |
| `EXIT_VERIFY_DELAY_S` | 1 | 3 (today's literal) | protocol timing | none |
| `EXIT_STILL_ON_PAGE_MIN_PER_DAY` | 1 | 2 | page noise bound | 0 = never page |

No config-flow field, no new entity.

---

## 7. Non-goals

- N1: covers, fans, auto/manual switches on gated vacancy (D1).
- N2: restoring brightness / colour.
- N3: persisting the record across restart.
- N4: changing the bypass rule (beyond F1) or the entry-side sleep branch.
- N5: HVAC zone vacancy sweep; the reconciler's availability-edge model.
- N6: Bermuda noise in the master suite.
- N7: deleting `_sleep_gate_turn_off_night_lights` before live validation.

## 8. Residuals accepted (README notes)

- R1: a restored main light that flaps unavailable → available while the room is occupied, sleep lighting is
  active and the room has night lights is turned off by the reconciler (`sleep_non_night_off`,
  `actuator_reconciler.py:825-876`).
- R2: a still person who does not return within the window gets the night light, not their mains.
- R3: no restore after a restart between vacancy and re-entry.
- R4: a later entry that passes bypass under house Sleep turns restored mains off (`automation.py:1484-1497`,
  pre-existing).
- R5: a gated vacancy can now turn off mains an alert turned on (same as a daytime exit).

## 9. Open question for the operator

- **Q2:** fix the bypass double count (bypass after 3 motion entries, as configured), or fix it and set the affected
  rooms' `sleep_bypass_motion_count` to 2 to keep today's feel? D5 follows the answer.

## 10. Plan completion tracking

Filled at ship: D1-D5 done / deferred with reason.

## 11. Review changes (plan review 1, verdict REVISE, 2026-12-17)

- HIGH-1: the record is written only at a real vacancy edge; the verify retry no longer passes through D1.
- MED-2: restore keys on `state == off` + `last_changed` bound; context is a shortcut only.
- MED-3: the verify retry is lights-only (no covers / switches / bypass reset / hold release).
- MED-4: D4 page is MEDIUM (raised to HIGH in the code-review fix-up, see D4), needs ≥ 2 still-on vacancies in a day, ignores person-turned-on entities.
- MED-5: device-area sufficiency on live HA 2026.12.2 cited (§0.4); no parent walk.
- MED-6: the v3.16 source re-trigger is listed and excluded from restore via an `edge` flag.
- LOWs: R1 wording, R4/R5 notes, indexed registry helpers. D0 replaced by the coordinator's measurement (§0.5).
  Q2 framed for the builder (D5).
