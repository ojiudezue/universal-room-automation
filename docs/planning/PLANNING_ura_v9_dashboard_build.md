# PLANNING: ura-v9 dashboard build (Tier 2)

Card: URA-V9-DASHBOARD-1. Status: plan, revised after the plan review (`docs/reviews/code-review/PLAN_REVIEW_ura_v9_dashboard_build.md`,
0 CRITICAL / 7 HIGH / 9 MEDIUM / 4 LOW, all folded in below). Design record (not a spec):
`ARCHIVE_ura_v9_dashboard_design_history.md`. Visual target: the **FINAL** boards on
https://claude.ai/artifact/1ubNiWTy8Q6FXrs6eXN1uu (generator `docs/dashboard-prototypes/ura-v9/genF.py`, a mockup only;
its literals, room list and camera names are not build inputs).

## Tier classification

**Tier 2** (two disjoint reviews plus live validation).

- **Web part.** CLAUDE.md caps web builds at Tier 2. It writes only the house-state override and switches that v8
  already exposes.
- **URA part (D1).** Three display-only additions with no behaviour change. One is in the HVAC coordinator, which
  carries the full-read rule. The other two are a TOU attribute and a reuse of `house_status.health()`.
- **Persistent state.** None beyond Lovelace storage. Data integrity folds into review B.

## Operator goals (verbatim, 2026-12-05)

- "mockup a good Urav9 dashboard that has this dna but still reflects the power of URA across the domains we care
  about."
- "balance simple with the power of URA. If every HA instance's dashboard can look like ours then whats the point?"
- "Assume we will go with the B direction ... recreate the existing URA 8 in this direction ... 70-80% of its most
  critical functions."
- Final feedback:
  - Climate: "Vacation should affect every zone"; the behaviour explainer text "is noisy. Remove".
  - People: "too much fine text"; "Evidence trail -> Simply 'how URA knows'"; census must be shown.
  - "Bump text size up where it can be born."
  - Rooms: "show occupancy and sensor data/agreement. If it has egress sensors, show state."
  - "Audit for data we have ... No new data sources. Zero."
  - Simplification: Quick actions loses its redundant row; People shows the last 3 door crossings. All other proposed
    cuts were declined.
- "only for my account. No map location for other accounts. Kiosks don't run my account."
- "Assume a second vehicle ... BMW x5 ... no hierarchy."
- "energy cost today ... not just what was saved."
- Earlier: "We use presets and ranges often vs specific temps."

## Decisions taken with a default (operator can overrule; recorded on the card)

**P1. Zone presets and ranges are shown, not driven by URA-side pills** (review H1).
- Tapping a zone opens the thermostat's own control. This is exactly how v8's mini-climate changes it today: a
  manual change that URA's guard and "Keep my changes" already handle.
- No new per-zone control path, because that would be a new URA feature. It is carded separately as
  HVAC-ZONE-PRESET-CONTROL-1.

**P2. Vacation is the whole-house state** (`select.ura_presence_coordinator_house_state_override` = `vacation`),
labelled "Vacation (whole house)" (review H2).
- It is hold-to-confirm and shows on the owner's account only.
- Away is hold-to-confirm and hidden on panels listed in `away_hidden_panels`.

**P3. Storage-mode dashboards written by the generator** (review M4), overriding the design record's YAML default.
- No HA restart is needed.
- A hash guard refuses to overwrite UI edits.

**P4. Weather hourly and next days use HA's native `weather-forecast` card** (no new entity; review H5). It already
runs on v8 /now at baseline CPU (12-05 re-measure).

## Falsifiable invariants

**I1, no new data.** Every displayed value comes from one of:
- an entity or attribute in the D0 registry snapshot (committed before D1 deploys);
- D1's three additions;
- a native card reading such an entity (`weather-forecast`, `statistics-graph`).

No hard-coded facts (dates, vendors, counts, names, rooms, cameras).
- Check 1: the generator asserts that every referenced id is in `entity_map.json`.
- Check 2: a flip test. Change one source state on the dev instance, or wait for a live change, and see the tile
  change.

**I2, privacy (display rule).** Off-property places (place name, city, distance, map) and interior cameras are never
**rendered** for any viewer except the owner. People and person tiles have no more-info tap on non-owner accounts.

Limit: HA has no per-user entity permission, so any HA user can still read `person.*` over the websocket. This is a
display rule, not access control, and is stated as such.

Check: log in as Wall Kiosk and confirm:
- People, Home and Security show no place, distance, map or interior camera;
- tapping a person tile opens nothing;
- typing the owner-only view URL shows nothing.

**I3, panels stay calm.** No wall view holds a panel above **70% CPU for 10 min** after a wake. That is the trip-wire
(blocks rollout). The build target is a **late mean ≤ 45%** per view. It is a quality bar and does not block alone.
Check: the D4 harness.

**I4, no name guessing, classify by capability.** Ids resolve through the entity and device registries (config
entry, `unique_id` suffix, platform). Sensor roles (motion vs radar vs camera) come from URA's own fused per-room
entities, `binary_sensor.<room>_motion`, `_sensor_presence` and `_camera_person_detected`, which already classify by
capability (SENSOR_FLEET_CLASSES), never from names.

Check: a generator test with a renamed entity in a fixture registry still resolves, and a name-only match fails.

## Identity model (F1-F5)

The People and Home tiles consume, all in the display consumer class (manual §5.5(b), floor 0):
- **F1:** `person.*`; place sensors on the owner account only.
- **F2:** census counts: `universal_room_automation_total_persons_on_property` (inside, outside, identified),
  `ura_census_guests_around`, presence house-state `residents_home`.
- **F3:** door crossings: `persons_entered_today` / `persons_exited_today` `entries`, last 3.
- **F4:** camera person tags (`<person>_likely_next_room` `camera_last_seen` / `camera_last_room`). Shown only as
  "not trusted" when they contradict F1. Never used for naming.

Nothing here makes a trust decision.

## Institutional context verified (re-run by the plan review; file:line there)

| Piece | Verdict | Source |
|---|---|---|
| Tiles | REUSE button-card 7.1.1. It auto-tracks every entity a template reads (verified bundle) | audit B1 |
| Grid, stacks, kiosk | REUSE layout-card 2.4.7, stack-in-card 0.2.0, card-mod 4.2.1 (per card only), kiosk-mode 16.0.0 | audit table B |
| Graphs | REUSE native `statistics-graph` (wall). apexcharts is phone-only | gate 12-05 |
| Weather hourly and days | REUSE native `weather-forecast` on `weather.phalanxmadrone` | P4 |
| Sheets | phone: REUSE browser_mod 3.4.0 pop-up. Wall: subview navigation; pop-ups only if a D4 gate step passes | audit C |
| House mode, Vacation, Away | REUSE `select.ura_presence_coordinator_house_state_override` | `select.py:228-345` |
| Narrative sentences | REUSE `sensor.ura_energy_coordinator_battery_strategy` `optimization_summary` / `reason`, `next_decision_boundary.expected_action`, presence house state. Direct slot substitution, no branching | review M6 |
| HVAC zone reason | **NEW** `decision_summary` attribute on each zone status sensor, composed in the HVAC coordinator | review: confirmed new |
| TOU day schedule | **EXTEND** `TOURateEngine.get_today_high_rate_transitions` (`energy_tou.py:778`) into a full-day sibling, exposed as `schedule_today` on `EnergyTOUPeriodSensor` (`sensor.py:9826`) | review H7 |
| Devices offline | **REUSE** `house_status.health()` (`house_status.py:392`): extract one pure helper, call it from NM and from a new sensor `sensor.ura_coordinator_manager_devices_offline` | review H6 |
| Spent today / without URA | REUSE `energy_cost_today`; "without URA" = `energy_cost_today` + `energy_savings_total_today` (labelled "+ saved") | review H5 |
| Climate savings | REUSE `ac_ramp_savings_this_cycle`; the longer figure is labelled "30 days" (source is a trailing 30-day sum) | review H5 |
| How URA knows | REUSE: phones `person_tracking_status`; Bluetooth `bermuda_global_active_proxy_count` / `_total_proxy_count`; cameras `binary_sensor.ura_coordinator_manager_camera_input_dark` `denominator` / `unavailable_count`; headcount `census_confidence` | review H5 |
| Behaviour stats | REUSE HVAC mode attributes (`fast_entry_runs_today`, `quick_returns_today`, `pre_cool_likelihood`, `vacancy_sweeps_today`), `ac_nudges_today`, `ac_hard_resets_today`, `governed_thermostat_borrows`, `ac_kwh_avoided_this_cycle`, `hvac_compliance`, `hvac_anomaly`. A stat D0 cannot resolve is cut, not invented | review H5 |
| Room music | REUSE each room entry's `room_media_player` (`const.py:106`, set on 12 rooms) and `music_following_enabled`; player state from that entity | operator 12-05 |
| Car sheet | REUSE the CX-90 integration entities (tyres, warnings, oil life, next maintenance date, refresh and flash buttons, climate). X5: placeholder text only | review H5 |
| Panel CPU | REUSE `sensor.<panel>_cpu_usage`, `light.<panel>_screen`, `select.<panel>_dashboard_view` | gate 12-05 |

**Docs to read in full:**
- before D1.1: `HVAC_ARCHITECTURE_STATE_OF_PLAY.md`;
- before Rooms and People: `PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md`, `SENSOR_FLEET_CLASSES.md` and
  `IDENTITY_FUSION_CAMERAS_MANUAL.md` §5.5.

## Name visibility truth table (review H4; operator 2026-12-05: "For People you can use names in the non Oji Mode")

| Viewer | Names | Places / distance / map | Camera "not trusted" notes | Person tap |
|---|---|---|---|---|
| Owner (any device) | yes | yes | yes | more-info |
| Any other HA account, including every wall panel | yes | no ("Away" / room) | no | none |

Input: the viewing user's id (button-card `user`, verified in D0). House state no longer gates names.

## Deliverables

### D0: Verify-before-build (read-only)

1. **Registry snapshot.** Committed before D1 deploys: `docs/dashboards/ura_v9/registry_snapshot.json`.
2. **Entity map.** `docs/dashboards/ura_v9/entity_map.json`, one resolver row per FINAL element. Each row gives:
   - entity or attribute;
   - how it was resolved;
   - existence;
   - the table row above.

   Unresolvable elements get a written cut.
3. **Frontend capabilities** (Y/N, recorded here):
   - view `visible` by user, and whether a hidden view is reachable by URL;
   - card `visibility` user condition;
   - button-card `user`;
   - `tap_action: none` on tiles;
   - native `weather-forecast` hourly and daily;
   - `statistics-graph` 5-minute period on the graph sensors.
4. **Churn.** The 24 h change rate of every room-card input (fused motion, presence, camera, egress, occupied,
   temperature, humidity, offline count) and every Home tile input.

**Acceptance criteria**
- **Verify:** zero unresolved ids without a cut note.
- **Verify:** the capability table is filled in. Any N changes the design here first.
- **Verify:** the churn table is committed. Any input above `v9_churn_max_per_min` is dropped from the wall or
  replaced by its fused room entity.

**D0 results (2026-12-05 17:00-17:15):**
- HA 2026.11.3.
- Registry snapshot: `docs/dashboards/ura_v9/registry_snapshot.json.gz` (45,583 entities, 2,984 devices, 612 config entries).
- Users: owner `66bda3b7…` (Oji); Wall Kiosk `eaf74480…` (system-users).
- button-card templates receive `user` = `hass.user` (bundle: `new Function("states","entity","user","hass",…)`): **Y**.
- View `visible` hides a view but HA still serves it by URL. So owner-only content is gated at **card** level with the
  `user` visibility condition (and in templates), never by view visibility alone. Verified by rendering in D3.
- Churn, 24 h, from the recorder:
  - median room-card input set 84 changes/day; Living Room 0.8/min; Study A 1.6/min (an Elgato light at 0.76/min);
  - closets with humidity sensors 6/min, so closet humidity is not shown on cards (room page only);
  - `battery_strategy`, presence `house_state`, `next_state` and `ev_charging_status` ~2/min each (attribute refresh
    every ~30 s);
  - SPAN power 4/min, Energy page only.
- Budget derived from the churn: Rooms view ≈ 6 updates/min across 16 cards; Home ≈ 15/min.
  - `v9_churn_max_per_min` applies per input (1/min). The four ~2/min URA sensors are allowed on Home because the 12-05
    gate measured v8 tiles reading the same sensors at baseline CPU.

### D1: URA display additions (one URA release, Tier 2)

1. **`decision_summary`** on each `sensor.ura_hvac_coordinator_zone_N_status`.
   - Composition:
     - composed in the HVAC coordinator from coordinator objects, not from other sensors' attributes;
     - the preset is the adapter read (`preset_of_for`, HVAC SoP §4.4), not raw `preset_mode`.
   - Cases: Home with an in-use room; Away since T; Sleep; manual hold or unreadable; live borrow (pre-arrival,
     banking, nudge); egress pause; pending-arm hold; energy pre-cool; runtime-limited.
   - Absolute times only ("since 10:40").
   - Wording constants in `hvac_const.py`. Unrecorded attribute.
2. **`schedule_today`** on `EnergyTOUPeriodSensor`.
   - Built by walking the day's 24 hours through `energy.tou_engine`, as a sibling of
     `get_today_high_rate_transitions`.
   - Unmatched hours are `off_peak`, as `get_current_period` does.
   - Runs are merged, with `rate` = base `import_rate`.
   - Unrecorded.
3. **`sensor.ura_coordinator_manager_devices_offline`.**
   - Extract a pure helper from `house_status.health()`; NM and the sensor both call it.
   - State = offline **entities** (parity with `health()`).
   - Attribute `rooms`: per room, entities grouped by registry `device_id`, with no-device entities listed singly.
   - Attribute `device_count`.

**Acceptance criteria**
- **Test:** `test_hvac_decision_summary_cases` covers every case listed above, a missing input giving no sentence,
  and absolute-time formatting.
- **Test:** `test_tou_schedule_today` covers summer, winter, shoulder, a file-loaded tariff, and the boundary minute.
- **Test:** `test_devices_offline_parity`: the sensor equals `house_status.health()` on the same fixture, plus device
  grouping.
- **Live:** after the restart, each zone's sentence matches a hand read of its zone state. `schedule_today` matches
  the PEC winter table. The devices-offline state matches the NM health reply.
- **README write-back**, per CLAUDE.md.

### D2: Theme, templates, generator

`scripts/ura_v9_generate.py` emits storage-mode JSON for `ura-v9` (wall) and `ura-v9-phone`.

**Inputs:** config entries plus registries plus `entity_map.json`. Never genF literals.

**Saving:**
- Saves through `lovelace/config/save` with an admin long-lived token from the environment (`URA_V9_HA_TOKEN`), never
  committed.
- Stores a hash of each saved config. If the live config hash differs, it refuses to save and prints a diff, unless
  `--force`.

**Room selection:**
- Room list, zones and order come from URA room and zone config entries.
- The 16 Rooms cards are: in-use rooms first, then the rest by zone order, then by soonest `next_occupancy_time`.

**Templates** (button-card): `v9_tile`, `v9_hero`, `v9_room_card`, `v9_car`, `v9_zone` (display plus tap to the
thermostat), `v9_behaviour`, `v9_list_row`, `v9_microviz_tou` (static SVG from `schedule_today`).

**Type scale** from the FINAL boards: body 14, caption 12.5, titles 16.5, numbers 28-44.

**Per-view budget, measured, not the old 40-entity rule:**
- The 12-05 gate ran 16 v8 room cards, at about 13 tracked entities each, at baseline CPU.
- Budget per wall view: ≤ 16 cards and ≤ 220 tracked entities.
- The generator asserts this per view.
- Named fallback if D4 fails: agreement icons collapse to the fused `_occupied` and `_camera_person_detected` only.

**Acceptance criteria**
- **Test:** `tests/test_ura_v9_generate.py`:
  - idempotent output;
  - an unresolved id fails;
  - a renamed-entity fixture resolves;
  - owner-only views carry the owner `visible`, and kiosk person tiles have `tap_action: none`;
  - per-view budget assertions;
  - no apexcharts, animated card or `card-mod-root` on the wall dashboard;
  - the hash guard refuses a changed live config.

### D3: Wall views (each FINAL board)

1. **Home:**
   - hero: mood photo; clock + weather line; narrative from verbatim URA text; mode pill (Away hold-to-confirm,
     hidden per `away_hidden_panels`); 5 actions.
   - Needs you. Ordered sources, max 4 lines, hidden when empty:
     - NM alert state;
     - lock states (`unavailable`/`unknown`);
     - the devices-offline sensor;
     - generator status ≠ off-standby;
     - HVAC anomaly ≠ normal.
   - Next up: 3 chips.
     - Energy uses `next_decision_boundary` and `charge_window_opens_at`.
     - The room chip uses the soonest `next_occupancy_time` across rooms not in use.
     - HVAC uses `decision_summary`.
   - Tiles:
     - Energy: TOU micro-viz; Spent + saved.
     - Climate.
     - Security.
     - People: counts, names per the truth table.
     - Cars: CX-90 + X5 placeholder peers.
     - Weather: native forecast hourly + 2 days; inside average; storm-hold line from `inclement_state`.
     - Music peek.
   - Sheets: car, music, Next-up why.
2. **Quick actions:** 4 groups.
3. **Rooms:**
   - 16 cards:
     - occupancy as URA's call only: a filled or empty glyph plus "In use" / "Empty · back ~T" (operator: no sensor detail on the grid);
     - alert chips: offline count, paused/manual/held, lock offline;
     - status chips (always shown, lit when active): lights on/total, fan, blinds open/total, music (the room's `room_media_player` from its URA config, CONF_ROOM_MEDIA_PLAYER `const.py:106`; gold playing, red speaker unavailable), URA automation as a text label "Auto" (teal) or "Paused" (orange), not an icon;
     - egress chip only when its sensor reports on/off;
     - a temperature · humidity pill, as in v8 (operator 12-05: no range bars on the Rooms page).
   - Filters; "Needs attention" counts rooms with an offline count > 0, a pause/manual/hold, or a lock offline.
   - All rooms subview, scrolling by zone.
   - Quick sheet: phone pop-up; on the wall, the room page.
   - Room page generated per room:
     - Sensors: each configured input with its state: mmWave, motion, radar, camera and Bluetooth.
       - The kind comes from URA's capability fields, not names.
       - "no scanner" appears when the room has no `scanner_areas`.
     - Comfort: temperature and humidity range bars against the room's own settings, shown only when they are set.
       - `target_temp_heat` / `target_temp_cool`, `humidity_fan_threshold`.
       - Otherwise `v9_temp_band` / `v9_hum_band`.
       - Plus the fan thresholds.
     - About: room type chips (`room_type`, `room_is_guest_room`, wet/infra from the type), egress state, HVAC zone, `adjacent_rooms` ("none set" if empty), and URA switches.
     - **Superset rule (operator 12-05): the room page shows everything the room's grid card shows, and more.** Chips: offline count, egress, type, HVAC zone, adjacency. In this room: lights, fan, blinds, URA automation, with holds and manual on the Sensors tile. Music player for `room_media_player`: state, art, title and artist when playing, play/pause, volume, the "follows people" line. A generator test asserts the room page entity set ⊇ the grid card entity set.
     - Room memory, compact: `occupancy_7_days`, `time_occupied_today`, `next_occupancy_time`, `comfort_score`, `last_automation_trigger`, and the sleep hours from config.
4. **Climate:**
   - 3 zones (P1).
   - Vacation (whole house) per P2.
   - 10 behaviours (title, switch, live stat).
   - Saved (this cycle; 30 days).
   - Watch (manual changes, HVAC anomaly, Keep my changes).
5. **Energy:** one vertical page, sections as in the FINAL board.
   - Graphs: 2 `statistics-graph`.
   - Spent / without URA per the table.
6. **Security:**
   - hero; openings by name (non-reporting counted); Today at the doors; garage remotes; 8 stills;
   - All cameras subview;
   - live view, auto-closing after `v9_live_view_close_s` on walls.
   - "Talk" is cut, since no two-way audio is verified.
7. **People:**
   - census strip; 4 person cards; How URA knows (4 stats + last 3 crossings);
   - the kiosk variant replaces How URA knows with "Rooms in use" (rooms whose `_occupied` is on).
8. **House health (owner):**
   - 9 rows: NM, coordinators, HAHM layers, devices offline, backup power (generator + UPSs), energy anomalies, safety,
     panels, DB;
   - owner switches;
   - Devices offline subview.

**Interaction:**
- Wall: tap = sheet or subview; hold = more-info (owner) or none (kiosk).
- Phone: tap = browser_mod sheet.

**Acceptance criteria**
- **Verify:** a screenshot of each wall view on Master at 1280x720, side by side with its FINAL board, run through a
  reviewer checklist: no clipped text, every FINAL element present or carrying a written cut.
- **Verify (I1):** flip test on 3 tiles (one Energy, one Rooms, one People).
- **Verify (I2):** run the Wall Kiosk checks under I2.
- **Live:** with an NM alert repeating, Needs you lists it. With none, the tile is hidden.

### D4: CPU gate on the real build plus the trip-wire

1. Harness per `reference_panel_cpu_gate_harness`. Homelab pauses ks-watchdog first.
   - Panels: Master, Study A, Media.
   - Scope: every wall view and subview, plus one step with a phone-style pop-up open on the wall.
2. Trip-wire: one HA automation per panel. CPU above `v9_panel_cpu_alert` for 10 min with the screen on → NM medium.

**Acceptance criteria**
- **Live (I3):** no view trips the 70%/10-min wire. The late mean target is ≤ 45%. All results go in the README table.
- **Live:** the trip-wire fires once in a forced test, then resets.

### D5: Phone dashboard

The same templates, 2 wide, with the navbar-card. Adds:
- apexcharts forecast overlay;
- 16 cameras live;
- browser_mod sheets.

**Acceptance criteria**
- **Verify:** at 390x844, no horizontal scroll except the Home swipe track.

### D6: Rollout

1. Master panel plus the operator's phone.
2. The fleet after the operator says OK.

v8 stays the default. Rollback: `select.*_dashboard_view` → `ura-v8/now`.

## Knobs

| Knob | Rung | Default | Why |
|---|---|---|---|
| `v9_panel_cpu_alert` | HA input_number | 70 % | trip-wire; 0 disables |
| `v9_churn_max_per_min` | generator constant | 1 | wall-card input churn cap (D0.4) |
| `v9_temp_band` / `v9_hum_band` | dashboard variable | 68–78 °F / 30–60 % | range-bar comfort bands; replace with URA comfort settings if D0 finds them |
| `v9_live_view_close_s` | dashboard variable | 120 | wall live camera auto-close |
| `v9_still_refresh_s` | dashboard variable | 60 | camera still refresh |
| `away_hidden_panels` | dashboard variable | guest-facing panels (operator lists) | P2 |
| `next_state_min_confidence` | dashboard variable | 0.5 | hide weak predictions |
| `stale_after_min` | dashboard variable | 15 | dim stale tiles |
| HVAC summary wording | module constant (`hvac_const`) | — | reviewed text |

## Non-goals

- No v8 change.
- No new integrations or data sources.
- No URA behaviour change.
- No per-zone preset control (HVAC-ZONE-PRESET-CONTROL-1).
- No room photos until the operator's set arrives.
- No X5 data until it is linked.
- No interior cameras on shared screens.
- No two-way camera talk.

## Reviews

- **Plan review:** done, folded in.
- **Build review A:** correctness, privacy truth table, entity resolution, D1 composer cases.
- **Build review B:** render cost and budgets, generator save safety (hash guard), storage writes, D1 restart and
  recorder behaviour.
- **Live validation:** D3 and D4; README `Validated` table.

## Sequencing

1. D0.
2. D1, built, released and restarted with the house awake.
3. D0 entity map re-run.
4. D2 assertions pass.
5. D3.
6. D4.
7. D5.
8. D6.

D2 template work may start alongside D1, but D3 waits for the D1 release (review L1).

The energy-strategy arc close (B0 v3 at 17:03, Summer Peak Export turn-on) comes first.
