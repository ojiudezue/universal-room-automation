# PLANNING: Garage arc completion (GARAGE-ARRIVE-DEPART-AUTO-1, completion cycle)

**Card:** GARAGE-ARRIVE-DEPART-AUTO-1 (thread security). GARAGE-CLOSE-BY-TIME-1 is folded in (card `dedupe_2026_12_20`).
**Status:** plan rev 2, 2026-12-20. Rev 1 (924e676c4) had three Tier-3 plan reviews (goal fidelity G; build prediction
and completeness, merged); every finding is folded into this text. Not built.
**Base:** develop @ ef88fa232 (v5.109.0 shipped, live at both houses).
**Arc map:** `docs/planning/ARC_SEQUENCE_2026_12_20.md` §B. Shipped design of record: `PLANNING_garage_arrive_depart.md`
rev 2 (INV-G1..G6, seam-v2). This plan extends it.
**Sibling, not redesigned here:** DECISION-TRAINING-MODE-1 (training rewrite). §6 states the interface this cycle needs.

**Charter (operator verbatim, 2026-12-20).** "I want it done without sharding and done well." "Ideally the collection of
evidence point should not need this [BLE 'wait a second'] or the magic evaporates. The design should press to not need
this except as a last resort. We know this is not fast and depends on ble beacon density and signal strength." "If it's in
the garage then it didn't need opening?" Driveway camera: "Optional. Most will not have it and analysis time would need to
be extraordinarily fast." Training (operator, this arc): fast setup calibration, only for hard per-house questions; "we win
no trophies by running training"; no shadow mode. Containment doctrine: detect false opens and close quickly. Omonele
(Wigton): garage shut by a set time daily. Wigton has no opener controller yet (ratgdo32 disco planned).

---

## 0. Shape (one cycle, no shards)

| # | Deliverable | Kind |
|---|---|---|
| B0 | Read-only probe + live checks. Gates B2a and the early-open question (T2), measures zone-wake latency. | probe |
| B1 | Open decision sees only exterior vehicle evidence; garage vehicle evidence (room cameras, opener laser) is for close safety and entry labels, edge-only. | code |
| B2 | Early open without a Bluetooth wait: phone location levers applied this cycle at Madrone, iCloud3 in the phone GPS group, door binding enforced in the consumer, one door per arrival, in-car evidence the UI can express, every resident scored, lead-time metric + trip-wire, day-0 go-live. | code + config |
| B3 | Shut-by-time daily close per house through `request_close(D, "schedule")`. | code |
| B4 | Wigton enablement runbook for when the ratgdo32 disco is fitted. | config only |

---

## 1. Institutional context verified

### 1.1 Reads
- **Card** GARAGE-ARRIVE-DEPART-AUTO-1 in full (problem_solution, refinements, `signals_2026_12_20`,
  `hardware_ratgdo32_disco_2026_12_20`, `drift_2026_12_20`, `dedupe_2026_12_20`, `followup_vehicle_source_2026_12_20`).
- `ARC_SEQUENCE_2026_12_20.md` (all), `PLANNING_garage_arrive_depart.md` rev 2 (full), `README_v5.109.0.md` (full incl.
  validated table: zero training counts at Madrone, Wigton `decisions: {}`, allowlist empty at both houses),
  `AUDIT_garage_d0_t0_probe_2026_12_20.md` (full), `AUDIT_arrival_to_garage_open_gap.md` (full),
  `PLANNING_decision_training_mode.md` (seam/C7/C8 and state machine only).
- `IDENTITY_FUSION_CAMERAS_MANUAL.md`: §1 platform roles (grep-led), linker block, door groups, §5.5 (full).
- `PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md`: header, §0, §1, start of §3, §10 ledger (all 44), §11 checklist. §2, §4-§9
  not read line by line (no room occupancy / debounce / fan / house-state logic changes here). Not re-asserted: #23, #33,
  #35, #43.
- `SENSOR_FLEET_CLASSES.md` (full). Research: `REPORT_companion_app_sensors.md`, iCloud3 report (via card summary).

### 1.2 Code surveyed
`arrival_approach.py` (all); `security_garage_auto.py` (`_DoorInputs`, `_camera_legs` :238-257, `door_inputs`,
`close_blockers` :500-560, `request_close` :589, `_issue_garage_command` :631-699, `_page_once` :857, `async_tick`
:1032-1052, `_maybe_ask_close`, all of `AutoOpenController` incl. `persons` :1272, `open_blockers` :1463-1546,
`async_consider` :1580-1620, prompt/action paths :1604-1690, `_fire_open` :1720-1750, trip-wires :1900-1946);
`decision_calibration.py` (`naive_bayes_score`, `evaluate`, `_derive_table`, `result`, `accept_offer` :1157);
`const.py:4330-4700`; `config_flow.py:8895-8960`; `person_profiles.py` (PROFILE_KEYS :50, `merge_profile_save` :285-326,
`validate_profile` :329); `time.py`; `notification_manager.py:4285-4302`; `security.py:555-565, 860-890, 2085-2108`;
`security_lock_regime.py:597-598`; `presence.py:5337`; `camera_census.py:2431, 2830`; `perimeter_alert.py:540-600`.

### 1.3 Contradictions found (code wins)
1. **Both doors open for one arrival.** Plan §7 says allowlist + per-person door binding; code binds every allowlisted
   person to every door, and every once-per-episode key is per door (`f"{person}|{door}|{episode_hint}"`,
   `security_garage_auto.py:1593`; `_last_open_at` per door :1190). Repro: two doors, allowlisted P, graduated, in-car on,
   phone near → both doors' scores pass → two opens. Inert today only because the allowlist is empty. **B2b.**
2. **iCloud3 skip premise refuted.** Q4 "not installed"; D0 found it live (`GARAGE_GPS_SKIPPED_PLATFORMS`,
   `const.py:4618`). Jaya and Ziri have only iCloud3 + BLE. **B2a, T1.**
3. **iOS in-car boolean cannot be configured.** `CONF_PERSON_IN_CAR_ENTITIES` selector allows `binary_sensor`/`sensor`
   only (`config_flow.py:8915-8919`) and assigns by registry device (`arrival_approach.py:317-325`); a helper has no
   device. **B2d.**
4. **Android Bluetooth connection never reads in-car** (state is a device count; `in_car_state` compares the state string,
   `arrival_approach.py:140-151`). **B2d.**
5. **Interior vehicle legs feed the open score** (`door_inputs().vehicle` from room cameras, read by
   `arrival_approach.py:244-253, 437-443`). **B1.**
6. **Day-1 seed table**: prior's absent bucket `_other` gives every unseeded state the same LR; Bluetooth home (1.91)
   scores below away (2.29); approach = ring = far (2.89). Training-side; §6 I2.
7. **No episodes while the allowlist is empty**: `arrival_approach.persons()` (:266-270) evaluates allowlisted people
   only. **B2e.**
8. **Steady vehicle-on blocks every close**: INV-G3(d) blocks on any `on` leg (`security_garage_auto.py:545-554`). A
   ratgdo32 laser reads `on` the whole time a car is parked, so every close (D1, sweep, B3) would block at Wigton. **B1d.**
9. **Rev-1 restart claim was false**: the ring/episode id is `uuid.uuid4()` (`arrival_approach.py:189`), not persisted;
   after a restart only `boot_blackout` (auto mode only, `AUTO_OPEN_EPISODE_MAX_S` after setup, :1494-1498) and the
   persisted per-door `_last_open_at` protect. **INV-C2 is restated on those (§4).**
10. **The sweep already closes at both houses.** `lock_check_interval` defaults to 30 min (`security.py:561`,
    `__init__.py:3854`); open garage doors are queued `(garage_id, "sweep", False)` behind `close_blockers`
    (`security.py:2093-2105`) with `SECURITY_LOCK_RETRY_CAP` 3 (`const.py:4467`). Rev 1 called it "hourly" and implied it
    covers the shut-by ask; it does not (it fires all day, on a period, not at a household time). §1.6 and T13.

### 1.4 Prior-art scan: REUSE or BUILD
| Piece | Verdict | Existing symbol |
|---|---|---|
| Exterior camera set | REUSE | `CONF_PERIMETER_CAMERAS` (`const.py:2446`) on the **integration entry**, read via `camera_census._get_integration_camera_list` (`camera_census.py:2431`, used :2830). B1 reads it there, never from CM options. `CONF_EGRESS_CAMERAS` is not exterior-safe (garage_a egress camera is inside). |
| Interior camera set | REUSE | every room's `CONF_ROOM_CAMERAS` (`const.py:1600`), resolved through `CameraResolver.resolve_operator_declaration` sibling matching as `_camera_legs` does (`security_garage_auto.py:238-250`), so a Protect camera and its Frigate `_2` twin are one camera |
| Approach camera list (which cameras watch the approach to which door) | **BUILD** `CONF_GARAGE_APPROACH_CAMERAS`, per door: `{cover_entity: [camera...]}` (rung 2, CM Security) | grep `APPROACH_CAMERA|DRIVEWAY|EXTERIOR_VEHICLE` = 0. `CONF_DOOR_GROUPS` (`const.py:3415`) maps camera stems to a group string, not a cover. Per door because an exterior car at Garage A's apron says nothing about Garage B. |
| Camera vehicle legs | REUSE | `CameraResolver.resolve_detection_legs(cam, "vehicle")` (:253) |
| Opener in-bay vehicle sensor | REUSE pattern | device-scoped registry lookup by `original_name` as `closing_delay_s` (:205-234); NEW rung-1 set `GARAGE_IN_BAY_VEHICLE_ENTITY_NAMES` |
| Edge-only vehicle blocking | REUSE | `GARAGE_VEHICLE_CLEAR_S` 20 (`const.py:4503`) |
| Resident definition | REUSE `SecurityLockRegime._is_resident` (`security_lock_regime.py:597`): `person.*` not in `CONF_SECURITY_LOCKOUT_EXCLUDED_PERSONS`. Chosen over `presence._residency_residents` (:5337, can be None while unresolved, display-name mapping) and a bare excluded-list read, because the security coordinator already owns it and it is deterministic at setup. Extract to a module function shared by both callers (no second copy). |
| Door binding, in-car entities, car Bluetooth name | REUSE surface, BUILD three keys | People screen: `CONF_PERSON_PROFILES` (`const.py:5775`), `person_profiles.PROFILE_KEYS` :50, `merge_profile_save` :285-326 (unknown keys coerced with `bool()` today, so new keys need explicit branches), `validate_profile` :329 |
| Existing device-assigned in-car list | REUSE (kept as fallback) | `CONF_PERSON_IN_CAR_ENTITIES` (`const.py:4561`) |
| Phone GPS group | REUSE + one constant | `resolve()` (:286-328), `GARAGE_GPS_SKIPPED_PLATFORMS` |
| Closing-speed filter | REUSE | `AUTO_OPEN_MIN_SPEED_KMH` 20, `AUTO_OPEN_CLOSING_SPEED_MAX_AGE_S` 300 (rung 1) |
| Approach zone for the forced location update | REUSE check first | `CONF_SECURITY_LOCKOUT_APPROACH_ZONE` (`const.py:4352`) names an approach zone for lockout. It needs a NON-passive zone (it reads person state), so it cannot double as the B2 passive ring. B2 adds passive HA zones (HA config, not URA config); no new URA key. |
| Scheduled close path | REUSE | `request_close` (:589) → `_issue_garage_command` (:631) |
| Time knob | REUSE pattern | `time.py` `EVChargeOnsetTimeEntity` (:101), `_parse_hhmm_to_time`, `TimeSelector` (`config_flow.py:7013-7021`) |
| Alert with Close button | REUSE | `_maybe_ask_close` shape (:1079-1112), `GARAGE_CLOSE_ACTION_PREFIX`, NM route (`notification_manager.py:4288-4300`) |
| Persisted per-day state | REUSE | `AutoOpenController._store` pattern (`Store`, `AUTO_OPEN_STORE_KEY` :1173); B3 adds keys to a `GarageAutoController` Store (NEW key `garage_auto_schedule`) |
| Reload-suppress | REUSE | `OPTIONS_RELOAD_SUPPRESS_KEYS` (`__init__.py:7533, 7909`) |
| Retry cap | REUSE | `SECURITY_LOCK_RETRY_CAP` 3; per-door `_close_failures` |
| Co-subject window | REUSE | `GARAGE_OPEN_CO_SUBJECT_S` 120 (`const.py:4624`) |

### 1.5 Identity model (F1-F5) and consumer classes
- **Produces** F5 graded "P's car is arriving at door D", for every resident and every door (B2e).
- **Consumes** F1 (`person.*`, the person's own trackers incl. iCloud3) and the person's in-car entities.
- **Exterior vehicle** = body evidence, no identity: corroborator only, never in the minimum-signal rule. **Garage
  vehicle** is not arrival evidence: close safety (edge-only) and post-open entry label.
- **Consumer classes:** D4 auto-open = access actuator; policy (allowlist, door binding, threshold, gate, one door per
  ring) lives in `open_blockers`. B3 = close actuator under INV-G3/G4/G6. Training sensor, diag ring = display.
- No F3 crossing or egress direction is read.

### 1.6 Config-first
- **B1:** no setting removes interior legs from the score without also removing them from close safety. Code.
- **B2:** location cadence is config and is **delivered this cycle** (B2g): Android High Accuracy Mode ring + car
  Bluetooth, iOS passive approach zones, iCloud3 present on each person. iCloud3 un-skip, binding, the in-car fields, the
  resident producer and go-live need code.
- **B3:** the sweep already closes open garages every 30 min at both houses where Security runs (§1.3 #10), behind
  INV-G3, cap 3 a day. It is a periodic all-day closer, not a "shut by 23:00" rule: it can close at 14:00 and give up for
  the day after 3 failed tries, and the household cannot choose the time. An HA automation would bypass INV-G3/G4/G6 and
  the training ledger. Code needed for B3. Whether Wigton should also get the sweep and D1 is T13.
- **B4:** config only.

---

## 2. Marginal-benefit decomposition
- **B1:** correctness. Exterior cameras lead the manual open by a median 3-7.5 s (D0), after Bluetooth; they buy coverage
  at the door, not lead. No model/colour/plate.
- **B2:** the large lever for "no Bluetooth wait" is location cadence, which is config, so it is a deliverable, not a
  footnote. Code margin: count iCloud3, express in-car, one door per arrival, start scoring at day 0. The arm-then-fire
  scheduler is priced in T2, not built.
- **B3:** one daily attempt + bounded retry + one alert, through the existing helper. No curfew (T3).

---

## 3. Does anything wait for Bluetooth today? (measured)

**Code: no path requires Bluetooth** (gate default `("in_car",)` `const.py:4568`; ring opens on GPS or BLE
`arrival_approach.py:492-495`; `open_blockers` never reads `house_ble`).

**What holds the open back:** (1) allowlist empty and training at zero episodes, so nothing can open (B2e, B2h);
(2) in-car evidence exists for one phone of four at Madrone (B2d, B2g); (3) fix cadence near home.

The door needs about **15 s** (13 s travel, D0 §2, + 1.2 s command latency, D0 §4).

| Signal | Fires on | Lead before manual open, median | Beats 15 s? |
|---|---|---|---|
| House BLE home edge | 95 % | 10 s (max 26 s) | under half the time |
| Phone ≤ 500 m / zone edge (app or iCloud3) | 54 % (20/37) | app 16 s, iCloud3 21 s | about half of those: roughly 25-33 % of all arrivals |
| Phone crossing 1000-1500 m | 51 % within 900 s | 2.5-3 min | yes |
| Car telematics | 0/24 in window | +2.5..+12 min after | never |
| Exterior camera car | 50 % | 3-7.5 s | no |

**Measured share today:** on about **half of Madrone arrivals there is no phone fix between 1.5 km and the door** (HA app
fix gap median 28 s, p90 78 s inside 2 km), so without the B2g levers the decision would rest on Bluetooth on roughly
**45-55 %** of arrivals and the driver waits a few seconds. That share is **T11**, an explicit operator tradeoff, with
B2g as the attack and B2f's trip-wire as the measure.

**Levers delivered this cycle (B2g):** Android High Accuracy Mode inside a ring + car Bluetooth (5 s fixes, about 70 m
at 50 km/h); iCloud3 15 s cadence inside 2 km (B2a); iOS passive approach zones at ~300 m and ~800 m so a region crossing
wakes the app for a fix. Whether passive zones get iOS geofences is **unverified** (research report says iOS registers a
region per zone; passive handling is not stated) and iOS caps monitored regions (20 per app); both are B0 #6 items, and
if passive zones get no geofence the fallback is the 1.5 km High Accuracy ring on Android only, stated in T11.

---

## 4. Falsifiable invariants

INV-G1..G6 carry over unchanged; reviewer D re-checks them over the whole surface.

- **INV-C1 (only exterior vehicle evidence reaches the open decision).** No vehicle leg of a camera that is, after
  `resolve_operator_declaration` sibling matching, a member of ANY room's `CONF_ROOM_CAMERAS`, no entity on a configured
  garage cover's registry device, and no leg of a camera outside the integration entry's `CONF_PERIMETER_CAMERAS` can
  change any (person, door) score, gate or ring. A camera in both lists is interior. Falsify: a config where such a leg
  (incl. a Frigate `_2` twin of a room's Protect camera) raises a score.
- **INV-C2 (one door per arrival).** Within one ring (arrival episode) for person P, URA sends at most one `open_cover`
  across all doors, by auto-open, prompt-Yes or the fail-safe, and only to a door in P's effective binding. Across a
  restart the guarantee rests on (a) `boot_blackout` (no auto-open for `AUTO_OPEN_EPISODE_MAX_S` after setup) and (b) a
  persisted per-person `last_open_at` across doors: no second open for P within `AUTO_OPEN_EPISODE_MAX_S` of P's last
  open on any door. Falsify: two doors, P bound to both, both scores pass → two opens; or a restart at t+60 s that opens
  the second door.
- **INV-C3 (scheduled close is just another close).** Every B3 close is `request_close(D, "schedule")` with
  `alert=False`, so INV-G3/G4/G6 apply and observation mode logs only; the timer fires once per local day; at most one
  B3 alert per door per local day, persisted across restart; no catch-up run on a day whose run already happened. Blank
  time = no timer, byte-identical to v5.109.0. Falsify: a close while an INV-G3 blocker holds; 60 fires in one minute; a
  second alert or a second run after a restart.
- **INV-C4 (score everyone, act only for the allowed).** The producer scores every resident (one definition, §1.4)
  against every configured door. `open_blockers` refuses unless the person is allowlisted AND the door is in the person's
  effective binding AND INV-C2 holds; the prompt path checks the same blockers. Falsify: a non-allowlisted or unbound
  person's passing score sends an open or a prompt.
- **INV-C5 (no Bluetooth dependency).** No default gate, ring rule or blocker references `house_ble`. Falsify: in-car
  on, phone near, no BLE tracker, score ≥ threshold, no open at that evaluation.
- **INV-C6 (a parked car never blocks a close).** A garage-vehicle entity that has been steady `on` for longer than
  `GARAGE_VEHICLE_CLEAR_S` does not appear in `close_blockers`; only an edge (on or off) within `GARAGE_VEHICLE_CLEAR_S`
  blocks. Falsify: laser `on` for an hour, garage otherwise clear, close refused with `vehicle:`.

---

## 5. Producer and consumer checks (incl. fire check)

| Value | Producer | Fired? | Consumers |
|---|---|---|---|
| `exterior_vehicle` (replaces `camera_vehicle` in the score) | `on` if a door's approach-camera vehicle leg is `on` or went off < `AUTO_OPEN_VEHICLE_RECENT_S` | D0: 355 car hops / 7.35 d at doorbell_lite, 199 with no open in 10 min (noisy) | score + ring re-eval (access); diag attr |
| `garage_vehicle` (renamed `_DoorInputs.vehicle`) | room-camera vehicle legs + in-bay sensors on the cover's device | Madrone: 0 sources today | `close_blockers` (d) edge-only (safety); `_watch_entry` :1827 (training label); D2 wait |
| `phone_gps` | best state across the person's trackers incl. iCloud3; closing speed per tracker | app 13 zone edges / 7.35 d; iCloud3 30 | score, ring, gate |
| `in_car` | profile entities, else device-assigned; Android BT = car name in connected-devices attribute | 57 onsets (Oji only) | gate, score, readiness nag |
| Arrival score | `naive_bayes_score` | **0 evaluations since deploy** (finding; B2e) | D4, calibrator, display |
| `lead_s` (new) | `arrival_at − door_open_at` after a URA open | new | diag, Live criterion, trip-wire, offered to training |
| Schedule run (new) | daily timer, local time | new | SC decision log, NM, ledger |

**Forward trace.** exterior_vehicle → score → `_fire_open` → helper → door. garage_vehicle → `close_blockers` → every
closer; → `_watch_entry` → `note_outcome`. schedule → `request_close` → helper → read-back → retry or alert. lead_s →
trip-wire → NM.

**Trip-wires.**
1. **Schedule silent:** checked on the first SC tick after `knob_time + GARAGE_AUTO_TICK_S`; if time is set and today's
   `last_run_local_date` is not today → one page per day (persisted, see B3).
2. **Exterior vehicle silent:** approach cameras configured, 0 `on` edges in `GARAGE_TRIPWIRE_WINDOW_D` (7) while ≥
   `GARAGE_TRIPWIRE_MIN_ARRIVALS` (3) manual arrivals → page.
3. **Lead share:** over the last `GARAGE_LEAD_WINDOW_D` acted arrivals window, if ≥ `GARAGE_TRIPWIRE_MIN_ARRIVALS` acted
   opens and the share with `lead_s ≥ 0` < `GARAGE_LEAD_TARGET_SHARE` → one page per window naming the per-person share.
4. **D3 trip-wire** (:1900-1926) counts every resident's arrivals; its page text "allowlisted people" (:1915, :1926) is
   rewritten to "residents".

**Emission sites (reviewers re-run):** `git grep -n "open_cover\|close_cover\|set_cover_position\|stop_cover\|
request_close(" custom_components/`. Garage closers: `security.py:881` (sweep/lockdown drain), `notification_manager.py:
4299` (operator Close), `security_garage_auto.py:625` (lockdown retry), `:1022` (D2), `:1072` (D1), `:1872` (no-entry).
Opens: only `_fire_open` → helper. **Added:** one closer (B3). Open key-building sites changed by B2b (all must use the
per-person ring key): `async_consider` :1593, `_prompted` / `_prompt_hint` :1604 / :1613 / :1655, explicit-door arriving
path :1648 / :1673, `async_handle_action` :1666, `async_im_arriving` :1686.

---

## 6. Training interface (DECISION-TRAINING-MODE-1 owns the design; this is what this cycle needs)

Operator framing applies: training is fast setup calibration for hard per-house questions, not a gate to sit through.
This cycle does **not** depend on the old 30-hit / 21-day graduation.

- **I1 (unchanged):** `result("garage_open")` → `state`, `threshold`, `lr_table`, `table_version`; D4 acts only in
  `{graduated, operator_accepted}`.
- **I0 (required for day-0 go-live, T12):** a way to reach `operator_accepted` at setup with a default threshold and the
  seed table, without first passing through `declined` (`accept_offer` today requires `DECLINED` + an offer,
  `decision_calibration.py:1157-1165`), OR a day-0 fit from recorder history. The training rewrite chooses the mechanism;
  this cycle calls whatever it exposes from the Security options "Turn on auto-open" action. If the rewrite has not
  landed when this cycle builds, B2h adds the minimum: `accept_default(decision_id, threshold)` that sets
  `operator_accepted` with `GARAGE_OPEN_DEFAULT_THRESHOLD`, written so the rewrite can replace it.
- **I2 (requested):** map the prior's absent counts to the non-present states; estimate state LRs from "seen at any point
  in the episode", not the peak snapshot only (`decision_calibration.py:582-587`), so early states can earn weight.
- **I3 (offered):** `lead_s` per acted episode.
- **Label noise to know about:** with every resident scored, a passenger riding in the driver's car produces a positive
  episode too; `GARAGE_OPEN_CO_SUBJECT_S` (120) already folds co-subjects, and the rewrite should keep that.
- **Ledger reset:** B1 bumps `SCORE_FN_VERSION` to `arrival_nb_v2`; the ledger resets once. Today's cost is zero
  episodes. It is not needed for anything else.

---

## 7. Deliverables

### B0: Probe (read-only, `ura-prober`; `docs/planning/AUDIT_garage_completion_b0.md`; every gate outcome is copied into the cycle README)
1. **Replay** the shipped `signals()` / `phone_gps_state()` (imported) over every manual garage open in the recorder
   window, per resident, with (i) app trackers and (ii) app + iCloud3: first `approach`, first `near`, BLE home edge, and
   when the score first reaches each grid threshold under the seed table and `GARAGE_OPEN_DEFAULT_THRESHOLD`. Share of
   arrivals with a decision ≥ 15 s before the manual open (`B0_REQUIRED_LEAD_S`).
2. **False side, after gates:** rings that would fire with no garage open in 600 s, with the in-car gate and the
   20 km/h filter applied (raw pre-gate count shown only for context); for each, the minutes the door would stand open
   before the no-entry close (`AUTO_OPEN_NO_ENTRY_S` 180) → exposure minutes a month, at ≤ 500 m and at 1-1.5 km.
3. **Entity shapes (live):** iCloud3 tracker attributes; Oji's audio_output in-car values; Omonele's BT connection
   attribute key and value format; `android_auto` and `detected_activity` states.
4. **Vehicle legs:** each garage room's camera vehicle legs and how long they stay `on` with a parked car.
5. **Live config:** required-signals value, allowlist, calibrator state, perimeter camera list (integration entry).
6. **Zone wake (live, iPhone):** after adding a passive test zone, does the iOS app register a geofence (app's zone list /
   `last_update_trigger` on crossing), and the latency from crossing to the fix landing; count existing zones vs the
   20-region iOS limit. **Android:** with High Accuracy Mode limited to the 1.5 km ring, the time from ring entry to the
   first 5 s fix.
- **Gates:** **B2a** GO if (ii) raises the ≥ 15 s share by ≥ 10 points over (i) or Jaya/Ziri gain any coverage.
  **T2 input:** after-gate false rings/month and exposure minutes at each distance. **B2g iOS zones** GO if #6 shows
  geofence wake; else iOS zones are dropped and T11 is restated.
- **Discriminates:** non-zero rows for both tracker sets or the replay failed; zero rings in #2 means the ring rule was
  not applied.

### B1: Exterior-only vehicle evidence for the open decision; edge-only for close
- **B1a** `_DoorInputs.vehicle` → `garage_vehicle` (room-camera legs + in-bay sensors on the cover's device via
  `GARAGE_IN_BAY_VEHICLE_ENTITY_NAMES`). Readers (`close_blockers` (d), `_watch_entry`, D2) move to it.
- **B1b** `_DoorInputs.exterior_vehicle` per door: legs of `CONF_GARAGE_APPROACH_CAMERAS[door]` that are in the
  integration entry's `CONF_PERIMETER_CAMERAS` and are not, after sibling matching, any room's camera. A rejected camera
  is dropped with one WARNING and counted on the snapshot.
- **B1c** `arrival_approach`: `camera_vehicle` → `exterior_vehicle`; `SCORE_FN_VERSION = "arrival_nb_v2"`.
- **B1d (INV-C6, from day one):** `close_blockers` (d) blocks only on a garage-vehicle state CHANGE within
  `GARAGE_VEHICLE_CLEAR_S`; steady `on` does not block. The opener photo-eye remains the last line. `_watch_entry` and D2
  read edges already.
- **B1e config flow:** the required-signals selector drops the camera option, and its form DEFAULT drops a stored
  `camera_vehicle` so the next save is clean. The stored REQUIRED value is never cleaned on load: a stored
  `camera_vehicle` keeps failing closed and pages "re-save the garage open settings" once a day until re-saved (intended
  cadence). `CONF_GARAGE_APPROACH_CAMERAS` is NOT on the reload-suppress list (a reload rebuilds `_inputs_cache`).
- **Verify:** interior leg (incl. a `_2` twin) never scores; approach leg scores for its own door only; parked car
  steady-on does not block a close; a car edge does.
- **Tests:** `test_interior_vehicle_leg_never_scores`, `test_frigate_twin_of_room_camera_is_interior`,
  `test_exterior_vehicle_leg_scores_own_door_only`, `test_camera_in_room_and_perimeter_is_interior`,
  `test_non_perimeter_approach_camera_dropped_and_warned`, `test_perimeter_list_read_from_integration_entry`,
  `test_inbay_steady_on_does_not_block_close`, `test_vehicle_edge_within_clear_blocks_close`,
  `test_garage_vehicle_still_labels_entry`, `test_in_bay_sensor_resolved_by_device`,
  `test_legacy_required_camera_fails_closed_and_pages_daily`, `test_form_default_drops_legacy_camera`,
  `test_score_fn_version_bump_resets_once`.
- **Discriminates:** the interior test fails on shipped code and on a rename-only build; the twin test fails on a raw
  entity-id filter; the steady-on test fails on shipped code.
- **Live:** one ledger reset on deploy and none after a later restart; snapshot `arrival_exterior_vehicle_sources` lists
  only perimeter cameras (empty at Wigton); B3's first Madrone run is not blocked by a `vehicle:` blocker while a car is
  parked.

### B2: Early open without a Bluetooth wait
- **B2a (T1, B0 gate):** `GARAGE_GPS_SKIPPED_PLATFORMS = frozenset()`; closing speed per tracker (one series per tracker
  entity, its own `last_updated`); group value = best state across trackers (INV-G5 holds).
- **B2b (binding in the consumer, INV-C2/C4):** profile key `garage_doors`. Effective binding = profile list if set, else
  every configured door. Producer scores every door regardless. `open_blockers` adds `door_not_bound` and
  `multi_door_person` (auto mode only: an auto-open needs exactly one effective door; several → prompt instead).
  Once-per-ring key = `f"{person}|{ring}"` at every site in §5's list; `_last_open_at` becomes per person (persisted) for
  the INV-C2 window, kept per door for the existing hold-off. Fail-safe ("I'm arriving") writes the per-(person, ring)
  key. **No-door fail-safe with several bound doors:** ONE message with one button per bound door
  (`arrive|<person>|<door>`); the first tap consumes the ring key, later taps are refused `episode_already_opened`.
- **B2d (in-car):** profile keys `in_car_entities` (selector `binary_sensor`, `sensor`, `input_boolean`) and
  `car_bluetooth` (list of car Bluetooth names/addresses). Order: profile list, else device-assigned
  `CONF_PERSON_IN_CAR_ENTITIES`. An Android BT-connection sensor reads `on` when a `car_bluetooth` value appears in its
  connected-devices attribute (key confirmed by B0 #3). `person_profiles`: add the three keys to PROFILE_KEYS, explicit
  branches in `merge_profile_save` (lists of strings, never `bool()`), checks in `validate_profile` (doors must be
  configured covers).
- **B2e (INV-C4):** change `arrival_approach.persons()` (:266) to every resident (extracted `_is_resident` rule) with ≥ 1
  GPS tracker; residents with no profile are scored. Do NOT touch `AutoOpenController.persons()` (:1272), which feeds
  the `not_allowlisted` blocker (:1484) and the guard at :1583.
- **B2f (lead + trip-wire):** after a URA open record `door_open_at` (cover reaches `open`) and `arrival_at` (first of
  garage vehicle edge, person home edge, BLE home); `lead_s = arrival_at − door_open_at`; on `last_open`, diag ring,
  decision-log record; trip-wire 3 (§5).
- **B2g (location levers, applied this cycle at Madrone; operator does the phone-side taps, the build ships the
  runbook and checks):** Omonele and any Android: High Accuracy Mode with zone trigger ~1500 m AND car Bluetooth. iPhones:
  passive HA zones `approach_300` / `approach_800` around home (`passive: true`; never active, which would change
  `person.*` state and trip every away reader) if B0 #6 passes. iCloud3 tracker on each iPhone `person.*`. URA reads a
  passive zone only through the tracker fix it causes; no URA key.
- **B2h (go-live, T12):** Security options gain "Turn on garage auto-open": sets the allowlist and calls I0 so the
  decision is `operator_accepted` at `GARAGE_OPEN_DEFAULT_THRESHOLD` from that moment; the in-car minimum signal and
  every INV-G2 blocker still apply; the no-entry close (180 s) contains a false open. Training keeps learning and may
  move the threshold later.
- **Tests:** `test_icloud_tracker_counts_as_phone_gps`, `test_icloud_and_app_fixes_no_spurious_approach`,
  `test_icloud_adds_no_second_group`, `test_unbound_person_scored_on_every_door`, `test_door_not_bound_blocks_open`,
  `test_two_doors_one_arrival_one_open`, `test_prompt_yes_second_door_same_ring_blocked`,
  `test_failsafe_multi_door_one_message_n_buttons`, `test_failsafe_writes_person_ring_key`,
  `test_ring_key_spans_doors_within_run`, `test_restart_second_door_blocked_by_person_last_open`,
  `test_boot_blackout_drill` (mutation: disable `boot_blackout`, the person-window test still holds),
  `test_profile_new_keys_round_trip`, `test_merge_profile_save_keeps_lists`, `test_validate_profile_rejects_unknown_door`,
  `test_input_boolean_in_car_from_profile`, `test_bt_count_sensor_car_present_is_on`,
  `test_bt_count_sensor_with_earbuds_is_off`, `test_non_allowlisted_resident_scored_not_opened`,
  `test_non_allowlisted_resident_no_prompt`, `test_resident_without_profile_scored`,
  `test_autoopen_persons_unchanged`, `test_phone_only_arrival_opens_at_near_without_ble`,
  `test_lead_recorded_after_open`, `test_lead_share_tripwire_pages_once`, `test_accept_default_goes_live`,
  `test_d3_tripwire_text_says_residents`.
- **Discriminates:** two-doors test fails on shipped code; mixed-tracker test fails on a shared speed series; earbuds
  test fails on count > 0 = on; restart test fails if only the uuid ring key is relied on.
- **Live:** at Madrone within a day, `arrival_evaluations_total` > 0 and episode counts grow for every resident with the
  allowlist empty (0 today). After go-live (T12): **≥ `GARAGE_LEAD_TARGET_SHARE` (default 60 %) of acted arrivals have
  `lead_s ≥ 0` within 7 days**, read from the diag ring; Jaya/Ziri show `phone_gps` other than `unknown` (if B2a ships);
  one Android drive shows a 5 s fix cadence inside the ring.

### B3: Shut-by-time daily close
- **Knob** `CONF_GARAGE_SHUT_BY_TIME` (`HH:MM[:SS]`, local; blank = off): options `TimeSelector` + `time.ura_garage_shut_by`
  (pattern `time.py:101`, `_parse_hhmm_to_time`); on the reload-suppress list; a change re-arms the timer and never fires
  retroactively.
- **Timer:** `async_track_time_change(hour=h, minute=m, second=s)` with all three set (second=None means every second).
  Persisted in a `GarageAutoController` Store: `last_run_local_date`, `alerted_local_date[door]`,
  `silent_paged_local_date`.
- **Run** (for each configured door reading `open`): `request_close(D, "schedule")`, `alert=False`. Outcome table:

| `request_close` result | Action |
|---|---|
| close issued, read-back `closed` | done for today |
| door already closed / not open | done for today |
| refused by an INV-G3 blocker (occupied, recent, vehicle edge, hold-off, input) | keep retrying on each SC tick |
| refused: observation mode | one decision-log row, done for today |
| hard refusal (door unhealthy/stuck, unverified platform, retry cap reached) | alert now |
| command sent, read-back not `closed` (helper pages `close_failed`) | that page counts as today's alert; stop |
| still blocked at `GARAGE_SHUT_BY_ALERT_AFTER_MIN` | alert now, keep retrying to window end |
| window `GARAGE_SHUT_BY_RETRY_WINDOW_MIN` ends | stop for today |

- **Alert:** one per door per local day (persisted), "Garage A is still open after the 23:00 close (reason)", with the
  existing Close action (tap = `request_close(D, "operator_button", alert=True)`).
- **Retry state** (`_schedule_pending: {door: deadline}`) lives on `GarageAutoController`; `async_tick` calls
  `_run_schedule_retries(now)` before the `auto_close_enabled` return (B3 is independent of that switch, T4); teardown
  cancels the timer and clears the state. B3 retries count against the same per-door `_close_failures` /
  `SECURITY_LOCK_RETRY_CAP` as other closes (a held door spends no try, as in the sweep).
- **Restart catch-up:** at setup, if the knob time passed today less than `GARAGE_SHUT_BY_RETRY_WINDOW_MIN` ago AND
  `last_run_local_date` ≠ today AND the door is open → run once. If today's run already happened, never re-run (a door
  opened after the close stays open: no curfew, T3).
- **Silent trip-wire:** on the first tick after `knob_time + GARAGE_AUTO_TICK_S`, if `last_run_local_date` ≠ today → one
  page per day (persisted).
- **Tests:** `test_schedule_fires_once_per_day`, `test_schedule_closes_open_door_at_time`,
  `test_schedule_respects_occupancy`, `test_schedule_respects_holdoff_then_closes`,
  `test_schedule_retries_until_window_end`, `test_schedule_alert_once_per_door_per_day_across_restart`,
  `test_schedule_hard_refusal_alerts_at_once`, `test_schedule_close_failed_counts_as_alert`,
  `test_schedule_observation_one_row`, `test_schedule_blank_registers_no_timer`,
  `test_schedule_knob_change_rearms_not_retroactive`, `test_schedule_local_time_not_utc`, `test_schedule_dst_day`,
  `test_schedule_restart_catch_up_inside_window`, `test_schedule_restart_skips_if_already_ran`,
  `test_schedule_independent_of_auto_close_switch`, `test_schedule_shares_retry_cap`, `test_schedule_teardown_clears`,
  `test_schedule_tripwire_silent_day`, `test_schedule_close_noted_in_training_ledger`; real `SecurityCoordinator`
  through the real CM.
- **Discriminates:** `fires_once_per_day` fails on a build without `second=`; `respects_occupancy` fails on `alert=True`;
  `skips_if_already_ran` fails on a build that does not persist the date.
- **Live:** set the time 2 min ahead at Madrone with Garage B open and clear → one decision-log row `garage_close`
  reason `schedule` and the cover `closed` within `GARAGE_CLOSE_READBACK_S`; restart after → no second run; restore knob.

### B4: Wigton enablement runbook (config only; new section in `RUNBOOK_wigton_ura_reenable.md`)
Prerequisites: T8 (Security on at Wigton vs perimeter paging, household Q18) and T13 (sweep/D1 at Wigton).
1. Fit the ratgdo32 disco; adopt in ESPHome; cover `platform` `esphome` (INV-G6) and `device_class` `garage`.
2. Opener device in a `Garage` area; URA Garage room on it; ratgdo motion in `motion_sensors`. The laser is picked up as
   a garage-vehicle input automatically (edge-only, INV-C6); never add it as occupancy.
3. CM Security: add the cover to garage entities. Per T13, set `switch.ura_security_garage_auto_close` and the sweep
   interval to the household's answer (rev 1 left both on by default, which closes the garage all day).
4. Opener device: Closing Delay (5-10 s); calibrate "Vehicle distance target" with the car parked.
5. People screen, Omonele: `garage_doors` = the cover; `in_car_entities` = `binary_sensor.omonele_android_android_auto`
   and/or the BT-connection sensor with `car_bluetooth` = her car's name as B0 read it. Phone: Nearby devices + Physical
   activity permissions; High Accuracy Mode ring ~1500 m AND car Bluetooth.
6. Shut-by time on `time.ura_garage_shut_by`.
7. Auto-open: per T12 at setup; ask-prompt per T9.
- **Live (when fitted):** cover resolves as discrete; first close (empty or schedule) logged through the helper; laser
  shows as a garage-vehicle source, not occupancy; parked car does not block the shut-by close; Omonele's in-car flips on
  one drive.

---

## 8. Knobs

| Knob | Default | Rung | Why / kill |
|---|---|---|---|
| `CONF_GARAGE_APPROACH_CAMERAS` (per door) | empty | 2 CM Security | per-house hardware; empty = no camera evidence |
| `GARAGE_IN_BAY_VEHICLE_ENTITY_NAMES` | `{"vehicle detected"}` | 1 | integration-declared names; review-only |
| `GARAGE_VEHICLE_CLEAR_S` | 20 | 1 REUSED | edge window for close blocking |
| `AUTO_OPEN_VEHICLE_RECENT_S` | 30 | 1 REUSED | exterior recency |
| `GARAGE_GPS_SKIPPED_PLATFORMS` | `frozenset()` | 1 REUSED | T1; `{"icloud3"}` restores the skip |
| `AUTO_OPEN_MIN_SPEED_KMH` / `_CLOSING_SPEED_MAX_AGE_S` | 20 / 300 | 1 REUSED | approach filter |
| profile `garage_doors` | unset = every door | 2 People | per person |
| profile `in_car_entities`, `car_bluetooth` | empty | 2 People | per person; empty BT list = BT sensor never in-car |
| `GARAGE_OPEN_DEFAULT_THRESHOLD` | from B0 #1 (the lowest grid threshold whose after-gate false rate ≤ the target); NEW | 1 | access threshold before training moves it; review-only |
| `GARAGE_LEAD_TARGET_SHARE` | 0.6 | 1 NEW | trip-wire target; 0 = trip-wire off |
| `GARAGE_LEAD_WINDOW_D` | 7 | 1 NEW | trip-wire window |
| `CONF_GARAGE_SHUT_BY_TIME` | blank both houses (T5) | 3 Time entity + options | household rule; blank = kill |
| `GARAGE_SHUT_BY_RETRY_WINDOW_MIN` | 60 | 1 NEW | bounds retries |
| `GARAGE_SHUT_BY_ALERT_AFTER_MIN` | 15 | 1 NEW | unloading grace |
| `SECURITY_LOCK_RETRY_CAP` | 3 | 1 REUSED | shared close cap |
| `GARAGE_TRIPWIRE_*` | 3 / 7 | 1 REUSED | trip-wires |
| `B0_REQUIRED_LEAD_S` | 15 | probe | 13 s travel + 1.2 s |
| `AUTO_OPEN_NEAR_M` | 500 | 1 REUSED | change is reviewed |

---

## 9. Non-goals, each with a revival trigger
- **Arm-then-fire scheduler (open at 1-1.5 km at predicted ETA).** Revives when B0 #2 (or a later probe) shows after-gate
  false opens at that distance ≤ the monthly target with exposure the operator accepts under T2, and lead ≥ 60 s on ≥ 30 %
  of arrivals.
- **Plate / model / colour.** Revives at ≥ 30 % arrivals with ≤ 2 s latency (D0: 0 %).
- **Camera in the minimum-signal rule.** Revives never by default (operator: optional); only per house on request.
- **Training changes.** Owned by DECISION-TRAINING-MODE-1; I0/I2/I3 are requests.
- **Curfew after the shut-by time.** Revives if a household asks for doors opened later that night to close (T3).
- **NM person-targeted prompts.** Revives when Wigton auto-open goes live (B4 step 7); until then Omonele has no prompt
  or fail-safe of her own (T9).
- **Departure fast-close from car Bluetooth disconnect or the ratgdo laser "vehicle leaving".** Revives when the ratgdo32
  is fitted (B4): the laser gives a direction-bearing exit within 5 min of a door change.
- **Relay (non-cover) openers.** Revives on the first house that has one.
- **Room-rule chained routes to a garage** (INV-G1 residual). Revives if a rule targets a garage cover.

---

## 10. Tier
**Tier 3.** Access actuator policy changes (who, which door, when it goes live, INV-C2/C4), a new evidence filter on the
access score (INV-C1), a change to close safety (INV-C6) and a new closer on the shared helper (INV-C3); failure mode is
one missed site. Plan: two plan reviews + framing G (done on rev 1; rev 2 re-review). Build: `ura-super-builder`; reviews
A/B/C(mutation)/D + G; orchestrator re-mutation of the ring-key sites, `door_not_bound`, edge-only (d) and the B3
`second=`/`alert` arguments; operator checkpoint before deploy.

---

## 11. What the builder will get wrong
1. One closing-speed series across trackers (spurious 180 km/h). One per tracker.
2. Removing vehicle legs everywhere. Only the score loses interior legs; close safety keeps them, edge-only.
3. Filtering exterior cameras by name, by `CONF_EGRESS_CAMERAS`, by raw entity id (misses `_2` twins), or reading
   `CONF_PERIMETER_CAMERAS` from CM options (it is on the integration entry).
4. Renaming the signal without bumping `SCORE_FN_VERSION`; silently cleaning a stored `camera_vehicle` requirement.
5. Calling the schedule close with `alert=True`.
6. `async_track_time_change` without `second=` (60 fires); UTC; parsing only `HH:MM`; firing on a knob change; timer when
   blank.
7. Holding the run-date or alert-date in memory (restart re-runs / re-alerts).
8. Gating B3 behind `auto_close_enabled` (T4 says independent; retry hook goes before that return).
9. Enforcing binding in the producer instead of `open_blockers` (training loses episodes).
10. Changing only `async_consider`'s key; the prompt, action, fail-safe and explicit-door paths keep per-door keys.
11. Trusting the uuid ring key across a restart.
12. Editing `AutoOpenController.persons()`; keep the guard at :1583 and `not_allowlisted` as they are; change only
    `arrival_approach.persons()`.
13. New profile keys falling through `merge_profile_save`'s `bool()` coercion.
14. Active (non-passive) approach zones.
15. Reading the Bluetooth-connection state as a boolean.
16. Adding the laser to occupancy, or letting a steady laser `on` block closes.
17. Touching `decision_calibration.py` beyond the minimal I0 shim, if the rewrite has not landed.
18. Fake coordinators in tests (v5.8.0 incident).

---

## 12. Operator decisions needed (none picked)
- **T1 iCloud3 into phone GPS** (Q4 premise refuted). Recommend yes.
- **T2 open timing:** ≤ 500 m (recommended) vs the parked 1-1.5 km scheduler. Priced on B0 #2's **after-gate** false
  rings/month and door-open exposure minutes under contain-and-close (no-entry close at 180 s), not the raw 29/month.
  Recommend deciding after B0.
- **T3 shut-by semantics:** close at the time + retry ≤ 60 min, no re-close of a door opened later (recommended) vs curfew.
- **T4 shut-by independent of the auto-close switch** (recommended) vs one switch.
- **T5 Madrone shut-by default:** blank (recommended) vs a time.
- **T6 multi-door people:** unbound = scored and promptable on every door, auto-open only with exactly one bound door;
  multi-door fail-safe = one message, one button per door (recommended) vs auto-open the higher score.
- **T7 Android car Bluetooth** read in code with a per-person car name (recommended) vs per-house template sensor.
- **T8 Wigton Security on** (needed for any garage action) also enables perimeter paging once cameras are configured;
  needs Q18.
- **T9 Wigton prompts:** until NM can target the arriving person, prompts go to NM's recipients (Oji). Options: ask
  confidence 0 at Wigton (no prompts, so Omonele has no prompt or fail-safe, and prompt-Yes labels stop feeding
  training) vs accept that her prompts reach Oji.
- **T10 score every resident in the background** (recommended; acting is allowlist + binding only). The version bump
  costs nothing today (zero episodes); no clock is needed.
- **T11 (NEW) Bluetooth-wait share:** without the levers, about 45-55 % of Madrone arrivals rely on Bluetooth (no phone
  fix between 1.5 km and the door), a few seconds' wait. With B2g applied the target is ≥ 60 % of acted arrivals with the
  door open before arrival (trip-wire). Decide: accept that target and the residual (iPhone-only arrivals if iOS passive
  zones do not wake the app), or require more (only the parked scheduler or a driveway camera would add more).
- **T12 (NEW) auto-open go-live:** from the "Turn on garage auto-open" action, auto-open runs at the default threshold
  immediately (operator_accepted at setup, contained by the in-car gate and the 180 s no-entry close), no training wait
  (recommended, matches "no shadow mode"), vs wait for training to graduate. Changes access behaviour, so it is yours.
- **T13 (NEW) sweep and D1 at Wigton:** enabling Security there arms the 30-min sweep and the empty-garage close, which
  close the garage all day, beyond the household's "shut by a set time" ask. Options: sweep + D1 on (Madrone behaviour);
  D1 off + sweep interval long, shut-by only (closest to the ask); or ask the household.

---

## 13. Build corrections (2026-12-20, branch `garage-completion`; code wins)

Citations re-verified during the build. Where the plan and the code disagreed, the code is recorded here and the plan
text above is NOT retro-edited (so the review trail stays legible).

| Plan says | Code (verified) | Effect on the build |
|---|---|---|
| `security_lock_regime.py:597` `_is_resident` | `def _is_resident` is at :598; the rule is now the module function `is_resident(person, cfg)` (+ `excluded_persons(cfg)`) with the method delegating | §1.4 reuse done as "extract, no second copy" |
| `camera_census._get_integration_camera_list` at :2431, used :2830 | `def` at :2827; :2431 is a caller | B1 does not call it: the exterior set is read directly from the INTEGRATION entry's `CONF_PERIMETER_CAMERAS` in `GarageAutoController._perimeter_cameras()` (same option, no cross-module private call) |
| `security.py:561`, `__init__.py:3854` sweep "30 min" | default 30 and the unit is MINUTES (`security.py:963` `timedelta(minutes=...)`); Madrone's live CM value is 60 | T13 wording unchanged; the sweep is a period, not the shut-by |
| `notification_manager.py`, `security_garage_auto.py`, `decision_calibration.py` cited without a directory | all three live under `domain_coordinators/` | none |
| `accept_offer` :1157 "requires DECLINED" | confirmed; hence the new `accept_default(decision_id, threshold, now)` (I0), callable from ANY state, called only from the Security form's turn-on action | §6 I0 |
| INV-C1 rejection rules: room camera, not perimeter, cover device | B0 §4 found `camera.garage_b_2` perimeter-listed AND in a garage area, so a third rule was added: a camera whose own area is a configured door's garage area is interior (`garage_area`). Rejections are logged once per door at WARNING and exposed as `garage_auto_rejected_approach_cameras` | INV-C1 holds with the extra rule; the plan's two-list wording was insufficient for the live config |
| B2a "iCloud3 tracker on each `person.*`" | NOT done on the HA person (coordinator 2026-12-20). Linked inside URA: People → My garage → `phone_trackers` (registry platform must be `icloud3` or `mobile_app`; validated in the form AND again in the producer). Mirror dedupe: an iCloud3 tracker whose `mobile_app` attribute names a tracker already in the person's GPS set is dropped as the same evidence source (B0 finding 2) | B2a gate GO stands; no `.storage/person` edit |
| B2b binding: "stale binding = unbound" | a `garage_doors` entry no longer configured yields NO effective doors (not "every door"); the person is scored, never acted for, until the profile is fixed | fail-closed on config drift |
| §7 B2 "auto-open only with exactly one bound door" | implemented as blocker `multi_door_person`; AND when an auto attempt is blocked only by that, the evaluation falls through to the ask prompt even above the open threshold, so a two-door unbound person is asked, not silently ignored | T6 |
| §6 (1) `accept_default` from setup/boot | never; only the explicit turn-on toggle on the Security form, which also stores `garage_auto_open_accepted_at` in CM options | coordinator note (1) |
| §6 (2) `arrival_nb_v2` hash reset drops OPERATOR_ACCEPTED | `register()` now carries OPERATOR_ACCEPTED + `accepted_t` + threshold onto the fresh record after a hash reset (cheap, done) | coordinator note (2) |
| §6 (4) override vs calibrator | `CONF_GARAGE_OPEN_MIN_CONFIDENCE` still wins; the source in effect is exposed as `garage_auto_open_threshold_source` (`operator_min_confidence` / `calibrator` / `default`) | coordinator note (4) |
| B3 catch-up "no catch-up on a day whose run already happened" | enforced in `async_run_schedule` (persisted `last_run_local_date`), the catch-up only checks the window; one site, not two | INV-C3 unchanged |
| `_schedule_try` outcome table `already_*` | unreachable by construction (both callers filter on the door's state synchronously before calling); kept as a defensive row, not mutation-anchored | review note |

### 13.1 Review fix-up (2026-12-20, reviews A / B / D / G; commit 6bc7c0cf0)

| Finding | Plan said | Decided / built |
|---|---|---|
| G-HIGH-1 | §7 B2 test `test_phone_only_arrival_opens_at_near_without_ble`; B2h "the in-car minimum signal ... still appl[ies]" | Operator: "the phone will be all we have in some cases"; misses go to "fail-safe + ask prompt". Built: the minimum-signal rule gates the AUTO open only; when it is the only blocker (alone or with `multi_door_person`) the ask prompt goes out. The prompt's own rule is the access class: phone GPS (approach/near/home) or house BLE home must be present; camera-only never prompts. The planned test is replaced by `test_phone_only_arrival_is_prompted_not_opened` (named for what it asserts: prompt, not open) + `test_camera_only_evidence_never_prompts`. The default rule stays `("in_car",)`; the per-house choice (G) is the operator's at the checkpoint, with the README runbook for producing in-car per person |
| A2 / D-L3 | §13 "falls through to the prompt ... the operator picks by answering" | the prompt named ONE door. Built: `_send_door_choice` generalised (`verb`, `with_no`, title/message/location); the multi-door prompt sends one Yes per closed effective door + No; `async_handle_action` spends every (person, door) hint sharing the episode hint on the first answer, so one label and one open per arrival |
| B-M3 / D-M1 / A6 | §6 I0 "called only from the Security form" | `accept_default` now runs after `if not errors` (lock / lockout / exclude checks), `accepted_at` stored in the same save; no calibrator in `hass.data` = `garage_turn_on_failed` (was a silent drop) |
| A1 / B-M2 / D-L1 | B3 "silent-timer trip-wire" | the run record carries `last_run_outcome`; stamped without a close when the knob is set to a time already past today (`set_after_time`), when the catch-up finds every door closed (`catch_up_all_closed`), when HA returns after the window (`catch_up_window_missed`); timer fire = `fired`, inside-window catch-up = `catch_up` |
| D-M2 | "a knob change never fires retroactively" | the catch-up runs only when the persisted `armed_time` equals the knob at setup; otherwise `set_after_time`. Consequence: the FIRST boot after this upgrade with a time already set (no `armed_time` in the store) does not catch up on that day; both houses are blank (T5) so nothing is affected |
| D-M3 | "never re-run" (plan did not price a restart inside the retry window) | pending `{door: {deadline, since}}` persisted in the schedule store on every change; restored on load when `now < deadline`, dropped otherwise; the 15-min alert counts from `since` (the run), not the boot. "Never re-run" still holds (one run per local day) |
| B-M1 / A5 | time entity "re-armed on the 30 s tick" | the entity re-reads `entry.options` on `SIGNAL_SECURITY_ENTITIES_UPDATE`; the controller dispatches that signal from `_arm_schedule` when the armed value changes (so a form edit shows within one tick). Not wired into `__init__._apply_in_place` (hot file; one site in the controller instead) |
| A7 | B2b "stale binding ... fail-closed" | the People form refused `cover.gone` on an explicit pick but an untouched re-save stored "unset" = every door. Built: when every stored bound door is stale and nothing replaces it, the save is refused with `people_garage_doors_stale` (placeholder `stale_doors`), the stale binding kept. A person with NO binding clearing the field still stores unset |
| A3 | "alerts once per door per day" | keyed on the RUN's local date (`since`), not the alert's |
| A4 | `async_track_time_change` daily | HA's `find_next_time_expression_time` skips a pattern inside the spring-forward gap for the whole day (verified in `homeassistant/util/dt.py`). Built: `_knob_today` reports `exists`; on a gap day the tick runs the schedule once the WALL clock passes the time (`_knob_passed`, first valid minute after the gap), outcome `dst_gap_tick`; the trip-wire uses the resolved instant |
| A8 | - | `_stored_dt` guards `fromisoformat` on `last_open_person` / `last_open_at` (absent + one WARNING per field) |
| B-L1 | - | the not-sent rollback of `last_open_person` is re-saved to the store |
| B-L2 | - | `AutoOpenController.tick` expires lead watches older than `GARAGE_OPEN_REVERSAL_WINDOW_S` and cancels their door listener |
| D-L2 | "close_failed counts as today's alert" | also the other order: the helper's `close_failed` page is suppressed for a door whose shut-by alert already went out for a run dated today (`_schedule_alerted_today`). A close_failed from another closer on the same day is suppressed too (one notice per door per night) |
| D-L4 | §9 "camera in the minimum-signal rule ... per house on request" | `exterior_vehicle` removed from the selector options; `GARAGE_HAND_SET_REQUIRED_SIGNALS` (rung 1) names it; a hand-set value is dropped from the rendered default (Submit not blocked) and re-added on save, so it survives form saves and can only be set or removed by hand |
| D-L5 | INV-C5 "no gate or blocker reads house_ble" | wording only: `_evidence_present`, `_prompt_evidence` and the ring rule READ `house_ble` as an OR alternative; no path REQUIRES it. Not changed |
| G MED-1 / MED-2 / LOW-1 | §8 threshold from the B0 grid; B2g a B0 gate; levers "applied this cycle" | README now says 0.80 comes from the seed prior (grid not run), B2g is a post-deploy operator test pending the operator's OK, and carries a Madrone runbook for producing in-car per person |

### 13.2 INV-C1 relaxed (2026-12-21, branch `garage-approach-designation`)

Operator, verbatim: "A and B. It is an outside camera as well as ingress/egress. Sits outside the garage. The g5 camera sits high on the roof suffit and watches that back driveway and is also a candidate. Make sure B does not change how we want the house to work. Too much. I'm ok with person alerts for the doorway lite."

At Madrone `camera.doorbell_lite` (Frigate) sits outside the Garage A lintel and watches the back driveway. Its device
is in HA area `garage_a` (it is the Garage A door camera) and it was off the perimeter list, so INV-C1 rejected it twice
(`not_perimeter`, `garage_area`).

**INV-C1 as amended.** Only the door's operator-designated approach cameras (`CONF_GARAGE_APPROACH_CAMERAS[door]`) can
raise that door's `exterior_vehicle`, and no leg of a camera that is, after registry sibling matching, a member of ANY
room's `CONF_ROOM_CAMERAS` ever does. Registry area and `CONF_PERIMETER_CAMERAS` no longer gate: the designation is the
authority on what a camera sees; the area is a coarse proxy, and moving the camera's area would change area-keyed camera
lookups (`camera_census._cameras_by_area`). Rejection reasons left: `unresolved`, `room_camera`, `cover_device`
(review L1: a camera on the door's own registry device, restoring that INV-C1 clause), `resolver_error`. Review M1: a
designated camera in a garage door's area is still accepted, but logs one WARNING per camera ("if it is inside the
garage, a parked car will boost every arrival") and is listed in `garage_auto_approach_cameras_in_garage_area`.
Unchanged: camera evidence alone never opens or prompts (`_evidence_present` / `_prompt_evidence` / the ring rule need
in-car, phone GPS or house BLE). Falsify: a designated non-room camera that does not feed its door, a room camera (or
its `_2` twin) that does, or an undesignated camera that feeds any door.

Built: `_exterior_vehicle_legs` drops the `not_perimeter` and `garage_area` rules; `_perimeter_cameras` removed (no
other caller); `_door_area` kept (`door_inputs` uses it). Census D2: `camera_census._calculate_property_census` dedupes
`egress + perimeter` (order kept), so a camera on both lists (B: doorbell_lite added to the perimeter list, operator
config) counts once with cross-validation on.

