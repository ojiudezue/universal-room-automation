# PLANNING — Night-light quiet hours (per room)

Card: **NIGHT-LIGHT-QUIET-HOURS-1** · Tier 2 (see §8) · operator approved build 2026-12-19
Adjacent: SLEEP-GATE-LEAVES-MAIN-LIGHTS-ON-1 (v5.108.60, `PLANNING_sleep_gate_vacancy_main_lights.md`)

Operator, verbatim: *"The Kitchen hallway garage - can we configure the night light to not turn on from
1am to waking. Just in case a sleepy person needs to use that bathroom? ... Or suggest changes to URA to
do it natively"*. Picked **"Keep it OFF"** (not dimmer).

Goal: one per-room setting, "night lights quiet from HH:MM until the house wakes". Inside the window
URA never turns that room's night lights ON from any automatic path. Kitchen Hallway Garage gets 01:00
after ship (night light `light.dimmer_tapo_wifi_matter_garagekitchenhallway`, sleep protection off; today
it lights at 15 % / 2000 K whenever house_state is `sleep`, last seen 12-18 03:20).

---

## 0. Institutional context verified

### Config-first
No existing setting does this (verified):
- `const.py:1159-1171` — `CONF_NIGHT_LIGHTS`, `CONF_NIGHT_LIGHTS_BY_DAY`, plus `CONF_NIGHT_LIGHT_*`
  brightness/colour. No time window. `grep -n quiet const.py` hits only NM/scene comments
  (1216-1225 says scenes deliberately have no quiet-window), Alexa DND, fan noise buckets.
- `CONF_SLEEP_START_HOUR / CONF_SLEEP_END_HOUR` exist but only read when
  `CONF_SLEEP_PROTECTION_ENABLED` (`automation.py:1310-1326`), and that gate *turns night lights ON*
  (`automation.py:1424-1432`), it does not quiet them. Turning sleep protection on would make this room
  worse, not better.
- Removing the bulb from `CONF_NIGHT_LIGHTS` makes it a main light (or nothing) — loses it all evening.
- Room rules (`rule_compiler.py adapt_rules`) only append actions after URA's own → on-then-off flash.
  Rejected (operator).
Verdict: code is needed.

### Prior-art scan — REUSE / BUILD per piece
| Piece | Verdict | Evidence |
|---|---|---|
| Choke point for every automatic ON | **REUSE** `RoomAutomation.light_hold_allowed(entities, "on")` | `automation.py:814-832`. Called by `_turn_on_night_lights` (`:2196`), `_turn_on_regular_lights` (`:2104`), quick-return restore (`:1558`), on-entry picker path (`:1807-1808`), and the **reconciler** for every light ON it asserts (`actuator_reconciler.py:686-692`). |
| House-state read | **REUSE** `RoomAutomation._read_current_house_state()` | `automation.py:4516-4532` (CoordinatorManager `house_state`, "" on failure). |
| House-state enum / wake transitions | **REUSE** `HouseState`, `VALID_TRANSITIONS` | `domain_coordinators/house_state.py:56-120`: SLEEP→{WAKING, AWAY}; WAKING→{HOME_DAY, AWAY}; HOME_DAY cannot return to SLEEP without passing HOME_EVENING/HOME_NIGHT. |
| Stuck-in-sleep safety valve | **REUSE (rely on)** wake backstop | `presence.py:202-208, 8574-8600`: forces WAKING at `sleep_end_hour + 3` (clamped) when census > 0. |
| Pure predicate home | **REUSE module** `lighting/resolver.py` (already shared by canonical + reconciler: `night_light_turn_on_params` `:177`) | BUILD one pure function there (below). |
| Options-flow step | **REUSE** `async_step_options_lighting_behaviour` | `config_flow.py:13974+` (holds the night-light picker `:14000, :14097`) + its `_flatten_sections` / clear-on-absent rule (`config_flow.py:84-92`, `:13985`). |
| Time field + enable toggle | **REUSE pattern** EVSE onset: `TimeSelector` + separate enable boolean | `config_flow.py:5746-5750, 7017-7023`. The comment there records that HA's TimeSelector rejects blank input, so "blank = off" was unreachable and a dedicated toggle replaced it. Whether blank is rejected with no `default=` was not verified against HA frontend source; the plan does not depend on it (D2 uses the toggle). |
| Scene hold check | **REUSE** `_activate_scene_checked` | `automation.py:2028-2048`: runs `light_hold_allowed(entry_set, "on")`; any removed member ⇒ `ARRIVAL_SCENE_RESULT_HOLD` ⇒ per-light fallback. |
| `CONF_NIGHT_LIGHT_QUIET_ENABLED`, `CONF_NIGHT_LIGHT_QUIET_START` | **NEW** | no `quiet`/`night_light_*time*` key after grep of `const.py`, `config_flow.py`, entity platforms, `domain_coordinators/*`. |
| `NIGHT_LIGHT_QUIET_MAX_HOURS` | **NEW** module constant | no equivalent. |
| Diagnostic counter / attribute | **NEW** (small) | precedent: `_sg_restores_today` counters (`automation.py:1492-1575`). |

### Docs / plans / memory consulted
- `PLANNING_sleep_gate_vacancy_main_lights.md` + `README_v5.108.60.md` (adjacent; sleep-gate ON path at `automation.py:1424-1440`).
- `PLANNING_night_light_action_selector.md`, `PLANNING_night_light_off_path.md`, `PLANNING_night_lights_house_sleep_all_rooms.md` (headers: source of the house-Sleep ⇒ sleep-slot rule at `automation.py:1731-1738` and reconciler `:900-907`).
- `docs/Coordinator/PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md`: **read in part only** (house-state / wake sections and corrections grep); this cycle only *reads* house_state, it changes no presence producer. Builder must read it fully per CLAUDE.md 5c before touching anything presence-side (nothing is planned there).
- Memory: feedback_label_style_guide, feedback_parsimonious_room_config, feedback_dead_sensor_is_faulty_equipment (not relevant), feedback_registry_not_name_guessing (predicate keys on config membership, not entity names).

---

## 1. Falsifiable invariant

**INV-NLQ:** For a room with `CONF_NIGHT_LIGHT_QUIET_ENABLED = True` and start `T`, while `quiet_active(now)` is true,
no URA automatic path (canonical entry, sleep gate, reconciler, regular/picker entry, quick-return
restore, slot scenes) issues a `turn_on` whose target includes an entity in that room's
`CONF_NIGHT_LIGHTS`. With the toggle off or absent, every path is byte-identical to today.

Exempt by design (explicit human or safety intent — §6): the "Room lights" switch (`switch.py:6047-6090`),
AI/room rules (`coordinator.py:1759-1800`), alert lights (`automation.py:5065-5190`).

Companion invariant **INV-NLQ-OFF:** quiet never blocks a `turn_off` (vacancy OFF of a night light still
happens during quiet), and never suppresses a slot scene for the main lights.

Break it with: a path that turns a night light on without calling `light_hold_allowed` (see §3).

---

## 2. "Until the house wakes" — exact definition

Stateless predicate (no latch, so restart-safe by construction):

```
quiet_active(now, house_state) =
    enabled AND T is set
    AND clock_in_window(now.local_time, start=T, end=T + NIGHT_LIGHT_QUIET_MAX_HOURS)   # wraps midnight
    AND house_state not in {"waking", "home_day"}
```

Why these two states: per `VALID_TRANSITIONS`, the only way out of SLEEP toward morning is
SLEEP→WAKING→HOME_DAY. Once the house says WAKING or HOME_DAY it is morning by the state machine's
own account. `away`/`vacation` are left quiet (no one home; harmless). `""` (read failure) counts as
quiet — failure lands on the operator's chosen behaviour (off), and the clock end still bounds it.
This is deliberately the opposite of `_house_state_is_sleep` (`automation.py:1295-1308`), which treats a
failed read as not-sleep. That helper chooses which brightness to turn ON at (fail toward normal); this
predicate decides whether to suppress (fail toward the operator's quiet choice, bounded by the cap).

Failure modes:
| Case | Result |
|---|---|
| House never enters sleep (stays `home_night`) | quiet from T until the clock end (T+max). |
| House enters sleep after T | quiet from T already (not keyed on sleep entry). |
| House wakes before T (glitch: `home_day` at 01:00) | not quiet while `home_day`; if it later goes back through evening/night, quiet resumes. Correct by state, no latch to go stale. |
| Restart inside the window | predicate recomputes from clock + live house_state; nothing persisted. Boot window where house_state reads "" → quiet (fail-quiet). |
| Stuck in sleep all morning | presence wake backstop (`sleep_end_hour+3`) forces WAKING; and the clock end caps it regardless. |
| DST | window compared on local wall-clock time-of-day (`dt_util.now()`); on change nights the real duration is ±1 h. Accepted. Spring-forward when T is in the skipped hour (02:xx): window still works because comparison is `>= T` on wall time after the jump. Test both transitions. |

Fallback end knob: **`NIGHT_LIGHT_QUIET_MAX_HOURS = 10`** (module constant, `const.py`). With T=01:00 the
window cannot extend past 11:00. Rung 1 (module const) because it is a safety bound against a stuck
quiet, not a preference; the operator-facing intent is "until wake". Must be 1..23 (enforced by a
module-level assert in tests).

---

## 3. Site enumeration (Bug Class #53)

`grep -n "SERVICE_TURN_ON\|\"turn_on\"" automation.py` + `grep -rn "CONF_NIGHT_LIGHTS\b"` across the package.

| # | Site | Can light a night light? | Through `light_hold_allowed`? | Action |
|---|---|---|---|---|
| 1 | Sleep gate occupied → `_turn_on_night_lights("sleep")` `automation.py:1432` | yes | yes (`:2196`) | covered by choke |
| 2 | Entry, sleep-lighting branch `:1691` | yes | yes | covered |
| 3 | Entry, night-light-only (dusk/by-day/house sleep) `:1738` | yes (**the 03:20 path for this room**) | yes | covered |
| 4 | Entry, on-entry picker `:1833` | yes | yes | covered |
| 5 | Entry, default path `:1846` | yes | yes | covered |
| 6 | Entry main lights `:1823`, `_turn_on_regular_lights :2135` | no — night members stripped (`:1772-1779`, `:2097`) | yes | covered twice |
| 7 | Sleep-gate quick-return restore `:1564` | no — capture excludes night set (`:1509-1514`) | yes (`:1558`) | covered |
| 8 | Reconciler `_resolve_light` sleep branch `actuator_reconciler.py:848-871` and entry branch `:890-938` | yes | yes (`:686-692`, applies to every light ON) | covered; add distinct skip reason (D1) |
| 9 | Sleep slot scene `automation.py:1686` (entry_set = night_lights) | yes | yes, via `_activate_scene_checked` (`:2036-2048`): every member filtered ⇒ HOLD ⇒ per-light path (filtered to nothing) | covered by choke, no extra code |
| 10 | Day/evening slot scene `:1789` (entry_set includes night lights when dark) | yes | yes, but too broadly: one filtered night light makes the WHOLE scene fall back (mains lose their scene, a music welcome scene is logged `scene_skipped_hold`). Repro: T=01:00, `home_night`, dark, evening scene + night light ⇒ scene never fires until wake | **D1b: strip quiet night lights from entry_set before the scene hold check**; the scene then fires for the mains. Residual: if the night light is itself a member of the scene's content, the scene still lights it (scene content is operator-authored); Live check the room's scene |
| 11 | `_control_auto_switches` `:2379-2410` (`homeassistant.turn_on`) | only if the night light is also an auto-device (misconfig) | no | non-goal; Live check room config |
| 12 | Room lights switch `switch.py:6047-6090` | yes | no | exempt (human command) |
| 13 | AI rules `coordinator.py:1759-1800` | yes | oracle only | exempt (operator-authored) |
| 14 | Alert lights `:5065-5190` | if listed as alert light | no | exempt (safety) |
| 15 | HVAC zone sweep `hvac.py:7029` | OFF only | — | n/a |
| 16 | Warning flash `:4870-4945` | night lights excluded (`_night_only`) | — | n/a |

**Choke point: `RoomAutomation.light_hold_allowed(entities, "on")`.** It is already the gate for every
automatic ON of a room light (canonical + reconciler). One guard there plus the scene entry_set filter (D1b, site 10)
covers INV-NLQ. Note the existing early return at `:822-823` (`oracle is None`) — the quiet filter must
run **before** it, otherwise a missing oracle bypasses quiet.

---

## 4. Producer / Consumer

**Producer** `quiet_active`: inputs = config T (options), wall clock, house_state from CoordinatorManager.
House_state health: SLEEP fires nightly (12-18 03:20 night-light event was house-Sleep driven); WAKING
fire rate — builder/prober runs a one-shot recorder query of `sensor`/house_state transitions to
`waking` over the last 14 days before build (count per night; expect ~1/night). If WAKING never fires
(house goes SLEEP→AWAY or the backstop is what wakes it), the clock end does the work; record the
finding. This is the only empirical dependency and it is cheap.

**Consumers:** `light_hold_allowed` (trust decision: suppress ON) and the sleep-scene skip (trust
decision). Display: one attribute on the room's existing automation/diagnostic sensor (D3).

**Fire check / trip-wire:** counter `night_light_quiet_suppressed_today` exposed as an attribute. Zero
fire is expected on rooms without T, so no NM anomaly; a Live check covers this room instead.

---

## 5. Deliverables

### D1: Quiet filter in the choke point
- `lighting/resolver.py`: pure `night_light_quiet_active(cfg, now_local, house_state) -> bool` (§2).
- `automation.py`: `night_light_quiet_active()` method (reads `dt_util.now()`, `_read_current_house_state()`);
  in `light_hold_allowed`, when `direction == "on"` and quiet is active, drop members of
  `CONF_NIGHT_LIGHTS` first (before the oracle early return), bump the counter, log INFO once per entry
  event.
- Ordering: the filtered list is reassigned to `entities` BEFORE the oracle early return (`:822-823`) and
  before the `try`, so the `except` path (`:830-831`, `return entities`) also returns the filtered list.
- Counter: `_nlq_suppressed_today` (rolls daily with `_sg_roll_counters`) is bumped once per call to
  `light_hold_allowed` that actually removed ≥1 night light, i.e. one per suppressed dispatch attempt
  (canonical call, reconciler entity, scene check). It counts suppressed dispatches, not people; the
  INFO log is rate-limited to once per room per quiet window.
- `actuator_reconciler.py:686-692`: before the hold check, only when `desired.service == "turn_on"`, if the
  entity is a night light and quiet is active, `_record_skip(entity_id, "night_light_quiet")` and return (distinct reason so diagnostics do not
  call it a manual hold). Quiet never asserts OFF: a night light already on stays under the normal
  vacancy-off rule.

### D1b: Scene entry_set filter
In `_maybe_activate_slot_scene` (`automation.py:1944`), before it calls `_activate_scene_checked`, remove
quiet-suppressed night lights from `entry_set` (`entry_set = [e for e in entry_set if not quiet or e not in
night_set]`). If the filtered set is empty (sleep scene, night-lights-only), skip the scene and return
"not applied" so the caller takes the per-light path. Otherwise the scene fires for the mains. No change
to the sleep branch at `:1686`.

#### Acceptance criteria (D1 + D1b)
- **Verify:** T=01:00, house `sleep`, 03:20, room occupied → no `light.turn_on` service call contains the
  night light from sites 1-5, 8, 9. **Discriminates** from "no motion" because the same test at 00:30
  (outside window) DOES produce the call.
- **Verify:** house `waking` at 05:30 inside clock window → night light turns on as today.
- **Verify:** T unset → service-call sequence byte-identical to baseline for every branch.
- **Verify:** oracle `None` + quiet active → still suppressed (guards the early-return ordering).
- **Test:** `test_nlq_sleep_gate_suppressed`, `test_nlq_entry_sleep_branch_suppressed`,
  `test_nlq_entry_nl_only_house_sleep_suppressed`, `test_nlq_picker_and_default_paths_suppressed`,
  `test_nlq_reconciler_skip_reason`, `test_nlq_reconciler_vacancy_off_still_asserted` (night light on, room
  vacant, quiet active ⇒ reconciler asserts OFF), `test_nlq_sleep_scene_falls_back`,
  `test_nlq_evening_scene_still_fires_for_mains` (T=01:00, home_night, dark, evening scene + night light ⇒
  `scene.turn_on` called, result not `scene_skipped_hold`), `test_nlq_oracle_raises_still_filters`,
  `test_nlq_counter_one_per_suppressed_dispatch`, `test_nlq_unset_byte_identical`,
  `test_nlq_waking_releases`, `test_nlq_home_day_not_quiet`, `test_nlq_clock_end_cap`,
  `test_nlq_house_state_read_failure_is_quiet`, `test_nlq_oracle_none_still_filters`,
  `test_nlq_dst_spring_forward`, `test_nlq_dst_fall_back`, `test_nlq_window_wraps_midnight`.
- **Mutation:** removing the filter from `light_hold_allowed` must fail ≥ the canonical tests; removing the
  reconciler guard must fail `test_nlq_reconciler_skip_reason` (falls to hold check, wrong reason/ON).
- **Live:** next night after config, between 01:00 and wake, the Kitchen Hallway Garage night light stays
  `off` through at least one occupied event (recorder: room occupancy `on` with light state unchanged);
  room attribute `night_light_quiet_suppressed_today ≥ 1`; after house WAKING, an occupied entry lights it.

### D2: Per-room knob (toggle + time)
Blank-as-off is not relied on: the EVSE onset precedent (`config_flow.py:5746-5750`) found HA's TimeSelector
rejects blank, and I could not verify the no-default case against HA frontend source. So, following that
precedent, two fields in `async_step_options_lighting_behaviour`, placed next to `CONF_NIGHT_LIGHTS_BY_DAY`
(top level, not the advanced section):
- `CONF_NIGHT_LIGHT_QUIET_ENABLED = "night_light_quiet_enabled"`, `BooleanSelector`, default `False`
  (`DEFAULT_NIGHT_LIGHT_QUIET_ENABLED`). This is the kill switch.
- `CONF_NIGHT_LIGHT_QUIET_START = "night_light_quiet_start"`, `TimeSelector`, default stored value else
  `DEFAULT_NIGHT_LIGHT_QUIET_START = "01:00:00"`. Ignored while the toggle is off.
- Because neither field is ever blank, no `clearable` entry is needed (the list at `config_flow.py:14039-14054`
  is untouched); turning the toggle off is the clear. Unparseable stored time ⇒ predicate returns False
  (fail-open to today) and logs once.
- Labels (style guide): **"Quiet night lights"** — *"Keep night lights off late at night until the house
  wakes."* · **"Quiet from"** — *"Night lights stay off from this time until the house wakes."*
- No RestoreEntity: it is config-entry data, not an entity. Options save is a parent-entry reload of the
  room only (normal path).
#### Acceptance criteria
- **Test:** `test_options_nlq_round_trip_set`, `test_options_nlq_toggle_off_disables` (previously stored
  enabled=True + 01:00, save with toggle off ⇒ predicate False, behaviour byte-identical),
  `test_options_nlq_bad_time_fails_open`,
  `test_options_nlq_hidden_without_night_lights`, translations present (`strings.json` + `translations/en.json`).
- **Live:** options form for Kitchen Hallway Garage shows the field; saving on + 01:00 stores `night_light_quiet_enabled: true` and `"01:00:00"` in
  `.storage/core.config_entries`.

### D3: Visibility
Attribute `night_light_quiet` (`active` / `inactive` / `off`) and `night_light_quiet_suppressed_today` on
the room's existing automation diagnostic surface (builder picks the entity that already exposes
`_sg_restores_today`; cite it).
- **Live:** attribute reads `active` at 01:05 with house in sleep/home_night.

---

## 6. Knobs
| Number | Knob | Rung | Why |
|---|---|---|---|
| enable | `CONF_NIGHT_LIGHT_QUIET_ENABLED` (default False) | 2 options flow, per room | kill switch per room |
| quiet start | `CONF_NIGHT_LIGHT_QUIET_START` (default 01:00) | 2 options flow, per room | per-room policy, set once |
| max window | `NIGHT_LIGHT_QUIET_MAX_HOURS = 10` | 1 module const | safety cap against a stuck quiet; changing it should need review |
| wake states | `NIGHT_LIGHT_QUIET_WAKE_STATES = ("waking", "home_day")` | 1 module const | semantic, not tunable |

## 7. Non-goals
- **Main lights at night keep working normally** (goal-adjacent decision): the operator's ask is about a
  dim-light-in-the-way problem for one bulb; a sleepy person who wants light can still get mains by the
  room's normal rules or the switch. Quieting mains is a different feature.
- No active OFF at T: a night light already on (occupied room) is not yanked off; vacancy-off handles it.
- No end time field (wake + cap instead). No dimmer variant (operator chose off).
- Not filtering the Room lights switch, AI rules, alert lights (explicit human/safety intent).
- Not inspecting scene contents for day/evening slot scenes (site 10); operator-authored. Recorded residual.
- No presence / house-state producer change.

## 8. Tier
**Tier 2** (2 framing-disjoint reviews + live validation; one adversarial plan review before build).
Reason: the change lands in `light_hold_allowed`, a shared gate read by canonical + reconciler, but it
only ever removes ON targets, is a no-op when the field is absent, and makes no write across coordinators.
Not Tier 3: no cost/safety value, no state machine threaded. With the toggle off it changes nothing. Review framings: A = correctness/edge cases
(window wrap, DST, house-state read failure, ordering vs oracle early return); B = site completeness +
reconciler/canonical agreement + no-flap.

## 9. For the operator
- **When quiet actually ends here:** the live `house_state_log` over 15 nights shows sleep→waking at
  06:00 local every morning, then waking→home_day 60 s later. That is clock-driven, not motion-driven, so
  for Kitchen Hallway Garage quiet will effectively run 01:00 → 06:00. The 10-hour cap (11:00) is only a backstop.
- **PENDING OPERATOR:** if someone turns the night light on by hand during quiet, it stays on (URA won't
  fight it; vacancy turns it off). Recommended default.
- **PENDING OPERATOR:** a night light already on at 01:00 (room occupied) is not turned off at 01:00;
  vacancy turns it off. Recommended default.

## 10. Review record
Plan review 2026-12-19: **REVISE**, no CRITICAL/HIGH. All findings folded in above.
| ID | Finding | Resolution |
|---|---|---|
| MED-1 | Scenes already gated by `_activate_scene_checked`; sleep-scene skip redundant; evening scene fully skipped during quiet | dropped the sleep-scene skip; D1b now filters night lights from entry_set before the scene check; §3 rows 9-10 corrected; scene tests added |
| MED-2 | clear-on-absent is an explicit `clearable` list; blank TimeSelector unverified | switched to enable toggle + time (EVSE precedent); no clearable entry needed; toggle-off test |
| MED-3 | reconciler guard would block vacancy OFF | guard limited to `turn_on`; INV-NLQ-OFF + vacancy-off test |
| LOW-1 | counter semantics | one per suppressed dispatch; bump site named |
| LOW-2 | except path must return filtered list | reassign before oracle/try; oracle-raises test |
| LOW-3 | wake is clock-driven at 06:00 | stated in §9 |
| LOW-4 | "" = quiet differs from `_house_state_is_sleep` | stated as deliberate in §2 |
