# AUDIT: Master Bedroom bed sensor dropped after 4 h on (P22 continuous-on rule)

Date: 2026-12-18 (CST). Read-only probe. Triggered by the operator on the STUCK-SENSOR-S3B-S1-1 overnight finding (card `docs/planning/kanban.data.yaml:35859`, `correction_2026_12_18_overnight`).
Read first: `docs/architecture/SENSOR_FLEET_CLASSES.md` (all), PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md §4.3b (P22), §4.4, §5. Code at file:line wins.

## Answer in one paragraph

The drop is the Fix #9 / P22 "continuous-on" rule. It was written 2026-03-02 (commit `14e563697`, v3.6.14) as a blanket 4 h timer for EVERY input in `motion_sensors`, `presence_sensors` and `occupancy_sensors`, with no class concept. It has been made smarter for motion-class inputs only (S1, `c8af8414a`, 2026-11-15: off-pulse tolerance). The S1 plan wrote "making P22 itself class-aware for room fusion" down as an explicit NON-GOAL (`PLANNING_stuck_sensor_truth.md:441-444`), and a still-holder class gate was built (`sensor_capability.is_still_holder`, `:537`) but it is used ONLY to deny the off-gap tolerance, never to exempt a still holder from the exclusion. So a pressure bed sensor, which legitimately reads on for 6+ h, is treated like a stuck PIR. "No harm" is real but is luck of redundancy (the partner-side bed sensor plus radars), not design: the bed sensor is the only input in the room that holds a sleeper.

## 1. Mechanism (file:line)

- Run stamping: `coordinator.py:4404-4406` calls `_p22_stamp_tick(now, (motion_sensors, mmwave_sensors, occupancy_sensors))`. Body `coordinator.py:2904-3000`. For tolerance 0 (all still holders and unknown families): `_sensor_on_since[sensor] = now` on first on-tick, popped on ANY observed not-on (`:2927-2943`). It samples per coordinator tick, so a 1-2 s off blip between ticks does not reset the run (see 12-17 below).
- Exclusion set: `_p22_stuck_sensor_set` `coordinator.py:2850-2875`: `(now - since) >= self._stuck_sensor_hours` AND boot-settled AND seen live-on post-restart. No class, no house-state gate. Then `coordinator.py:4435-4441` promotes each into the exclusion set as client `p22_continuous`; logs/NM `"stuck on for 4.0 hours - ignoring"` via `_emit_p22_stuck_sensor_for_tick`.
- Knob: `const.py:6625 STUCK_P22_HOURS = 4.0` (rung 1, review-only). `const.py:6636 STUCK_P22_OFF_GAP_TOLERANCE_S = 10.0` (motion class only).
- "Stuck" definition: input reads `on` continuously for >= 4 h. Nothing else (no corroboration, no sleep gate, no class).
- Consumers of the exclusion: room fusion via `_fusion_filter_active` (`coordinator.py:3184-3194`), so the room tick ignores the excluded input. The zone tier/census read substrate raw (STATE_OF_PLAY §4.3b "Reach").
- Separate nightly noise, not the drop: the duty-cycle detector flags the bed sensor almost every night (anomaly_log `dutycycle` rows 11-09..12-18). It is notify-only here because Master Bedroom has no `motion_sensors`, so `_promote_dutycycle_to_exclusion` fails predicate (3) (no corroborator) at `coordinator.py:4015-4018`; it is also barred in SLEEP/WAKING/HOME_NIGHT by predicate (2) (`:4011-4013`, `_d2_house_state_allows` `:2809`). The anomaly text says "excluded from occupancy", which is misleading for this room.

## 2. Root cause / class

- Does it classify? No. `_p22_stuck_sensor_set` treats every list entry the same. The only class logic in P22 is `_p22_off_gap_tolerance_s` (`coordinator.py:2877`) -> `is_p22_motion_class` (`sensor_capability.py:554`), which only decides whether short off-gaps are tolerated.
- Why built: v3.6.14 "Automation Engine Hardening" (`git show 14e563697`): `_stuck_sensor_hours = 4.0 # hours before flagging stuck`, aimed at a stuck PIR/radar holding a room occupied forever. The duty-cycle variant (v5.35.0, `PLANNING_stuck_signal_watchdog.md:169`) was motivated by the 2026-08-09 Master Bedroom "empty-suite" cooling incident and explicitly stayed notify-only for sleepers: "a sleeping person is ~100% mmWave duty cycle with zero PIR — excluding would vacate sleeping bedrooms" (`coordinator.py:4491-4497`). The continuous rule never got the equivalent protection. `PLANNING_stuck_sensor_consequence.md:434` calls P22 "already excluding" and does not revisit still holders.
- Known and documented but un-actioned: `const.py:3908-3911` ("P22 has no house-state gate; a still sleeper on a radar reaches it at 4 h"); STATE_OF_PLAY §4.3b/§10 note STEP-EXCLUDE-4 keeps zone/night limb raw because "a radar P22-excluded at 4 h is often a still sleeper" (`PLANNING_stuck_sensor_truth.md:247`). The plan's sleep gate D-M1 (`:234-237`) was built only for the crossing-vision anchor consumer (`CROSSING_VISION_ANCHOR_P22_HOLD_STATES`, `const.py:3909`), not for room fusion.
- Which classes the rule is right/wrong for:
  - Right: motion-class (PIR, Hobeian ZG-204ZV). They cannot hold a still person (SENSOR_FLEET_CLASSES, ZV drops in 30-70 s), so 4 h `on` is a stuck device, never a person.
  - Wrong: any still holder: bed/seat pressure, true presence radar (ZK/ZX/LD2410/Screek), camera presence, BLE. A 4 h `on` is a sleeper's signature there (const.py:3911).
- Is there a class the bed sensor should belong to? Yes, two things exist and neither reaches P22 or this sensor:
  1. Capability kind `bed` (`const.py:663`; trust STRONG_EVIDENCE / failure PHYSICAL_INDEPENDENT, `sensor_capability.py:103,113`), selectable as "Bed or seat" in the options flow (`config_flow.py:13310`). Master Bedroom has NO `sensor_capabilities` override (core.config_entries), and the bed entities sit in `occupancy_sensors`, so `derive_capability` resolves them to kind `occupancy` ("Combined sensor", `sensor_capability.py:240-248`), which is NOT in `_STILL_HOLDER_KINDS` (`:522-527`). Device family resolves `unknown` (ESPHome reports the board, `esp32-c3-devkitm-1`; registry model for the Bed Presence device is the node, product `BedPresenceMk1` by ElevatedSensors). So `is_still_holder` is False for the bed sensor today even if P22 consulted it.
  2. `is_still_holder` itself (`sensor_capability.py:537`), the SENSOR_FLEET_CLASSES rule-3 property "holds a still person".
  Gap: bed is classified by nothing in the registry (no `FAMILY_BY_MODEL_ID` entry for `BedPresenceMk1`), and P22 does not read still-holder status.
- Related existing instance of the same class gap: ZIRI-LD2410-MOVING-TARGET-AS-PIR-1 and `mmwave_zigbee_ziribedroom_presence` "stuck on 19 h" (card text), and the Ziri 12-10 01:59 forced vacancy (P24 failsafe). Same family: still holders judged by duration.

## 3. Is it the only bed sensor?

- Device registry (`core.device_registry`): exactly one bed device, "Bed Presence 2bd7b4" (ElevatedSensors BedPresenceMk1; ESPHome; 13 binary_sensor entities incl. left/right x fast/normal/slow/raw, either/both). No other device model/name matches bed/seat/pressure/FP2. The `...pressure...` InvisOutlet entities are barometric, not occupancy.
- URA room configs (`core.config_entries`, domain universal_room_automation): only Master Bedroom lists them (`occupancy_sensors` = left_slow, right_slow). Other `occupancy_sensors` entries are PIR/motion devices: Guest Bedroom 2 Bathroom (ThirdReality night light), Guest Bedroom 2 Hallway (PIR), Powder and Staircase (Matter RGBW motion/occupancy). Only one `sensor_capabilities` override exists in the house: Game Room, one entity, kind `pir`. No other bed/seat/contact sustained sensor is in any room list. Aqara door/window sensors (Jaya/Ziri/DnGuest) are not in any URA list. Confirmed: only bed sensor, only one hit by kind.
- But the same rule hits other still holders by class: every `presence_sensors` radar (Screek, Hobeian ZX, Inovelli mmWave in Master Bedroom; Ziri/Jaya ZK + LD2410; Study A/B...). The 12-15 Ziri Zigbee radar "stuck on 19 h" is the same rule firing on a radar. Unknown for Wigton (URA disabled there).

## 4. Harm, measured

Data: HA recorder via REST (retention starts 2026-12-11 ~04:00 CST, so 7 nights not 14), URA DB `anomaly_log` (since 11-08, UTC timestamps; 06:00Z = midnight CST), `core.config_entries`. `binary_sensor.master_bedroom_occupied` OFF stretches 12-11..12-18 during 21:00-09:00 windows: 06:52 12-14 (9.4 min), 07:59 12-15 (23.7), 08:35 12-15 (3.1), 08:38 12-17 (9.5), 08:50 12-18 (10): all morning exits after getting up; none during sleep. (12-10 23:03 restart blip is from the card, not in this recorder window.)

Drop events (anomaly_log `stuck_signal`/`continuous`, bed sensor): 11-08 04:20 CST, 12-09 03:13, 12-16 00:49, 12-17 01:46, 12-18 00:32 (all `bed_occupied_right_slow`). Left-side runs never reached 4 h in the window (max 1.6 h, flappy).

What held the room while the right bed was excluded (recorder, CST):
| Window (excluded) | Radars (Screek + ZX + Inovelli) off >= 5 min stretches | Gaps uncovered by radars OR left bed | Result |
|---|---|---|---|
| 12-16 00:49-02:46 | 6, max 43 min, 87 of 117 min | 71 s, 134 s, 58 s | room stayed on |
| 12-17 01:46-05:51 | 12, max 43 min, 191 min | 7-12 s | room stayed on |
| 12-18 00:33-01:37 | 3, max 33 min, 58 of 65 min | 35 s, 11 s | room stayed on |
So with the right bed dropped, the LEFT bed sensor (a different sleeper, never reaching 4 h only because its on-runs break up) plus brief radar pulses carried the room; the largest uncovered gap was 134 s against the room's `occupancy_timeout` of 300 s (config, core.config_entries; I did not verify that timeout is the exact hold path, and BLE-chain hold may also contribute, see `ble_persons` live attr). Margin about 2.2x at worst.

Radars do NOT hold the sleeper: across nights 12-11..12-17 the three radars were on only 1.9-3.6 h of 9.5-11.8 h of bed-occupied time, with 26-35 off stretches >= 5 min per night (max 97 min on 12-14, 80 min on 12-18). The bed sensor was on 9.5-11.8 h per night. (This contradicts SENSOR_FLEET_CLASSES' "ZX holds a still person: Yes" for this room; one-room measurement, flag for the fleet doc, not re-litigated here.)

Counterfactual (not observed): a night with one sleeper on the right (partner away/other bed) leaves radars only for 4 h after the exclusion: 12-17 window has 12 radar gaps >= 5 min, longest 43 min, 191 of 245 min. Occupancy timeout is 300 s, so the room would flap vacant repeatedly (lights, shades, HVAC retreat). "No harm in 8 nights" is therefore luck of a two-sided bed with a restless left sensor, not a property of the rule.

Falsifier I looked for: a night-time `master_bedroom_occupied` off stretch during an excluded window. None found (above). Falsifier for "luck": if radars alone held the room >= 300 s gaps. They did not; gaps were bridged by the left bed.

## 5. Recommended correction

Fix shape: make P22 class-aware for room fusion, reusing existing primitives. Two parts:
1. Classification (registry, not name): add the ElevatedSensors `BedPresenceMk1` device to the registry-model table (`fan_veto.FAMILY_BY_MODEL_ID` / `sensor_capability.family_for_model`, the S3b `ms600-un` precedent) as a new still-holder bed family, and/or declare `kind: bed` via `CONF_SENSOR_CAPABILITIES` on both bed entities (config-first stopgap, but alone it does nothing for P22, so code still needed). Verify the registry model value of the actual device record first (`model` of the esphome node record is the board; the product name sits on the "Bed Presence 2bd7b4" device); do not match entity ids.
2. Policy in the consumer: in `_p22_stuck_sensor_set` (`coordinator.py:2850`) skip still holders (`is_still_holder(cap, family)`, `sensor_capability.py:537`) when the house is in a sleep family state (reuse `CROSSING_VISION_ANCHOR_P22_HOLD_STATES`, `const.py:3909`, and the fail-closed `_d2_house_state_allows`, `coordinator.py:2809`) or, for kind bed, with a separate long cap knob (e.g. `STUCK_P22_STILL_HOLDER_HOURS`, rung 1, about 14-16 h, so a truly stuck bed sensor still releases; unnumbered here, needs operator/Review). Keep P22 as is for motion class. Keep the drop for still holders outside sleep (a radar stuck on all day still exits at 4 h). Keep the warn NM but mark kind `still_holder_long_on` so it is not "ignoring".
   Radars (ZX/ZK/LD2410/Screek) are the same defect by class; whether to include them in the same exemption is an operator call (stuck-on radar vs sleeper: STATE_OF_PLAY §10 and the Ziri 19 h instance show both happen), so the minimum correct scope is bed + sleep-family gate, with radars handled by the same sleep-state gate.
3. Add the zero-fire trip-wire and acceptance: a nightly bed run >= 4 h in Master Bedroom must NOT write `p22_continuous`; the room must stay on when only the bed holds. Test authority: mutate `is_still_holder` to False and expect a RED named test (`test_p22_still_holder_in_sleep_not_excluded`).

Prior art to reuse (REUSE verdicts): `is_still_holder` (`sensor_capability.py:537`), kind `bed` (`const.py:663`) + options-flow label (`config_flow.py:13310`), `_d2_house_state_allows` (`coordinator.py:2809`), `CROSSING_VISION_ANCHOR_P22_HOLD_STATES` (`const.py:3909`), registry-model table precedent (`ms600-un`, SENSOR_FLEET_CLASSES S3b). NEW: bed-family registry entry and the P22 gate branch.
Marginal-benefit check: the simplest version (sleep-family exemption for still holders, no new duration knob) captures the harm; the long-cap knob and radar scope are the marginal parts.
Tier: Tier 2-DB (standing policy: changes a shared exclusion primitive consumed by room fusion, HVAC, lights, crossing ledger; presence ripple). Not Tier 3 unless the operator elevates.
Why this was missed: the card disposed it as "no harm"; per `feedback_fire_check_and_forward_trace` the fire check (drops fired 5 times in 6 weeks, 3 in the last 3 nights) was done but the forward trace to "what holds the room if the other bed side is also long-on" was not.

## Uncertainties
- Recorder retention shows 7 nights, not 14 (the 14-night view comes from anomaly_log only).
- `occupancy_timeout` 300 s as the exact vacancy hold was read from config, not traced; BLE-chain hold effect during these windows is unknown.
- Registry `model`/`model_id` string for the bed device record to key the family on was not printed; confirm before building.
