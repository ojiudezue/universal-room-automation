# PLANNING: the 4-hour stuck-sensor rule must not drop the bed sensor during sleep, and a bed can never hold forever

Card: BED-SENSOR-P22-STILL-HOLDER-1 (`docs/planning/kanban.data.yaml`, tier 2 on the card; tier set in §8).
Root-cause audit: `docs/planning/AUDIT_bed_sensor_long_on_drop.md` (read in full).
Operator: 2026-12-18 "correct this properly vs declaring no harm. Class of sensor thing?"; 2026-12-19 scope "Just the bed
sensor. Narrow is good. Make it can't be stuck on forever though".
Planner date 2026-12-19. Read first, completely: `docs/Coordinator/PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md` and
`docs/architecture/SENSOR_FLEET_CLASSES.md` (both read end to end for this plan; nothing in either ledger is re-asserted
here). Code at file:line wins over this doc.

## 0. Shape in one paragraph

Give the bed a registry class and teach P22 one narrow exception. The ElevatedSensors bed device's registry `model` is
`BedPresenceMk1`; add it to `FAMILY_BY_MODEL_ID` as a new family `bed_pressure`. In `_p22_stuck_sensor_set`, the one
producer of the P22 exclusion set, a bed-class input whose run has passed `STUCK_P22_HOURS` is NOT excluded while the house
is in a sleep-family state (reused `CROSSING_VISION_ANCHOR_P22_HOLD_STATES` = sleep / waking / home_night, unreadable
house state counts as sleep-family, as the crossing anchor already reads it) AND its run is shorter than a new hard cap
`STUCK_P22_BED_MAX_HOURS` (14 h, rung 1). Past the cap it is excluded in every state, with its own HIGH page. Every
other input, radars included, is byte-identical.

## 1. Institutional context verified

### 1.1 Mechanism re-read (code wins)
- P22 exclusion set: `coordinator.py:2850-2875` `_p22_stuck_sensor_set` = run age ≥ `_stuck_sensor_hours` AND boot
  settled AND seen live-on post-restart. No class, no house-state gate. One caller, `coordinator.py:4435`, which promotes
  each into `SensorExclusionSet` client `p22_continuous` (`:4440-4443`), labels `_stuck_sensor_kinds[s]="continuous"` and
  calls `_emit_p22_stuck_sensor_for_tick` (`:3000-3029` → `_fire_stuck_sensor_nm` `:193` → `fire_stuck_signal`, which
  also writes the `anomaly_log` row, `_stuck_signal_nm.py:127-170, :269-279`).
- Run bookkeeping: `_p22_stamp_tick` `coordinator.py:2903-2998`. Tolerance from `_p22_off_gap_tolerance_s` `:2876-2901`
  (`is_p22_motion_class`). The bed has tolerance 0 today (family `unknown`) and keeps it (still holder ⇒ not motion class).
- `is_still_holder` `sensor_capability.py:537-551`: override decides both ways; else kind in `_STILL_HOLDER_KINDS`
  (`:523-528`: mmwave, bed, camera_presence, ble_presence) or family in `RADAR_SENSOR_FAMILIES`. Its ONLY consumer is
  `is_p22_motion_class` (`:562`) (grep `is_still_holder` over `custom_components/`).
- `derive_capability` `sensor_capability.py:173-245`: the bed sits in `occupancy_sensors`, no override, so kind
  `occupancy` (not a still-holder kind).
- Family: `fan_veto.resolve_sensor_family` `fan_veto.py:80-110` → `family_for_model(model_id, model)`
  `sensor_capability.py:440-455`, exact key in `FAMILY_BY_MODEL_ID` (`:386-411`) then first token in
  `FAMILY_BY_MODEL_TOKEN`. Cached per boot.
- House state read: `_house_state_value` `coordinator.py:3449-3462` (None when no manager / presence). The crossing anchor
  getter `camera_input_room_stuck_excluded` `coordinator.py:3412-3447` already applies "p22 does not count in
  `CROSSING_VISION_ANCHOR_P22_HOLD_STATES`, None fails closed (= hold)". `_d2_house_state_allows` `coordinator.py:2809-2835`
  is the same set but fails OPEN; it is not the one to reuse for this direction.
- Hold states: `const.py:3914` `CROSSING_VISION_ANCHOR_P22_HOLD_STATES` = {sleep, waking, home_night}; its comment
  (`const.py:3910-3913`) already states the defect ("P22 has no house-state gate; a still sleeper on a radar reaches it at
  4 h").

### 1.2 Registry facts (live `core.device_registry` / `core.entity_registry` / `core.config_entries`, read 2026-12-19)
- `binary_sensor.bed_presence_2bd7b4_bed_occupied_{left,right}_slow`: platform `esphome`, device
  `49440108d36292dd557d7b451d1d2f53`, original device class `occupancy`.
- That device: manufacturer `ElevatedSensors`, **model `BedPresenceMk1`, model_id None**, sw `v2.0.0 (ESPHome 2026.4.3)`.
  A second orphan-looking record `eabd3680...` carries the same name/model; a third `19e87a3b...` (`Espressif Inc.`,
  model None) shares the MAC. The entities resolve to `49440108...`, so `resolve_sensor_family` reads `BedPresenceMk1`.
  The audit's open question 3 ("confirm the model string") is answered: key on `model` = `BedPresenceMk1`. The ESP32
  board string (`esp32-c3-devkitm-1`) is on OTHER ESPHome devices, not this one.
- `BedPresenceMk1` is the only device of that model (2 records, one device). No other device would change family:
  run the S3b golden (`quality/tests/fixtures/s3b_live_device_models.json`) extended with this pair.
- Master Bedroom config: `motion_sensors` [] ; `presence_sensors` Screek, Hobeian ZX, Inovelli; `occupancy_sensors` the two
  bed `_slow` entities; `sensor_capabilities` None; `occupancy_timeout` 300; `room_type` bedroom.

### 1.3 Proposed additions, REUSE or NEW
| Item | Verdict |
|---|---|
| Classification of the bed | NEW family constant `SENSOR_FAMILY_BED_PRESSURE = "bed_pressure"` + `FAMILY_BY_MODEL_ID["BedPresenceMk1"]`. Grep `bed_pressure\|BedPresence\|BED_MAX` over `custom_components/`, `quality/tests/*.py`, `docs/planning/PLANNING_*.md`: only a scanner name in `test_person_tracking.py` and a library note. Precedent REUSED: the S3b `ms600-un` registry-model entry (`sensor_capability.py:403-406`). |
| Capability kind `bed` | REUSED `CAPABILITY_KIND_BED` (`const.py:663`), honoured only through an operator override (see §1.4 verdict). Not set by this cycle. |
| Still-holder truth | REUSED `is_still_holder`; extended so family `bed_pressure` is a still holder (its sole consumer `is_p22_motion_class` already returns False for an unknown family, so no behaviour change there). |
| Bed-class predicate for P22 | NEW pure `sensor_capability.is_p22_bed_class(cap, family)`: override present ⇒ `cap.kind == bed`; else `family == bed_pressure`. Radars can never satisfy it (kind mmwave / radar families). |
| Sleep-family states | REUSED `CROSSING_VISION_ANCHOR_P22_HOLD_STATES` (`const.py:3914`), same concept ("a still sleeper legitimately reaches P22 here"); read through REUSED `_house_state_value`. Consequence: the anchor and room fusion move together if the operator ever edits the set (intended). |
| Hard cap knob | NEW `STUCK_P22_BED_MAX_HOURS` (rung 1). Grep `STUCK_P22` in `const.py`: only `STUCK_P22_HOURS` (`:6625`) and `STUCK_P22_OFF_GAP_TOLERANCE_S` (`:6637`); no max/cap. |
| Cap page | REUSED `fire_stuck_signal` (`_stuck_signal_nm.py`) with a NEW kind `p22_bed_cap` (per (kind, key) per day latch and the anomaly row come with it). |
| Display filter | REUSED `AutomationHealthSensor` (`sensor.py:2522`); two existing re-derivation sites get a filter (§4). |

Prior planning consulted: `PLANNING_stuck_sensor_truth.md` (S1; non-goal "making P22 itself class-aware for room fusion",
`:441-444`, which this card now reverses for the bed only), `PLANNING_stuck_signal_watchdog.md` (duty-cycle sleep doctrine),
`PLANNING_stuck_sensor_consequence.md:434`, `PLANNING_crossing_vision.md` P3-D8 (the anchor hold-states rule). Memory
bodies: `feedback_registry_not_name_guessing`, `feedback_config_first_before_code`, `feedback_measure_before_build`,
`feedback_marginal_benefit_pushback`, `feedback_fire_check_and_forward_trace`, `feedback_dead_sensor_is_faulty_equipment`.
Code read end to end for scoping: `coordinator.py:2809-3060, 3405-3470, 4395-4510, 5840-5892`;
`sensor_capability.py:90-250, 370-570`; `sensor_role.py:50-140`; `fan_veto.py:80-125`; `sensor.py:2545-2640`;
`presence_fan_recheck.py:1440-1480`; `radar_tuning.py:110-125`.

### 1.4 Config-first verdict: code is required; the `kind: bed` override is NOT the fix
- P22 never consults capability (`_p22_stuck_sensor_set` has no class read), so no setting changes the 4 h drop. Every
  knob in reach (`STUCK_P22_HOURS`) is house-wide and rung 1; raising it would also delay real stuck radars and ZVs.
- Setting `sensor_capabilities: {bed entities: {kind: bed}}` in Master Bedroom would make `is_still_holder` True but has
  collateral effects through `sensor_role.resolve_role` (`sensor_role.py:113-131`): the bed stops being a duty-cycle stuck
  candidate (trust STRONG_EVIDENCE) and becomes a room CORROBORATOR. Duty-cycle promotion predicate (3)
  (`coordinator.py:3995-4011`) is then satisfiable in Master Bedroom, so in daytime states the three RADARS could be
  duty-cycle-excluded while the bed reads off. That widens the change to radars, which the operator put out of scope.
- So the hook is the registry family (no role change: `derive_capability` still returns kind occupancy). The override
  stays honoured as an operator choice (`is_p22_bed_class` reads it first) but this plan does not set it and does not
  depend on it. Side note for the operator (no action in this cycle): the override would also silence the nightly
  misleading duty-cycle NM on the bed; that is a separate decision because of the radar effect above.

## 2. Measurement (Measure Before You Build; read-only, done before writing this plan)

Source: HA recorder `home-assistant_v2.db` over `ssh ha` (read-only URI), retention 2026-12-11 04:12 → 2026-12-19 (8 nights);
URA DB `anomaly_log` (since 2026-05-15). Times CST. Scripts in the session scratchpad (`bedruns2.py`, `anom.py`, `anom2.py`).
Runs are counted the way P22 sees them: tolerance 0, a run ends on an OBSERVED not-on at a 30 s room tick, so not-on gaps
shorter than one poll are usually not seen. Three bridging rules shown: raw (every off ends a run), bridge < 30 s (the
tick model), bridge < 60 s (pessimistic upper bound).

| Entity | Rule | Runs | ≥ 1 h | ≥ 4 h | ≥ 8 h | Longest |
|---|---|---|---|---|---|---|
| right_slow | raw | 215 | 26 | 3 | 0 | 6.28 h (12-16 23:34) |
| right_slow | bridge < 30 s | 76 | 31 | 3 | 1 | **8.08 h (12-16 21:46 → 05:51)** |
| right_slow | bridge < 60 s | 63 | 28 | 5 | 1 | 8.08 h |
| left_slow | raw | 378 | 17 | 0 | 0 | 1.63 h |
| left_slow | bridge < 30 s | 191 | 21 | 0 | 0 | 3.74 h |
| left_slow | bridge < 60 s | 144 | 25 | 1 | 0 | 7.94 h (12-16 22:03 → 06:00) |

- **Longest real session: 8.08 h** (right, 12-16 21:46 → 12-17 05:51; this is the run P22 excluded at 01:46 on 12-17).
- Runs ≥ 4 h start between 19:35 and 23:07 (home_evening / home_night / sleep) and end 00:43-06:00. House state at the
  moment each crossed 4 h and for the rest of the run: **0 minutes outside sleep / waking / home_night** across all
  ≥ 3 h runs (both bridge rules). The latest-ending one: right 12-15 04:15 → 07:42 (3.46 h, never reached 4 h).
- Daytime (home_day) bed runs: longest 1.63 h (left 12-14 12:31). Naps never approach 4 h in the window.
- House state per night (recorder): home_night 21:00, sleep 22:00, waking 06:00, home_day 06:01. The sleep-family span is
  about 9 h.
- Total bed-on time per night is 9.5-11.8 h (audit §4), fragmented into runs; a single unbroken run cannot exceed time in
  bed, so ~12 h is the physical ceiling for one night.
- `anomaly_log` P22 `continuous` rows on a bed entity since 2026-05-15: 6. Five on `right_slow` (11-08 04:20, 12-09 03:13,
  12-16 00:49, 12-17 01:46, 12-18 00:32, all sleep). One on `bed_occupied_either_fast` 2026-10-06 23:39Z = 18:39 CDT
  (home_evening; that entity was configured then and is not now; run start ~14:39; cause unknown, recorder gone). It is
  the only bed ≥ 4 h run ever seen outside the sleep family.
- P22 across the house since 11-08: 68 `continuous` rows over 17 inputs; the bed is 5 of them. No other input changes
  family under this plan (§5).

**Cap chosen: `STUCK_P22_BED_MAX_HOURS = 14.0`.** 1.7× the longest measured run (8.08 h), above the ~12 h one-night
ceiling and above the ~9 h sleep-family span (so a real night never reaches it), below a day (a bed stuck on overnight
is excluded by mid-morning at the latest). The exemption only operates inside the sleep family, so in practice the cap
bites only when the house state stays sleep-family abnormally long (a pinned override, presence unreadable) or a run
started in the afternoon and carried through the night.

## 3. Falsifiable invariants

- **INV-BED-SLEEP.** For any room input whose registry device resolves family `bed_pressure` (or carries a `kind: bed`
  override): if the house state read by `_house_state_value` is None or in `CROSSING_VISION_ANCHOR_P22_HOLD_STATES`, and
  its run age is < `STUCK_P22_BED_MAX_HOURS`, then it is NOT in that room's `p22_continuous` exclusion on that tick, and no
  P22 `continuous` NM / anomaly row is written for it on that tick.
- **INV-BED-CAP.** In ANY house state (including None, any override), a bed-class input whose run age is
  ≥ `STUCK_P22_BED_MAX_HOURS` (and which passes the existing MED-1 boot guards) IS in `p22_continuous` on that tick. No
  reachable path keeps a bed run counting in room fusion past the cap.
- **INV-BED-NARROW.** For every input that is not bed-class (all radars, ZVs, PIRs, cameras, unknown families), the P22
  set, the NM / anomaly writes, the run bookkeeping and the off-gap tolerance are byte-identical to develop for every
  (house state, run age) pair.

Falsifier for D: find a legal config + state where a bed run < cap is excluded in sleep-family, or ≥ cap is counted, or a
non-bed input's P22 answer differs. Config extremes to test: `STUCK_P22_BED_MAX_HOURS` ≤ `STUCK_P22_HOURS` (must equal
pre-change behaviour), = 0, very large; `STUCK_P22_HOURS` > cap; hold-states set empty; override `kind: bed` on a radar
(operator-declared: becomes bed-class, accepted, documented); override `kind: occupancy`/`pir` on the bed (not bed-class,
pre-change behaviour).

## 4. Producer AND consumer checks

### 4.1 Producer: the P22 exclusion set
- Arithmetic: `(now - _sensor_on_since[s]) / 3600 >= _stuck_sensor_hours` + boot guards. Dependencies: `_sensor_on_since`
  (healthy: runs match the recorder within one poll; persisted across restarts, MED-1 guarded), boot settle (healthy).
- New dependency: device family by registry (healthy, verified §1.2; a boot-time registry miss returns `unknown` uncached,
  which fails toward the pre-change exclusion, i.e. the cap side, never toward holding forever) and house state (healthy;
  `unknown` for ~1 min at each restart is not None and not in the hold set, so it is NOT exempt; the boot guard already
  blocks P22 in that window).
- Fire check: P22 on the bed fired 5 times in 6 weeks (§2). Under the plan the expected fire count in sleep-family is 0;
  in other states unchanged (one ever, 10-06). The cap's expected fire count is 0 (no stuck bed observed).

### 4.2 Consumers of the P22 exclusion (each enumerated; `grep -n "stuck_sensors\|_sensor_on_since\|_stuck_sensor_hours\|p22_continuous"`)
| Consumer | file:line | Class | What changes |
|---|---|---|---|
| Room fusion `_fusion_filter_active` (motion / presence / occupancy legs) | `coordinator.py:3184`, `:4690-4737`, `:6765`, `:2792` | trust (room occupancy → lights, fans, HVAC `hvac_occupied`, NM panel targeting) | The bed keeps counting through the night. Master Bedroom no longer depends on radar pulses + the other bed side to stay occupied. |
| P22 NM + `anomaly_log` (`continuous`) | `coordinator.py:3000-3029`, `:193-223` | display / page | No "stuck on … ignoring" page for a sleeping bed. New HIGH `p22_bed_cap` page at the cap (§D3). |
| Label map `_stuck_sensor_kinds` → `get_stuck_sensor_kinds` → `sensor.ura_stuck_signal_watchdog` (`sensor.py:5950-5997`) | `coordinator.py:4445-4449` | display | No `continuous` label while exempt. Note: the duty-cycle loop skips inputs already in the P22 set (`coordinator.py:4485-4488`); an exempt bed now falls through to it, may be labelled `dutycycle` (it already is most nights, audit §1) and its promotion is barred by predicates (2) sleep family and (3) no corroborator. No new exclusion; at most the existing per-day `dutycycle` NM, already firing nightly. |
| `AutomationHealthSensor` state `stuck_sensor` + `stuck_sensors` attribute | `sensor.py:2557-2563`, `:2628-2635` | display | These RE-DERIVE P22 from `_sensor_on_since` (Bug Class #53 if missed): Master Bedroom would still read `stuck_sensor` every night. Filter out inputs in the coordinator's per-tick `_p22_bed_exempt` map; add attribute `p22_bed_exempt` (`[{entity_id, on_since}]`). |
| Crossing ledger anchor (P3-D8) | `coordinator.py:3412-3447` | display / shadow | In hold states the anchor already discards `p22_continuous`, so the bed held the anchor before and still does. Past the cap in a hold state the anchor still holds (pre-existing D-M1 rule); outside hold states identical. No change. |
| P24 max-occupancy failsafe | `coordinator.py:5840-5892` | trust | Master Bedroom has no `motion_sensors`, so `_d2_motion_sensors_present()` is False and P24 never arms there. No change; the cap is the only bound on a bed hold, which is why it is mandatory. |
| Zone tier / nobody-home / path β / census / house state | STEP-EXCLUDE-4 (STATE_OF_PLAY §4.3b Reach) | trust | Read the substrate raw; never saw the P22 exclusion. No change. |
| Off-gap tolerance (`_p22_off_gap_tolerance_s`) | `coordinator.py:2876-2901` | bookkeeping | Bed becomes a still holder; it was already tolerance 0 (unknown family). Byte-identical. |

Forward trace: the exemption's action is "Master Bedroom stays occupied while a sleeper is on the bed". The downstream
actions that should follow are HVAC bedroom occupancy (`hvac_occupied`, keep-on through sleep) and no vacancy light/fan
actions; both read room `STATE_OCCUPIED`, so they receive it with no further wiring.

### 4.3 Other inputs newly affected by the family change (expected none)
`resolve_sensor_family` readers: `_p22_off_gap_tolerance_s` (above), `fan_veto.is_fan_immune_motion_witness` (motion
list only; `bed_pressure` not a radar family → no change; the bed is not in a motion list), `radar_tuning.py:121` (acts
only for `zigbee_zk_zx`), `presence_fan_recheck.py:1476` (with capability routing on, non-radar entities are skipped
before the family read; with routing off only `presence_sensors` are read; the bed is in neither path; and an absent
family factor is 1.0 anyway). Golden over every live (model_id, model) pair: only `BedPresenceMk1` changes.

## 5. Deliverables

### D1: Registry class for the bed
`sensor_capability.py`: `SENSOR_FAMILY_BED_PRESSURE = "bed_pressure"`; `FAMILY_BY_MODEL_ID["BedPresenceMk1"] =
SENSOR_FAMILY_BED_PRESSURE` with a comment citing the live registry record (manufacturer ElevatedSensors, model_id None);
`BED_SENSOR_FAMILIES = frozenset({bed_pressure})`; `is_still_holder` also returns True for a family in
`BED_SENSOR_FAMILIES` (after the override branch, which still decides both ways); NEW pure
`is_p22_bed_class(cap, family)` (override present ⇒ `cap.kind == CAPABILITY_KIND_BED`; else family in
`BED_SENSOR_FAMILIES`; `cap is None` ⇒ False). No entity-id or name test anywhere.
#### Acceptance Criteria
- **Verify:** `family_for_model(None, "BedPresenceMk1") == "bed_pressure"`; `"esp32-c3-devkitm-1"` stays `unknown`.
- **Verify:** golden over `s3b_live_device_models.json` extended with the bed pair: the bed is the ONLY pair whose family
  changes (discriminates a token-table or prefix match that would catch other ESPHome boards).
- **Verify:** `is_p22_bed_class` False for every radar family and for kind `mmwave`, True for the bed family, override
  `kind: bed` True, override `kind: pir` on the bed False.
- **Test:** `test_bed_family_by_registry_model`, `test_bed_family_golden_only_bed_changes`,
  `test_is_p22_bed_class_matrix`, `test_is_still_holder_bed_family`.
- **Live:** `fan_veto.resolve_sensor_family` for both `_slow` entities returns `bed_pressure` (diagnostics / dev-tools
  template is not available for this; read it from the new `p22_bed_exempt` attribute appearing at night, D2 Live).

### D2: P22 sleep-family exemption with hard cap (the one producer site)
In `_p22_stuck_sensor_set` (keep it the single producer; still callable on a stub coord): compute the base set as today;
then for each member `s`: resolve `cap = derive_capability(room_config, s)`, `family = resolve_sensor_family(hass, s)`; if
`is_p22_bed_class(cap, family)` and `run_h < STUCK_P22_BED_MAX_HOURS` and (`hs is None` or `hs in
CROSSING_VISION_ANCHOR_P22_HOLD_STATES`), drop it from the returned set and record `self._p22_bed_exempt[s] = since`.
`_p22_bed_exempt` is reset to `{}` at the top of every call (entry-reset; per-tick value). House state read once per call
through `_house_state_value()` (capture before the loop). Any exception in the class or house-state read ⇒ the input
stays in the set (fails to the pre-change exclusion, never to holding). `STUCK_P22_BED_MAX_HOURS <= STUCK_P22_HOURS`
(incl. 0) ⇒ no exemption at all (kill switch). Read both knobs from the `const` module at call time (S1 pattern).
#### Acceptance Criteria
- **Verify:** bed run 5 h, house `sleep` ⇒ not in the set, in `_p22_bed_exempt`; same with `waking`, `home_night`, None.
- **Verify:** bed run 5 h, house `home_day` / `home_evening` / `away` / `guest` / `unknown` ⇒ in the set (pre-change).
- **Verify:** bed run 14.0 h, house `sleep` ⇒ in the set (cap); 13.9 h ⇒ not (boundary pinned both sides).
- **Verify:** radar run 5 h, house `sleep` ⇒ in the set (INV-BED-NARROW; discriminates a wrong predicate such as
  `is_still_holder`, which is True for radars and would widen scope).
- **Verify:** cap knob 0 and cap 3.0 (< `STUCK_P22_HOURS`) ⇒ bed excluded at 4 h in sleep (kill switch).
- **Verify:** registry raises / house-state read raises ⇒ bed excluded at 4 h (fail direction).
- **Verify:** restored run (restart) with age 13 h, input live-on, boot settled, sleep ⇒ exempt; age 15 h ⇒ excluded
  (the cap clock survives restart via the persisted `_sensor_on_since`).
- **Test:** `test_p22_bed_exempt_in_sleep_family`, `test_p22_bed_excluded_outside_sleep_family`,
  `test_p22_bed_cap_boundary`, `test_p22_bed_unknown_house_state_exempt`, `test_p22_radar_unchanged_in_sleep`,
  `test_p22_bed_cap_kill_switch`, `test_p22_bed_fail_closed_on_error`, `test_p22_bed_cap_survives_restart`,
  `test_p22_non_bed_byte_identical_golden` (a recorded tick sequence of the 17 live P22 inputs incl. radars, before vs
  after: identical sets).
- **Mutation (framing C):** neuter the house-state condition ⇒ `test_p22_bed_excluded_outside_sleep_family` RED; neuter
  the cap comparison ⇒ `test_p22_bed_cap_boundary` RED; replace `is_p22_bed_class` with `is_still_holder` ⇒
  `test_p22_radar_unchanged_in_sleep` RED; drop the `_p22_bed_exempt` reset ⇒ a stale-exempt display test RED.
- **Live:** on the first night after deploy, no `anomaly_log` row `coordinator_id='stuck_signal' AND metric_name=
  'continuous'` naming a bed entity with a timestamp between 21:00 and 06:00 CST; the Master Bedroom Automation Health
  sensor does not read `stuck_sensor` overnight and shows `p22_bed_exempt` with the right side listed once its run passes
  4 h; `binary_sensor.master_bedroom_occupied` has no off stretch between 22:00 and the first morning exit.
  Discriminator: under a broken classification (family still `unknown`) the `continuous` row reappears near 00:30-04:30
  and `p22_bed_exempt` stays empty; under a broken house-state read the row appears and `p22_bed_exempt` is empty too, so
  the attribute distinguishes "exemption ran" from "no 4 h run tonight" (if no run passes 4 h, `p22_bed_exempt` stays
  empty AND no row: re-check the next night; the measured rate is ≥ 4 h on 3 of 8 nights).

### D3: Cap trip-wire page
When a bed-class input is in the P22 set because of the cap (run ≥ cap; not merely because the house left the sleep
family), fire `fire_stuck_signal(kind="p22_bed_cap", key=(room, entity), severity="HIGH")` once per (room, entity) per day,
diagnosis "room <room>: bed sensor <entity> on continuously for <h> h, past the <cap> h cap; excluded from occupancy;
likely a stuck bed sensor". The ordinary `continuous` page keeps its text and latch. Both write their `anomaly_log` row
through the existing helper.
#### Acceptance Criteria
- **Verify:** bed run reaches cap in `sleep` ⇒ exactly one `p22_bed_cap` page + one anomaly row; next tick none; next day
  (run still on) one more.
- **Verify:** bed excluded at 4 h in `home_day` (run 5 h) ⇒ the ordinary `continuous` page only, no `p22_bed_cap`
  (discriminates a cap page wired to every bed exclusion).
- **Test:** `test_p22_bed_cap_pages_once_per_day`, `test_p22_bed_daytime_exclusion_not_cap_page`.
- **Live:** none expected (no stuck bed). The trip-wire is visible by construction: an `anomaly_log` row with
  `metric_name='p22_bed_cap'` and an NM HIGH. Zero rows is the healthy state; a row is a finding to dispose against the
  bed's real state.

### D4: Display consumers follow the producer
`sensor.py:2557-2563` and `:2628-2635` skip inputs present in `c._p22_bed_exempt` (use `getattr(c, "_p22_bed_exempt",
{})`); add attribute `p22_bed_exempt` = `[{entity_id, on_since}]` (list, empty when none). Add `p22_bed_exempt` to the
sensor's `_unrecorded_attributes` if that sensor declares them (avoid nightly churn rows); otherwise keep it static between
ticks (on_since does not move during a run).
#### Acceptance Criteria
- **Verify:** exempt bed ⇒ state not `stuck_sensor`, `stuck_sensors` empty for it, `p22_bed_exempt` lists it; a stuck
  radar in the same room still shows `stuck_sensor`.
- **Test:** `test_automation_health_hides_exempt_bed`, `test_automation_health_still_shows_stuck_radar`.
- **Live:** covered by D2 Live.

### D5: Docs in the same commit
- `PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md` §4.3b: add the bed exemption + cap (knob, rung, hold states, fail direction,
  the display filter); §5 family note; a §10 ledger entry: "P22 continuous-on is class-blind for room fusion" was true
  until this cycle (non-goal of `PLANNING_stuck_sensor_truth.md`), now false for bed-class inputs only.
- `SENSOR_FLEET_CLASSES.md`: add a short "Bed sensors" section (ElevatedSensors `BedPresenceMk1`, registry `model`, family
  `bed_pressure`, still holder, P22 exempt in sleep family up to the cap). Do NOT touch the radar rows: the audit's
  one-room measurement (Master Bedroom ZX "holds a still person: Yes" contradicted, radars on 1.9-3.6 h of 9.5-11.8 h
  bed time) is already flagged to the operator separately and is out of scope here.
- `const.py` comment on `CROSSING_VISION_ANCHOR_P22_HOLD_STATES`: note it is now also read by the room-fusion bed
  exemption.

## 6. Numbers get knobs
| Number | Knob | Rung | Why | Kill-switch |
|---|---|---|---|---|
| 14 h bed cap | `STUCK_P22_BED_MAX_HOURS` (const.py, next to `STUCK_P22_HOURS`) | 1 (module const, review-only) | It bounds how long one device can hold a bedroom; moving it moves a safety bound on a trust input, so a change should be reviewed, and it is set from a measurement (§2). | Any value ≤ `STUCK_P22_HOURS` (incl. 0) = no exemption, exact pre-change behaviour. |
| Sleep-family states | REUSED `CROSSING_VISION_ANCHOR_P22_HOLD_STATES` | 1 | One concept, one constant. | Empty set = exemption only when the house state is unreadable (still capped). |
| `BedPresenceMk1` → `bed_pressure` | `FAMILY_BY_MODEL_ID` entry | 1 | Empirical registry fact, golden-tested. | Removing the entry restores the old behaviour. |
| 4 h | existing `STUCK_P22_HOURS` | 1 | unchanged | unchanged |

## 7. Marginal-benefit check and alternatives considered

- **Chosen (A): sleep-family exemption + cap.** Captures the whole measured harm (every one of the 5 bed drops was in
  sleep). A stuck bed in daytime is still dropped at 4 h, as today.
- **(B) still-holder + cap only, no house-state gate.** Simpler (no house-state read) and also covers a lie-in and an
  afternoon-into-evening bed session. Cost: a bed stuck on during the day holds Master Bedroom occupied (HVAC bedroom
  keep-on, no vacancy lights) for up to 14 h instead of 4 h, and the operator's own stuck-bed signature ("on all day with
  the house in home_day") would be caught only by the cap. Measured benefit over A: 0 minutes in 8 nights (no ≥ 4 h run
  outside the sleep family), one unexplained case in 7 months (10-06 18:39, either_fast). A wins on margins.
- **(C) A + a BLE leg ("outside the sleep family, exempt while a resident is BLE-placed in the room").** Matches the
  operator's discriminator exactly and would cover lie-ins. Adds a cross-coordinator read (person coordinator) into a
  room-tier trust path, BLE flakiness, and a phone-on-the-nightstand false hold. Not worth it at a measured rate of zero.
  **PARKED** with revival trigger: any `anomaly_log` `continuous` row on a bed entity between 06:00 and 12:00 CST (a lie-in
  dropped at the home_day edge), or the operator reporting a morning bedroom vacancy while in bed.
- **(D) operator override `kind: bed` only (config-first).** Rejected, §1.4 (does nothing for P22; widens the duty-cycle
  role change to the radars).
- **Radars (same defect by class).** Out of scope by operator ruling. Note for the record: the same predicate with
  `is_still_holder` would extend it to radars in one line; that is exactly the widening D2's mutation test guards against.

## 8. Tier classification

**Tier 2-DB (three framing-disjoint reviews + live validation), one adversarial plan review before build.** Not a DB
cycle; elevated under the standing policy (regression-prone): it changes the P22 exclusion, a shared room-fusion primitive
whose output reaches HVAC occupancy, lights, fans, NM and the crossing anchor, and it adds a house-state read on a
presence trust path. Not Tier 3: one producer site plus two display sites, the value is not threaded through a state
machine, the change is byte-identical for every non-bed input (pinned by a golden), and it does not change any
house-state transition. Suggested framings: A = local correctness (predicate, cap boundary, fail direction, knob extremes);
B = integration / lifecycle (restart and the persisted run, boot guards, house-state None vs `unknown`, duty-cycle
fall-through, NM latches, display sites); C = test authority by per-site source mutation (the four drills in D2/D3).
Plus framing G (goal fidelity: narrow bed-only, cannot be stuck forever) in the plan review.

## 9. Non-goals
- Radars (ZK / ZX / LD2410 / Screek / Inovelli / MS600) and every other still holder: unchanged.
- Editing the radar rows of `SENSOR_FLEET_CLASSES.md` (contradiction already flagged to the operator).
- Changing `STUCK_P22_HOURS`, the off-gap tolerance, the duty-cycle detector, P24, the zone tier / census
  (STEP-EXCLUDE-4) or the crossing anchor rule.
- Setting a `sensor_capabilities` override in Master Bedroom; silencing the nightly bed `dutycycle` NM (separate decision).
- The BLE leg (parked, §7 C), naps / lie-in handling beyond the measured need, a Number entity for the cap.
- The orphan duplicate `BedPresenceMk1` device record (`eabd3680...`) cleanup (HA-side housekeeping, not URA).

## 10. Named residuals
- A lie-in: an unbroken bed run ≥ 4 h still on after 06:01 (home_day) is dropped at that tick (0 measured; parked §7 C).
- An afternoon bed session ≥ 4 h ending before 21:00 is dropped as today (one ambiguous case in 7 months).
- House pinned to GUEST overnight by a manual override (GUEST is not sleep-family): bed dropped at 4 h as today. With the
  default stay rule the night yields to HOME_NIGHT / SLEEP (STATE_OF_PLAY §7), so normal guest nights are covered.
- Past the cap in a sleep-family state the crossing anchor still treats the bed as holding (pre-existing D-M1 rule).
- A bed sensor that flickers off at least once per 14 h never reaches the cap: P22 cannot see it (same as every input);
  the duty-cycle detector is the tool for that shape.

## 11. Open questions for the operator
1. Cap value: 14 h (recommended) or another number? It must stay above ~12 h (one night in bed) to never drop a sleeper.
2. Accept option A (sleep-family gate; lie-ins past 06:01 drop the bed at the home_day edge, measured 0 times) over B
   (no gate; a daytime stuck bed holds the bedroom up to the cap)?
