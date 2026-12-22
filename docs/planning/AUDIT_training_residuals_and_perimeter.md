# AUDIT: training residuals (Study A pucks, Master Closet) and perimeter single-camera alerts (TRAINING-CANDIDATES-1)

Run 2026-12-21 about 20:00-20:40 CST by ura-prober. Read-only: `ssh ha`, recorder `home-assistant_v2.db` and URA DB opened `mode=ro`, `/api/states` GETs only. No HA state changed. HVAC/presence state-of-play docs not read (not relevant to lighting config or perimeter alerts). Follows `docs/planning/AUDIT_lights_on_darkness_s0.md`.

## Answers first

1. **Study A pucks: config-only fix.** The pucks (`light.switch_leviton_thread_studya_pucks`) are listed under "dark only" but not under "on entry", and the entry set is built from the on-entry list. Add the pucks to `lights_on_entry`. Code behaves as written; the UI help text says dark-only only applies when the room is "Always".
2. **Master Closet: not a bug, no change needed.** The dark gate works (plug turned on at median prior lux 45, left off at median 384). The 40-1038 lx figures are the closet's own sensor seeing the closet's main light, which URA turns on in the same second. Threshold 20, dark gating via the night-light rule, sensor is in the closet.
3. **Perimeter: nothing big to change by settings; low false volume, no label signal.** 501 initial person alerts in 14 days (about 36/day). Only 46 of the 331 with a matched track look false (14%), about 20 of them g5_bullet street traffic. The single-source demote is already ON (34 demotes). Only safe settings move: set `select.ura_perimeter_vlm_gate` to `shadow` to start collecting evidence. Calibration stays blocked on a "Real / False alarm" label.

## 1. Study A pucks never turned on

**Config** (`.storage/core.config_entries`, entry `01KAAHJG9BHAP2VDTEYWDWZTA7`, title Study A, not disabled; merged data + options):
- `entry_light_action = turn_on_if_dark`, `illuminance_dark_threshold = 15.0`, `illuminance_sensor = sensor.invisoutlet_b7d0_illuminance`, `light_dark_use_sun_fallback = false`.
- `lights` (6): smart_light_...e9c00955, `light.switch_leviton_thread_studya_pucks`, fancyoverhead, two elgato, office_downlights.
- `lights_on_entry = ["light.smart_light_23031714641167590a0248e1e9c00955"]` (one entity; the pucks are NOT in it).
- `lights_on_entry_dark_only = ["light.switch_leviton_thread_studya_pucks"]`.
- `night_lights = ["light.smart_light_...e9c00955"]` (same smart light as the on-entry one), `night_lights_by_day = false`.
- `sleep_start_hour 21`, `sleep_end_hour 6`, `sleep_protection_enabled true`.

**Why the pucks never fire (code):**
- `automation.py:1831-1838`: `main_should_on = bool(lights) and (turn_on or (turn_on_if_dark and is_dark))`; dark entries at 3.8-6.5 lx are below 15, so this is true.
- `automation.py:1873-1879` calls `effective_entry_set`. In `lighting/resolver.py:129-137`: when `lights_on_entry` is set, `base = on_entry`; `dark_only` is only a SUBTRACTOR (`if dark_only and is_dark is False: base = [e for e in base if e not in dark_only]`). So the base is `[smart_light]` only, and the smart light is then stripped as a night light (`automation.py:1893-1897`). The pucks are never in the set, dark or not.
- UI text agrees (`strings.json:2412`, `translations/en.json:2412`): dark-only is "Only used when the room is set to Always: these lights still wait for dark." Study A is set to turn_on_if_dark, and the pucks are not in the on-entry list.
- The reconciler uses the same resolver, so it does not add them either.

**Recorder evidence (home-assistant_v2.db, 2026-12-14 to 12-21):**
- Pucks: 16 state rows total (13 off, 1 on, 2 unavailable), so the entity exists and is not dead; last row 12-21 15:37. Registry: `platform matter`, device `45b368d9...` (D2ELV, area study_a), `disabled_by None`. Not offline.
- URA activity log for Study A, 12-14 to 12-21: the only `light_turn_on` rows read "Turned on 0 light(s) and 0 switch(es)" with entity = the smart light, at 00:53Z, 02:30Z, 12:54Z, 23:25Z (12-16) and 00:50Z, 02:40Z (12-17) (18:53, 20:30, 06:54, 17:25, 18:50, 20:40 CST). That is the night-light-only path (`automation.py:1853-1881`). Five of six are before the 21:00 sleep start, so the sleep gate is not the cause (06:54 is just after the 06:00 end).
- Time/mode gate: a second gate exists. In sleep hours (21:00 to 06:00) with a night light present, only the night light turns on (`automation.py:1789-1799`, `resolver.py:125-127`). This would keep the pucks off after 21:00 even after the fix; it is by design.

**Verdict: config-only fix.** In Study A room options, add `light.switch_leviton_thread_studya_pucks` to the on-entry list (`lights_on_entry`, UI "lights on entry"). With `turn_on_if_dark` the pucks will then turn on only when lux is below 15 (main_should_on needs `is_dark`). The dark-only entry becomes redundant and can stay. Device problem: no. Code: no (the field semantics are documented; the surprise is a UX gap that may deserve a card: dark-only is silently inert when the room is already "if dark").

Falsifier, not yet run (I may not change config): after adding, a dark entry should log "Turned on N light(s)" with N >= 1 and the pucks should show a URA-marked on. If they stay off with the pucks in the on-entry list, this verdict is wrong.

## 2. Master Closet dark-only light on at 40-1038 lx

**Config** (entry `01M4E5E14Z6YMW6KBD7QF74FDJ`, Master Closet):
- `entry_light_action = turn_on`, `illuminance_dark_threshold = 20.0`, `light_dark_use_sun_fallback = true`.
- `illuminance_sensor = sensor.mmwave_lux_temp_hum_zigbee_mastercloset_illuminance`. Registry: `platform mqtt`, device `ca8ca329...` "Mmwave_Lux_Temp_Hum_Zigbee_MasterCloset", model "24Ghz millimeter wave and T&H sensor". The same device provides the room's `presence_sensors` entry, so it is the closet's own sensor. (Device area is empty in the registry; I take location from the room config, not the name.)
- `lights = [switch.switch_sonoffm4rm_matter_mastercloset (main, in lights_on_entry), switch.smartplug_ua_matter_masterclosetoji]`.
- The "dark-only" entity `switch.smartplug_ua_matter_masterclosetoji` is in `lights_on_entry_dark_only` AND in `night_lights` (`night_lights_by_day = false`). It is not in `lights_on_entry`, so (as in section 1) the dark-only list does nothing here. The plug is driven by the night-light rule: `nl_should_on = is_dark is True or nl_by_day` (`automation.py:1833-1835`), so it IS dark-gated at 20 lx, just through the night-light path, not the dark-only path.

**What the 40-1038 numbers are:**
- The main closet light and the plug are switched in the same second at entry (e.g. 12-19 13:02:05Z and 14:48:00-01Z, URA-marked), so any lux sample after the ON includes the closet's own light.
- `environmental_data` (5-minute cadence, room_id = entry id): occupied rows read 246-340 lx, empty rows read 0 (12-19 00:01Z to 00:12Z, 01:41Z to 05:54Z), with stale holds of 32-46 right after the light goes off. The closet sensor is recorder-excluded, so decision-time lux cannot be read directly (`RUNBOOK_recorder_excludes.md`).
- Gate discrimination, 170 presence-on entries 12-14 to 12-21: plug on in 55, off in 115. Prior 5-minute lux: median 45 for entries where the plug came on, median 384 where it did not. If the gate were not working these two medians would match.
- Residual: 37 of the 55 plug-on entries had a prior sample at or above 20, but those are mostly stale 40-52 holds (30 of 37 had `occupied = 0` in the prior sample), and 18 of the 115 no-plug entries had a prior sample below 20. Both mean the 5-minute sample is too coarse to judge a single decision, not that the threshold is wrong. The S0 figure "23 of 35 ONs above threshold" is the same artifact.

**Verdict: no change needed (measurement artifact).** There is no config value that fixes it: a higher threshold would only make the stale 40-50 holds count as dark and cost real darkness cases. If someone wants a true decision-time read, the one lever is the sensor's illuminance report interval (`number.mmwave_lux_temp_hum_zigbee_mastercloset_illuminance_interval` exists in the registry; I did not read its value). I did not verify that lever fixes anything. Closet lux while URA's own light is on can never be a dark/bright label; exclude Master Closet from lux-based training.

## 3. Perimeter single-camera person alerts

**Measurement (URA DB, window 2026-12-08T00:00Z to 2026-12-22T01:56Z, about 14 days; `notification_log` retains from 12-08):**
- `notification_log` `hazard_type=exterior_person`: 2046 rows (2-6 rows per alert, one per channel plus audit rows). Grouped by trigger entity within 6 s and by title: 501 initial alerts, 339 repeats, 130 escalations, 17 "Repeats stopped", 15 [ACK] rows removed. Initial alerts by severity at first send (gate `severity_after` where a gate row exists): HIGH 197, CRITICAL 156, MEDIUM 38, LOW 2.
- Initial alerts by camera key (from `perimeter_gate_decision.camera`; where no gate row matched, the entity is shown): sonoffwindow 93, g5_bullet 87 + 32 (`_person_detected`) + 16 (`_occupancy_2`) = 135, rear_ptz 43 (+15 unmatched), pool_equipment 40 (+16), front_side_ptz 39 (+9), utilities_ptz 22 (+8), armcrest 21, hot_tub 17 (+3), reolinkstudybporchptz 15, back_yard 10 (+1), garage_b 6 (+8).
- Join to `memory_episodes` `exterior_track` (label person, within 90 s, same camera): 331 of 501 alerts matched a track (the rest had no gate row or no track within the window, so the false rate is of the matched set). "False-looking" = the track saw one camera only AND (duration 3 s or less OR best score under 0.6): **46 of 331 (14%).** By camera: g5_bullet about 20 (6 + 14, mostly the `_person_detected` Protect leg; 15 of 16 of the unmatched g5 Protect tracks scored under 0.6), pool_equipment about 8, rear_ptz 3, utilities_ptz 3, back_yard 3, others 1-2 each. Total person tracks 405; single-camera 287.
- Existing gates, from gate rows: the single-source demote did fire. `would_demote and demoted` = 34 in 14 days: g5_bullet 17, pool_equipment 8, utilities_ptz 4, front_side_ptz 3, back_yard 1, rear_ptz 1, all in daylight. Other single-source reasons: not_first_alert 170, single_nvr 138, classification_transition_exemption 79, night 53, corroborated_settle 53, not_eligible 45, adjacent_activity 15, corroborated_lookback 13. Egress mute rows: no_record 201, ambiguous 109, vetoed_unknown 59, below_floor 24, synthetic 6 (none demoted).
- Fire check: producer is alive (3142 `perimeter_gate_decision` rows, 2026-11-14 to 2026-12-22). VLM gate: zero rows (select is `off`), so it has never produced evidence.

**sonoffwindow is the biggest source (93 initial alerts, 19%), and it is NOT a false-alarm problem.** Frigate-only (all 93 gate rows `nvr_family: frigate`), in `perimeter_cameras`. Its 80 person tracks are 52 approach, 23 circling, 5 pass_by, median 19 s, 5 identified. These look like real people. If the operator does not want alerts from it, that is a camera-list or identity question, not calibration. I did not establish what the camera views (registry device has no area, model or name beyond "SonoffWindow"). Unknown.

**Knobs that exist (file:line):**
- Per-camera cooldown `PERIMETER_ALERT_COOLDOWN_SECONDS` (`perimeter_alert.py:1504-1543`; value defined in `const.py`, rung 1). Repeats are already throttled (339 repeat rows, 17 "Repeats stopped").
- Burst demote `PERIMETER_BURST_DEMOTE_ENABLED = True`, `PERIMETER_BURST_NIGHT_ONLY = True`, window 23:00-05:00 (`const.py:2583-2607`, evaluated at `perimeter_alert.py:2764`).
- Single-source first-alert demote: switch `perimeter_single_source_demote` (`const.py:2652-2653`, default False; **live ON**, `switch.ura_perimeter_single_source_demote`), min agreement 0.6, min samples 20, settle 8 s, window 100 (`const.py:2656-2659`), daylight only (`const.py:2665`, `perimeter_alert.py:5052`).
- Zone-agreement demote: `perimeter_zone_agreement_demote` (`const.py:2647-2648`; live OFF).
- VLM person check: `select.ura_perimeter_vlm_gate` (`perimeter_alert.py:4920-4957`; live OFF). A `PERSON: NO` on a Frigate-event frame lowers an alert to LOW only in `enforce`.
- There is no per-camera min-confidence knob in this module; `best_score` is only recorded on the track, not a dispatch gate (I did not find one; grep of `perimeter_alert.py` for confidence shows only leg-trust uses at about :1870-1893).

**Verdict: nothing to change in the main settings; a calibration candidate exists but cannot be trained today.**
- Settings change that is safe and useful: set `select.ura_perimeter_vlm_gate` from `off` to `shadow`. Shadow records decisions without changing severity (`perimeter_alert.py:4920-4957`), so it gives the first durable evidence for g5_bullet/pool_equipment ghosts. It adds an image-model call per alert (cost, not risk). It is the operator's call because it changes the enrichment prompt (`perimeter_enrichment.py:263-292`).
- Do NOT turn on `perimeter_zone_agreement_demote` or widen single-source demote to night: the daylight-only rule is an operator safety ruling (`const.py:2660-2665`), and the 11-13 audit found 2 of 18 g5_bullet demote candidates were real people on own property (`AUDIT_perimeter_settings_and_masks_2026_11_13.md`). The 14-day numbers (46 false-looking of 331, about 3 a day) do not justify the risk.
- Calibration candidate: per-camera single-source agreement threshold for g5_bullet (live rate 28/41 = 0.683 against a global 0.6, per the 11-13 audit; I did not re-read the agreement file's current rate). It needs a truth label: `AUDIT_training_candidates.md` S1 already says the labels are missing (ack is not truth). Without a "Real / False alarm" action, no training can run.
- Not worth building now: volume is about 36 initial alerts/day with about 14% false-looking.

## Falsification and limits

- Would disprove Q1: pucks appear in a URA activity row or a URA-marked on within a dark entry. None in 7 days (pucks have 1 on state in the week, no URA-marked parent seen in the log). Not verified by editing config (read-only).
- Would disprove Q2: a no-plug entry with prior lux < 20 AND `occupied=0` AND later lux holds low. There are 18 no-plug entries below 20; I did not check each. They might be hand-off or hold-window cases (`light_manual_off_cooldown_s 900`, `light_manual_on_hold_s 3600`); unknown.
- Q3 limits: group-by-6-seconds is an approximation, 34% of alerts had no matched track, and `notification_log` holds only about 14 days. "False-looking" is a proxy, not truth (no label exists). HA error log was not read.

## Cards this suggests (not created; I edited nothing)

- Config: add the pucks to Study A's on-entry list (operator action, one field).
- UX: the dark-only field is inert when the room is already "if dark" (Study A) or when the entity is only a night light (Master Closet). Consider a config-flow warning.
- Perimeter label signal ("Real / False alarm") remains the blocker for any perimeter training.
