# PLANNING: Garage arc completion (GARAGE-ARRIVE-DEPART-AUTO-1, completion cycle)

**Card:** GARAGE-ARRIVE-DEPART-AUTO-1 (thread security). GARAGE-CLOSE-BY-TIME-1 is folded in (card `dedupe_2026_12_20`).
**Status:** plan rev 1, 2026-12-20. Not reviewed, not built.
**Base:** develop @ ef88fa232 (v5.109.0 shipped and live at both houses).
**Arc map:** `docs/planning/ARC_SEQUENCE_2026_12_20.md` §B (B1-B5). Shipped design of record:
`docs/planning/PLANNING_garage_arrive_depart.md` rev 2 + amendments (INV-G1..G6, seam-v2). This plan extends it; it does
not restate it.

**Charter (operator verbatim, 2026-12-20).** "I want it done without sharding and done well." "Ideally the collection of
evidence point should not need this [BLE 'wait a second'] or the magic evaporates. The design should press to not need
this except as a last resort. We know this is not fast and depends on ble beacon density and signal strength." "If it's in
the garage then it didn't need opening?" Driveway camera: "Optional. Most will not have it and analysis time would need to
be extraordinarily fast." Omonele (Wigton): the garage shut by a set time daily. Wigton has no opener controller yet
(ratgdo32 disco planned, operator hardware).

---

## 0. Shape (one cycle, no shards)

| # | Deliverable | Kind |
|---|---|---|
| B0 | Read-only probe: replay the shipped producer over the recorder, read the live entity shapes this plan depends on. Go/no-go for B1c and B2b. | probe, no code |
| B1 | Vehicle evidence split: **exterior** vehicle (approach cameras) is the only camera evidence the open decision sees; **garage** vehicle (room cameras, opener laser) is used only for close safety and entry labels. | code |
| B2 | Early open with no Bluetooth wait: iCloud3 into the phone GPS group, per-person door binding (one door per arrival), per-person in-car evidence that the UI can express (iOS Shortcut boolean, Android car Bluetooth), the producer scores every resident so training can start, a lead-time metric. | code + config |
| B3 | Shut-by-time daily close per house through `request_close(D, "schedule")`, alert if it cannot close. | code |
| B4 | Wigton enablement runbook for when the ratgdo32 disco is fitted. | config only |

The answer to "does anything wait for Bluetooth" is in §3 with numbers. Short version: no code path requires Bluetooth, but
three things hold the open back today, and only one of them (phone fix cadence) is physical.

---

## 1. Institutional context verified

### 1.1 Reads (and what changed the plan)
- **Card** GARAGE-ARRIVE-DEPART-AUTO-1, read in full via `yaml.safe_load` (problem_solution, all refinement beats,
  `signals_2026_12_20`, `hardware_ratgdo32_disco_2026_12_20`, `review_round_2026_12_20`, `drift_2026_12_20`,
  `dedupe_2026_12_20`, `followup_vehicle_source_2026_12_20`).
- **`ARC_SEQUENCE_2026_12_20.md`** (all; §B is this plan).
- **`PLANNING_garage_arrive_depart.md`** rev 2, full: INV-G1..G6 (§3), §8 non-goals (shut-by-time = `request_close(D,
  "schedule")`), D5 phone setup, seam-v2 (§9), operator amendment, Amendment 2, known limits.
- **`README_v5.109.0.md`** full, incl. the validated table (training registered at Madrone with zero counts; Wigton has no
  garage, `decisions: {}`; allowlist empty at both houses, so no URA open can fire today).
- **`AUDIT_garage_d0_t0_probe_2026_12_20.md`** full and **`AUDIT_arrival_to_garage_open_gap.md`** full. Numbers used in §3.
- **`PLANNING_decision_training_mode.md`**: §0-§2 and the seam/C7/C8 text only, for the interface this plan depends on
  (§6). No training changes are planned here.
- **`IDENTITY_FUSION_CAMERAS_MANUAL.md`**: §1 platform roles (grep-led), §4 linker/seam file block (lines 768-800), door
  groups (lines 640-660), §5.5 consumer map and classes (read in full). Fact model below.
- **`PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md`**: header per-ship paragraphs, §0, §1 (pipeline + signal table rows for
  `person.*` / `SIGNAL_PERSON_ARRIVING` / arrival sources), §3 opening (BLE producers, arrival timing), §10 corrections
  ledger (all 44 items) and §11 checklist read in full; §2, §4-§9 bodies NOT read line by line (this plan touches no room
  occupancy, debounce, fan or house-state logic; it reads `person.*` and tracker attributes only). Items not re-asserted:
  #23 (iPad stale GPS), #33 (blip gate), #35 (ARRIVING does not release), #43 (no new BLE listener for speed).
- **`SENSOR_FLEET_CLASSES.md`** full. Relevant: the ratgdo / GDO blaQ opener motion is motion-class; a ZV mmWave cannot
  hold a still person (Garage A's chattering ZV, card `sensor_chatter_audit_2026_12_20`).
- **Research:** `docs/planning/research/REPORT_companion_app_sensors.md` (zone geofences, High Accuracy Mode, Bluetooth
  connection sensor shape, iOS update model) and `REPORT_icloud3_for_garage_fusion.md` (via the card's verified summary).

### 1.2 Code surveyed (end to end unless noted)
`arrival_approach.py` (all 556 lines); `domain_coordinators/security_garage_auto.py` (`_DoorInputs`, `door_inputs`,
`close_blockers`, `request_close`, `_issue_garage_command`, `async_tick`, `_maybe_ask_close`, all of `AutoOpenController`);
`domain_coordinators/decision_calibration.py` (`derive_garage_open_prior`, `naive_bayes_score`, `evaluate`, `_derive_table`,
`result`); `const.py:4470-4700` (every garage / auto-open / training constant and the seed prior); `config_flow.py:8895-8960`
(security garage fields); `time.py` (the time-entity pattern); `notification_manager.py:4285-4302` (Close action route);
`perimeter_alert.py:540-600, 5365-5470` (camera role lists, door groups); `domain_coordinators/security.py:860-890`
(`_drain_garage_closes`).

### 1.3 Contradictions found (code wins; each is fixed in this cycle or named)
1. **Both doors open for one arrival.** Plan §7 says `CONF_SECURITY_AUTO_OPEN_PERSONS` is "allowlist + per-person door
   binding". Code binds every allowlisted person to every door (`const.py` comment at `CONF_SECURITY_AUTO_OPEN_PERSONS`;
   `arrival_approach.update` loops `self.doors()`, `arrival_approach.py:510`; `AutoOpenController.async_consider` keys the
   once-per-episode guard per door, `security_garage_auto.py:1591`; `_last_open_at` is per door, `:1499`). Repro (legal
   config, Madrone): two doors, one allowlisted person, graduated, `in_car` on, phone `near`: `signals()` differs per door
   only by the camera leg, so both scores pass and both doors open. Inert today only because the allowlist is empty. **B2c
   fixes it.**
2. **iCloud3 skip rested on a refuted premise.** Plan Q4 B ("skip; not installed") was picked; D0 §0.3(a) found iCloud3
   installed and live (809 rows in 7.35 d for one tracker). `GARAGE_GPS_SKIPPED_PLATFORMS = {"icloud3"}`
   (`const.py:4618`). Jaya and Ziri have no HA-app tracker, only iCloud3 + BLE (D0 §5), so their `phone_gps` is always
   `unknown`. **B2a reverses it, operator decision T1.**
3. **The in-car field cannot hold the iOS Shortcut boolean.** Plan D5 tells iPhone users to make an
   `input_boolean.<person>_in_car`; the options selector allows only `binary_sensor` / `sensor`
   (`config_flow.py:8915-8919`), and assignment to a person is by the entity's registry device (`arrival_approach.py:
   317-325`), which a helper does not have. The dict form `{person: [entities]}` is honoured in code but no UI writes it.
   **B2d fixes it.**
4. **Android "Bluetooth connection" never reads as in-car.** Its state is the COUNT of connected devices, the car is in the
   attribute list (research report line 81). `in_car_state` compares the state string to `GARAGE_IN_CAR_ON_STATES`
   (`arrival_approach.py:140-151`, `const.py:4612`), so `"1"` is never "on". The card enabled exactly this sensor for
   Omonele. **B2d fixes it.**
5. **Interior camera vehicle legs feed the open score.** `camera_vehicle` = the garage ROOM's `CONF_ROOM_CAMERAS` vehicle
   legs (`security_garage_auto.py:441-453`, read by `arrival_approach.py:244-253, 437-443`). Operator 12-20: "if it's in
   the garage then it didn't need opening". **B1 fixes it.**
6. **The seed table makes Bluetooth score DOWN and treats "far" like "approach".** Worked from
   `DECISION_PRIOR_GARAGE_OPEN_V1` and `_derive_table` (`decision_calibration.py:937-966`): the prior's absent bucket is
   stored as `_other`, which is not one of the signal's states, so it inflates the totals and every unseeded state gets the
   same LR. Day-1 LRs: `house_ble` home 1.91, away 2.29, unknown 2.29; `phone_gps` near 19.2, every other state (far, ring,
   approach, home, unknown) 2.89; base odds 0.431. Training-side defect, not fixed here: named in the §6 interface (I2) for
   the training rewrite.
7. **Training cannot start while the allowlist is empty.** The producer evaluates only allowlisted people
   (`arrival_approach.persons()`, `:266-270`), so with the shipped empty allowlist the calibrator gets zero episodes and
   reaches `declined` at `registered_at + 21 d` with nothing measured. **B2e fixes it** (producer scores every resident;
   acting stays allowlist-gated in the consumer).
8. **A parked car may block every close.** INV-G3(d) blocks on any `on` vehicle leg (`security_garage_auto.py:545-554`).
   If a room camera's vehicle leg (or the ratgdo32 "vehicle detected" laser) stays `on` while a car is parked, D1, D2 and B3
   never close that door. Unmeasured: B0 measures it; **B1c** is gated on the result.

### 1.4 Prior-art scan: REUSE or BUILD (per piece)
| Piece | Verdict | Existing symbol |
|---|---|---|
| "Which cameras are exterior" | REUSE | `CONF_PERIMETER_CAMERAS` (`const.py:2446`), operator-declared outward cameras, already resolved by `perimeter_alert._resolve_camera_infos` (`perimeter_alert.py:596`). `CONF_EGRESS_CAMERAS` is NOT exterior-safe: the garage_a egress camera is inside the garage (manual line 213). |
| "Which cameras are interior" | REUSE | every room entry's `CONF_ROOM_CAMERAS` (`const.py:1600`), as `door_inputs` already reads it (`security_garage_auto.py:441`) |
| Per-door approach camera list | **BUILD** `CONF_GARAGE_APPROACH_CAMERAS` (rung 2) | grep `APPROACH_CAMERA|DRIVEWAY|EXTERIOR_VEHICLE` in `const.py`/`config_flow.py` = 0. `CONF_DOOR_GROUPS` (`const.py:3415`) maps egress-camera stems to a group string, not to a cover entity, so it cannot bind a camera to a door without a name guess. |
| Camera vehicle legs | REUSE | `CameraResolver.resolve_detection_legs(cam, "vehicle")` (`security_garage_auto.py:253`) |
| In-bay vehicle sensor on the opener | REUSE pattern | device-scoped registry lookup by integration-declared `original_name`, exactly as `closing_delay_s` (`security_garage_auto.py:205-234`, `GARAGE_CLOSING_DELAY_ENTITY_NAMES` `const.py` ~4537). New rung-1 set `GARAGE_IN_BAY_VEHICLE_ENTITY_NAMES`. |
| Vehicle recency window | REUSE | `AUTO_OPEN_VEHICLE_RECENT_S` 30 (`const.py:4608`), `GARAGE_VEHICLE_CLEAR_S` 20 (`:4503`) |
| Per-person door binding + in-car entities | REUSE surface, BUILD two fields | People screen per-person profiles (`CONF_PERSON_PROFILES`, `const.py:5775`; `person_profiles.get_person_profile`, `person_profiles.py:91`; options form at `config_flow.py:~10348`). grep `garage_door|in_car` in `person_profiles.py` = 0. |
| Existing in-car list | REUSE (kept) | `CONF_PERSON_IN_CAR_ENTITIES` (`const.py:4561`), device-assigned; stays valid. |
| Phone GPS group | REUSE, change one constant | `resolve()` (`arrival_approach.py:286-328`), `GARAGE_GPS_SKIPPED_PLATFORMS` (`const.py:4618`) |
| Closing speed | REUSE + EXTEND (per tracker) | `signals()` (`arrival_approach.py:413-430`) |
| Scheduled close path | REUSE | `GarageAutoController.request_close` (`security_garage_auto.py:589`) → `_issue_garage_command` (`:631`), named for this use in plan §8 |
| Time-of-day knob | REUSE pattern | `time.py` `EVChargeOnsetTimeEntity` (`time.py:101`), `_parse_hhmm_to_time` (accepts `HH:MM:SS`), config-flow `TimeSelector` (`config_flow.py:7013-7021`), blank = off |
| "Can't close" alert with a Close button | REUSE | `_maybe_ask_close` notice shape (`security_garage_auto.py:1079-1112`), `GARAGE_CLOSE_ACTION_PREFIX` (`const.py:4531`), NM route `request_close(door, "operator_button", alert=True)` (`notification_manager.py:4288-4300`) |
| Once-per-day page | REUSE | `GarageAutoController._page_once` (`security_garage_auto.py:857`) |
| Reload-suppress list | REUSE | `OPTIONS_RELOAD_SUPPRESS_KEYS` (`__init__.py:~7533/7909`, where `garage_auto_close_enabled` already sits) |
| Lead-time record | BUILD (small) | `AutoOpenController.last_open` / `diag` (`security_garage_auto.py:1772-1779`) carry no lead; grep `lead` = 0 |
| Score / threshold / LR / labels | NOT HERE | calibrator (training rewrite) |

Knob grep (`const.py`, `config_flow.py`): `SHUT_BY|CLOSE_BY|SCHEDULE_CLOSE|GARAGE_.*TIME` = 0 hits. Every knob in §8 is NEW
unless marked REUSED.

### 1.5 Identity model (F1-F5) and consumer classes
- **Produces:** F5 (graded "P's car is arriving at door D") in `arrival_approach.py`, now for every resident (B2e).
- **Consumes:** F1 (`person.*` state and the person's own trackers, now incl. iCloud3), the person's in-car entities.
- **Exterior vehicle detections** are body evidence with no identity (manual §5.5): corroborate only, never alone, never in
  the minimum-signal rule (operator: optional). **Garage vehicle** (interior camera, opener laser) is not arrival evidence
  at all; it is close safety and an entry label (post-open).
- **Consumer classes:** D4 auto-open = access actuator, policy in the consumer (allowlist, door binding, threshold, gate).
  B3 = a close actuator, safety class, gated by INV-G3/G4/G6. The training sensor and diag ring = display.
- A crossing (F3) is not used. Egress direction stays excluded (biased to `exit`, manual lines 1093-1095).

### 1.6 Config-first
- **B1:** no setting removes interior legs from the score; the only lever (unset Garage A/B room cameras) would also remove
  them from close safety. Code needed.
- **B2:** three parts ARE config and are in the B4/D5 runbook, not code: Android High Accuracy Mode limited to a ring and
  car Bluetooth; iOS passive approach zones (each zone gets an iOS geofence, and a crossing forces a location update,
  research report lines 127, 176); enabling iCloud3 trackers on `person.*` where missing. The un-skip of iCloud3, door
  binding, the in-car field fixes and the all-residents producer need code.
- **B3:** no URA or HA setting closes a garage at a time. The hourly sweep closes blind at Madrone; Wigton has no URA
  garage path at all. An HA automation could, but it would bypass INV-G3/G4/G6 and the training ledger (C4). Code needed.
- **B4:** config only by definition.

---

## 2. Marginal-benefit decomposition (done before speccing)

- **B1** is a correctness fix (interior evidence can only arrive after the door opens). Simplest version = drop the camera
  from the score entirely. The exterior route is worth keeping only because it costs one option and one filter, and it
  helps a phone-borderline arrival at the door. D0: exterior car tracks lead the manual open by a median 3-7.5 s
  (doorbell_lite +3 s; any camera 7.5 s), i.e. AFTER Bluetooth (10 s). So exterior cameras do not buy lead; they buy
  coverage at the door. No model/colour/plate (parked, D0 0 % vs the 30 % / 2 s trigger).
- **B2:** the large component of "no Bluetooth wait" is phone fix cadence near home, which is config (§1.6). The code
  margin is: let iCloud3's 15 s cadence count (two Madrone residents have nothing else), make in-car evidence expressible,
  and stop opening two doors. **Not built:** an "arm at 1.5 km, fire at predicted time-to-door" scheduler. It adds
  synthetic time (dead reckoning on sparse fixes), a rare-fire path, and holds a door open 2-3 min early if fired at
  approach. Parked with a trigger (§9).
- **B3:** simplest version = one daily attempt through the existing helper, retries while blocked, one alert. A "curfew"
  that also closes doors opened later that night is NOT built (D1 and the sweep already cover later opens); named T3.

---

## 3. Does anything wait for Bluetooth today? (measured, with numbers)

**Code answer: no path requires Bluetooth.** The minimum-signal rule defaults to `("in_car",)` (`const.py:4568`); the ring
opens on phone GPS or BLE (`arrival_approach.py:492-495`); `open_blockers` never reads `house_ble`
(`security_garage_auto.py:1463-1546`); the fail-safe treats BLE as one of three evidence options (`:1455-1461`).

**What actually holds the open back:**
1. **Nothing can open yet:** allowlist empty, calibrator `training` with zero episodes (README validated table). Not a
   design defect; B2e lets training accrue.
2. **The minimum signal exists for one phone of four** at Madrone (Oji's CarPlay audio output; D0 §5). B2d + the B4/D5
   runbook.
3. **Fix cadence near home.** The door needs about **15 s** from command to fully open: 13 s `opening` to `open` (D0 §2)
   plus about 1.2 s command latency (D0 §4). Measured leads before the manual open (D0 §5, §6):

| Signal (state it drives) | Fires on | Lead median (range) | Beats 15 s? |
|---|---|---|---|
| House BLE home edge (`house_ble`) | 95 % of arrivals | 10 s (max 26 s in window) | less than half of the time |
| Phone inside 500 m or zone edge (`phone_gps` = near/home), app or iCloud3 | 54 % (20/37 pairs) | app 16 s (-5..37), iCloud3 21 s (-11..54) | about half of the arrivals that have a fix, so roughly a quarter to a third of all arrivals |
| Phone crossing 1000-1500 m (`approach` if closing at ≥ 20 km/h) | 51 % within 900 s | 2.5-3 min (iCloud3 1500 m 189 s) | yes, by minutes |
| Car telematics | 0 of 24 in window | +2.5 to +12 min AFTER the open | never |
| Exterior camera car track | 50 % (12/24) | 3-7.5 s | no |

**So:** the phone can open before Bluetooth today on roughly a quarter to a third of Madrone arrivals (the ones with a fix
inside 500 m at 16-21 s lead). On the other half there is **no phone fix between 1.5 km and the door** (HA app median 28 s
/ p90 78 s between fixes inside 2 km; at 50 km/h a car covers about 390 m between app fixes), so Bluetooth is what is left
and the driver waits a few seconds. The 1-1.5 km crossings give minutes of lead but fire about 29 times a month with no
garage arrival following (D0 §6, before any in-car or speed gate) against a target of 1 false open a month, and on the
day-1 table `approach` scores the same as `ring` and `far` (2.89, §1.3 #6), so a learned threshold cannot sit between
them. **Opening at 1-1.5 km is not supportable on the measured data**; B0 re-measures it with the in-car and closing-speed
filters applied, and the parked scheduler (§9) is the route if it ever is.

**Levers, in order of margin:** (a) Android High Accuracy Mode in a ring + car Bluetooth (5 s fixes → about 70 m between
fixes at 50 km/h; config, Omonele); (b) iCloud3 15 s cadence inside 2 km counted as phone GPS (B2a; D0 iCloud3 cadence
median 15 s, p90 49-181 s); (c) iOS passive approach zones at about 300 m and 800 m (config; each crossing wakes the app
for a location update; latency unmeasured, B0 and live). With (a) a 500 m `near` fix lands at 430-500 m, about 30 s before
the door at 50 km/h. **Honest residual:** iPhone-only households without (a) will still hit the Bluetooth last resort on a
material share of arrivals; B0 gives the share with (b) counted.

---

## 4. Falsifiable invariants

INV-G1..G6 (`PLANNING_garage_arrive_depart.md` §3) carry over unchanged and are re-checked by reviewer D over the whole
surface. New for this cycle:

- **INV-C1 (only exterior vehicle evidence reaches the open decision).** Under any legal config, no entity that is (a) a
  vehicle leg of a camera listed in ANY URA room's `CONF_ROOM_CAMERAS`, (b) an entity on the registry device of a
  configured garage cover, or (c) a leg of a camera NOT in `CONF_PERIMETER_CAMERAS`, can change the `garage_open` score,
  gate, or ring for any (person, door). A camera in both the perimeter list and a room's cameras counts as interior.
  Falsify: a config where such an entity turning `on` raises a score or opens a ring.
- **INV-C2 (one door per arrival).** For any person P and approach ring R, URA sends at most one `open_cover` across all
  doors (auto or prompt-Yes), only to a door in P's binding, and only when P is bound to exactly one door; a person bound to
  several doors gets a prompt with one button per bound door, never an auto-open. Holds across restart (write-ahead key is
  per person and ring, not per door). Falsify: two doors, P bound to both or unbound with two doors configured, both
  scores ≥ threshold → two opens, or one auto-open.
- **INV-C3 (the scheduled close is just another close).** Every B3 close goes through `request_close(D, "schedule")` →
  `_issue_garage_command` with `alert=False`, so INV-G3 (occupancy, dead/quarantined input, motion-only dwell, vehicle,
  hold-off), INV-G4 and INV-G6 all apply, observation mode logs only, and at most one "could not close" alert per door per
  local day is sent. With the time blank, no timer is registered and behaviour is byte-identical to v5.109.0. Falsify: a
  schedule close sent while any INV-G3 blocker is true; a timer with the time blank; two alerts for one door in one day.
- **INV-C4 (training for every resident, acting only for the allowlist).** The producer evaluates every resident with at
  least one GPS tracker; `_fire_open(mode="auto")` and the prompt never act for a person not on
  `CONF_SECURITY_AUTO_OPEN_PERSONS`. Falsify: a non-allowlisted resident's passing score sends an open or a prompt.
- **INV-C5 (no Bluetooth dependency).** No default gate, ring rule or open blocker references `house_ble`. Falsify: an
  arrival fixture with `in_car` on, `phone_gps` near, `house_ble` unknown (no BLE tracker) and a table where that score ≥
  threshold that does not open at that evaluation.

---

## 5. Producer and consumer checks (incl. fire check)

| Value | Producer (arithmetic, dependency health) | Fired? | Consumers (file:line, class) |
|---|---|---|---|
| `exterior_vehicle` (new signal; replaces `camera_vehicle` in the score) | `on` if any vehicle leg of an approach camera is `on` or turned off < `AUTO_OPEN_VEHICLE_RECENT_S`; legs from `resolve_detection_legs`; approach cameras filtered to `CONF_PERIMETER_CAMERAS` minus every room camera | D0: 355 car hops / 7.35 d at doorbell_lite, 11/24 arrivals (noisy: 199 with no open within 10 min) | score + ring re-eval (`arrival_approach.update`), access; display attr |
| `garage_vehicle` (renamed from `_DoorInputs.vehicle`) | room-camera vehicle legs + in-bay sensors on the cover's device | Madrone: **0 sources today** (Garage A has no room cameras, D0 §7; GDO blaQ / ratgdo 2.5i have no laser). Zero-fire by absence, not a defect | `close_blockers` (d) (`security_garage_auto.py:545`), safety; `_watch_entry` (`:1827`), training label; D2 vehicle wait |
| `phone_gps` | best state across the person's GPS trackers, now incl. iCloud3; closing speed per tracker from that tracker's own successive fixes | app: 13 zone edges / 7.35 d; iCloud3: 30 | score, ring, gate (if configured) |
| `in_car` | any assigned entity in an on-state; Android BT connection = car identifier present in the connected-devices attribute | 57 onsets (Oji CarPlay only) | gate (minimum signal), score; readiness nag (`:1934-1946`) |
| Arrival score / episodes | `naive_bayes_score` over the calibrator table | **0 evaluations since deploy** (allowlist empty): finding, fixed by B2e | D4 (access), calibrator (labels), display |
| Lead time (new) | `door_open_at` (cover reaches `open` after a URA open) vs `arrival_at` = first of garage vehicle on, person home edge, BLE home | new | display (diag ring, `garage_auto_open_last`), live criterion; offered to training (§6 I3) |
| Schedule close (new) | timer at the knob time, local clock | new; trip-wire below | SC decision log, NM, training ledger via `note_ura_command` |

**Forward trace.** exterior_vehicle → score → D4 `_fire_open` → helper → door. garage_vehicle → close_blockers → every
closer; → `_watch_entry` → `note_outcome(entry)`. schedule timer → `request_close` → helper → door → read-back → retry or
alert. No producer here reaches no action.

**Trip-wires (new producers).** (1) Schedule: time set and the timer did not run on a local day →
`_page_once("schedule_silent")`. (2) Exterior vehicle: approach cameras configured and 0 `on` edges in
`GARAGE_TRIPWIRE_WINDOW_D` (7, REUSED) while ≥ `GARAGE_TRIPWIRE_MIN_ARRIVALS` (3, REUSED) manual garage arrivals happened →
page. (3) Existing `tripwire_d3` now counts every resident's arrivals (it keyed on allowlisted only, `:1900-1912`).

**Emission-site enumeration (reviewers re-run):** `git grep -n "open_cover\|close_cover\|set_cover_position\|stop_cover\|
button.press\|request_close(" custom_components/`. Today: `security.py:881` (sweep/lockdown drain),
`notification_manager.py:4299` (operator Close), `security_garage_auto.py:625` (lockdown retry), `:1022` (D2), `:1072`
(D1), `:1872` (no-entry), `_fire_open` → `:1749`; filtered non-garage sites `automation.py:2887/2984/3032/3116`,
`hvac_covers.py:665/693`. **This cycle adds exactly one caller:** the B3 schedule run. Open sites: still only `_fire_open`;
B2c changes its door choice, not its path.

---

## 6. Interface this plan depends on from the training rewrite (stated, not planned)

The training plan is being rewritten separately. This cycle depends only on seam-v2 C2/C3/C8 as shipped, plus:
- **I1 (unchanged contract):** `result("garage_open")` with `state`, `threshold`, `lr_table`, `table_version`; the
  consumer acts only in `{graduated, operator_accepted}`. B2 relies on nothing else.
- **I2 (requested, not required to ship):** the LR table must assign the prior's absent counts to the signal's non-present
  states (today `_other` gives every unseeded state the same LR and makes BLE home < away, §1.3 #6), and should estimate a
  state's LR from whether the state was seen at any point in the episode, not only at the peak snapshot (`evaluate`
  stores signals at the peak only, `decision_calibration.py:582-587`), otherwise early states such as `approach` can never
  earn weight and the open time is pinned to `near`. The training rewrite owns both.
- **I3 (offered):** the consumer records `lead_s` per acted episode (B2f). If training wants lead as a graduation metric
  (card refinement), it can read it through a new `note_outcome(kind="lead", value=...)`; not added here.
- **Ledger reset:** B1 changes the signal schema and bumps `SCORE_FN_VERSION` to `arrival_nb_v2`, a changed ledger hash
  (seam C2): the calibrator resets its ledger and clock once and pages NM once. Cost today: zero episodes (B0 confirms).
  This also restarts the 21-day clock at deploy, which the empty first weeks need.

---

## 7. Deliverables

### B0: Probe (read-only, `ura-prober`; report `docs/planning/AUDIT_garage_completion_b0.md`)
Over the recorder window available (7 days; `purge_keep_days: 7`) plus live state:
1. **Replay:** run the shipped `arrival_approach.signals()` / `phone_gps_state()` logic (imported, not re-implemented) over
   every manual garage open in the window, per resident, with (i) app trackers only and (ii) app + iCloud3; per arrival:
   time of first `approach`, first `near`, BLE home edge, and the time the score first reaches each grid threshold under
   the live `lr_table` (read from the calibrator Store) and under the day-1 prior. Report the share of arrivals where the
   decision lands ≥ 15 s before the manual open (`B0_REQUIRED_LEAD_S`), per signal set.
2. **False side:** rings the producer would open (away ≥ 15 min, inside 1500 m) with no garage open in 600 s, counted
   per threshold, with the in-car gate applied where in-car data exists, and with/without the ≥ 20 km/h closing-speed
   filter.
3. **Entity shapes (live read):** iCloud3 `device_tracker.*` attributes (`latitude`, `longitude`, `source_type`, state
   values incl. `home`), `sensor.phalanxiphone15promax_audio_output` state values while in the car, Omonele's
   `sensor.omonele_android_bluetooth_connection` attribute names and value format, `binary_sensor.omonele_android_android_auto`
   and `sensor.omonele_android_detected_activity` states (Wigton).
4. **Vehicle legs:** per garage room, its `CONF_ROOM_CAMERAS` vehicle legs (if any) and how long they stay `on` while a
   car is parked (max continuous `on` vs door events); which cameras are in `CONF_PERIMETER_CAMERAS` at each house.
5. **Live config:** `CONF_GARAGE_OPEN_REQUIRED_SIGNALS` value at Madrone, allowlist, calibrator counts.
- **Go/no-go:** **B2a** GO if (ii) raises the share of arrivals with a ≥ 15 s pre-open decision by ≥ 10 points over (i), or
  if Jaya/Ziri gain any phone coverage (they have none today). **B1c** GO only if a parked car holds a vehicle leg `on` for
  longer than `GARAGE_VEHICLE_PARKED_S` (else not built: nothing to fix). An `approach`-state open stays parked unless
  (2) shows ≤ 1 false ring a month at a threshold that `approach` alone can pass.
- **Discriminates:** (1) must show non-zero rows for both trackers sets, or the replay failed; (2) with zero rings means
  the ring rule was not applied.

### B1: Exterior-only vehicle evidence for the open decision
- `_DoorInputs.vehicle` renamed `garage_vehicle` (room-camera legs + in-bay sensors on the cover's device via
  `GARAGE_IN_BAY_VEHICLE_ENTITY_NAMES`, device-scoped registry lookup as `closing_delay_s`). Every existing reader
  (`close_blockers` (d), `_watch_entry`, D2) moves to it unchanged.
- New `_DoorInputs.exterior_vehicle`: vehicle legs of `CONF_GARAGE_APPROACH_CAMERAS` cameras that are in
  `CONF_PERIMETER_CAMERAS` and in no room's `CONF_ROOM_CAMERAS` (registry entity ids, compared as entity ids; a camera
  failing the filter is dropped with one WARNING naming it and counted on the snapshot). Applied to every door.
- `arrival_approach`: `camera_vehicle` → `exterior_vehicle` in `SIGNAL_SCHEMA` / `PRESENT_STATES`; `_default_vehicle_legs`
  reads `exterior_vehicle`; `SCORE_FN_VERSION = "arrival_nb_v2"`.
- Config flow: the required-signals select drops the camera choice (operator: the minimum signal never references the
  camera). A stored legacy `camera_vehicle` keeps failing closed (`gate` unknown name = False) and pages once
  "re-save the garage open settings"; never silently loosened.
- **B1c (only if B0 GO):** a vehicle leg `on` continuously for longer than `GARAGE_VEHICLE_PARKED_S` counts as a parked
  car and stops blocking closes; any edge (on or off) within `GARAGE_VEHICLE_CLEAR_S` still blocks. The opener photo-eye
  stays the last line.
- **Verify:** an interior leg turning on never changes the score or opens a ring; an approach camera leg does; a camera in
  both lists counts as interior; close safety still blocks on a garage vehicle edge.
- **Discriminates:** `test_interior_vehicle_leg_never_scores` fails on the shipped code (interior leg = `camera_vehicle`
  `on`) and on a build that only renames; `test_camera_in_room_and_perimeter_is_interior` fails on a build that filters by
  the perimeter list alone.
- **Tests:** `test_interior_vehicle_leg_never_scores`, `test_exterior_vehicle_leg_scores`,
  `test_camera_in_room_and_perimeter_is_interior`, `test_non_perimeter_approach_camera_dropped_and_warned`,
  `test_garage_vehicle_still_blocks_close`, `test_garage_vehicle_still_labels_entry`, `test_in_bay_sensor_resolved_by_device`,
  `test_legacy_required_camera_fails_closed_and_pages`, `test_score_fn_version_bumped_resets_once`; B1c:
  `test_parked_car_does_not_block_close`, `test_vehicle_edge_within_clear_blocks_close`.
- **Live:** `sensor.ura_decision_training` `decisions.garage_open` shows the reset once (ledger hash changed) and no second
  reset after a restart; the arrival snapshot attribute `arrival_exterior_vehicle_sources` lists only perimeter cameras;
  with no approach camera configured (Wigton) it is empty and the score keys show `exterior_vehicle: unknown`.

### B2: Early open with no Bluetooth wait
- **B2a (iCloud3, if T1 = yes and B0 GO):** `GARAGE_GPS_SKIPPED_PLATFORMS = frozenset()`. Closing speed is computed per
  tracker from its own successive fixes (keyed by tracker entity id, using the fix's `last_updated`), and the group value
  is the best state across trackers, so INV-G5 (one contribution per group) holds by construction.
- **B2b (door binding, INV-C2):** per-person profile field `garage_doors` (cover selector, multiple). A house with one door
  binds everyone to it by default. Producer evaluates only bound doors. Consumer: auto-open only when the person has
  exactly one bound door; several → the prompt carries one Yes button per bound door (`yes|<person>|<door>`, existing
  action format); the "I'm arriving" button with no door and several bound doors asks the same way instead of picking. The
  write-ahead key gains the ring id across doors (`<person>|<ring>`) so a second door cannot open in the same ring.
- **B2c** is folded into B2b (it is the same fix). **B2d (in-car evidence the UI can express):** per-person profile field
  `in_car_entities` (selector domains `binary_sensor`, `sensor`, `input_boolean`) and `car_bluetooth` (text list: the car's
  Bluetooth name or address as the phone reports it). Assignment order: profile list, else the existing device-assigned
  `CONF_PERSON_IN_CAR_ENTITIES`. `in_car_state` reads an Android Bluetooth-connection sensor as `on` when any
  `car_bluetooth` value appears in its connected-paired-devices attribute (attribute key confirmed by B0 #3; not guessed in
  the build).
- **B2e (INV-C4):** producer `persons()` = every resident with ≥ 1 GPS tracker (residents = `person.*` minus
  `CONF_SECURITY_LOCKOUT_EXCLUDED_PERSONS`, REUSED, `const.py:4342`); D4 keeps the allowlist gate (unchanged
  `not_allowlisted` blocker, `security_garage_auto.py:1484`), and the prompt checks it too.
- **B2f (lead metric):** after a URA open, record `door_open_at` and `arrival_at` (first of garage vehicle `on`, the
  person's home edge, BLE home); `lead_s = arrival_at - door_open_at` (positive = door was open first) on `last_open`,
  the diag ring and the decision-log record.
- **Config (runbook, in B4 and the README):** Android High Accuracy Mode with zone trigger range ~1500 m AND car Bluetooth
  (AND switch on); iOS: passive zones `zone.approach_300` / `approach_800` (radius 300 / 800 m, `passive: true`, so
  `person.*` state never changes); iCloud3 tracker present on each iPhone person.
- **Verify:** an arrival with only phone signals opens at the `near` evaluation; two doors never both open; a
  non-allowlisted resident produces episodes but no open; the Bluetooth-count sensor reads `on` only for the car.
- **Discriminates:** `test_two_doors_one_arrival_one_open` fails on the shipped code; `test_icloud_and_app_fixes_no_
  spurious_approach` fails on a build that mixes trackers in one closing-speed series (an app fix at 1200 m and an iCloud3
  fix at 1100 m 2 s later reads 180 km/h); `test_bt_count_sensor_with_earbuds_is_off` fails on a build that maps count >
  0 to `on`.
- **Tests:** `test_icloud_tracker_counts_as_phone_gps`, `test_icloud_and_app_fixes_no_spurious_approach`,
  `test_icloud_adds_no_second_group`, `test_two_doors_one_arrival_one_open`, `test_person_bound_to_two_doors_prompts_
  per_door`, `test_single_door_house_binds_by_default`, `test_write_ahead_key_spans_doors_across_restart`,
  `test_input_boolean_in_car_from_profile`, `test_bt_count_sensor_car_present_is_on`,
  `test_bt_count_sensor_with_earbuds_is_off`, `test_non_allowlisted_resident_scored_not_opened`,
  `test_non_allowlisted_resident_no_prompt`, `test_phone_only_arrival_opens_at_near_without_ble` (INV-C5),
  `test_lead_recorded_after_open`; config extremes: profile with zero doors, doors not configured, `car_bluetooth` empty.
- **Live:** within a day of deploy at Madrone, `arrival_evaluations_total` > 0 and the training sensor's episode counts
  grow with the allowlist still empty (fails today: 0); Jaya's and Ziri's evaluations show `phone_gps` other than
  `unknown` (only if B2a shipped); Omonele's in-car reads `on` during one drive (B4).

### B3: Shut-by-time daily close
- Knob `CONF_GARAGE_SHUT_BY_TIME` (`HH:MM[:SS]`, local), options-flow `TimeSelector` + `time.ura_garage_shut_by` entity
  (pattern `time.py:101`), blank = off. Read live; key on the reload-suppress list.
- At the time (local clock, `async_track_time_change` on hour/minute; re-armed when the knob changes; DST via HA local time),
  for each configured door reading `open`: `request_close(D, "schedule")`. If refused by an INV-G3 blocker or the read-back
  shows it did not close, retry on the SC tick (`GARAGE_AUTO_TICK_S` 30, REUSED) through the same helper until closed or
  `GARAGE_SHUT_BY_RETRY_WINDOW_MIN` ends. Once blocked for `GARAGE_SHUT_BY_ALERT_AFTER_MIN`, or at once on a hard refusal
  (door unhealthy, unverified platform, retry cap), send ONE alert per door per local day: "Garage A is still open after
  the 23:00 close (reason)", with the existing Close action (operator's tap = `request_close(D, "operator_button",
  alert=True)`, a human decision, photo-eye still applies).
- Restart catch-up: at setup, if the time passed less than `GARAGE_SHUT_BY_RETRY_WINDOW_MIN` ago and the door is open, run
  once.
- Independent of `switch.ura_security_garage_auto_close` (that switch governs inferred closes; the scheduled close is an
  explicit household rule with its own kill = blank time). Operator decision T4.
- **Verify:** door open at the time with the garage clear → one close, reason `schedule`; occupied → no close, retries,
  then one alert; door closed at the time → nothing; blank → no timer.
- **Discriminates:** `test_schedule_respects_occupancy` fails on a build that calls with `alert=True`;
  `test_schedule_blank_registers_no_timer` fails on a build that registers a timer and checks the value inside it.
- **Tests:** `test_schedule_closes_open_door_at_time`, `test_schedule_respects_occupancy`,
  `test_schedule_respects_holdoff_then_closes`, `test_schedule_retries_until_window_end`,
  `test_schedule_alert_once_per_door_per_day`, `test_schedule_hard_refusal_alerts_at_once`,
  `test_schedule_blank_registers_no_timer`, `test_schedule_knob_change_rearms`, `test_schedule_local_time_not_utc`,
  `test_schedule_dst_day`, `test_schedule_restart_catch_up_inside_window`, `test_schedule_observation_logs_only`,
  `test_schedule_close_noted_in_training_ledger`, `test_schedule_tripwire_silent_day`; real `SecurityCoordinator` through
  the real CM (`manager.py` `_execute`), as D1's tests do.
- **Live:** set the time 2 min ahead at Madrone with Garage B open and clear: a decision-log row `garage_close` reason
  `schedule` within 1 min of the time and the cover `closed` within `GARAGE_CLOSE_READBACK_S`; then restore the knob.

### B4: Wigton enablement runbook (config only; goes into `RUNBOOK_wigton_ura_reenable.md` as a new section)
Prerequisite, operator decision T8: Security Coordinator is OFF at Wigton (handoff 12-20 03:45) and the garage controller
lives in it; turning it on also turns on perimeter alerts once cameras are configured (household question Q18).
1. Fit the ratgdo32 disco (Security+ variant matching the opener); adopt in the ESPHome integration. Check the cover's
   registry `platform` is `esphome` (INV-G6 allowlist, `const.py:4516`) and `device_class` is `garage`.
2. Put the opener device in a `Garage` area; create the URA Garage room on that area; occupancy: the ratgdo motion entity in
   `motion_sensors` (motion class); a ZG-204ZK/ZX radar later shortens the empty wait. The laser "Vehicle detected" is
   picked up automatically as a garage-vehicle input (B1) and must NOT be added as an occupancy input.
3. Coordinator Manager → Security: add the cover to garage entities; leave auto-close on.
4. Opener device: set "Closing Delay" (e.g. 5-10 s beep; URA adds it to its read-back, capped 300 s); set "Vehicle distance
   target" with the car parked.
5. People screen, Omonele: `garage_doors` = the cover; `in_car_entities` = `binary_sensor.omonele_android_android_auto`
   and/or the Bluetooth-connection sensor with `car_bluetooth` = her car's name as B0 read it. Phone: grant Nearby devices
   and Physical activity; High Accuracy Mode zone trigger ~1500 m AND car Bluetooth, AND switch on.
6. Security options: allowlist Omonele only after a week of episodes shows in-car evidence firing (training runs for every
   resident regardless, B2e). Ask prompts go to NM's recipients (Oji's phone at Wigton today, amendment 6), not to
   Omonele: set ask confidence 0 at Wigton until NM can target the arriving person (T9).
7. Shut-by time: Omonele's chosen time on `time.ura_garage_shut_by`.
8. Expect a low arrival rate (one driver): training will likely reach day 21 without 30 hits and offer an operating point
   (Accept / Keep training / Off). That is the designed path, not a failure.
- **Live (when fitted):** `sensor.ura_decision_training` lists `garage_open` with one target; first empty-garage or
  schedule close logged through the helper; Omonele's in-car flips during one drive; the laser shows as a garage-vehicle
  source on the SC snapshot, not as an occupancy input.

---

## 8. Knobs (every number)

| Knob | Default | Rung | Why / kill |
|---|---|---|---|
| `CONF_GARAGE_APPROACH_CAMERAS` | empty | 2 options (CM Security) | per-house hardware; empty = no camera evidence (most houses) |
| `GARAGE_IN_BAY_VEHICLE_ENTITY_NAMES` | `{"vehicle detected"}` | 1 | integration-declared names on the opener's own device; review-only |
| `GARAGE_VEHICLE_PARKED_S` (B1c only) | 120 | 1 | a safety-blocker relaxation must require review |
| `AUTO_OPEN_VEHICLE_RECENT_S` | 30 | 1 (REUSED) | exterior recency |
| `GARAGE_GPS_SKIPPED_PLATFORMS` | `frozenset()` (was `{"icloud3"}`) | 1 (REUSED) | T1; restoring `{"icloud3"}` is the kill |
| profile `garage_doors` | one-door house: that door; else empty | 2 People screen | per person; empty on a multi-door house = no auto-open for that person |
| profile `in_car_entities` | empty | 2 | per person |
| profile `car_bluetooth` | empty | 2 | per person; empty = BT-count sensors never read `on` |
| `CONF_GARAGE_SHUT_BY_TIME` | blank (off) at both houses | 3 Time entity + options | household rule tuned by feel; blank = kill |
| `GARAGE_SHUT_BY_RETRY_WINDOW_MIN` | 60 | 1 | bounds the retry loop |
| `GARAGE_SHUT_BY_ALERT_AFTER_MIN` | 15 | 1 | long enough for someone unloading in the garage; review-only |
| `B0_REQUIRED_LEAD_S` | 15 | probe constant | 13 s travel + 1.2 s latency (D0) |
| `GARAGE_TRIPWIRE_*` | 3 / 7 | 1 (REUSED) | trip-wires |
| `AUTO_OPEN_NEAR_M` | 500 | 1 (REUSED) | B0 may propose a value; changing it is a reviewed change |

---

## 9. Non-goals and parked designs
- **Parked: arm-then-fire scheduler** (open at a predicted time-to-door from sparse fixes). Revival trigger: B0 (or a later
  probe) shows `approach`-state rings at ≤ 1 false a month after in-car + speed gates AND a lead ≥ 60 s on ≥ 30 % of
  arrivals, with the training rewrite's I2 in place.
- Plate / model / colour (stays parked, D0 0 %). A camera in the minimum-signal rule.
- Training changes of any kind (I2/I3 are requests to the training rewrite).
- A curfew that closes doors opened after the shut-by time (T3; D1 and the sweep cover them).
- NM person-targeted prompts (T9 residual; prompts go to NM recipients).
- Departure fast-close from a camera vehicle exit or car Bluetooth disconnect (card idea; no direction-bearing exit signal,
  D0 §7).
- Relay (non-cover) openers, Wigton hardware, iCloud3 installation at Wigton.
- Room-rule chained routes to a garage (INV-G1 documented residual, unchanged).

---

## 10. Tier
**Tier 3.** B2 changes who and which door an access actuator opens for (INV-C2, INV-G1/G2 surface) and what evidence the
score sees (INV-C1); B3 adds a closer writer to the shared garage helper consumed by six callers; the arc shipped as Tier 3
and its failure mode is one missed site (a second door, an interior leg, an `alert=True` close). Plan: two plan reviews
(completeness; adversarial build-prediction) + framing G. Build: `ura-super-builder`; reviews A/B/C(mutation)/D + G;
orchestrator re-mutation of the B2b door-choice site and the B3 `alert` argument; operator checkpoint before deploy. B4 is
config and rides along.

---

## 11. What the builder will get wrong (read before building)
1. **Mixing trackers in one closing-speed series.** `_last_dist` is per person today (`arrival_approach.py:417-423`). With
   iCloud3 added, a fix from each source alternates and reads as a huge closing speed. Keep one series per tracker.
2. **Removing vehicle legs everywhere.** Only the score/ring lose the interior legs. `close_blockers` (d), `_watch_entry`
   and the D2 wait keep them (renamed `garage_vehicle`).
3. **Filtering exterior cameras by name, or by `CONF_EGRESS_CAMERAS`.** Use the perimeter list minus room cameras, by
   entity id. The Garage A egress camera is interior.
4. **Renaming the signal without the version bump**, so stored episodes with `camera_vehicle` keys mix with the new schema
   under one ledger hash. Bump `SCORE_FN_VERSION`. And a stored `camera_vehicle` requirement must keep failing closed and
   page, not be dropped.
5. **Calling the schedule close with `alert=True`** (copying the operator-button route). That skips every INV-G3 check.
   Only the human Close tap uses `alert=True`.
6. **UTC time for the schedule** (`dt_util.utcnow`), or parsing only `HH:MM` (the selector returns `HH:MM:SS`; use
   `_parse_hhmm_to_time`), or not re-arming on a knob change, or registering a timer when blank.
7. **Gating the schedule on `auto_close_enabled`** without T4's answer.
8. **Fixing two-door opens in the producer only.** The once-per-episode key in the consumer must span doors, or a restart
   mid-ring re-opens the other door.
9. **Making the iOS approach zones non-passive.** A normal zone changes `person.*` state to the zone name, which every
   away/departure reader treats as not home. `passive: true` only.
10. **Reading the Bluetooth-connection state as a boolean.** It is a count; earbuds make it 1.
11. **Treating the laser as occupancy.** It sees a car, not a person; it is a garage-vehicle input. Adding it to
    `motion_sensors` would hold the room occupied while the car is parked.
12. **Touching `decision_calibration.py`.** Out of scope; the training rewrite owns it. Only `SCORE_FN_VERSION` and the
    signal schema change on the consumer side.
13. **Fake coordinators in tests** (v5.8.0 incident). Drive the real `SecurityCoordinator` through the real CM, as D1's
    tests do; mutation drills per site.
14. **Scoring non-allowlisted residents and then letting the prompt fire for them.** The prompt path
    (`async_consider` → `_send_prompt`) must check the allowlist too, not only `_fire_open`.

---

## 12. Operator decisions needed (none picked silently)
- **T1 iCloud3 into phone GPS:** the Q4 "skip" pick rested on "not installed", which D0 refuted. Recommend YES (15 s
  cadence inside 2 km; Jaya and Ziri have no other phone location). Cost: none new (already installed; Apple re-auth every
  ~90 days is already the case).
- **T2 open timing:** open at ≤ 500 m (recommended; ~16-21 s lead on the arrivals with a fix) vs build the parked
  arm-at-1.5 km scheduler (minutes of lead, door open 2-3 min early, synthetic time, ~29 false crossings a month before
  gates). Recommend ≤ 500 m now, scheduler parked with its trigger.
- **T3 shut-by semantics:** close at the time and retry for an hour, then alert (recommended) vs a curfew that also closes
  doors opened later that night.
- **T4 shut-by vs the auto-close switch:** independent (recommended; blank time is its kill) vs one switch for every URA
  close.
- **T5 Madrone shut-by default:** blank (recommended: hourly sweep and D1 already close) vs a time.
- **T6 multi-door people:** prompt per door, no auto-open (recommended) vs auto-open the door with the higher score (only
  the exterior camera can differ, and most houses have none).
- **T7 Android car Bluetooth:** code reads the attribute with a per-person car name (recommended, portable) vs ask each
  house to build an HA template sensor.
- **T8 Wigton Security:** turning on the Security Coordinator (needed for any URA garage action) also enables perimeter
  paging once cameras are configured; needs the household's Q18 answer first.
- **T9 Wigton prompts:** set ask confidence 0 at Wigton until NM can send the prompt to the arriving person (recommended),
  or accept that Omonele's "Arriving?" goes to Oji.
- **T10 training starts for everyone:** the producer scores every resident in the background (recommended; acting stays
  allowlist-only) vs wait for the allowlist. The B1 version bump restarts the 21-day clock at deploy.
