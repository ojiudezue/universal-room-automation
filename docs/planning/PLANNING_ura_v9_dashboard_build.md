# PLANNING: ura-v9 dashboard build (Tier 2)

Card: URA-V9-DASHBOARD-1. Status: plan, pending plan review. Design record (not a spec):
`ARCHIVE_ura_v9_dashboard_design_history.md`. Approved visual target: the **FINAL** boards on
https://claude.ai/artifact/1ubNiWTy8Q6FXrs6eXN1uu (generator `docs/dashboard-prototypes/ura-v9/genF.py`).

## Tier classification

**Tier 2** (two disjoint reviews plus live validation).
- **Web part.** CLAUDE.md caps web builds at Tier 2. It is new dashboards and a generator script, no write to URA state
  logic.
- **URA part (D1).** Three additive, display-only sensor attributes with no behaviour change. Tier 2 because one of
  them is in the HVAC coordinator, which has the full-read rule.
- **Persistent state.** None beyond Lovelace storage, so data-integrity checks fold into review B.
- **Not Tier 2-DB / Tier 3.** No DB, no shared-primitive writes, no state-machine change.

## Operator goals (verbatim, 2026-12-05)

- "mockup a good Urav9 dashboard that has this dna but still reflects the power of URA across the domains we care
  about."
- "balance simple with the power of URA. If every HA instance's dashboard can look like ours then whats the point?"
- "Assume we will go with the B direction ... recreate the existing URA 8 in this direction ... 70-80% of its most
  critical functions."
- Final feedback:
  - Climate: "Vacation should affect every zone"; behaviour explainer text "is noisy. Remove".
  - People: "too much fine text"; "Evidence trail -> Simply 'how URA knows'"; census must be shown.
  - Text: "Bump text size up where it can be born."
  - Rooms: "show occupancy and sensor data/agreement. If it has egress sensors, show state."
  - Data: "Audit for data we have ... No new data sources. Zero."
  - Simplification approved: Quick actions loses its redundant row; People shows the last 3 door crossings. Every
    other proposed cut was declined.
- Privacy: "only for my account. No map location for other accounts. Kiosks don't run my account."
- Second car: "Assume a second vehicle ... BMW x5 ... no hierarchy."
- Spent today: "energy cost today ... not just what was saved."

## Falsifiable invariants (review targets)

- **I1, no new data.** Every value on every v9 view is read from an entity or attribute that existed in the HA
  registry before this build, or from D1's three attributes. Those are rollups of existing URA values, not new
  sources. Falsifier: any card config referencing an entity id absent from the pre-build registry snapshot, or a
  hard-coded fact (a date, a vendor, a count).
- **I2, privacy.** No off-property place (place name, city, distance, map) and no interior camera renders for any HA
  user except the owner. Falsifier: open `ura-v9` as the Wall Kiosk user and find one.
- **I3, panels stay calm.** No v9 wall view keeps a panel above 70% CPU for 10 minutes after a wake (the gate
  method). Falsifier: the gate run on Master, Study A or Media.
- **I4, no name guessing.** Entity ids are resolved through the entity and device registries (config entry,
  `unique_id` suffix, platform). An entity-id string match is allowed only on URA's own entities.

## Institutional context verified

| Piece | REUSE / NEW | Evidence |
|---|---|---|
| Tiles | REUSE button-card 7.1.1 (it auto-tracks every entity a template reads) | installed bundle `_createStateProxy`/`_monitoredEntities` (verified 12-05); audit B1 |
| Grid, stacks, kiosk | REUSE layout-card 2.4.7, stack-in-card 0.2.0, card-mod 4.2.1 (per-card only), kiosk-mode 16.0.0 | `AUDIT_ura_v9_inspo_feasibility.md` table B |
| Graphs | REUSE native `statistics-graph`; NOT apexcharts on the wall | gate 12-05: statistics-graph at baseline, apexcharts +15-25 pts |
| Sheets (room, car, music, why) | REUSE browser_mod 3.4.0 pop-up on the phone; wall = subview navigation unless the gate passes pop-ups | audit C ask 1; browser_mod already loaded |
| Mood photo, CX-90 renders | REUSE `/local/wallpanel/moods/*`, `/local/ura_vehicles/*` | live `ls` |
| House mode control | REUSE `select.ura_presence_coordinator_house_state_override` | `select.py:228-345` |
| Panel CPU signal | REUSE `sensor.<panel>_cpu_usage`, `select.<panel>_dashboard_view` (Kiosk Satellite) | gate harness 12-05 |
| HVAC one-line reason | **NEW** attribute `decision_summary` on each `sensor.ura_hvac_coordinator_zone_N_status` | grep 12-05: no `decision_summary`/`zone_decision` in `hvac*.py`/`sensor.py`; facts exist in `HVACZoneIntelligenceSensor` (`sensor.py:15127`) and zone status attributes |
| Today's TOU schedule | **NEW** attribute `schedule_today` on `EnergyTOUPeriodSensor` (`sensor.py:9826`) | rates live in `PEC_TOU_RATES` (`energy_const.py`); the sensor exposes only now/next |
| House devices-offline rollup | **NEW** house-level sensor or attribute summing per-room `UnavailableEntitiesSensor` (`sensor.py:1824`, attribute `unavailable_actuators` :2087) | no house rollup found (GAP-3) |
| Theme | NEW `URA v9` theme tokens (bg #121415, tile gradient, teal #5fc4cf, gold #eac578, Open Sans) | design record §6 |

**Docs to read in full before D1:**
- `HVAC_ARCHITECTURE_STATE_OF_PLAY.md`, end to end (mandatory for the HVAC attribute).
- `docs/Coordinator/ENERGY*.md` for the TOU attribute.
- `IDENTITY_FUSION_CAMERAS_MANUAL.md` §5.5: People is display-class, F1 + F2 only; camera matches are shown as
  "not trusted", never used for naming.

## Deliverables

### D0: Verify-before-build probes (read-only, about 1 h)

1. Registry snapshot: dump the entity and device registries. Every entity id in the FINAL boards gets a resolver row
   (entity, how resolved, exists Y/N). Output `docs/dashboards/ura_v9/entity_map.json`, committed.
2. HA frontend capabilities on the installed version:
   - view-level `visible` by user;
   - card `visibility` condition `user`;
   - button-card's `user` template variable (for Guest-mode name hiding);
   - `statistics-graph` 5-minute period on the three graph sensors.
3. Measure the 24 h change rate of every chip and agreement source per room: motion, presence, camera, egress,
   `_current_occupants`. Any source above 1 change per minute is debounced or dropped from the wall card.

**Acceptance criteria**
- **Verify:** `entity_map.json` has zero unresolved ids for the FINAL boards, or each unresolved one carries an
  operator-visible cut decision.
- **Verify:** a table in this doc with Y/N for each frontend capability. A N changes the design here, before the build.

### D1: URA display attributes (URA release, Tier 2, one cycle)

1. `decision_summary` on each HVAC zone status sensor: one plain sentence built from facts URA already holds,
   e.g. "Away · empty since 10:40" or "Home · Guest Bedroom 1 is in use". Inputs: preset, `retreat_reason`,
   `occupied_rooms`, `hvac_empty_since`, `zones_pre_arrival`, `zones_energy_precool`, `zones_runtime_limited`. No
   new inputs.
2. `schedule_today` on the TOU period sensor: a list of `{start, end, period, rate}` for today, from the same rate
   table the sensor already uses.
3. House devices-offline rollup: `sensor.ura_coordinator_manager_devices_offline`. State = count of offline devices.
   Attribute = per-room list of names. Built by reading existing per-room `UnavailableEntitiesSensor` values; no new
   polling.

**Acceptance criteria**
- **Test:**
  - `test_hvac_decision_summary_*`: each preset/reason combination gives the expected sentence, and a missing
    input gives no sentence rather than an invented one.
  - `test_tou_schedule_today_*`: winter and summer tables, and the period-boundary minute.
  - `test_devices_offline_rollup_*`: sum, de-dup, and a room with an unavailable count sensor.
- **Live:** the three attributes are present after the restart, each matching a hand check against the source
  values.
- **README write-back**, per CLAUDE.md.

### D2: Theme, templates, generator

`scripts/ura_v9_generate.py` reads `entity_map.json` and the registries, and emits one storage-mode dashboard JSON per
target. Targets: `ura-v9` (wall) and `ura-v9-phone`. It saves through `lovelace/config/save`. Storage mode needs no HA
restart; the generator owns the JSON, and nothing is hand-edited on the box.

Templates (button-card, in `button_card_templates`):
- `v9_tile` (chip header, one big value, optional teal "why");
- `v9_hero`, `v9_room_card` (agreement icons, egress chip, temperature/humidity range bars);
- `v9_car` (peer panels; X5 placeholder until linked);
- `v9_zone` (presets plus range);
- `v9_behaviour`, `v9_list_row`, `v9_microviz_tou`, `v9_microviz_curve` (static SVG from attributes).

Text scale from the FINAL boards (body 14, captions 12.5, titles 16.5, numbers 28-44).

**Acceptance criteria**
- **Verify:** the generator is idempotent (two runs give byte-identical JSON).
- **Verify:** no template reads an entity that is not in `entity_map.json` (I1, checked by a generator assertion).
- **Test:** `tests/test_ura_v9_generate.py`:
  - an unresolved id fails the build;
  - the owner-only views carry `visible` = owner user id;
  - the wall dashboard contains no apexcharts, no animated card and no `card-mod-root`.

### D3: Wall views

1. **Home:**
   - hero (mood photo, clock + weather line, narrative from house state + battery strategy, mode pill, 5 action
     buttons);
   - Needs you (NM alert state, silent locks, devices-offline rollup, generator status, HVAC anomaly; at most 4
     lines + Health link);
   - Next up (3 chips from `next_decision_boundary`, `charge_window_opens_at`, room `next_occupancy_time`, HVAC
     `decision_summary`);
   - tiles: Energy (price microviz, spent and saved), Climate, Security, People (counts; names per privacy rule),
     Cars (CX-90 + X5 peers), Weather (feels, inside, wind, hourly, next days, storm-hold line), Music peek;
   - sheets: car, music, Next-up why.
2. **Quick actions:** 4 groups, no "Right now" row.
3. **Rooms:**
   - 16 cards with occupancy, agreement icons, chips, egress state where the sensor reports, and range bars;
   - filters; the All 47 rooms subview (scrolls down by zone); quick sheet; room page generated per room.
4. **Climate:**
   - 3 zones with presets Home/Away/Sleep/Wake plus range, and a house-wide Vacation switch;
   - 10 behaviours (title, switch, live stat; no explainer text);
   - saved by climate; watch tile (manual changes + HVAC anomaly).
5. **Energy:** one vertical page:
   - posture (now/next price, spent today with the "without URA" figure, saved, cycle, bill forecast);
   - power flow;
   - 2 statistics-graphs (solar vs house + forecast; battery + reserve);
   - battery strategy; inclement weather; EV + rates;
   - microgrid health (8 units, grid, SPAN, Envoy, Emporia, Generac, UPSs); savings;
   - controls (9 switches, night-drain targets, EV waits/resumes, history link).
6. **Security:**
   - status hero with arm control and lock rules;
   - openings named (doors, covers, windows; non-reporting counted);
   - Today at the doors (perimeter + crossings); garage remotes; 8 stills;
   - All cameras subview (scrolls down) and the live view.
7. **People:**
   - census strip (in house, residents, guests, outside, mode, Guest left);
   - 4 person cards (place, distance, signal, phone with them, last room, untrusted camera match);
   - How URA knows (4 stats + last 3 crossings);
   - the kiosk variant hides places, distances and camera matches, and hides names in Guest mode.
8. **House health (owner only):**
   - 9 system rows with red/amber/green lights;
   - owner switches (security coordinator, NM on, mute, dry run);
   - Devices offline subview.

**Acceptance criteria**
- **Verify:** each wall view at 1280x720 matches its FINAL board, with no clipped text, on Master.
- **Verify (I2):** as Wall Kiosk, People shows no place, distance or camera match, Health is absent, and the rail
  has 7 items.
- **Verify (I1):** a reviewer samples 20 displayed values against Developer Tools state and finds 20/20 traceable.
- **Live:** "Needs you" lists the live NM alert while one repeats; it is empty, and the tile hidden, when none is
  active.

### D4: CPU gate on the real build plus the trip-wire

1. Re-run the 12-05 harness (`/home/okosisi/cpu_gate.py` pattern) on Master, Study A and Media for every wall view and
   subview. First ask Homelab to pause ks-watchdog (memory `reference_panel_cpu_gate_harness`).
2. Trip-wire: an HA automation per panel. If `sensor.<panel>_cpu_usage` is above `input_number.v9_panel_cpu_alert`
   (default 70) for 10 min while `light.<panel>_screen` is on, send an NM medium alert. Knob rung: HA helper; 0 = off.

**Acceptance criteria**
- **Live (I3):** each view's late mean is ≤ 45% on all three panels, with results recorded in the README table.
- **Live:** the trip-wire fires once in a forced test (threshold set to 1 for one wake), then resets.

### D5: Phone dashboard

The same templates, laid out 2 wide, with the navbar-card. Extra: apexcharts forecast overlay on Energy, all 16
cameras live, browser_mod sheets.

**Acceptance criteria**
- **Verify:** at 390x844, no horizontal scroll except the Home swipe track.

### D6: Rollout

1. Phase 1: Master panel (`select.master_panel_dashboard_view` → `ura-v9/home`) plus the operator's phone.
2. Phase 2: the fleet, only after the operator says OK.

v8 stays the default and stays unedited apart from the 12-05 animated-card fix. Rollback: set
`select.*_dashboard_view` back to `ura-v8/now`.

## Knobs (ladder)

| Knob | Rung | Default | Why |
|---|---|---|---|
| `v9_panel_cpu_alert` | HA helper (input_number) | 70 % | operator-tunable trip-wire; 0 disables |
| `show_names_on_wall` | dashboard variable | off in Guest mode | privacy |
| `next_state_min_confidence` | dashboard variable | 0.5 | hide weak predictions |
| `stale_after_min` | dashboard variable | 15 | dim stale tiles |
| HVAC summary wording | module constant (hvac_const) | — | reviewed text, not a tunable |

## Non-goals

- No change to v8.
- No new integrations or data sources.
- No URA behaviour change.
- No room photos until the operator's ChatGPT set arrives; drawn stand-ins until then.
- No BMW X5 data until it is linked; the placeholder stays.
- No interior cameras on shared screens.
- No Music Assistant changes.

## Review plan

1. **Plan review (before build):** one adversarial `ura-planner` critique. It re-runs every grep, checks I1-I4 are
   falsifiable, checks goal fidelity against the operator quotes above, and checks that each FINAL board element
   maps to D0-D5.
2. **Build review A:** correctness, privacy, entity resolution (generator, templates, D1 code).
3. **Build review B:** runtime and render cost, panel lifecycle, storage-dashboard save safety, and D1 attribute
   restart behaviour.
4. **Live validation:** D3 and D4 acceptance; README `Validated` table.

## Sequencing

1. D0 probes.
2. D1 as one URA release, and D2 generator skeleton, in parallel.
3. D3 views.
4. D4 gate.
5. D5 phone.
6. D6 Master first.

The energy-strategy arc close (B0 v3 at 17:03, Summer Peak Export turn-on) goes first tonight.
