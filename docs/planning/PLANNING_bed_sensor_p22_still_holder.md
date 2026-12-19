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
producer of the P22 exclusion set, a bed-class input whose run has passed `self._stuck_sensor_hours` is NOT excluded while
the house state is READABLE and in a sleep-family state (reused `CROSSING_VISION_ANCHOR_P22_HOLD_STATES` = sleep / waking /
home_night; an unreadable house state is NOT exempt) AND its cap clock is shorter than a new hard cap
`STUCK_P22_BED_MAX_HOURS` (12 h, rung 1, operator decision 2026-12-19). The cap clock is a separate, persisted per-input timestamp that
ONLY an observed real `off` resets: unavailable / unknown / missing (ESPHome reconnects, HA restarts) never reset it. Past
the cap the bed is excluded in every state, with its own HIGH page. Every other input, radars included, is byte-identical
on every trust output.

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
  Three more records belong to the same hardware (corrected after plan review LOW-2):
  - `eabd3680...`: same name and model, orphan-looking;
  - `19e87a3b...` "BedPresence": `Espressif Inc.`, model empty, same Wi-Fi MAC;
  - `384735717aace80b21f5a1ccaf5c9f02` "Bed Presence 2bd7b4 (B0:81:84:2B:D7:B6)": `Espressif Inc. (esphome)`, model
    `esp32-c3-devkitm-1`. It has a `bluetooth` connection, and its `via_device` is `49440108...`; this is the board's BLE
    proxy record.

  The entities resolve to `49440108...`, so `resolve_sensor_family` reads `BedPresenceMk1` and behaviour is unaffected by
  the other records. That answers the audit's open question 3: key on `model` = `BedPresenceMk1`. The board string
  `esp32-c3-devkitm-1` is shared by this BLE record and many other ESPHome devices, so it must never be a key.
- Family is per DEVICE: all 13 binary sensors of `49440108...` (left / right × fast / normal / slow / raw, either / both,
  and `binary_sensor.bed_presence_2bd7b4_status`, a connectivity sensor) would resolve `bed_pressure`. So bed-class also
  requires an occupancy-type device class (D1, LOW-1).
- Unavailability is frequent (plan review HIGH-1, recorder): `right_slow` read `unavailable` 8 times in 8 days. Three of
  those came 73-100 s after `homeassistant_start` (12-13 21:31, 12-14 17:30, 12-17 13:23); the other five were ESPHome
  reconnects.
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
| Bed-class predicate for P22 | NEW pure `sensor_capability.is_p22_bed_class(cap, family, device_class)`: override present ⇒ `cap.kind == bed`; else `family == bed_pressure` AND `device_class == "occupancy"`. Radars can never satisfy it (kind mmwave / radar families). |
| Bed cap clock | NEW `self._p22_bed_cap_since: dict[str, datetime]` on the room coordinator, persisted in the EXISTING per-room stuck Store (`_stuck_store_key`, `coordinator.py:3031-3033`), no new writer. Grep `cap_since\|bed_cap` over `custom_components/`: none. |
| Display source | REUSED the producer's per-tick result, stored as NEW `self._p22_last_tick_set: frozenset` (MED-2). |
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

**Cap: `STUCK_P22_BED_MAX_HOURS = 12.0` (operator decision 2026-12-19, "12 hours").** It is 1.5× the longest
measured run (8.08 h) and above the ~9 h sleep-family span. A 21:00 start is capped at 09:00. The ~12 h figure is an
upper bound on total bed-on time per night (9.5-11.8 h, fragmented into runs); no single measured run comes near it. So
a real night is not expected to reach the cap, and a bed stuck on overnight is excluded by mid-morning at the latest. The exemption only operates inside the sleep family, so in practice the cap
bites only when the house state stays sleep-family abnormally long (a pinned override) or a run started in the
afternoon and carried through the night. The cap is measured on the cap clock (wall-clock since the last real `on` after
an observed `off`). Time the bed spent unavailable, or HA spent down, counts toward the cap. That errs toward excluding,
which is the safe side for "can't be stuck on forever".

## 3. Falsifiable invariants

- **INV-BED-SLEEP.** For any bed-class room input (D1): if `_house_state_value()` is a string in
  `CROSSING_VISION_ANCHOR_P22_HOLD_STATES` and its cap-clock age is < `STUCK_P22_BED_MAX_HOURS`, then it is NOT in that
  room's `p22_continuous` exclusion on that tick, and no P22 `continuous` NM or anomaly row is written for it on that tick.
  If the house state is None, it is treated exactly as today.
- **INV-BED-CAP.** In ANY house state (None, any override, a pinned state), a bed-class input that reads `on` this tick,
  has been seen live-on since this boot, and whose cap clock is ≥ `STUCK_P22_BED_MAX_HOURS` old (boot settled) IS in
  `p22_continuous` on that tick. Only an observed `off` resets the cap clock. No sequence of unavailable / unknown /
  missing readings, HA restarts, ESPHome reconnects or house-state values keeps a continuously-on bed counting in room
  fusion for more than `STUCK_P22_BED_MAX_HOURS` of wall-clock time after its last observed `off`. The only extra delay
  is the existing boot guard: boot settle plus the first live-on tick.
- **INV-BED-NARROW.** For every input that is not bed-class (all radars, ZVs, PIRs, cameras, unknown families), the P22
  set, the NM / anomaly writes, the run bookkeeping and the off-gap tolerance are byte-identical to develop for every
  (house state, run age) pair.

Falsifier for D: find a legal config + state where a bed run < cap is excluded in sleep-family, or a bed that has read
`on` with no observed `off` for ≥ cap is counted. Include sequences with unavailable ticks and restarts in the middle, and
house state None or pinned to sleep. Or find a non-bed input whose P22 answer differs. Config extremes to test: `STUCK_P22_BED_MAX_HOURS` ≤ `self._stuck_sensor_hours` (must equal
pre-change behaviour), = 0, very large; `self._stuck_sensor_hours` > cap; hold-states set empty; override `kind: bed` on a radar
(operator-declared: becomes bed-class, accepted, documented); override `kind: occupancy`/`pir` on the bed (not bed-class,
pre-change behaviour).

## 4. Producer AND consumer checks

### 4.1 Producer: the P22 exclusion set
- Arithmetic: `(now - _sensor_on_since[s]) / 3600 >= _stuck_sensor_hours` + boot guards. Dependencies: `_sensor_on_since`
  (healthy: runs match the recorder within one poll; persisted across restarts, MED-1 guarded), boot settle (healthy).
- New dependency: device family by registry (healthy, verified §1.2). A boot-time registry miss returns `unknown`
  uncached, which fails toward the pre-change exclusion and never toward holding. House state is healthy. During boot,
  `_house_state_value()` (`coordinator.py:3449-3462`, never raises) returns None, and the house reads `unknown` for about
  1 min at each restart; neither is in the hold set, so neither is exempt. The boot guard already blocks P22 in that
  window. **Fail direction (review HIGH-1(b)): room fusion is a trust path, so an unreadable house state is NOT exempt.**
  The crossing anchor's None-holds rule (`coordinator.py:3432-3439`) protects a display / shadow consumer and is not
  copied here.
- Cap clock dependency. `_p22_stamp_tick` pops `_sensor_on_since` on any not-on, unavailable included
  (`coordinator.py:2933-2943`, tolerance 0). With 8 unavailable episodes in 8 days, the P22 run clock restarts several
  times a week, so it CANNOT serve as the cap clock (review HIGH-1). That is why the cap has its own clock (D2).
- Fire check: P22 on the bed fired 5 times in 6 weeks (§2). Under the plan the expected fire count in sleep-family is 0;
  in other states unchanged (one ever, 10-06). The cap's expected fire count is 0 (no stuck bed observed).

### 4.2 Consumers of the P22 exclusion (each enumerated; `grep -n "stuck_sensors\|_sensor_on_since\|_stuck_sensor_hours\|p22_continuous"`)
| Consumer | file:line | Class | What changes |
|---|---|---|---|
| Room fusion `_fusion_filter_active` (motion / presence / occupancy legs) | `coordinator.py:3184`, `:4690-4737`, `:6765`, `:2792` | trust (room occupancy → lights, fans, HVAC `hvac_occupied`, NM panel targeting) | The bed keeps counting through the night. Master Bedroom no longer depends on radar pulses + the other bed side to stay occupied. |
| P22 NM + `anomaly_log` (`continuous`) | `coordinator.py:3000-3029`, `:193-223` | display / page | No "stuck on … ignoring" page for a sleeping bed. New HIGH `p22_bed_cap` page at the cap (§D3). |
| Label map `_stuck_sensor_kinds` → `get_stuck_sensor_kinds` → `sensor.ura_stuck_signal_watchdog` (`sensor.py:5950-5997`) | `coordinator.py:4445-4449` | display | No `continuous` label while exempt. Note: the duty-cycle loop skips inputs already in the P22 set (`coordinator.py:4485-4488`); an exempt bed now falls through to it, may be labelled `dutycycle` (it already is most nights, audit §1) and its promotion is barred by predicates (2) sleep family and (3) no corroborator. No new exclusion; at most the existing per-day `dutycycle` NM, already firing nightly. |
| `AutomationHealthSensor` state `stuck_sensor` + `stuck_sensors` attribute | `sensor.py:2557-2563`, `:2628-2635` | display | These RE-DERIVE P22: wall-clock `now`, a strict `>` (the producer uses `>=`), no boot-settle or seen-live-on guards (Bug Class #53 / #63). Filtering them would still misreport in the 0-30 s window and during boot. Both sites are rewritten to read the producer's stored per-tick result `c._p22_last_tick_set` (D4); `on_since` for each entry comes from `_sensor_on_since`, else `_p22_bed_cap_since`. New attribute `p22_bed_exempt`. |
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
`BED_SENSOR_FAMILIES` (after the override branch, which still decides both ways). NEW pure
`is_p22_bed_class(cap, family, device_class)`:
- override present ⇒ `cap.kind == CAPABILITY_KIND_BED`;
- else family in `BED_SENSOR_FAMILIES` AND `device_class == "occupancy"`;
- `cap is None` ⇒ False.

The coordinator reads `device_class` from the entity registry: `entry.device_class or entry.original_device_class`. The
live bed `_slow` entities carry `original_device_class` `occupancy`. The device-class leg keeps the device's
connectivity `_status` sensor and any non-occupancy entity out of the class (review LOW-1); the room lists accept any
binary sensor (`config_flow` EntitySelector domain=binary_sensor). There is no entity-id or name test anywhere. The
coordinator caches the class answer per input with the same miss rule as `resolve_sensor_family`: a registry miss is not
cached and answers not-bed.
#### Acceptance Criteria
- **Verify:** `family_for_model(None, "BedPresenceMk1") == "bed_pressure"`; `"esp32-c3-devkitm-1"` stays `unknown`.
- **Verify:** golden over `s3b_live_device_models.json` extended with the bed pair: the bed is the ONLY pair whose family
  changes (discriminates a token-table or prefix match that would catch other ESPHome boards).
- **Verify:** `is_p22_bed_class` False for every radar family and for kind `mmwave`; True for the bed family with
  device class `occupancy`; False for the bed family with `connectivity` or None; override `kind: bed` True; override
  `kind: pir` on the bed False.
- **Test:** `test_bed_family_by_registry_model`, `test_bed_family_golden_only_bed_changes`,
  `test_is_p22_bed_class_matrix`, `test_is_still_holder_bed_family`.
- **Live:** `fan_veto.resolve_sensor_family` for both `_slow` entities returns `bed_pressure` (diagnostics / dev-tools
  template is not available for this; read it from the new `p22_bed_exempt` attribute appearing at night, D2 Live).

### D2: Bed cap clock + P22 sleep-family exemption with hard cap (one producer site, one bookkeeping site)

**(a) The cap clock (review HIGH-1).** NEW `self._p22_bed_cap_since: dict[str, datetime]`, kept by `_p22_stamp_tick`
(`coordinator.py:2903`) for bed-class inputs only (D1 predicate; resolve the class once per input per tick). Rules, per
tick, from the input's live state:
- state exactly `on` ⇒ if absent, set to `now`;
- state exactly `off` (an observed real off) ⇒ pop;
- `unavailable`, `unknown`, any other string, or no state object ⇒ leave unchanged. This follows the "dead sensor
  neither creates nor ends occupancy" doctrine: a dead reading is faulty equipment and never ends a run.
- an input that is no longer in any of the room's three lists, or no longer bed-class ⇒ pop (pruned on each stamp call).

The existing P22 run clock `_sensor_on_since` is left exactly as it is: still popped by any not-on (`:2933-2943`). The 4 h
P22 rule keeps reading it; the cap reads only the new clock.

**Persistence (verified in code).** The per-room stuck Store is `Store(hass, version=1, key=_stuck_store_key())`
(`coordinator.py:3031-3033`, `:3044-3049`). It is loaded by `_async_load_stuck_state` (`:3034-3075`), which is awaited
from first-refresh setup BEFORE the first tick (`coordinator.py:1990-1999`). It is saved through the dirty-gated
`_schedule_stuck_state_save` (`:3109-3150`), which fires on every tick (`:4421`) via `Store.async_delay_save` (60 s) and
the payload provider `_stuck_state_payload_provider` (`:3152-3172`). Three changes, all in that existing Store (no new
writer, no version bump, an absent key reads `{}`):
1. `_stuck_state_snapshot` (`:3090-3107`) gains the sorted `(eid, iso)` tuple of `_p22_bed_cap_since`. Without this,
   the dirty gate never saves a cap-clock change. That would be a Bug Class #53 site and is mutation-drilled below.
2. `_stuck_state_payload_provider` writes the key `"bed_cap_since"` as `{eid: iso}`.
3. `_async_load_stuck_state` restores `"bed_cap_since"` next to `sensor_on_since` (`:3053-3058` pattern; a bad
   timestamp is skipped).

**Boot window.** HA restarts and the bed reads `unavailable` for about 73-100 s (measured, §1.2) or `unknown` / no state
before ESPHome connects. Those readings leave the restored clock untouched (rules above), so the run keeps its pre-restart
start. If the first REAL reading is `off`, the clock pops; if it is `on`, the clock continues. Downtime counts toward the
cap (errs toward excluding). The MED-1 guards (`_d2_boot_settle_done()` and `_post_restart_seen_on`) still gate the
exclusion, so a restored clock never excludes before boot settle and a live `on`.

**(b) The exclusion, in `_p22_stuck_sensor_set`** (`coordinator.py:2850`; it stays the single producer and stays callable
on a stub coord). The comparand for both the threshold and the kill switch is the instance attribute
`self._stuck_sensor_hours` (`coordinator.py:407`, compared at `:2872`), NOT a const read at call time (review MED-3). The
cap is `const.STUCK_P22_BED_MAX_HOURS`, read at call time. Steps:
1. `self._p22_bed_exempt = {}` (entry reset; per-tick value). Compute `base` exactly as today.
2. If `cap <= self._stuck_sensor_hours` (incl. 0) ⇒ kill switch: return `base` unchanged, with no cap additions.
   Byte-identical to develop for every input.
3. `hs = self._house_state_value()`, read once before the loop. This is the one existing reader
   (`coordinator.py:3449-3462`); it never raises. `sleep_family = hs is not None and hs in
   CROSSING_VISION_ANCHOR_P22_HOLD_STATES`. None or `unknown` ⇒ not exempt (review HIGH-1(b), MED-1). There is no second
   house-state read anywhere.
4. For each bed-class `s` in `base`: if `sleep_family` and the cap-clock age is < cap ⇒ drop `s` from the result and
   record `self._p22_bed_exempt[s] = cap_since`. A missing cap clock counts as age 0: a bed in `base` always has one,
   because `on` set both clocks on the same tick.
5. Cap additions: for each bed-class input of the room whose cap-clock age is ≥ cap, that reads `on` this tick, that is
   in `_post_restart_seen_on`, and with boot settled ⇒ add it to the result even if `_sensor_on_since` was reset by an
   unavailable tick. Record it in `self._p22_bed_capped` (a per-tick set, entry-reset) so D3 can page it.
6. A class-resolution exception for an input ⇒ treat it as not bed-class. It then keeps today's P22 answer, and today's
   answer never holds a bed past what it does now.

The caller at `:4435` stores `self._p22_last_tick_set = frozenset(result)` right after the call (D4 reads it). The rest
of the call site is unchanged.

#### Acceptance Criteria
- **Verify:** bed cap-clock 5 h, house `sleep` ⇒ not in the set, listed in `_p22_bed_exempt`. Same for `waking` and
  `home_night`.
- **Verify:** bed 5 h, house `home_day` / `home_evening` / `away` / `guest` / `unknown` / **None** ⇒ in the set
  (pre-change; None is NOT exempt).
- **Verify:** bed cap-clock 12.0 h, house `sleep` ⇒ in the set (cap); 11.9 h ⇒ not. Boundary pinned on both sides.
- **Verify (review HIGH-1(d), the restart and reconnect sequence):** bed `on` at t0. Unavailable for 90 s at t0+3 h
  (P22 run clock pops, cap clock kept). Back `on`. Simulated restart at t0+8 h: persist, new coordinator, restore, two
  ticks with no state then `unavailable` for 100 s, boot settle, `on`. Unavailable again at t0+11 h. House pinned `sleep`
  throughout. Expected: not excluded at t0+11.9 h; EXCLUDED at t0+12 h of wall-clock time since the last observed `off`,
  and `p22_bed_cap` paged. The same sequence with a single `off` reading at t0+6 h ⇒ excluded at t0+6 h+12 h, not before.
- **Verify:** reconnects every 3 h with no restart, house None the whole time ⇒ excluded at 4 h (None is not exempt).
  Under house pinned `sleep` ⇒ excluded at 12 h. Never held beyond 12 h.
- **Verify:** radar run 5 h, house `sleep` ⇒ in the set (INV-BED-NARROW). This discriminates a wrong predicate such as
  `is_still_holder`, which is True for radars and would widen scope. Radars get no cap clock entry.
- **Verify:** cap knob 0, and cap 3.0 with `_stuck_sensor_hours` 4.0 ⇒ the bed is excluded at 4 h in sleep, with no cap
  additions and no `_p22_bed_cap_since` effect on the result (kill switch compares against the instance attribute).
- **Verify:** a registry exception during class resolution ⇒ the bed is excluded at 4 h (today's behaviour).
- **Verify (review LOW-3):** an exempt bed in sleep falls through the duty-cycle loop (`coordinator.py:4485-4488`, which
  skips only inputs in the P22 set) and is NOT promoted, because predicate (3) fails: Master Bedroom has no corroborator.
  This holds with house state None too, where `_d2_house_state_allows` (`coordinator.py:2809-2835`) fails OPEN and
  predicate (2) passes. A bed duty-cycle label and NM are allowed; a `stuck_dutycycle` exclusion is not.
- **Test:** `test_p22_bed_exempt_in_sleep_family`, `test_p22_bed_excluded_outside_sleep_family`,
  `test_p22_bed_house_state_none_not_exempt`, `test_p22_bed_cap_boundary`,
  `test_p22_bed_cap_clock_survives_unavailable_and_restart` (the sequence above, through the real Store payload and
  `_async_load_stuck_state`, not a stub dict), `test_p22_bed_cap_clock_reset_only_by_off`,
  `test_p22_bed_reconnects_never_hold_past_cap`, `test_p22_radar_unchanged_in_sleep`, `test_p22_bed_cap_kill_switch`,
  `test_p22_bed_fail_closed_on_error`, `test_p22_bed_exempt_dutycycle_not_promoted` (incl. house None),
  `test_p22_non_bed_byte_identical_golden` (a recorded tick sequence of the 17 live P22 inputs including radars, before
  vs after: identical sets).
- **Mutation (framing C), one site at a time:**
  - neuter the house-state condition ⇒ `test_p22_bed_excluded_outside_sleep_family` RED;
  - treat None as sleep-family ⇒ `test_p22_bed_house_state_none_not_exempt` RED;
  - neuter the cap comparison ⇒ `test_p22_bed_cap_boundary` RED;
  - let `unavailable` pop the cap clock ⇒ `test_p22_bed_cap_clock_survives_unavailable_and_restart` RED;
  - drop `bed_cap_since` from `_stuck_state_snapshot` ⇒ same test RED (dirty gate never saves);
  - drop the restore of `bed_cap_since` ⇒ same test RED;
  - delete the cap-addition step ⇒ `test_p22_bed_reconnects_never_hold_past_cap` RED;
  - replace `is_p22_bed_class` with `is_still_holder` ⇒ `test_p22_radar_unchanged_in_sleep` RED;
  - drop the `_p22_bed_exempt` reset ⇒ `test_automation_health_hides_exempt_bed` (stale case) RED.
- **Live:**
  - On the first night after deploy there is no `anomaly_log` row with `coordinator_id='stuck_signal' AND
    metric_name='continuous'` naming a bed entity, timestamped between 21:00 and 06:00 CST.
  - The Master Bedroom Automation Health sensor does not read `stuck_sensor` overnight. It lists the right side in
    `p22_bed_exempt` once that side's run passes 4 h.
  - `binary_sensor.master_bedroom_occupied` has no off stretch between 22:00 and the first morning exit.
  - The per-room stuck Store (`.storage/stuck_state_<entry_id>`, key from `_stuck_store_key`, `coordinator.py:3031-3033`) carries `bed_cap_since` while
    the bed is on.
  - Discriminator: if the classification is broken (family still `unknown`), the `continuous` row reappears near
    00:30-04:30 and `p22_bed_exempt` stays empty. If no run passes 4 h, there is no row and `p22_bed_exempt` stays
    empty: re-check the next night (measured ≥ 4 h on 3 of 8 nights).

### D2b: Post-sleep grace, max 4 h after sleep ends (DECIDED by operator 2026-12-19: "Yes" to "4 more hours after the house wakes, never more than 12 hours total"; BUILD THIS)
The operator's reading, being confirmed: "So you mean it stops holding the room after 10am? Ie max 4 hours after sleep
is off?" Alternative if not confirmed: **drop at the transition**, i.e. D2 exactly as written above (the bed is excluded
on the first non-sleep-family tick once its P22 run is past 4 h).

**Rule.** A bed-class input is exempt from the 4 h P22 rule while EITHER:
- the house state is in `CROSSING_VISION_ANCHOR_P22_HOLD_STATES`, OR
- `now - self._p22_hold_last_seen < timedelta(hours=self._stuck_sensor_hours)` (the grace).

In both cases the cap clock must also be < `STUCK_P22_BED_MAX_HOURS`. The cap wins over the grace. The grace length is
the instance threshold (4 h), so it has no new knob. Kill: the D2 cap kill switch also turns the grace off.

**Capturing the transition time.** NEW `self._p22_hold_last_seen: datetime | None` holds the wall-clock time of the last
P22 evaluation (`_p22_stuck_sensor_set`, each 30 s tick) at which `_house_state_value()` returned a hold state. So "the
moment the house left those states" is known to within one poll.
- It is written only on a hold tick. A non-hold tick leaves it, so the grace runs from the last hold tick.
- None / `unknown` house state never writes it and never counts as a hold tick.
- One per room coordinator; it is house-level data, but each room keeps its own copy (no cross-room state, no new
  signal).

**Restart-safe.** Persist it in the same stuck Store as `bed_cap_since` (D2): a snapshot tuple entry, a payload key
`hold_last_seen`, and a restore in `_async_load_stuck_state`.
- A missing or unparsable stored value ⇒ None ⇒ no grace (fail closed).
- A restart during sleep keeps the stamp.
- A restart after waking restores the pre-restart stamp, so the grace keeps counting from the real transition and a
  restart cannot extend it.
- The boot window (house state None) adds nothing.

**Outside the window (bed-class only).** The 4 h rule reads the cap clock, not the P22 run clock, so an
unavailable / restart reset of `_sensor_on_since` cannot add another 4 h. This is the dead-input doctrine: a dead reading
does not end a run. So a bed-class input that is not exempt is excluded when its cap-clock age is ≥
`self._stuck_sensor_hours` (live `on`, seen live-on since boot, boot settled). Non-bed inputs are unchanged.

**Worked timeline** (waking at 06:00, home_day at 06:01, last hold tick ≈ 06:01):
- grace to ≈ 10:01;
- a lie-in that started 23:00 is held to 09:59 and dropped at 10:01 (cap clock 11 h < 12 h, so the grace decides);
- a night that started 21:00 is dropped at 09:00 by the 12 h cap, before the grace ends.

#### Acceptance Criteria
- **Verify (lie-in):** bed `on` from 23:00 with no `off`; sleep → waking 06:00 → home_day 06:01. At 09:59 the bed is
  not excluded (in `_p22_bed_exempt`). At 10:01 it is excluded, with the ordinary `continuous` page and no
  `p22_bed_cap`.
- **Verify (cap first):** bed `on` from 21:00, same transitions. At 08:59 it is held. At 09:00 it is excluded with a
  `p22_bed_cap` page (12 h cap), although the grace runs to 10:01.
- **Verify (stuck in home_day after a restart):** bed `on` since 07:00, last hold tick 06:01 (stored). HA restarts at
  14:00, with the bed unavailable for 100 s, then `on`. After boot settle, at the first live-on tick (≈ 14:05), the bed
  is excluded: the grace ended 10:01 and the cap-clock age 7 h is ≥ 4 h. The pre-change code would have held it until
  ≈ 18:05 because the restart reset its P22 run clock.
- **Verify (fail closed):** no stored `hold_last_seen` after a restart into home_day ⇒ no grace; a restart in home_day
  with a stored stamp older than 4 h ⇒ no grace; house state None at every tick ⇒ never stamps, never exempt.
- **Verify:** a radar in the same scenarios is byte-identical to develop.
- **Test:** `test_p22_bed_grace_lie_in_held_to_0959_dropped_1001`, `test_p22_bed_grace_cap_wins_0900`,
  `test_p22_bed_stuck_home_day_after_restart_excluded`, `test_p22_bed_grace_fail_closed_no_stamp`,
  `test_p22_bed_grace_restart_does_not_extend`, `test_p22_hold_last_seen_persisted`.
- **Mutation:** stamp on non-hold ticks too ⇒ `test_p22_bed_grace_lie_in_held_to_0959_dropped_1001` RED (the grace never
  ends); drop the persist / restore of `hold_last_seen` ⇒ `test_p22_bed_grace_restart_does_not_extend` RED; use
  `_sensor_on_since` for the bed's 4 h rule ⇒ `test_p22_bed_stuck_home_day_after_restart_excluded` RED.
- **Live:** in the first week, any morning bed run that is still on after home_day starts stays counted until about
  10:00 at the latest. No `continuous` row on a bed entity before about 10:00 CST, unless the cap fired (a `p22_bed_cap`
  row).

**Invariant impact if confirmed.** INV-BED-SLEEP extends to "in hold states, or within `self._stuck_sensor_hours` after
the last hold tick". INV-BED-CAP is unchanged (12 h, any state). The §10 lie-in residual becomes "a lie-in past about
10:00 is dropped". Option C (BLE) stays parked.

### D3: Cap trip-wire page
When a bed-class input is in `self._p22_bed_capped` this tick (D2 step 5: cap-clock age ≥ cap, not merely the house
leaving the sleep family), fire `fire_stuck_signal(kind="p22_bed_cap", key=(room, entity), severity="HIGH")` once per (room, entity) per day,
diagnosis "room <room>: bed sensor <entity> on continuously for <h> h, past the <cap> h cap; excluded from occupancy;
likely a stuck bed sensor". The ordinary `continuous` page keeps its text and latch. Both write their `anomaly_log` row
through the existing helper.
#### Acceptance Criteria
- **Verify:** bed cap clock reaches the cap in `sleep` ⇒ exactly one `p22_bed_cap` page + one anomaly row; next tick none; next day
  (run still on) one more.
- **Verify:** bed excluded at 4 h in `home_day` (run 5 h) ⇒ the ordinary `continuous` page only, no `p22_bed_cap`
  (discriminates a cap page wired to every bed exclusion).
- **Test:** `test_p22_bed_cap_pages_once_per_day`, `test_p22_bed_daytime_exclusion_not_cap_page`.
- **Live:** none expected (no stuck bed). The trip-wire is visible by construction: an `anomaly_log` row with
  `metric_name='p22_bed_cap'` and an NM HIGH. Zero rows is the healthy state; a row is a finding to dispose against the
  bed's real state.

### D4: Display consumers read the producer's per-tick result (review MED-2)
The two sites `sensor.py:2557-2563` (state `stuck_sensor`) and `:2628-2635` (attributes `stuck_sensors` /
`stuck_sensor_count`) stop re-deriving P22. Today they use wall-clock `now`, a strict `>`, and no boot guards. Both now
read `getattr(c, "_p22_last_tick_set", frozenset())`, the frozenset the call site at `coordinator.py:4435` stores after
`_p22_stuck_sensor_set` returns.
- **Source: the stored copy, not `_exclusion_set.entities_for_client("p22_continuous")`.** The exclusion set is
  `reset_tick()`-ed mid-tick (`:4432`) and later clients write into it, so a read between ticks reflects the last tick
  only by ordering accident. The stored frozenset is assigned once per tick.
- **Entries:** `{entity_id, on_since}`. `on_since` is `_sensor_on_since[eid]`, else `_p22_bed_cap_since[eid]` (a
  cap-added bed whose P22 run clock was reset).
- **New attribute `p22_bed_exempt`:** `[{entity_id, on_since}]` from `c._p22_bed_exempt` (empty when none). Add it to
  the sensor's unrecorded attributes if it declares any; otherwise it is static during a run.
- **Display-only change for every room:** the attribute now matches the producer (`>=`, boot settle, seen-live-on)
  instead of disagreeing for 0-30 s and during boot. That is intended. No trust reader uses these attributes.
#### Acceptance Criteria
- **Verify:** exempt bed ⇒ state not `stuck_sensor`, not in `stuck_sensors`, listed in `p22_bed_exempt`. A stuck radar
  in the same room still shows `stuck_sensor`.
- **Verify:** an input at exactly `_stuck_sensor_hours` shows as stuck (`>=` parity). An input past the threshold before
  boot settle does not (guard parity). Both are cases where the old re-derivation disagreed with the producer.
- **Verify:** a cap-added bed (P22 run clock reset by an unavailable tick) shows in `stuck_sensors` with the cap-clock
  `on_since`.
- **Test:** `test_automation_health_hides_exempt_bed`, `test_automation_health_still_shows_stuck_radar`,
  `test_automation_health_reads_producer_set_parity`, `test_automation_health_shows_cap_added_bed`.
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
| 12 h bed cap (operator 2026-12-19) | `STUCK_P22_BED_MAX_HOURS` (const.py, next to `STUCK_P22_HOURS`) | 1 (module const, review-only) | It bounds how long one device can hold a bedroom; moving it moves a safety bound on a trust input, so a change should be reviewed, and it is set from a measurement (§2). | Any value ≤ the room's `self._stuck_sensor_hours` (initialised from `STUCK_P22_HOURS`, `coordinator.py:407`), incl. 0 = no exemption and no cap additions, exact pre-change behaviour. |
| Sleep-family states | REUSED `CROSSING_VISION_ANCHOR_P22_HOLD_STATES` | 1 | One concept, one constant. | Empty set = no exemption (an unreadable house state is never exempt). |
| `BedPresenceMk1` → `bed_pressure` | `FAMILY_BY_MODEL_ID` entry | 1 | Empirical registry fact, golden-tested. | Removing the entry restores the old behaviour. |
| 4 h | existing `STUCK_P22_HOURS` | 1 | unchanged | unchanged |

## 7. Marginal-benefit check and alternatives considered

- **Chosen (A): sleep-family exemption + cap.** Captures the whole measured harm (every one of the 5 bed drops was in
  sleep). A stuck bed in daytime is still dropped at 4 h, as today.
- **(B) still-holder + cap only, no house-state gate.** Simpler (no house-state read) and also covers a lie-in and an
  afternoon-into-evening bed session. Cost: a bed stuck on during the day holds Master Bedroom occupied (HVAC bedroom
  keep-on, no vacancy lights) for up to 12 h instead of 4 h, and the operator's own stuck-bed signature ("on all day with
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
Plus framing G (goal fidelity: narrow bed-only, cannot be stuck forever) in the plan review. Review B must include the
cap-clock persistence path (snapshot, payload, restore) and the boot unavailable window.

## 9. Non-goals
- Radars (ZK / ZX / LD2410 / Screek / Inovelli / MS600) and every other still holder: unchanged.
- Editing the radar rows of `SENSOR_FLEET_CLASSES.md` (contradiction already flagged to the operator).
- Changing `STUCK_P22_HOURS`, the off-gap tolerance, the duty-cycle detector, P24, the zone tier / census
  (STEP-EXCLUDE-4) or the crossing anchor rule.
- Setting a `sensor_capabilities` override in Master Bedroom; silencing the nightly bed `dutycycle` NM (separate decision).
- The BLE leg (parked, §7 C), naps / lie-in handling beyond the measured need, a Number entity for the cap.
- The orphan duplicate `BedPresenceMk1` device record (`eabd3680...`) cleanup (HA-side housekeeping, not URA).

## 10. Named residuals
- **First boot after deploy (build review B-L2, accepted).** The old Store has no `bed_cap_since`. The run start falls
  back to the restored P22 run clock, but if the bed reads unavailable / unknown in the boot window that clock pops, so
  the cap clock starts at the first live `on`. A bed already on at deploy can therefore get one fresh 12 h, once.
- **Over-age restored cap clock is kept (review B-L1, not taken).** Dropping it at load would give a stuck bed a fresh
  12 h after every restart.
- **Bound on a stuck bed (rewritten after review HIGH-1).** A bed that reads `on` with no observed `off` is counted in
  room fusion for at most `STUCK_P22_BED_MAX_HOURS` of wall-clock time since its last observed `off`. Unavailable
  stretches, ESPHome reconnects, HA restarts, an unreadable house state and a pinned sleep state do not extend this.
  The only added delay is the existing boot guard after a restart: boot settle plus the first live `on`. A bed that
  reports a real `off` at least once per 12 h restarts the cap clock each time. That is a sensor that is not stuck
  (P22 cannot tell it from a sleeper), and the duty-cycle detector is the tool for that shape.
- **A lie-in.** An unbroken bed run of 4 h or more still on after 06:01 (home_day) is dropped at that tick. Measured
  0 times; parked, §7 C.
- **An afternoon bed session** of 4 h or more that ends before 21:00 is dropped, as today (one ambiguous case in
  7 months).
- **Unreadable house state** (no presence coordinator): the bed is dropped at 4 h, as today. This is the trust-path fail
  direction.
- **House pinned to GUEST overnight** by a manual override (GUEST is not sleep-family): the bed is dropped at 4 h, as
  today. With the default stay rule the night yields to HOME_NIGHT / SLEEP (STATE_OF_PLAY §7).
- **Crossing anchor past the cap in a sleep-family state:** it still treats the bed as holding (pre-existing D-M1 rule,
  display / shadow consumer).
- **Display parity:** the Automation Health attributes now follow the producer in every room (D4). This changes display
  only.

## 11. Open questions for the operator
1. DECIDED 2026-12-19: cap 12 h.
2. **DECIDED 2026-12-19 (operator: "Yes")**: build D2b, the post-sleep grace (§5 D2b, recommended) or option A as written (drop at the transition). Earlier framing, kept for the record: accept option A (recommended default: sleep / waking / home_night gate; lie-ins past 06:01 drop the bed at the home_day edge, measured 0 times) over B
   (no gate; a daytime stuck bed holds the bedroom up to the cap)?

## 12. Review record

**Plan review 1 (2026-12-19): REVISE, 1 HIGH, 3 MEDIUM, 3 LOW. All amended in place above.**

| ID | Finding | Resolution |
|---|---|---|
| HIGH-1 | The cap clock reset on any not-on, including unavailable. `right_slow` was unavailable 8 times in 8 days, 3 of them 73-100 s after HA start. With house state None treated as exempt, or pinned to sleep, a stuck bed could be held forever. The "survives restart" claim was false live and its stub test was hollow. | (a) New persisted `_p22_bed_cap_since`, popped only by an observed `off`. Persisted in the existing stuck Store (snapshot `:3090`, payload `:3152`, restore `:3053`; load before first tick `:1999`). The boot unavailable window leaves it untouched (D2). (b) House state None is NOT exempt. (c) §10 residual rewritten. (d) Restart and unavailable sequence test through the real Store path, plus mutation drills on snapshot / restore / pop rule. INV-BED-CAP restated. |
| MED-1 | The house-state failure criterion was inconsistent; the helper never raises. | One read via `_house_state_value()`; None or `unknown` = not exempt; no second reader (D2 step 3). |
| MED-2 | The display sites re-derive P22 (wall-clock, strict `>`, no guards). | Both read the stored per-tick `_p22_last_tick_set`. The choice over `entities_for_client` is justified in D4. Parity tests added. |
| MED-3 | Comparand for threshold and kill switch. | `self._stuck_sensor_hours` (`coordinator.py:407`, `:2872`) for both. |
| LOW-1 | Family is per device: all 13 entities, including the connectivity `_status`, would be bed-class. | Bed-class also requires registry device class `occupancy` (D1). |
| LOW-2 | §1.2 missed records. | Added `384735717...` (BLE record, `esp32-c3-devkitm-1`, via `49440108...`) and `19e87a3b...`. Behaviour unaffected. |
| LOW-3 | Duty-cycle fall-through. | `test_p22_bed_exempt_dutycycle_not_promoted`, including house None, where `_d2_house_state_allows` fails open. |

Operator decisions: cap DECIDED 12 h (2026-12-19). The house-state gate is PENDING: the recommended reading is "max 4 h
after sleep is off" (D2b); the alternative is drop at the transition.
