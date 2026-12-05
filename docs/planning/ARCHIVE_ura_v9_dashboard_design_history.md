> **NOT A BUILD SPEC. History only.** The design rounds of 2026-12-05 (direction A/B, drafts 1-3, feedback, gate results). The build spec is `PLANNING_ura_v9_dashboard_build.md`.

# PLANNING — ura-v9 dashboard: design outline + design architecture

Card: **URA-V9-DASHBOARD-1** · Status: DESIGN (no build, no HA writes) · Author: ura-planner, 2026-12-05
Tier (when built): **Tier 2.** The tiles are a Lovelace build (Tier 1 on their own), but the hero mode control writes
house state, which is regression-prone (house-state writes are Tier 2-DB-minimum territory per memory
`feedback_tier2db_minimum_arc`; here the write is an existing select, so Tier 2 with framing B = house-state side
effects). Any GAP sensor (§5.4) is its own card and tier.

Operator brief (verbatim): "prototype a more visual dashboard using the images I uploaded and this repo as inspo -
https://github.com/ruudmens/home-assistant-dashboard. It's not react, it's based on Lovelace and custom cards but still
has a ton of visual polish. See if you mockup a good Urav9 dashboard that has this dna but still reflects the power of
URA across the domains we care about. More important in this one to carefully consider what to leave out. Start with an
outline of what needs to be in the design and the design architecture."

---

## 0. Institutional context verified

### 0.1 Sources read
| Source | How | Relevance |
|---|---|---|
| `/config/.storage/lovelace.ura_v8` (live) | parsed: 9 views, card-type counts, section headings | leave-out list (§3) built from it |
| `/config/.storage/lovelace_resources` (live) | full list | dependency budget (§7.2) |
| `/config/.storage/lovelace_dashboards` (live) | full list | 21 dashboards, `ura-v9` slug free; no YAML-mode dashboards and no `lovelace:` key today |
| `/config/www/` (live `ls`) | `wallpanel/moods/{dawn,morning,day,golden-hour,evening,night,rain,snow}` (+ `manifest.json`), `ura_vehicles/cx90_{1..5}.png` | imagery we own; **no room photos** |
| `core.config_entries` (live) | 47 room entries (titles: Study A, Study B, Upstairs Hallway, Foyer, Media, Master Bedroom, Kitchen, Living Room, Jaya Bedroom (Bedroom 4), Ziri Bedroom (Bedroom 5), Garage A/B, Patio, …) | room-page generation (§4.4); real names in Q3 |
| `core.entity_registry` (live), platform `universal_room_automation` | 3,154 enabled entities | every URA id below comes from it |
| `select.py:228-345` | read | three house-state override selects share one base class (§5.1 H) |
| `presence.py:10025`, `const.py:4483` | per Review A | override is sticky until `auto`; option vocabulary (§5.1 H) |
| `docs/planning/AUDIT_ura_v8_panel_render_spin_2026_10_26.md` + card `URA-V8-PANEL-RENDER-SPIN-1` | full | spin unresolved (`waiting_operator`); hard perf rules (§7.5) |
| homelab `plan-wallpanel-fleet.md:289`, `CONFIGS.md:856/:895` | per Review B | panel viewports (§4.1) |
| `docs/dashboard-prototypes/URA_V8_DESIGN_PASS_2026_10_19.md` | full | markdown first-paint latency; 53 pop-ups = biggest cost; operator chose one occupied colour |
| `docs/planning/DASHBOARD_BACKLOG.md` | headers + Killed | ETA/commute killed 2026-05-19 |
| `docs/dashboards/*.md` (5) | skim | v8 EC/EV/census/exterior cards → v9 Energy page source |
| `HVAC_ARCHITECTURE_STATE_OF_PLAY.md` | §1 + full §10 ledger (C1-C39); rest by heading | zone names; HVAC zone ≠ house zone; no ledger claim re-asserted |
| `PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md` | §1 + §7 in full; §10 by heading | GUEST has no →SLEEP edge (affects "Next:" legality, §5.1 H) |
| `IDENTITY_FUSION_CAMERAS_MANUAL.md` §5.5 | full | v9 is a display-class consumer (§5.2) |
| `sensor.py` `EnergyBatteryStrategySensor` :10109, `EnergySituationSensor` :13298, `PresenceNextStateSensor` :7137 | read | intent attributes are real |

Honesty note: the HVAC and presence state-of-play docs were not read cover to cover (sections above). v9 writes only
the existing house-state override select and makes no HVAC/presence mechanism claim. A builder adding a GAP sensor in
those domains must do the complete read first. `SENSOR_FLEET_CLASSES.md` was not opened; v9 never classifies sensors.

### 0.2 Reuse-or-build verdicts
| Piece | Verdict | Evidence |
|---|---|---|
| Tile engine | REUSE `custom:button-card` v7.1.1 | resources. v7.1.1 has **no `triggers_update`** (Review B) |
| Grid | REUSE `custom:layout-card` | resources |
| Chrome strip | REUSE `card-mod`, per-card only, never `card-mod-root` | spin suspect #2 |
| Kiosk | REUSE `kiosk-mode` v16 | resources |
| Combined tiles | REUSE `stack-in-card` | resources |
| Cameras (Security page, phone) | REUSE `advanced-camera-card` | resources |
| Media | REUSE `mediocre-hass-media-player-cards` | resources |
| Phone nav | REUSE `navbar-card` | resources |
| Font | REUSE installed Open Sans resource (default); Poppins = one NEW resource only if Q5 says so | resources |
| House-mode control | REUSE `select.ura_presence_coordinator_house_state_override` | registry + `select.py` |
| Price timeline card / repo local JS cards / Phosphor icons | NOT ADOPTED | §4.4, §5.4 GAP-2 |
| Room photos | NEW assets | none exist |
| Hero mood images, CX-90 renders | REUSE `/local/wallpanel/moods/*`, `/local/ura_vehicles/*` | live `ls` |
| New URA sensors | none required for direction A; GAP-1 blocks direction B (§5.4) | — |

---

## 1. What v9 is

A glance-and-touch surface for the people who live here: wall panels (Kiosk Satellite WebView) and phones. **v8 stays
unedited as the engineering console**; every diagnostic, rate, knob and table lives there. A v9 tile that needs more
than one sentence links to v8.

## 2. Design principles

1. **Show intent, not instruments.** Each domain tile answers "what is the house doing and why" in words with at most
   one number, sourced from URA's own decision attributes (`optimization_summary`, `next_decision_boundary`,
   `next_state`), never recomposed in the dashboard.
2. **One glance, then one tap.** No vertical scroll on the wall home view; every tap goes exactly one level deeper.
3. **Quiet when normal.** Safety, notifications, anomalies, outside-unidentified and system health have no permanent
   tile; one Attention tile appears only when something is non-nominal.
4. **People the URA way.** Names from F1 (`person.*`) and F2 (census) only, display class, never a trust decision,
   never inferred from strings; privacy defaults on shared screens (§5.2).
5. **Colour means state, identically across domains** (§6.4). Decoration is photography and type.
6. **Cheap to render** (§7.5): button-card + layout-card on the wall; no charts, markdown, pop-ups, history.
7. **Wall and phone share templates, not layouts.**

---

## 3. THE LEAVE-OUT LIST

**KEEP** = on v9 home/room page · **MOVE** = v9 detail page or reachable on v8 via link · **CUT** = not in v9
(still on v8; nothing is deleted from v8).

### 3.1 v8 views
| v8 view | Verdict | Reason |
|---|---|---|
| Actions | KEEP (folded) | becomes the hero mode pill + room scene rows |
| Now | KEEP (rebuilt) | v9 home replaces it |
| Rooms | KEEP (rebuilt) | one generated room-page template replaces 47 cards + 53 pop-ups |
| Energy | MOVE | 1 home tile + v9 Energy page; charts stay on v8 |
| People | MOVE | 1 home tile; diagnostics stay on v8 |
| Security | MOVE | 1 home tile + v9 Security page |
| Climate | MOVE | 1 home tile; settings/savings stay on v8 |
| Health | CUT | console; surfaces only via Attention |
| Music | MOVE | 1 tile; full player via more-info |

### 3.2 v8 sections and card classes
| v8 section / card class | View | Verdict | Reason |
|---|---|---|---|
| Right now quick actions | Actions | KEEP | hero mode pill + scene row |
| Garage, Patio, Doors buttons | Actions | MOVE | Security page / room pages |
| Lights & fans, Blinds buttons | Actions | MOVE | room pages |
| Welcome greeting markdown | Now | CUT | hero clock; markdown is slow |
| At a Glance stat heroes (10) | Now | KEEP (5 of 10) | only those that carry a decision survive as tiles |
| `weather_hero` | Now | KEEP (simplified) | one tile, no gradients/nesting |
| `security_score` hero | Now | CUT | a score is a diagnostic; the tile states what is open |
| Today stats | Now | CUT | "saved today" survives as the Energy foot line |
| Occupied Now (wildcard auto-entities) | Now | CUT | spin suspect; Kiosk Satellite filtering killer |
| Car | Now | KEEP | EV tile |
| Zones room cards | Rooms | KEEP | room index by house zone |
| 47 `room_card` with JS chips | Rooms | KEEP (rebuilt) | lean template, own-entity reads only (§7.3) |
| 53 bubble-card pop-ups | Rooms | CUT | biggest v8 render cost; real pages instead |
| Status & control lists | Rooms | MOVE | v8, linked from room page footer |
| Night lights lists | Rooms | KEEP (one tile) | on the room light tile |
| Energy now heroes | Energy | KEEP (1 tile) | the decision tile |
| Live energy (Helios) | Energy | MOVE | phone Energy page only (animated) |
| Energy Situation | Energy | KEEP (as text) | `energy_situation` state on Energy page header |
| Right Now / Tomorrow's Outlook | Energy | MOVE | Energy page, tomorrow line |
| Battery Strategy Detail | Energy | MOVE | Energy page, 4 stats |
| Storm Readiness | Energy | MOVE | Weather tile storm band; detail on Energy page |
| EV Charging Detail | Energy | MOVE | Energy page EV block |
| Solar vs draw 24 h chart | Energy | CUT | charts stay on v8 |
| Battery bank · 8 units | Energy | CUT | hardware diagnostics |
| Solar forecast vs actual chart | Energy | CUT | chart |
| Energy Controls toggles | Energy | CUT | console knobs |
| Energy Savings | Energy | MOVE | Energy page; "saved today" also on home tile foot |
| Energy history | Energy | CUT | v8 / HA Energy panel |
| House Census | People | KEEP | People tile |
| Census detail table | People | CUT | diagnostic |
| Where is Everyone | People | MOVE | phone-only per-person room list |
| Family map / Trackers | People | CUT | heavy; HA Map panel exists |
| Zone Occupancy | People | CUT | room index covers it |
| Presence Signals / Diagnostics / Tracker freshness / Fleet health / Guest evidence / Zone signals & cameras | People | CUT | engineering (one row, 6 sections) |
| Openings & Egress | Security | KEEP | Security page + tile |
| Alarm & Access (locks) | Security | KEEP | Security page |
| Security Status | Security | KEEP (as tile) | tile headline |
| Egress / Exterior cameras | Security | MOVE | Security page, phone only, 3 max |
| Interior cameras | Security | CUT | privacy + cost on a shared screen |
| Manual Changes / detail | Climate | CUT | arrester diagnostics |
| Rooms Holding HVAC | Climate | KEEP (as text) | climate tile line (direction B decision line) |
| AC Ramp Savings | Climate | MOVE | Energy page savings |
| Climate Settings toggles | Climate | CUT | console |
| Health at a glance | Health | CUT (→ Attention) | non-nominal only |
| Anomalies | Health | CUT | not on the wall by default (§5.1 Attention) |
| Coordinator Health | Health | CUT | console |
| Notification Manager | Health | CUT (→ Attention) | active alert only |
| HA Health Monitor | Health | CUT | console |
| Music player + room list | Music | KEEP (1 tile) | now playing + following line |

### 3.2a Cutting-room-floor scan: v8 vs the B prototypes (2026-12-05, before simplification)

Operator: "did we leave out security and Health? ... Scan URAv8 and see what we left on the cutting room floor even
before we start to simplify." I scanned the live `ura-v8` config (9 views, every section) against draft 1 and draft 2.
✔ = covered, ◐ = partly, ✗ = missing.

| v8 view | Section / item | v9 B | Where, or what is missing |
|---|---|---|---|
| Actions | all 6 groups (garage, patio, doors, lockouts, lights/fans, blinds, guest left) | ✔ | Quick actions page |
| Now | glance stats, weather_hero, forecast, today stats, house state, battery strategy, next state | ✔ | Home hero, Next-up, tiles |
| Now | `security_score` hero | ✗ | deliberately cut (a score is a diagnostic) |
| Now | **CX-90 vehicle-status-card**: doors, tyres, 7 warnings, refresh/flash/hazards, cabin climate | ✗ | **missing: car detail sheet** |
| Energy | posture, strategy detail, EV, storm, savings, bank, controls, forecast vs actual | ✔ | Energy2 |
| Energy | Battery Plan knobs (EV waits until 85%, lead time, 4 night-drain targets) | ◐ | rules text only; knobs belong in the controls block |
| Energy | lifetime charged/discharged; energy-history shortcut | ✗ | minor; a link to the HA Energy panel |
| People | census, where is everyone, signals, mode, guest left, crossings | ✔ | People2 |
| People | likely next room + next-room accuracy; total on property | ✗ | add to person cards (owner account) |
| People | **phone left home** list | ✗ | **missing; it is an action prompt, belongs on Attention** |
| People | family map | ✗ | places listed instead; map only on the owner account (§5.2) |
| Security | armed state, locks, lockouts, open entries, arrivals, alert, water, perimeter | ✔ | Security page |
| Security | **openings by name** (35-entity list of doors, windows, covers) | ◐ | count only; **needs the named list** |
| Security | Security Coordinator on/off switch | ✗ | owner-only control |
| Security | cameras: 6 egress + 10 exterior | ◐ | 4 shown + link |
| Security | 8 interior cameras | ✗ | cut on shared screens (privacy); owner account only |
| Security | ELK alarm tile | ✗ | left out on purpose (ELK unreliable, operator rule) |
| Climate | presets, ranges, behaviours, savings, manual changes, rooms holding, settings | ✔ | Climate2 |
| Climate | **HVAC anomaly** (advisory now: 1 active, 4 suppressed) | ✗ | **missing; belongs on Health and Attention** |
| Health | **the whole view**: coordinators 8/8, safety, anomalies, memory/DB, last activity, NM (sent today, alert state, channels, delivery, suppress/dry-run/enable), HA Health Monitor layers | ✗ | **only an Alerts tile on Security** |
| Music | player + following-rooms list | ◐ | peek tile only |
| Rooms | zones, 47 cards, pop-ups, night lights, status & control | ✔ | Rooms2 + quick sheet |

**Proposal, Security (add to the page):**
- A named **Openings** list grouped as doors, windows, covers and garage, each with a state and open time.
- A **perimeter timeline** for today (time, camera, identity or "unknown").
- **Lock regime** status (auto garage lockout, away lock: on/off and why).
- Cameras as a 6 + 10 grid of snapshot stills that open live on tap; interior cameras on the owner account only.
- The Security Coordinator switch, owner-only. ELK stays out.

**Proposal, Health:** a **"House health" page on the owner account only** (8th rail item, hidden on kiosks), built as
one row per system with a traffic light and one line:
- URA coordinators (8 of 8, HVAC advisory).
- Safety (94 sensors, clear).
- Notifications (sent today, delivery %, channels, the active alert and its repeat state, plus the suppress / dry-run /
  enable switches).
- HA Health Monitor layers.
- Anomalies (HVAC, energy circuits).
- Devices offline house-wide (GAP-3 rollup).
- Network and UPS.
- Panel CPU (the trip-wire).
- Database and memory.

Every non-green row also feeds the **Attention** tile on Home, which every account sees. Kiosks get Attention only.

**Proposal, Car:** tap a car → car sheet with doors, tyres, warnings, last update, and actions (refresh, flash lights,
precondition cabin). The X5 gets the same sheet when it is linked.

**Proposal, Music:** Home tile = now playing + "following · 3 rooms"; tap → player sheet with the room list.

### 3.3 Counts
- Views (9): KEEP 3, MOVE 5, CUT 1.
- Sections / card classes (48 rows): **KEEP 14, MOVE 12, CUT 22**.
- No v9 surface beyond Attention: safety, notifications, coordinator health, optimizer, routines and prediction
  accuracy, DB/memory, AV-closet UPS, network, generator (Attention when not standby).

---

## 4. Information architecture

### 4.1 Viewports (verified per homelab fleet docs)
| Device | Viewport (CSS px) | Dashboard |
|---|---|---|
| 15.6" wall panels (wm size 1600x900, density 200) | **1280x720** | wall |
| 10.1" Study B panel | **1280x800** | wall (extra 80 px goes to top/bottom padding) |
| 2x Fire HD 8 (Jaya, Ziri) | UNVERIFIED; builder reads `window.innerWidth/innerHeight` from the device before choosing | wall if ≥1180 wide, else mobile |
| Phones | ~390x844 | mobile |

### 4.2 Wall grid (1280x720)
Rail 52 px, gutters 16 px, gap 12 px → track width 1280 − 52 − 32 = **1196 px**. Columns: hero = 2 units, then 4 tile
columns: 6u + 60 = 1196 → **u = 189 px**. Hero = 390 px wide. Rows: 2 rows in 688 px → row height **338 px** (portrait
tiles, like the reference light tiles). Visible: hero (2 cols x 2 rows) + 4 cols x 2 rows = 8 tile cells. Cells beyond
scroll sideways, with the first off-screen tile peeking 40 px (repo DNA scroll track).

### 4.3 Sidebar destinations (4)
Home · Rooms · Security · Energy. No Climate/People/Music/Health pages. The v8 console link sits in the Rooms footer.

### 4.4 Room page template (generated, one per room in scope)
Hero (2x2): room photo (variant, §6.3), room name, clock, occupancy line ("Occupied · 2" / "Empty 12 min"), and a
**scene row** of up to 3 round buttons (all lights, night/evening scene if the room has one, fan). Then tiles for what
the room has: light groups, blinds, fan, room climate, media. Tap toggles; long-press opens more-info (brightness).
Not adopted: the repo's local dimmer/scroll/slider JS cards (new unreviewed JS on spinning panels, no measured need).
Revival trigger: operator asks for in-tile dimming after a week on v9.

Room ids: resolved by `config_entry_id` (room entries, `entry_type == room`) + the entity `unique_id` suffix
(`_occupied`, `_current_occupants`, `_lights_on`, `_temperature`, …), **never by slug** (room slugs are not titles:
"Jaya Bedroom (Bedroom 4)", "Media"). A generator script emits one view file per room.

### 4.5 Phone
Mobile dashboard file, same templates: full-width 16:9 hero band, 2-wide tile column, `navbar-card` with the 4
destinations. Phone-only: Helios on Energy, exterior cameras, per-person room list, Vacation mode.

### 4.6 Prototype directions (same tokens, same leave-out list; build A first unless Q1 says B)

**Direction A — "Calm Room"** (reference-faithful). Photo hero + 6 large tiles; URA intent appears as small teal lines
*inside* the domain tiles. Price is merged into Energy. Weather and Music live in the scroll track.
| Cell | Tile |
|---|---|
| hero 2x2 | mood photo, clock, house state, "Next:" line, mode pill, Pinned badge |
| row 1 cols 1-2 | **Energy** (2 wide): decision headline, `optimization_summary` teal line, period + effective rate, SOC, "saved today" foot |
| row 1 col 3 | **People** |
| row 1 col 4 | **Security** |
| row 2 cols 1-2 | **Climate** (2 wide): 3 zones + preset; teal decision line if GAP-1 resolved |
| row 2 col 3 | **EV** (photo) |
| row 2 col 4 | **Attention** when present, else first scroll tile peeks here |
| scroll | Weather, Music |

**Direction B — "The House Is Thinking"** (narrative). The hero carries one sentence over the mood photo ("Home for the
evening. Battery is holding for the 4 PM peak.") built from house state + the energy decision, and below it a
**"Next up" strip** of 3-4 upcoming URA decisions with times: energy (`next_decision_boundary`), house state
(`next_state` + ETA), EV (`ev_charging_plan`), HVAC (**GAP-1**). Then only 4-5 tiles; room pages carry the photography.
| Cell | Tile |
|---|---|
| hero 2x2 + strip | narrative sentence, clock, mode pill, Pinned badge, Next-up strip (4 chips) |
| cols 1-4 row 1 | People, Energy, Climate, Security |
| row 2 | EV (2 wide), Attention (conditional), scroll: Weather, Music |

B is blocked until GAP-1 gives HVAC a decision line (else its strip has a hole in the domain that matters most for
comfort); A degrades gracefully without it.

**Decision 2026-12-05 — direction B, recreate v8 first.** Draft-2 feedback the same day: room quick controls (pop-up or
subview) so the room page is optional; v8 chips on room cards; Climate leads with presets and ranges, gives URA's
comfort behaviours and savings room; Energy is a deep vertical page (posture, strategy, EV, inclement, grid and
microgrid health, graphs); People shows where everyone is plus a summary of the evidence trail. Feasibility and the
wall/phone split for pop-ups, chips and charts: `AUDIT_ura_v9_inspo_feasibility.md`.** Operator: "Assume we will go with the B direction. Instead of
starting sparse, recreate the existing URA 8 in this direction. Fully. Not slavishly but with reach 70-80% of its most
critical functions in the new style. Things to nail: Quick actions, Home Now, Energy, HVAC, Security, Presence, Rooms.
Once we have a sense of that replacement we'll do a simplification pass." Consequences: the §3 leave-out list is
suspended for the replacement pass and re-applied in the simplification pass; the rail grows to 7 destinations
(Home, Actions, Rooms, Climate, Energy, Security, People); Health and Music stay off the rail (Health → Attention
tile, Music → Home scroll tile). GAP-1 is now required: live 12-05 shows no sentence attribute, but
`sensor.ura_hvac_coordinator_hvac_zone_intelligence` (`zones_away_override`, `zones_pre_arrival`,
`zones_energy_precool`, `zones_runtime_limited`) plus each zone status's `away_due_at` / `hvac_release_at` /
`occupied_rooms` carry the facts; the prototype composes the line from them and the build adds a URA-side
`decision_summary` attribute so the dashboard never composes it (principle 1).

---

## 5. Tile inventory

Rules for every tile: templates carry no entity ids (§7.3); each tile reads **its own entity and that entity's
attributes only**; non-URA ids (weather, `person.*`, media, locks, vehicle) are resolved through the registry by
platform/device at build time and recorded in the generator output, never guessed from names.

### 5.1 Home tiles
| Tile | Reads | Shows | Tap | Template |
|---|---|---|---|---|
| **Hero (H)** | state of `sensor.ura_presence_coordinator_presence_house_state` (state only); `sensor.ura_presence_coordinator_next_state` (state, `transition_eta_minutes`, `confidence`); `select.ura_presence_coordinator_house_state_override` | "Home · Evening"; "Next: Sleep ~40 min" only if confidence ≥ knob AND the transition is legal from the current state (GUEST has no →SLEEP, so on a GUEST night "Next:" is hidden); **badge "Pinned: Sleep · tap for auto"** whenever the select ≠ `auto` | mode pill (below) | `v9_hero` |
| **Energy** | `sensor.ura_energy_coordinator_battery_strategy`: state, `optimization_summary` (verbatim, only source of the line), `next_decision_boundary`, `soc`; `sensor.ura_energy_coordinator_tou_period`: `effective_import_rate`, `next_period`, `hours_until_transition`; `sensor.ura_energy_coordinator_energy_savings_total_today` | mode in words; summary line (teal); "Peak · 31¢ · off-peak in 2 h"; SOC; foot "Saved $1.84 today" | → Energy page | `v9_tile_decision` |
| **People** | F1 `person.*` (residents home); F2 `sensor.ura_census_people_around`, `sensor.ura_census_guests_around` | avatars (names per `show_names_on_wall`), "+2 guests", "Nobody home" | → Rooms (wall); phone: per-person list | `v9_tile_people` |
| **Climate** | `sensor.ura_hvac_coordinator_zone_{1,2,3}_status`, `sensor.ura_hvac_coordinator_hvac_zone_preset_zone_{1,2,3}`, zone `climate.*` current temp (registry) | 3 rows "Upstairs 72° · Home"; decision line = GAP-1; **no amber borrow/manual row** (GAP-4) | more-info of tapped zone | `v9_tile_zones` |
| **Security** | `sensor.ura_security_coordinator_security_armed_state`, `sensor.ura_security_coordinator_security_open_entries`, lock states (registry) | "All locked · Armed home" / "2 open: Garage A, Patio" (red if armed) | → Security page | `v9_tile_status` |
| **EV** | `sensor.ura_energy_coordinator_ev_charging_status`, `sensor.ura_energy_coordinator_ev_charging_plan`, vehicle range/SOC (registry) | range, %, plan line ("Waits for off-peak") | → Energy page EV block | `v9_tile_vehicle` |
| **Weather** | `weather.*` of `sensor.ura_energy_coordinator_weather_active_provider` (registry), `sensor.ura_energy_coordinator_inclement_state` | temp, condition, hi/lo; red band "Storm hold: battery reserved" when inclement ≠ clear | more-info | `v9_tile_weather` |
| **Music** | `sensor.ura_music_following_coordinator_music_following_active_rooms`, media player (registry) | art, title, "Following · Kitchen" | play/pause; long-press more-info | `v9_tile_media` |
| **Attention** (conditional) | `binary_sensor.ura_safety_coordinator_safety_alert`, `binary_sensor.ura_security_coordinator_security_alert`, `binary_sensor.ura_notification_manager_notification_active_alert`, `sensor.ura_security_coordinator_outside_unidentified_people` (> 0 only), `sensor.ura_energy_coordinator_generator_status` (≠ standby); anomalies only via knob (default 0, §6.5) | one line per active item | → v8 health | `v9_tile_attention` |

**Mode pill (hero).** The override is sticky until set back to `auto` (`presence.py:10025`); options are
`auto/away/arriving/home_day/home_evening/home_night/sleep/waking/guest/vacation` (`const.py:4483`). There is no
`home`: **"Home" = release to `auto`.** Wall shows **Auto · Sleep · Guest**; **Away** is hold-to-confirm and hidden on
guest-visible panels (Q2 lists them); **Vacation is phone-only**. The pill is the only house-state writer in v9.
Three override selects exist (`select.universal_room_automation_house_state_override`,
`select.ura_coordinator_manager_house_state_override`, `select.ura_presence_coordinator_house_state_override`; one
base class `_HouseStateOverrideSelectBase`, `select.py:228`, subclasses at :295/:316/:337). v9 writes the presence one;
the builder confirms the three share one backing value before wiring, and the review's framing B checks the side
effects of each option (lock regime, HVAC presets, guest latch).

### 5.2 People and identity (display class)
- F-facts consumed: **F1** (`person.*`, home/away) and **F2** (census counts). **No F3, no F4 sighting**, no egress names.
- Display class (manual §5.5(b)), threshold none, never a trust decision.
- Knob `show_names_on_wall`: default **off while house state is GUEST**, on otherwise (Q4). Off = initials-free
  silhouettes + counts.
- "Guests" means the census guest count (`ura_census_guests_around`); `visitors_present` is not shown, to avoid two
  meanings of one word.
- Per-person room location: phone only.
- **Off-property places (place name, city, distance, map) are visible to Oji's HA account only** (operator 2026-12-05:
  "only for my account. No map location for other accounts. Kiosks don't run my account."). Every other account,
  including every kiosk panel account, sees "Away" (plus "at school"-style text only if the operator later allows it,
  not by default). Gate: HA's per-card `visibility` user condition keyed to the operator's user id (resolved from
  `.storage/auth` at build time, never from a name string; builder verifies the condition type against the installed
  frontend), and the generator emits the place tiles only into views whose visibility is that user. This is enforced
  in the dashboard layer only; the place sensors remain readable through the API by any admin, which is accepted.
- Room occupancy counts use `sensor.<room>_current_occupants` attribute `count`, never the state string (it can read
  `None`).

### 5.3 Room page tiles
| Tile | Reads (resolved by entry + unique_id suffix) | Tap | Template |
|---|---|---|---|
| Room hero | `_occupied`, `_current_occupants` (`count`), `_time_since_occupied`, photo variant (§6.3) | scene row | `v9_hero_room` |
| Light | room's configured `lights` from its config entry | toggle / more-info | `v9_tile_light` |
| Blinds | configured covers | open/close | `v9_tile_cover` |
| Fan | room fans + `_fan_should_run` ("URA wants it on") | toggle | `v9_tile_fan` |
| Climate | `_temperature`, `_humidity` | more-info zone thermostat | `v9_tile_room_climate` |
| Media | room media player (registry) | play/pause | `v9_tile_media` |

### 5.4 GAPs
| GAP | Need | Today | Proposal | Blocks |
|---|---|---|---|---|
| GAP-1 | HVAC one-line decision ("Upstairs pre-cooling for peak") | `hvac_zone_intelligence` attributes unverified as a sentence | builder verifies; if none, card a summary attribute (Tier 2, HVAC full-read rule applies) | **B** (Next-up strip); A shows preset only |
| GAP-2 | Today's TOU period bar | `tou_period` has now + `next_period` + `hours_until_transition` | v9 shows text "off-peak in 2 h"; **no static tariff table**; day bar waits for a URA schedule attribute (card) | neither |
| GAP-3 | House-level dead-actuator count | per-room `_unavailable_entities.unavailable_actuators` only | omit from Attention; card a rollup only if wanted | neither |
| GAP-4 | Zone "URA borrow / manual hold" flag | none verified as a clean flag | cut the amber row; candidate sources `hvac_zone_preset_zone_N.retreat_reason` / `override_count_today` to verify before any use | neither |
| GAP-5 (optional) | One entity for the energy line | summary and boundary are two attributes | optional template sensor mirroring `optimization_summary` + `next_decision_boundary` as one string | neither |

---

## 6. Visual system

### 6.1 Theme tokens (`themes/ura-v9.yaml`, theme `URA v9`, no `card-mod-root`)
| Token | Value | Meaning |
|---|---|---|
| `--v9-bg` / `--v9-card` / `--v9-card-raised` | `#1b1d1f` / `#26292c` / `#2f3337` | surfaces |
| `--v9-text` / `--v9-text-dim` | `#eceff1` / `#8a9299` | |
| `--v9-radius` | 16 px tiles, 50% round buttons | repo DNA |
| `--v9-accent` | `#5fc4cf` teal | URA acting / intent / next |
| `--v9-warm` | `#eac578` gold | occupied / lit (continues v8's one occupied colour) |
| `--v9-good` / `--v9-warn` / `--v9-bad` | `#7cc68d` / `#f0a35a` / `#e5645a` | state only |

Why teal: gold already means "lit/occupied"; URA's distinctive content is decisions and needs a colour that cannot be
read as "a light is on".

### 6.2 Typography
Default **Open Sans** (already a resource; zero new dependencies). Poppins (repo DNA) is one new Google Fonts resource,
opt-in via Q5. Scale at 1280: clock 52/300, tile value 30/300, title 14/600, line 12/400 dim; tabular figures.

### 6.3 Imagery
- **Home hero:** existing mood folders (each ~14 images + `manifest.json`). Pick is deterministic: folder by `sun.sun`
  elevation bucket + weather condition (rain/snow), file by day-of-year mod count. No random, no rotation timer.
- **Room photos (new):** 6-8 rooms that have wall panels (Q3) x 3 variants (day / lit / night) + 3 generic stylised
  fallbacks ≈ 21-27 images, **960x540, ≤120 KB**, `/config/www/ura_v9/rooms/<entry_id>/{day,lit,night}.jpg`.
- **Variant triggers:** `sun.sun` + the room's `_lights_on` only. Before relying on `_lights_on`/temperature as image
  triggers, measure their 24 h change rate in the recorder (build step 0); if a source churns > ~1/min, debounce it in
  a template binary_sensor instead.
- Tile art: 6 small transparent PNGs (pendant, lamp, blind, fan, speaker, car) + CX-90 renders. Icons: MDI.

### 6.3a Reference DNA — what makes the inspiration images work (added 2026-12-05)

Source: the four reference images the operator shared 12-05 (living room wall + phone, garage and bedroom wall
pages, holiday living room). What is special about them, and whether v9 had it:

| # | Trait | In plan before? | v9 rule |
|---|---|---|---|
| D1 | **The page is a place.** A photo-real room render fills the 2x2 hero; one warm light source; the room changes per page (living, garage, bedroom) | yes (§6.3) | keep; Home hero = house at time-of-day, room pages = that room |
| D2 | **Clock as typography**: huge light-weight time, small date under it, top-left of the hero; nothing else in the hero's top half | partly | clock 56/300 + date 14 dim; the B narrative sits in the hero's lower half, not over the clock |
| D3 | **Icon-chip tile header**: glyph in a dark rounded-square chip, title (white 15/600), subtitle "Area \| State" in dim 12 | **no** | every v9 tile uses this header; subtitle is always "where \| state" |
| D4 | **The object shows the state.** A pendant lamp casts a lit cone when on, a car has a glowing green charge port, a heat pump breathes a teal plume, curtains show closed folds | **no** (plan had static PNGs) | each tile art has an on/off (or active/idle) variant; the variant IS the state read |
| D5 | **One big number per tile**, units small and raised (79,7 öre, 526km, 4°), range or H/L beside it | partly | one value per tile at 34-44/300; unit at 40% size |
| D6 | **Micro-viz, not charts**: price = segmented colour bar (cheap/mid/peak) with a "now" marker and a dotted 00-06-12-18-00 timeline; weather = one smooth filled curve with a now dot | **no** (plan said "no charts") | allowed as static SVG drawn by the tile template from attributes already on the entity (no history fetch, no apexcharts); this is how TOU and the forecast show on the wall |
| D7 | **Vertical pill slider** with teal fill, white knob and a tick scale (thermostat 6.5°, bedside dimmer 47%); mode buttons as small squares, active one teal-filled | rejected (§4.4) | adopt for Climate zone tiles and dimmable lights on room pages; revisit the "local JS" cost note in review |
| D8 | **Colour is rationed**: near-black tiles; teal only for active nav, glyph strokes, slider fill, active mode; green only for charging; orange only inside the price bar; media art is the one colourful tile | partly | same; URA's decision teal stays the single accent |
| D9 | **Rail of 3 unlabeled glyphs**, active one filled teal | yes (4) | v9-B needs 7 destinations (operator 12-05: recreate v8) — still glyph-only, active filled |
| D10 | **Peek**: the next tile is cut by the screen edge, so the page says "more →" without a control | yes | keep |
| D11 | **Ambient glow**: page background has a faint teal bloom top-left and warm amber bottom-right | **no** | add as the page background (static radial gradients, zero runtime cost) |
| D12 | **Round hero buttons**: 3-4 dark squircle icon buttons along the hero's bottom edge = the room's scenes | yes | Home hero buttons = the top v8 quick actions |
| D13 | **No sentences anywhere** in the reference | n/a | the deliberate break: URA adds ONE teal sentence per tile (why), because that is what no other HA dashboard can show (operator 12-05 differentiation rule) |
| D14 | Phone: hero band with room name over the photo, 2-col tiles, a full-width row tile with a trailing action button, bottom nav of the same glyphs | partly (§4.5) | keep |

### 6.4 State language
| Colour | Meaning |
|---|---|
| warm | occupied / on / lit |
| teal | URA is acting or will act |
| green | safe / done / good |
| orange | look soon (door open while home, stale data) |
| red | act now (alarm, safety, open while armed, storm hold) |
| dim | off / idle / unknown ("—", never a fake value) |

### 6.5 Display knobs (rung: dashboard variables in `v9_entities`)
| Knob | Default | Why / kill |
|---|---|---|
| `next_state_min_confidence` | 0.5 | below it, hide "Next:" |
| `stale_after_min` | 15 | tile dims with "as of HH:MM" |
| `attention_anomaly_min_high` | 0 | 0 = anomalies never on the wall (`recent_anomalies` reads ~74 at rest; only a high-severity bucket could ever qualify, unverified) |
| `show_names_on_wall` | auto (off in GUEST) | privacy on shared screens |
| `away_on_wall_panels` | list of panel users allowed | hides Away on guest-visible panels |

---

## 7. Design architecture

### 7.1 File layout
```
/config/themes/ura-v9.yaml
/config/ura_v9/
  templates/                 # !include_dir_merge_named → button_card_templates
    v9_entities.yaml         # variables-only template: ALL entity ids + knobs live here
    base.yaml hero.yaml tiles_house.yaml tiles_room.yaml
  views/wall_{home,rooms,security,energy}.yaml  views/mobile_*.yaml
  views/rooms/<entry_id>.yaml                   # generated
  dashboard_wall.yaml  dashboard_mobile.yaml
/config/www/ura_v9/{rooms,tiles}/
```
Repo source of truth: `docs/dashboards/ura_v9/` plus `scripts/ura_v9_generate.py` (registry → `v9_entities.yaml` and
room views; never edited on the box).

YAML anchors do not cross `!include`, so entity ids are shared through the **`v9_entities` variables-only template**
that every tile template inherits (`template: [v9_entities, v9_tile]`).

**Registration cost:** YAML-mode dashboards need a `lovelace: dashboards:` block, which does not exist today; adding it
(and later removing it) each needs an **HA restart**, scheduled while the house is awake. After that, file edits are a
browser refresh. Alternative: storage mode written via `lovelace/config/save` (no restart, but loses `!include`, so the
generator must emit one flat JSON). Default: YAML mode.

### 7.2 Dependencies
Used: button-card, layout-card, card-mod (per-card), kiosk-mode, stack-in-card, navbar-card (phone), mediocre media
card, advanced-camera-card (phone Security). New: none (Poppins only if Q5). Not used on v9: bubble-card,
auto-entities, mushroom, apexcharts, mini-graph, plotly, Helios on wall. Note: material-you-utilities is a global
resource and loads on v9 too (spin suspect #1); v9 cannot exclude it, which matters for the CPU gate (§7.5).

### 7.3 Template hierarchy and entity hygiene
`v9_entities` → `v9_base` → `v9_tile` → domain tiles; `v9_base` → `v9_hero` → `v9_hero_room`. Each tile's JS reads
`entity` and its attributes, plus only the extra entities it needs. Verified 2026-12-05 (installed bundle,
`AUDIT_ura_v9_inspo_feasibility.md` B1): button-card 7.1.1 tracks every entity a JS template reads (`_createStateProxy`
→ `_monitoredEntities`), so multi-entity tiles and chips do not go stale; the cost is the re-render rate, which equals
the sum of the change rates of every entity the tile reads. Rule: each tile lists the entities it reads and their
measured churn; no high-churn entity (power, lux, countdown timers) on a wall tile.

### 7.4 Kiosk handling
kiosk-mode `user_settings` match the HA **user name** of the panel account (not a `person.*` id): hide header and
sidebar there; admins see chrome. Views set `theme: URA v9`.

### 7.5 Performance budget (hard rules)
1. No `auto-entities`; no templates over `states`.
2. No pop-ups on wall views.
3. No `backdrop-filter`, `@keyframes`, blur, layout transitions; opacity/transform ≤150 ms on tap only.
4. No charts, sparklines, history, statistics, forecast calls, cameras, markdown on wall views.
5. ≤12 button-cards per wall view (hero stack counts its parts); ≤40 entities per view.
6. Minute clock only.
7. Hero ≤120 KB; one hero image per view.
8. **CPU gate:** Media Room panel renderer < 20% for 5 min after wake on `ura-v9`. Controls in the same session: a v8
   `/now` wake (expected > 80%), the screen-off baseline (12.9% in the audit), and a trivial default-theme one-card
   dashboard. If the trivial dashboard also spins, the cause is global (material-you-utilities / WebView), v9 is not
   judged on it, and that result goes to `URA-V8-PANEL-RENDER-SPIN-1`.

### 7.5a Adaptive tiers: full vs lite per panel (operator idea 2026-12-05)

Operator: "Maybe we can dynamically adjust the dashboard based on a lightweight CPU test on load that will tell us
which strategy to use - full or lightweight."

Decomposition. A test inside the page cannot read CPU (the browser exposes long-task timings, not CPU %), it would add
new JS to the panels that already spin, and the spin starts minutes after wake, so a load-time test misses it. But every
Kiosk Satellite panel already reports `sensor.<panel>_cpu_usage` and `_cpu_temperature` to HA over ESPHome, and HA can
switch a panel's dashboard with `select.<panel>_dashboard_view` (verified 12-05). So the adaptive part lives in HA, not
in the page:

1. **Static tier per panel (the simple version, most of the value).** The CPU gate (§7.5 item 8, run 12-05 on Master,
   Study A and Media Room) gives each panel a default: `ura-v9` (full) or `ura-v9-lite`. The panels are fixed hardware,
   so a one-time measurement covers most of the benefit.
2. **Dynamic fallback (the margin).** An HA automation per panel: if CPU stays above a knob (`v9_degrade_cpu_pct`,
   default from the gate) for N minutes while the screen is on, switch that panel to lite; switch back after M quiet
   minutes with the screen off. It catches what a static tier cannot: thermal throttling (Kitchen runs 140 °F), the
   Study A camera, and KS updates. Hysteresis and a daily cap on switches prevent flapping. Lite and full share
   templates and URLs differ only by dashboard path, so a switch costs one page load.
3. Rung: the threshold and timers are dashboard-automation helpers (number entities), not URA code. Kill switch: an
   `input_boolean.v9_adaptive_tier` off pins every panel at its static tier.
Revisit trigger: if the gate shows no panel needs lite for v9-full, drop (2) and keep a single tier.

**Result 2026-12-05 (gate run, `AUDIT_ura_v9_inspo_feasibility.md` "CPU gate run"):**
- The v9-style tiles, v8 chips and statistics-graph sat at baseline (34–42%) on all three panels. apexcharts added +15
  to +25 points. v8 /now spun at 75–83%.
- No panel needs lite, so (2) is dropped. One full tier for the wall, with apexcharts phone-only.
- The dynamic switch is replaced by a code trip-wire: panel CPU above 70% for 10 min with the screen on → NM alert.
- The gate re-runs on the real v9 build before fleet rollout.

### 7.6 Rollout
1. Build in repo; generator run; push files. **No edit to `ura-v8`.**
2. Register both dashboards (one restart, house awake).
3. Phone first (operator), then Media Room panel + CPU gate, then fleet.
4. Fleet default stays v8 until operator OK (Q-default).
5. Rollback: unregister (one restart) or simply stop navigating to it.

---

## 8. Acceptance criteria

### A1: Home view fits
- **Verify:** on a 15.6" panel, Kiosk Satellite WebView reports `innerWidth == 1280`, `innerHeight == 720`; hero + 8
  cells visible, no vertical scroll. Same on Study B at 1280x800.
- **Verify:** the Energy line equals `battery_strategy.optimization_summary` verbatim; with the attribute absent it
  shows "—" dim (discriminates wired vs hard-coded).
- **Live:** screenshot + same-minute attribute read via `ssh ha`.

### A2: Mode control is correct
- **Verify:** "Auto" writes `auto`; Sleep/Guest write `sleep`/`guest`; Away requires a hold; Vacation absent on wall;
  Away absent on the panels in `away_on_wall_panels`' complement.
- **Verify:** with the select ≠ `auto`, the hero shows "Pinned: <state> · tap for auto"; tap restores `auto` and the
  badge clears.
- **Verify:** in GUEST, "Next: Sleep" never renders (illegal transition).
- **Live:** one round trip Sleep → Auto while awake, confirming house state follows and returns.

### A3: Render budget
- **Verify:** grep of wall YAML: 0 `auto-entities`, 0 `bubble-card`, 0 `markdown`, 0 chart cards, 0 `backdrop`,
  0 `keyframes`.
- **Live:** CPU gate §7.5.8 with all three controls recorded.

### A4: Entity hygiene
- **Verify:** `grep -rE '(sensor|binary_sensor|select|light|switch|climate|person|media_player|lock|cover|weather)\.'
  ura_v9/templates/ --exclude=v9_entities.yaml` = 0.
- **Verify:** every id in `v9_entities.yaml` exists in the live registry; room ids were derived from config_entry_id +
  unique_id suffix (generator log).

### A5: Leave-out and privacy honoured
- **Verify:** no CUT item from §3.2 appears in any v9 view; `lovelace.ura_v8` sha256 unchanged.
- **Verify:** with house state GUEST, the People tile shows no names on wall; outside-unidentified appears only in
  Attention and only when > 0.

### A6: Phone
- **Verify:** at 390 px, 2-wide tiles, no horizontal scroll, navbar with 4 destinations; Vacation and per-person rooms
  present.

---

## 9. Non-goals
- No change to `ura-v8`, the PWA, or other dashboards.
- No URA integration code in this build (GAPs are separate cards).
- No local JS cards, charts, history, maps, interior cameras, diagnostics, knobs, compliance/accuracy numbers.
- No identity-driven behaviour; F1/F2 display only, no F3/F4.
- No fix for the v8 render spin (v9 supplies a clean control).
- No ETA/commute (killed 2026-05-19).
- No static tariff tables in the dashboard.

## 10. Open questions (recommended default first)
1. **Which direction first?** Default: **A "Calm Room"** (no GAP blocks it); B after GAP-1.
2. **Which panels are guest-visible (no Away button)?** Default: Foyer, Kitchen, Living Room; Away allowed only on
   Master Bedroom and Study B.
3. **Room photos: which rooms, real or generated?** Default: the 6-8 rooms that have wall panels (Master Bedroom,
   Kitchen, Media, Foyer, Study B, Jaya Bedroom, Ziri Bedroom, + Upstairs Hallway if it has one), real phone photos,
   stylised fallback for the rest.
4. **Names on the wall:** default on, auto-off in GUEST. Alternative: always off on wall, names on phone only.
5. **Font:** default Open Sans (installed); Poppins adds one resource for closer repo DNA.

---

## 11. Review dispositions
| Finding | Resolution |
|---|---|
| A HIGH-1 mode buttons (sticky override, no `home`, three selects) | §5.1 mode pill: Home = `auto`, Pinned badge, Sleep/Guest on wall, Away hold + not on guest panels, Vacation phone-only; registry ids verified (3 selects, one base); presence select chosen, builder confirms shared backing; plan re-tiered to Tier 2 |
| A HIGH-1 "scenes" misnamed | hero has one mode pill; real scene row lives on room pages (§4.4) |
| A HIGH-2 prototype directions | §4.6 A "Calm Room" and B "The House Is Thinking" with per-direction tile lists |
| A MED HVAC decision line | GAP-1 marked as B blocker; A shows preset only |
| A MED "saved today" | Energy foot line (§5.1) |
| A MED outside-unidentified | Attention only, > 0 only |
| A MED names / F-facts / per-person | §5.2: F1+F2 only, `show_names_on_wall` knob, per-person phone-only; Q4 |
| A MED Q2 room count, new questions | Q1 direction, Q2 guest panels, Q3 6-8 panel rooms, Q4 name privacy |
| A MED illegal "Next:" | hidden when transition illegal (GUEST ↛ SLEEP), A2 test |
| B-1 viewport 1280x720 / 1280x800, Fire HD 8 | §4.1-4.2 grid redone (u=189, rows 338); Fire HD 8 measured before choosing; A1 checks innerWidth |
| B-2 no `triggers_update` in v7.1.1 | removed; own-entity-only rule + stack-in-card for multi-entity (§7.3) |
| B-3 anomalies at 74 | anomalies off by default (`attention_anomaly_min_high` = 0) |
| B-4 dead Envoy stream SOC | `battery_strategy` attr `soc` |
| B-5 YAML registration restarts | §7.1 cost stated, storage-mode alternative named, restart while awake |
| B-6 anchors across !include | `v9_entities` variables-only template |
| B-7 room ids by slug | config_entry_id + unique_id suffix; real room names in Q3 |
| B MED hero/energy sources | hero state-only + `next_state`; energy line from `optimization_summary` only; GAP-5 optional mirror sensor |
| B MED photo triggers | sun.sun + `_lights_on` only, churn measured first (§6.3) |
| B MED price | `tou_period.effective_import_rate` + `next_period`/`hours_until_transition`; static table dropped; day bar → GAP-2 card |
| B MED zone amber row | cut; GAP-4 |
| B MED visitors vs guests, occupants count | guests = census; `current_occupants.count` (§5.2) |
| B MED CPU gate controls, MYU global | §7.5.8 three controls; §7.2 MYU note |
| B LOW images, mood pick | 960x540 ≤120 KB; deterministic pick from mood folders |
| B LOW kiosk user name | §7.4 |
| B LOW Poppins new resource | default Open Sans; Q5 |
