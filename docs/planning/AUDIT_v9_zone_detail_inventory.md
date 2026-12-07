# AUDIT: ura-v9 zone detail page - zone information inventory

Probe run 2026-12-07 02:15-02:35 CST. Read-only. Sources: `ssh ha cat /config/.storage/core.{config_entries,entity_registry,device_registry}`, live `get_states` over the v9 `ws_run` auth path (20106 states, token never printed), `.storage/lovelace.ura_v8`, source in `custom_components/universal_room_automation/`. Entities resolved through the registry (platform + config_entry_id + unique_id), not entity_id strings. I did NOT re-read the HVAC/PRESENCE STATE_OF_PLAY docs in full for this inventory (it is an entity/config inventory, not an HVAC/presence diagnosis); do not treat anything here as an HVAC-behaviour claim.

## 1. House zones (zone field on room entries) vs HVAC zones

Source: room entries' `zone` option + zone_manager entry `01KJEC3ARCN49EVC80VZZPHCZQ` (`.storage/core.config_entries`, options.zones).

| House zone | Rooms | Zone-manager config (keys set) | HVAC zone (by `zone_thermostat`) |
|---|---|---|---|
| Back Hallway | 16 | thermostat `climate.back_hallway_zone_3`, cameras `binary_sensor.staircase_person_occupancy` (frigate), `binary_sensor.garage_a_camera_person_detected` (URA), persons [], power/energy `sensor.span_panel_ac_3_power/_consumed_energy`, ac_load, player_mode fallback, dynamic_preset on (offset 1.0, bucket table) | zone_3 |
| Master Suite | 11 | thermostat `climate.thermostat_bryant_wifi_studyb_zone_1`, camera `master_hallway_person_occupancy`, persons ezinne+oji, AC1 power/energy, player_mode aggregate | zone_1 |
| Entertainment | 3 (Living Room, Receiving Room, Foyer) | thermostat zone_1 (same as Master Suite), cameras family_room/foyer_fisheye/master_hallway, persons ezinne+oji, AC1 load (no zone power/energy sensors) | zone_1 |
| Upstairs | 14 | thermostat `climate.up_hallway_zone_2`, cameras upstairs_hall_2/playroom_2/stairs_top, persons ziri+jaya, AC 2 power/energy | zone_2 |
| Outside | 1 (Patio) | `zone_is_outdoor: true`, no thermostat/cameras/persons | none |
| (no zone) | 2 (Garage A `''`, Garage B `None`) | not in zone manager, no zone entities | none |

Total 47 rooms. HVAC zone map (live `sensor.ura_hvac_coordinator_hvac_zone_preset_zone_N.zone_name`): zone_1 = "Entertainment + Master Suite", zone_2 = "Upstairs", zone_3 = "Back Hallway". So one HVAC zone (zone_1) = two house zones; Garage A/B/Patio have no HVAC zone. A house-zone page must show the HVAC zone block via this mapping (zone_manager `zone_thermostat` -> `climate_entity` attribute of `zone_N_status`).

Zone-level CONF keys (const.py): `zone_rooms`, `zone_description` (no runtime reader, :82), `zone_is_outdoor` (:87), `zone_player_entity`/`zone_player_mode` (:110-111; read by `music_following.py:3796-3804`; `zone_player_entity` is unset in all zones, only `zone_player_mode` is set), `zone_power_sensors`/`zone_energy_sensors` (:375-376), `zone_thermostat` (:2411), `zone_cameras`, `zone_persons`, `zone_dynamic_preset_*` (buckets), `hvac_ac_load_sensor`, `hvac_ac_ramp_zone_enabled`.

## 2. Zone-level URA entities (registry platform universal_room_automation, config entry = zone_manager, 105 entities, 21 per zone x 5 zones)

IMPORTANT: entity_id slugs are inconsistent: Entertainment has doubled names (`sensor.zone_entertainment_entertainment_rooms_occupied`, `..._entertainment_avg_temperature`, `binary_sensor.zone_entertainment_entertainment_anyone`); Master Suite occupied is `sensor.zone_master_suite_rooms_occupied`. The v9 generator must resolve by unique_id (`universal_room_automation_zone_<Zone Name>_<suffix>`; presence status `universal_room_automation_zone_<zone_slug>_presence_status`; select `universal_room_automation_<zone_slug>_presence_mode`), per `resolve.py` `ura()`. Examples below use Back Hallway (BH) unless noted; live values 2026-12-07 ~02:15 CST (house state `sleep`).

| Item | entity / attr (unique_id suffix) | Live example | In v8? | Suggested use |
|---|---|---|---|---|
| Rooms occupied count | `sensor.zone_back_hallway_rooms_occupied` (`_occupied`); attr `rooms` list, `total_rooms` | 2; ['Guest Bedroom 1','Butler Pantry'] of 16 | yes | glance hero ("2 of 16 in use") |
| Anyone (occupied) | `binary_sensor.zone_back_hallway_anyone` (`_anyone`) | on | yes | hero state dot |
| Active rooms | `sensor.zone_back_hallway_active_rooms`; attrs active_rooms/inactive_rooms/active_count | "Guest Bedroom 1, Butler Pantry" (state is the literal string `None` when 0 active - Master Suite) | no | detail: room chips (link to room pages); treat "None" as empty |
| Avg temperature | `..._avg_temp`; attr `room_temperatures` {room: F}, `room_count` | 71.9 F (14 of 16 rooms report) | yes | glance tile; per-room temps give a mini heat strip |
| Avg humidity | `..._avg_humidity` | 45.2 % | yes | tile |
| Temp delta (spread max-min across rooms) | `..._temp_delta` | 6.9 F (Master 12.4) | yes, but v8 labels it "(+x vs set)" - source `aggregation.py:5358-5385` is `max(temps)-min(temps)`, NOT vs setpoint (v8 mislabel) | tile "spread 6.9 F"; label correctly |
| Humidity delta (spread) | `..._humidity_delta` | 12.0 % | yes (same mislabel risk, `:5387-5413`) | detail |
| Safety alert | `sensor.zone_back_hallway_safety_alert` (registered under `sensor.` but class is a BinarySensor); attrs tripping_rooms, reasons, comfort_drift_rooms, bands_source | off | yes (v8 tests `is_state(...,'on')`) | hero alert chip; list tripping rooms |
| Total power | `..._total_power`; attrs rooms_power_w, zone_level_power_w, zone_level_sensors, zone_level_unavailable | 105.6 W (rooms 99.7 + AC3 5.9); Master 1514.9 W | yes | tile + split (rooms vs AC) |
| Energy today | `..._energy_today`; attrs rooms_energy_kwh, zone_level_energy_kwh | 0.41 kWh | yes | tile |
| Cost today | `..._energy_cost_today`; attrs rate_source=ec_tou, rate_used 0.086715 | $0.0353 | yes | tile |
| Cost per hour | `..._cost_per_hour` | $0.0092/h (Outside: unknown) | yes | tile |
| Identified people (list) | `..._current_occupants` (`_identified_people`); attrs person_ids, person_details, person_rooms, zone_rooms | state `None`, count 0 | no (v8 uses identified_persons) | detail: who is where (person_rooms map) |
| Identified people count | `..._occupant_count` | 0 | yes | hero |
| Identified persons (names) | `..._identified_persons` (`_zone_identified_persons`); attrs persons, count, zone | `none` | yes | hero names |
| Guest count | `..._guest_count`; attrs camera_total, identified_count, unidentified_count, confidence | 0 (camera_total 1, identified 1, conf low) | yes | detail |
| Last occupant | `..._last_occupant`; attrs last_seen (naive UTC), room | Jaya, 2026-12-06 21:16:35 UTC, Guest Bedroom 1 Bathroom | yes | detail "last seen" row |
| Last occupant time | `..._last_occupant_time` (timestamp) | 2026-12-06T21:16:35+00:00 | yes | relative time |
| Person tracking status | `..._person_tracking_status`; attrs zone_rooms, persons_in_zone, total_persons | "No persons in zone" | yes | diagnostic only |
| Zone presence status | `sensor.zone_back_hallway_presence_status` (`zone_<slug>_presence_status`); attrs: mode, derived_mode, is_overridden, override, has_sensors, signal_tiers {room_sensors,camera_sensors,ble_sensors}, rooms {room: bool}, rooms_provenance {room: {motion,mmwave..}}, last_kind_per_room, fan_on_rooms, cameras, ble_occupied, last_activity, last_face_recognized, last_face_time, face_arrivals_today | mode `sleep`, derived_mode `occupied`, override `sleep`, last_activity 2026-12-07T08:10:54Z, last_face_recognized oji_udezue 04:26Z, face_arrivals_today 0 | NO (not referenced anywhere in v8) | hero mode chip (derived vs override), detail: per-room provenance, last activity, face recognised |
| Presence mode (override) | `select.back_hallway_presence_mode` (`<slug>_presence_mode`) options auto/away/occupied/sleep | sleep (all 5 zones overridden to sleep right now; Master derived_mode `away` vs override `sleep`) | no | control: segmented selector (write, only for the zone page) |
| Zones with motion (house) | `sensor.universal_room_automation_zones_with_motion`; attr zones | 1; ['Back Hallway'] (5-min window) | v8 uses an auto-entities `zone_` filter on Now | glance "motion now" |

No dead entities among the zone_manager set except these (live state): `sensor.zone_outside_identified_persons` and `sensor.zone_outside_guest_count` (registry `disabled_by: integration`, correct for outdoor), `sensor.zone_outside_temp_delta`/`humidity_delta`/`cost_per_hour` = `unknown` (1 room, no spread; Patio is the only room), `active_rooms`/`current_occupants` = literal string `None` when empty (Master, Entertainment, BH current_occupants, Outside).

## 3. HVAC-zone entities (coordinator_manager entry; keyed zone_1..3; resolve by unique_id because entity_id slugs are stale/crossed)

WARNING: `sensor.ura_hvac_coordinator_ac_kwh_rate_back_hallway` actually has unique_id `..._ac_ramp_kwh_rate_zone_1` (zone_name "Entertainment + Master Suite"); `..._ac_kwh_rate_entertainment` is zone_2 (Upstairs); `..._ac_kwh_rate_master_suite` is zone_3 (Back Hallway). Buttons/numbers have the same crossed slugs (`force_ac_nudge_back_hallway_2` = zone_3, `..._entertainment_master_suite` = zone_1). A page that picks by entity_id name will show the wrong zone. Examples below zone_3 (Back Hallway).

| Item | entity (unique_id) | Live example | In v8? | Suggested use |
|---|---|---|---|---|
| Thermostat | `climate.back_hallway_zone_3` (non-URA, from zone config) | heat_cool, 71 F now, 70-77 F, preset sleep, hvac_action idle | yes (mini-climate on Climate tab) | hero thermostat (glance: current + band) |
| Zone status | `sensor.ura_hvac_coordinator_zone_3_status` (`hvac_coordinator_zone_3_status`); attrs: zone_id, climate_entity, thermostat_profile, preset_mode, hvac_action, current_temperature/humidity, target_temp_high/low, any_room_occupied, any_room_hvac_occupied, hvac_empty_since, hvac_release_at, away_due_at, pending_arm_rooms, pending_hold_s_today, transit_filtered_today, live_rooms, excluded_rooms, transient_rooms, coordinator_absent_rooms, occupied_rooms, avg_temperature/humidity, room_count, override_count_today, ac_reset_count_today, zone_persons, zone_cameras, camera_face_arrivals_today, zone_presence_state, vacancy_sweep_done/enabled, energy_shed_cap_reached, runtime_exceeded, runtime_duty_cycle_pct, continuous_occupied_hours, decision_summary | heat_cool; decision_summary "Sleep settings for the night."; continuous_occupied_hours 1.9; runtime_duty_cycle_pct 0.0; away_due_at None | partly (climate-tab markdown uses away_due_at/hvac_release_at/empty) | detail: "why is HVAC doing this" (decision_summary), away countdown, duty cycle, overrides today |
| Zone preset | `sensor.ura_hvac_coordinator_hvac_zone_preset_zone_3` (`hvac_zone_preset_zone_3`); attrs zone_name, target band, overrides_today, ac_resets_today, d5_occupancy_deferred, season, retreat_reason, retreat_reason_at | sleep; 70-77; retreat_reason house_state_transition at 06:22Z; season winter | yes | hero chip (preset), detail retreat reason |
| AC ramp state / last action | `sensor.ura_hvac_ac_ramp_state_zone_3` / `..._last_action_zone_3` | idle; last_action unknown (never) | no | detail (diagnostic) |
| AC kWh rate + threshold + buttons | `sensor ac_ramp_kwh_rate_zone_N`, `number ac_kwh_threshold_zone_N` (0.8/1.0), buttons force/cancel nudge, clear lockout, force AC reset | rate 0.006 (z3), 0.046 (z1), 0.044 (z2) | no | detail: AC load + manual actions (writes) |
| AC reset counts / last outcome | `ac_reset_day_count_zone_N`, `..night_count..`, `ac_reset_last_outcome_zone_N` | 0 / 0 / `unavailable` (all 3 zones) | no | skip (dead: last_outcome unavailable) |
| AC ramp durability / gate4 blind fraction 7d | `ac_ramp_durability_rate_zone_N`, `ac_gate4_blind_fraction_7d_zone_N` | z3 unknown, z1 1.0, z2 1.0; blind 0.0 | no | diagnostic only |
| Egress pause state / window open | `hvac_zone_zone_N_egress_state`, `..._egress_window_open` | idle / off | partly (room-level `egress_window_open` in v9 rooms) | tile "window pause" |
| Dynamic preset bucket / range | `sensor.ura_energy_coordinator_dynamic_preset_bucket_*` (unique `dynamic_preset_active_bucket_zone_N`), `..._range_*` | state `unknown` for all 3 zones (attrs populated: relative_delta_f -10.0, apparent_high_f 60.0, active_overrides_count 0) | no | state is dead/unknown while attrs live: show attrs only or skip |
| Zone Intelligence | `sensor.ura_hvac_coordinator_hvac_zone_intelligence` + switches `zone_intelligence`, `zone_sweep`; numbers `zone_entry_dwell` 3, `vacancy_grace_minutes` 5, `vacancy_grace_constrained` 5, `max_occupancy_hours` 4 | zones_occupied 0 (note: BH has an occupied room yet this reads 0; unverified why, may count only HVAC-occupied) | yes (Zone intel card, vacancy delays) | house-level; link only |
| HVAC mode attrs (house, keyed by zone_N) | `sensor.ura_hvac_coordinator_mode`; attrs person_zone_map, camera_zone_map, zone_limits {Zone: {cool_low, heat_high}}, pre_arrival_zones, energy_precool_zones, vacancy_override_zones, quick_returns_today {zone_3:1}, transit_filtered_today, pre_arrival_sources | zone_limits BH cool_low 70 heat_high 77 | partly | detail: pre-arrival / pre-cool flags for this zone, quick returns |
| Governed thermostat borrows | `sensor.ura_hvac_coordinator_governed_thermostat_borrows` attrs active_borrows (zone_id), returned_today, last_return | state 0; returned_today {banking:1}, last_return zone_2 S12_pre_arrival | yes (borrows in Climate markdown) | tile "temporary change active" per HVAC zone |
| Zone humidity | `sensor.back_hallway_zone_3_humidity` (thermostat), `sensor.office_b_zone_1_humidity`, `sensor.up_hallway_zone_2_humidity` | n/a | yes | thermostat humidity tile |
| Zone AC power (non-URA SPAN) | `sensor.span_panel_ac_3_power` (zone cfg `hvac_ac_load_sensor`), AC1, AC 2 | BH 4.5 W, Master/Ent 46.0 W (AC1 shared), Up 186.3 W | no | tile (compressor load; BH 4.5 W = idle) |

## 4. Zone-level data computed but not (fully) exposed as entities (source)

| Datum | Where | Exposed? |
|---|---|---|
| Per-room presence provenance / last_kind_per_room / signal tiers / BLE occupied | `ZonePresenceStatusSensor` `aggregation.py:6827` | attributes only (not in v8) |
| Zone cameras list -> camera_zone_map | zone config `zone_cameras`; `sensor.ura_hvac_coordinator_mode.camera_zone_map`; `zone_N_status.zone_cameras` | attribute only. Live camera states: 8 zone cameras all `off` (frigate binary_sensors, plus URA `garage_a_camera_person_detected`) - no URA zone-level "camera person" entity exists |
| Zone persons (person.*) | zone config `zone_persons`; used by sleep-veto in `aggregation.py:4791-5042` (zone_persons home during sleep vetoes vacancy) | no entity; person.* states are ordinary HA entities (ezinne/oji not_home, ziri not_home, jaya home) |
| Zone player entity / mode (music) | `music_following.py:3796-3804`; zone_player_entity unset in all zones | not exposed; zone music must be derived from room media players |
| Zone dynamic preset bucket table + offset | zone config `zone_dynamic_preset_*` | exposed only via `dynamic_preset_*_zone_N` sensors (state unknown) |
| Zone limits / HVAC away_due_at / hvac_release_at | HVAC coordinator | attributes (above) |
| Room-level aggregatable data (per zone, via member rooms; registry suffixes, 47 rooms each) | `lights_on_count`, `fans_on_count`, `covers_open_count`, `covers_position_avg`, `switches_on_count`, `comfort_score`, `energy_efficiency_score`, `occupancy_percentage_7d`, `time_occupied_today`, `next_occupancy_time`, `unavailable_entities`, `automation`/`manual_mode`, `energy_today/weekly/monthly` + costs, `hvac_cooling/heating`, `humidity_fan_active`, `occupancy_anomaly`, `room_alert`, `dark`, `illuminance`, `time_since_motion` | per room only; a zone page can sum/avg them in JS (v9 `room_ents` pattern) |
| Live actuator rollup by zone (from room config `lights`/`night_lights`/`fans`/`covers`) | computed in probe | no zone entity: Master 0/29 lights on, Back Hallway 4/43, Upstairs 1/26 (+1/7 fans), Entertainment 2/7, Outside 0/7; covers open: Entertainment 1/11, Outside 1/5 |
| Zone media | room `room_media_player` per room | Master: 4 players (study_a, study_b, master_bathroom idle; `media_player.master_bedroom_sonos_2` ABSENT from state machine), BH 3 idle, Upstairs 3 idle, Entertainment living_room_2 `on` |

Dead / suspect actuators configured in zone rooms (live `unavailable` or absent; check before showing counts): Master `light.elgato_cw39j1a00672` (unavailable), `light.switch_inovelli_thread_office_downlights_light_1` (absent), `media_player.master_bedroom_sonos_2` (absent); BH `light.levds_dimmer_c26a_light`, `light.staircase_staircase_chandelier_dimmer` (unavailable); Upstairs `light.game_room_leviton_dimmer_game_room`, `light.media_room_mediaroomdimmer` (unavailable); Entertainment `light.d2elv` (unavailable); Outside patio1-4 `light.rgbw_light_jullison_wifi_patio*` (unavailable). Per-room `sensor.<room>_unavailable_entities` already counts these (CLAUDE.md troubleshooting).

## 5. What ura-v8 shows per zone

Source: `.storage/lovelace.ura_v8`, views quick-actions/now/rooms/energy/people/security/climate/health/music. Zone content is on the `rooms` view: per zone a button-card (zone name + anyone/rooms_occupied/avg_temp/guest/occupant_count/safety_alert) and a markdown detail with four blocks: Who's here (occupant_count, guest_count, identified_persons, last_occupant + relative time, person_tracking_status), Climate status (avg_temp, temp_delta shown as "vs set" [mislabel], avg_humidity, humidity_delta), Energy and activity (total_power, cost_per_hour, energy_today, energy_cost_today), Safety (safety_alert on/off). A summary markdown lists all five `..._anyone` sensors. `now` view: auto-entities filter on `binary_sensor.zone_*`. `people`: guest_count per zone. `climate` view: per HVAC zone mini-climate (`climate.*_zone_N` + humidity), markdown with `hvac_zone_preset_zone_N`, `zone_N_status` (away_due_at, hvac_release_at, hvac_empty_since, any_room_hvac_occupied), vacancy delay numbers, governed borrows, "Zone intel" button (vacancy_override_zones), zone_intelligence/zone_sweep switches. Not in v8: zone presence_status, presence_mode select, active_rooms, current_occupants, zone cameras, AC ramp/kWh/buttons, decision_summary, dynamic preset, egress zone state, zone actuator rollups (lights/covers/fans/media), per-room breakdown. v8 has no per-house-zone page: it is five cards + HVAC-zone cards that straddle house zones (zone_1 serves two).

## 6. Top suggested items for the v9 zone page (also see summary)

Hero: zone name, rooms in use / total, Anyone, presence mode (derived vs override), safety alert, who is here. Glance tiles: avg temp + spread, humidity, thermostat (current/band/preset), power now, energy+cost today, last occupant. Detail: per-room list (occupied, temp, lights on), HVAC decision_summary + away countdown + overrides today, lights/covers/fans/media rollup, camera person-detected (zone_cameras), AC load, pre-arrival/borrow flags, dead-actuator list.

## 7. Caveats / unknowns

- `zone_intelligence.zones_occupied` = 0 while Back Hallway/Upstairs have occupied rooms: unknown whether it counts only non-sleep/HVAC-occupied zones; unverified.
- All five zone presence selects are overridden to `sleep` at probe time (02:15 CST, house state sleep); this is live state, not a finding.
- Last-occupant attribute `last_seen` is naive UTC (matches the timestamp state, source `aggregation.py:5944-6015`); not a bug.
- Outside zone is `zone_is_outdoor`; Garage A/B have no zone, so a zone page cannot list them under any zone (consider a "Garage / unzoned" bucket).
- Entities were found at 05:15 UTC states snapshot; v9's own generator should resolve via `Resolver.ura()` unique_ids, which exist for all rows above.
