# Wigton climate stage: the household's temperature ranges on URA HVAC control

Card: WIGTON-URA-REENABLE-1 (climate stage of `PLANNING_wigton_lightup.md` §2 Stage 3 / §4 "Climate").
Status: PLAN ONLY, nothing applied. Every step marked **[change]** needs the operator's go. No code.

Operator asks carried here: 12-19 "We will not just watch, we will actuate, but we will find the customers'
preferences like HVAC temp range"; card `plan_2026_12_19` "climate observation week with arrester/nudge/reset OFF";
12-20 Master Suite day "71-73 or 70-72" (default 71-73).

## 0. Institutional context verified

Read completely before anything else: `docs/Coordinator/HVAC_ARCHITECTURE_STATE_OF_PLAY.md` (all 774 lines, incl. §5b
ecobee facts, §9e four gates, §10 ledger C1-C39). Nothing below re-asserts a §10 claim. Relevant ledger entries:
C30 (Seasonal Baselines exist house-wide and are never missing), C33 (ecobee stores S10 ranges URA-side), C35/C36
(select readable in heat_cool; `held` is the oracle).

Also read: `RUNBOOK_wigton_ura_reenable.md`, `PLANNING_wigton_lightup.md`, card WIGTON-URA-REENABLE-1 fields
`household_answers_2026_12_20`, `household_map_2026_12_20`, `operator_2026_12_20_master_suite_range`,
`plan_2026_12_19`, `operator_2026_12_20_decisions`, `build_2026_12_20`, `stage1_2026_12_19`.

Everything proposed is REUSED; nothing NEW.

| Piece | Verdict | Where |
|---|---|---|
| Per-zone numbers | REUSED: each ecobee's own Home / Sleep / Away comfort settings, selected by URA's ecobee adapter Branch S | `hvac_strategy.py:1167-1190` (`EcobeeHomeKitStrategy` docstring); funnel `emit_select_comfort` (state of play §4.1) |
| House-wide fallback numbers | REUSED: Seasonal Baselines `hvac_baseline_winter_{home,sleep,away,vacation}_{cool,heat}` | `hvac_const.py:1334-1341`; form `config_flow.py:8457` (`async_step_hvac_baseline_presets`); reader `hvac_preset.py:126-175` |
| Add HVAC with features off | REUSED: CM "Add coordinator" → HVAC settings form, keys `hvac_arrester_enabled`, `hvac_ac_reset_enabled`, `hvac_pre_conditioning_enabled`, `zone_vacancy_sweep_enabled` | `config_flow.py:1124-1133` (`_COORDINATOR_ADD_STEP["hvac"] = "coordinator_hvac_settings"`), `:7507`; consts `hvac_const.py:153,167,168,345`; seeded at setup `__init__.py:4364-4370` |
| Post-add switches | REUSED: "26 · AC Nudge" (`..._hvac_ac_nudge`), "35 · Pre-Arrival Conditioning" (`..._hvac_pre_arrival`), "10 · HVAC Observation Mode" (`..._hvac_observation_mode`) | `switch.py:3218`, `:4778`, `:3358` |
| Min heat/cool gap | REUSED: Zone → Thermostat `hvac_thermostat_min_delta_f`, live 5.0 on all four Wigton zones; code clamps 5-10 | `hvac_const.py:790-796` |
| Custom Preset Ranges (S10) per zone | NOT USED. Its per-zone numbers come only from the Energy Coordinator's weather-comfort overrides and only for the cool side (`hvac.py:4640-4668`, low side is always the house baseline); Energy is off at Wigton and the rollout list is empty | `hvac.py:4670-4690` |

Searched for a per-zone heat setpoint in URA config and found none: `const.py`, `hvac_const.py`, `config_flow.py`
(steps at 7489-8760), `strings.json` zone steps (the only per-zone temperature field is weather-comfort
`zone_dynamic_preset_offset`, an Energy-driven cool-side shift). So **the household's per-zone ranges cannot be
typed into URA. They live on the thermostats, and URA picks which one applies.** That is the shipped design
(option C, operator rulings 2026-10-05: "URA picks the comfort setting and the numbers live on the device").

## 1. Live state at Wigton (read-only, 12-20 ~12:40 CST, `core.config_entries`, `core.entity_registry`, recorder)

- Three ecobees on `homekit_controller`, each its own config entry (Downstairs, Upstairs, master); each has a
  Current Mode select (`translation_key` `ecobee_mode`) and a `clear_hold` button:
  `climate.game_room_ecobee_upstairs`, `climate.study_hallway_ecobee_master_suite`,
  `climate.master_closet_ecobee_downstairs` (+ `select.<same>_current_mode`, `button.<same>_clear_hold`).
- **HVAC zones vs house zones.** Four house zones, three HVAC zones (one per thermostat):

  | Household name | Thermostat | URA house zones (rooms) |
  |---|---|---|
  | Upstairs | `climate.game_room_ecobee_upstairs` | Upstairs Zone (Up Guest Bedroom, Grandma Room, Kelechi room, Chinenye Room, Game room, Media Room) |
  | Master Suite | `climate.study_hallway_ecobee_master_suite` | Master Suite (Master Bedroom, Master Bathroom, Study, Study Hallway, Formal Dining) |
  | Downstairs | `climate.master_closet_ecobee_downstairs` | Back hallway (Laundry, Down Guest Bedroom, Down Guest bedroom hallway, Gym) **and** Entertainment Zone (Living Room, Receiving Room, Kitchen) |

- CM: `hvac_coordinator_enabled` false (never added); Presence and Safety on; Energy off. No `hvac_*` or
  `hvac_baseline_*` keys stored, so baselines are code defaults (winter Home 72/70, Sleep 70/68, Away 78/60,
  Vacation 80/58, `hvac_const.py:1276-1281`, cool/heat). December is winter (`WINTER_MONTHS`, `hvac_const.py:1245`).
- All four ZM zones: `hvac_thermostat_min_delta_f` 5.0, `hvac_ac_ramp_zone_enabled` false, no `ac_load_sensor`.
  Entertainment Zone has weather comfort on (offset 1); inert without Energy.
- Thermostats now: all three in `heat` (single setpoint), idle; Upstairs set 67 at 72 °F, Master Suite 70 at 71 °F,
  Downstairs 70 at 71 °F. Last 30 days: **Upstairs ran mostly `cool`** (3923 of 4379 rows, setpoints 75/79/77),
  Master Suite `heat_cool` 3923 rows then `heat`, Downstairs `heat` only. Current Mode selects read `home`/`sleep`
  at times, so **the ecobees are running their own schedules**.
- House state: Presence only came on 12-20 10:29; `home_day` since. **No night has run with Presence on, so URA has
  never produced `sleep` at Wigton yet.**

## 2. The household's ranges (Q13-Q16, as stated)

| Zone | Day heat / cool | Night heat / cool | Empty zone | Empty house |
|---|---|---|---|---|
| Upstairs | 72 / 74 | 71 / 73 | 4 °F drift | 6 °F drift |
| Master Suite | 71 / 72 → **71 / 73** (operator 12-20 default) | 69 / 73 | 4 °F | 6 °F |
| Downstairs | 72 / 74 | 71 / 73 | 4 °F | 6 °F |

Q16 Grandma runs cold (Grandma Room is on the Upstairs ecobee). Q17 Master Bedroom gets hot at random.

## 3. Picks (missing or contradictory answers, with my recommended default)

| # | Issue | Recommended default | Why |
|---|---|---|---|
| P1 | **Heat/cool gap.** Every day range (2 °F) and Master night (4 °F) is narrower than the ecobee Heat/Cool Min Delta of 5 °F (installer setting, verified on Upstairs and Master Suite 2026-10-05, §5b; Downstairs not checked). URA's own gap field cannot go below 5 (code clamp, `hvac_const.py:795`) and the baseline form refuses a gap under 3 (`BASELINE_MIN_DEADBAND`, `hvac_const.py:1353`; `config_flow.py:8583`). | Honour every **heat** point exactly; set each cool point to heat + 5 (Upstairs Home 72/77, Sleep 71/76; Master Home 71/76, Sleep 69/74; Downstairs Home 72/77, Sleep 71/76). Revisit the cool points before March (shoulder season), when cooling starts to matter. | In winter only the heat point acts in `heat_cool`. Lowering the installer min delta is an on-site installer change and would still disagree with URA's 5 °F floor on any URA-written range. |
| P2 | **Empty zone 4 °F vs empty house 6 °F.** URA sends the same `away` comfort for a vacant zone and for house `away` (`HOUSE_STATE_PRESET_MAP`, `hvac_const.py:1359-1369`); an ecobee has one Away comfort. | **4 °F for both.** Away = day heat − 4 / day cool + 4. | Comfort-safe choice; a 6 °F setback on every briefly empty zone would be felt. The 6 °F house value can come later via the Vacation baseline if they want it. |
| P3 | Master Suite day 71/72 (1 °F) | **71 / 73** (operator default; P1 then makes it 71/76 on the device) | Keeps the heat point they asked for. |
| P4 | **Observation week vs actuate.** Card `plan_2026_12_19` says "observation week"; operator 12-19 says "we will actuate". | **Actuate the comfort selects; keep every add-on OFF for the week** (arrester, AC nudge, AC reset, predictive conditioning, pre-arrival, vacancy sweep). | Delivers the ranges now; the risky automations get a week of evidence first. Pure observation (switch 10 ON) would deliver nothing the household asked for. |
| P5 | **Turning off the ecobees' own schedules** (required: with a schedule on, each schedule step reads to URA as a person's change; state of play §4.2 header, repair `thermostat_hold_action_not_set`). The household loses its own schedule; URA's night switch to Sleep has never run at Wigton. | **Gate it:** do not start until one night shows `sensor.universal_room_automation_house_state` going `sleep` and back in the morning (first possible: night of 12-20). | If URA never reaches `sleep`, every night would stay on Home comfort. |
| P6 | Grandma runs cold (Q16) | **No URA change.** Upstairs heat 72 is already the highest; tell the household a room heater is the fix for one room on a shared thermostat. | URA has no per-room setpoint; the Upstairs unit also serves the Game room, which ran in `cool` most of the last 30 days. |
| P7 | Master Bedroom hot at random (Q17) | No change; watch Master Suite zone status for the week. | No cause known; could be sun, fireplace construction, or the shared hallway thermostat location. |
| P8 | Who changes the ecobee comfort settings and schedule (ecobee app account) | Omonele, or the operator with her login, on the ecobee app | HA cannot write comfort numbers (Branch D, the comfort-number write, is PARKED by ruling 3). |

## 4. What URA will and will not write to these thermostats (verified in code)

- **Mode:** the heat_cool enforcer B1 sets `heat_cool` on every zone not in it, each tick, when not in observation
  mode (`hvac.py:2854-2913`; operator decision 2026-06-16: single-mode `heat` is intentionally not exempt). All three
  units will go from `heat` to `heat_cool` within one 5-minute tick of the add.
- **Comfort (the range):** Branch S, `select.select_option` home / sleep / away on the Current Mode select
  (`emit_select_comfort`). URA sends **no numbers**; the device holds its own comfort settings. Mapping: house
  `home_day/evening/night`, `waking`, `arriving`, `guest` → home; `sleep` → sleep; `away` and a vacant zone → away;
  `vacation` → see Branch R.
- **No preset service:** the ecobee is never sent `set_preset_mode` (`supported_features` has no PRESET_MODE, §5b).
- **Numbers (Branch R)** are written only when: freeze protection is active (outdoor ≤ 35 °F, `hvac_const.py:1259`),
  `vacation` with numbers different from Away's, an unmapped preset, or S10 composed numbers (not configured). A
  Branch R write is the **house-wide** Seasonal Baseline, guarded, with the 5 °F gap. This is why §5 step 6 sets the
  baselines too.
- **Holds:** every select (and every range write) leaves an ecobee hold ("Holding ⊗"). With Hold Action "Until I
  change it" it stays until URA selects again or a person changes it.
- **A person's change at the wall or app:** the adapter reads it as `manual` (legs moved more than 0.5 °F from the
  settled comfort, §4.4). With the arrester OFF, gate (d) of §9e holds, so S1 leaves a manual zone alone: **the
  household's change wins and stays** until they press Clear hold or the operator reselects. Expected and wanted
  for the first week.

## 5. Steps, in order

Daytime only, household awake. No HA restart at any step (memory `feedback_no_restart_during_sleep`). Back up
`/config/.storage/core.config_entries` to `.claude/scratch/wigton.core.config_entries.bak-<date>-preclimate` before
step 5.

| # | Step | Who / where | Reload impact |
|---|---|---|---|
| 1 | **Gate P5:** one night of house state. Read `sensor.universal_room_automation_house_state` for the night of 12-20 → 12-21: must show `sleep` (and `waking` or `home_day` in the morning). Fail → stop; climate waits on presence. | me, read-only | none |
| 2 | **Check the Downstairs min delta** (ecobee: Main Menu → Settings → Installation Settings → Thresholds → Heat/Cool Min Delta). Expect 5 °F. If it is larger, raise `hvac_thermostat_min_delta_f` for Back hallway (it mirrors to Entertainment, same thermostat) to that value. | household or operator on the unit/app | none (ZM save only if changed: one ZM entry reload) |
| 3 | **[change] Set each ecobee's comfort settings** (ecobee app → the thermostat → Comfort Settings), per §3 P1/P2: **Upstairs** Home 72 heat / 77 cool, Sleep 71/76, Away 68/78. **Master Suite** Home 71/76, Sleep 69/74, Away 67/77. **Downstairs** Home 72/77, Sleep 71/76, Away 68/78. | ecobee app owner (P8) | none |
| 4 | **[change] On each ecobee:** Hold Action = "Until I change it" (Settings → Preferences → Hold Action); **turn the thermostat's schedule off** (URA runs Home/Sleep/Away from house state). Leave the unit in heat for now; URA switches it to heat_cool in step 5. | ecobee app owner | none |
| 5 | **[change] Add HVAC:** CM → Configure → Add coordinator → HVAC → settings form: Override Arrester **off** (`hvac_arrester_enabled`), AC Reset **off** (`hvac_ac_reset_enabled`), Predictive Conditioning **off** (`hvac_pre_conditioning_enabled`), Vacancy sweep **off** (`zone_vacancy_sweep_enabled`; rooms already turn their own lights off), everything else default (vacancy grace stays the 15-min default, a margin for the flicker-prone radars). Save. | me (operator go) | `_cm_save_and_reload` writes CM options and reloads the **parent integration entry** once (`config_flow.py:4211-4253`); measured ~1 s at Wigton for the 12-20 Safety add. Not a cold boot, so boot-settle releases at once (`hvac.py:1337`): **the first decision cycle actuates within seconds.** That is why steps 3-4 come first. |
| 6 | **[change] Immediately after:** resolve the HVAC switches by registry unique_id (`universal_room_automation_hvac_ac_nudge`, `..._hvac_pre_arrival`), never by guessed entity_id, and turn **"26 · AC Nudge" off** and **"35 · Pre-Arrival Conditioning" off**. (Nudge cannot run anyway: no zone has an `ac_load_sensor` and the ramp master defaults False, `hvac_const.py:735`; off makes it explicit.) | me | none (entity toggles, RestoreEntity) |
| 7 | **[change] Seasonal Baselines, winter** (CM → Configure → HVAC → Baseline Presets → Winter): Home heat 72 / cool 77, Sleep 71 / 76, Away 68 / 78, **Vacation 68 / 78** (equal to Away, so a Vacation house state selects each device's Away instead of writing numbers, ruling 5). Shoulder and summer untouched (non-goal). | me | CM options save with non-allowlisted keys → **CM entry full reload** (rebuilds coordinators; `__init__.py:6880-6893`); 1-2 s, measured at Madrone 12-05. |
| 8 | Run the §6 Live checks at +10 min, at the first `sleep`, and the next morning. | me, read-only | none |

Order note: step 7 cannot come before step 5 (the Baseline Presets screen only exists once HVAC is added). Between
5 and 7 a Branch R write would use code defaults; that only happens on a freeze or vacation, so do 7 within minutes
of 5 and check the forecast low is above 35 °F that day.

## 6. Live checks (prove each thermostat honours the range)

Entity ids for URA's own HVAC entities are resolved through the registry after step 5 (zone N ↔ thermostat from
`sensor.ura_hvac_coordinator_zone_N_status` attribute `climate_entity`).

| # | Check | Pass | Discriminates against |
|---|---|---|---|
| L1 | `climate.<each>` state | `heat_cool` within 10 min of step 5 | a unit HVAC never reached (not discovered / unreadable) stays `heat` |
| L2 | `climate.<each>` `target_temp_low` / `target_temp_high` in `home_day` | Upstairs 72/77, Master Suite 71/76, Downstairs 72/77 | old schedule comfort numbers (e.g. 70/75) = step 3 not done; 70/72-style baseline numbers = a Branch R write happened |
| L3 | `select.<each>_current_mode` | `home` in the day; `sleep` within one tick of house `sleep`; `home` after waking | a select that flips at fixed clock times with no URA write = the ecobee schedule is still on (step 4 missed) |
| L4 | URA DB `ura_activity_log`, `action='climate_write'`, these three entity_ids, since step 5 | only `verb` `climate.set_hvac_mode` (site `B1_heat_cool_enforcer`, once per unit) and `select.select_option` (with `select_entity_id`) rows; **zero `climate.set_temperature` rows** unless freeze was active | a `set_temperature` row = Branch R fired (freeze / vacation / unmapped); check why before continuing |
| L5 | Night: legs at house `sleep` | Upstairs 71/76, Master Suite 69/74, Downstairs 71/76 | `home` legs overnight = URA did not reach sleep (gate P5 regressed) |
| L6 | Empty zone: a zone vacant past grace | select `away`, legs = that unit's Away (e.g. Upstairs 68/78) | legs at house-wide 60/78 = Branch R default numbers |
| L7 | HA Repairs | no `thermostat_hold_action_not_set_*`, `thermostat_no_heat_cool_*`, `thermostat_heat_cool_not_reached_*` | `hold_action_not_set` = step 4 hold action not saved |
| L8 | Arrester and features | switch "20 · Override Arrester", "25 · AC Reset", "26 · AC Nudge", "28 · HVAC Predictive Conditioning", "35 · Pre-Arrival Conditioning" all `off`; `ac_ramp_events` has zero Wigton rows | a nudge or reset row = a switch came up on |
| L9 | Household | no complaint about temperature for the week; any wall change shows as a `manual` zone (zone status), left alone | URA overriding a person = gate (d) not holding |

**Falsifiable invariant for the week:** for each Wigton ecobee, URA's only writes are one `set_hvac_mode heat_cool`
and `select_option` home/sleep/away; no `set_temperature` ever reaches an ecobee while outdoor > 35 °F and the house
is not in `vacation`. Broken by any `climate_write` row with `verb` `climate.set_temperature` on these entities under
those conditions (L4).

## 7. Off for the observation week, and why

| Feature | Setting | Why |
|---|---|---|
| Override Arrester (20) | off (add form) | With it off, a person's change wins and is only logged (gate (d)); a week of `override_detected` rows (mode passive) tells us how often they adjust before URA starts reverting. Also the ecobee wall-change separability (§5b P4) was never tested. |
| AC Reset (25), AC Nudge (26), AC ramp master | off / off / default False | No `ac_load_sensor` at Wigton; these are Carrier-tuned compressor features with no evidence base here. |
| Predictive Conditioning (28) | off (add form) | Its winter pre-heat writes raw ranges from the house-wide baseline (S13), not the per-zone device comfort. |
| Pre-Arrival Conditioning (35) | off | Same: the arrival pre-heat leg writes `min(Home heat + 2, ...)` from the house-wide baseline (state of play §4.2 S13 row); no zone has `zone_persons` yet. |
| Vacancy sweep (46) | off (add form) | A lighting actuator inside HVAC; the room tier already turns lights off, and Grandma's room must not be swept (it is paused, so it would be skipped, but one owner is simpler). |
| Custom Preset Ranges (01) / S10 | rollout list empty (default) | Per-zone numbers already live on the devices; S10 needs Energy. |
| HVAC Observation Mode (10) | **off** | Off is what actuates the selects. It is the rollback lever (§9). |

Revisit at the end of the week from the L4/L8/L9 evidence: arrester on (yes/no), pre-arrival (needs `zone_persons`).

## 8. Risks

1. **First live run of the ecobee adapter.** W1-C P2 option C shipped v5.103.40-41 but was never live-validated
   (state of play line 55: "no ecobee zone runs an HVAC coordinator yet"). Branch S, the 180 s settle, `preset_of`
   and the R4 re-select are all unproven on real units. Mitigation: L1-L4 at +10 min; rollback is one switch.
2. **The add actuates at once** (step 5). All three units switch to `heat_cool` and get a comfort hold within one
   tick. Steps 3-4 must be finished first or the units hold their OLD comfort numbers.
3. **Upstairs cools in December.** In `heat_cool` at 72/77 the AC can still run when the Game room passes 77 °F.
   That is the household's range (their stated cool 74 is lower still); note it so a winter AC run is not read as a
   fault.
4. **Shared Downstairs thermostat.** Back hallway and Entertainment are one HVAC zone; the unit goes Away only when
   all seven rooms are HVAC-empty. Flicker-prone radars hold it on Home longer, not shorter (safe direction).
5. **Person changes stick** under arrester off (gate (d)) with Hold Action "Until I change it": a night-time wall
   change stays until Clear hold or a URA reselect after the zone leaves `manual`. Accepted for the week.
6. **Freeze day:** a freeze-active zone gets the house-wide baseline range (heat 72 Home / 68 Away, floor 50) instead of
   its own comfort; Master Suite would be held 1 °F warmer than asked. Small and safe.
7. **HomeKit link loss:** URA holds writes while a climate entity reads unavailable/unknown (§4.2 S1 row), so an
   outage leaves the last comfort in place.

## 9. Rollback

- **Fast (no reload):** turn "10 · HVAC Observation Mode" ON. S1 and the heat_cool enforcer stop at once
  (`hvac.py:2525`, `:4208`); the units keep their current hold.
- **Hand the units back:** press `button.<each>_clear_hold` (returns the unit to its own schedule at once, §5b),
  turn the ecobee schedule back on and Hold Action back to its old value in the app, set each `climate.*` back to
  `heat` if wanted.
- **Remove HVAC:** CM → Remove coordinator → HVAC (one parent reload, same path as step 5). Restore
  `core.config_entries` from the step-5 backup only if the remove path fails.

## 10. Non-goals

- No code change; no per-room setpoints (Grandma); no shoulder/summer numbers (revisit before March); no Energy
  coordinator; no S10; no arrester, nudge, reset, pre-arrival or predictive conditioning this week; no change to
  Madrone.

## 11. Tier

Config-only rollout, no code, so no build tier. Because it is the first live exercise of a Tier-3 adapter, run
one adversarial plan review (Tier 2 plan rule) before step 5, and get the operator's go at step 5 explicitly.
