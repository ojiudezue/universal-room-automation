# Plan review: ura-v9 dashboard build (Tier 2, one adversarial pass, before build)

Plan: `docs/planning/PLANNING_ura_v9_dashboard_build.md`. Reviewer: ura-planner (Mode 2), 2026-12-05.
Inputs read: the plan; `ARCHIVE_ura_v9_dashboard_design_history.md` (targeted); `AUDIT_ura_v9_inspo_feasibility.md`
(targeted); `docs/dashboard-prototypes/ura-v9/genF.py` in full plus the `gen_b2.py` energy posture tile it pulls in.
Mandatory reads done in full before this review: `docs/Coordinator/HVAC_ARCHITECTURE_STATE_OF_PLAY.md` (all 763
lines, §10 ledger included), `docs/Coordinator/PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md` (all 1227 lines, §10 ledger
included), `docs/architecture/SENSOR_FLEET_CLASSES.md`. No ledger claim is re-asserted below. No code/doc
contradiction found that needs a state-of-play fix.

**Verdict: ⚠️ simplify and fix before build. Scope: FOCUSED, with one CREEPING edge (D1 grows a TOU and a house
rollup that each have prior art).** Counts: CRITICAL 0, HIGH 7, MEDIUM 9, LOW 4.

---

## 1. Institutional context, re-run

| Plan verdict | Re-run result | Evidence |
|---|---|---|
| `decision_summary` NEW | **Confirmed NEW.** No `decision_summary` / `zone_decision` / one-line zone reason anywhere in `sensor.py` or `domain_coordinators/hvac*.py`. Closest: `house_status.hvac()` composes per-zone text (temp, set range, "thermostat reports <preset>", running/idle) for NM replies, `house_status.py:260-291`; it carries no WHY. | grep 12-05 |
| `schedule_today` NEW | **NEW as an attribute, but partial prior art missed.** `TOURateEngine.get_today_high_rate_transitions` (`energy_tou.py:778-798`) already lists today's high-rate windows "for at-a-glance display". The rates are `self._rates` (`energy_tou.py:66`), which can be a loaded tariff file (`rate_source`, `tou_file_status`, `energy_tou.py:76-454`), not `PEC_TOU_RATES`. | see H7 |
| devices-offline rollup NEW ("no house rollup found, GAP-3") | **Wrong: the rollup logic exists.** `house_status.health()` (`house_status.py:392-453`) walks every room entry, resolves `sensor.<room>_unavailable_entities` by registry unique_id `{entry_id}_unavailable_entities`, and reports per-room counts with `actuator_count`. It has no entity (NM reply consumer only, `notification_manager.py:4966-4975`). REUSE it; do not write a second walk. | see H6 |
| Vacation control (implied REUSE of a switch) | **No Vacation switch exists.** Vacation is a house state (`HouseState.VACATION`, `house_state.py:67`), set through `select.ura_presence_coordinator_house_state_override` option `vacation` (`const.py:4483-4486`); HVAC maps it to the `vacation` preset on every zone (`hvac_const.py:1359-1369`). | see H2 |
| Per-zone preset control (implied by "presets Home/Away/Sleep/Wake") | **No URA per-HVAC-zone preset control exists.** `select.py` has only house-state override, zone PRESENCE mode (`ZonePresenceModeSelect`, house zones, options auto/away/occupied/sleep, `select.py:359`), and unrelated selects. | see H1 |
| Crossings (People "last 3 door crossings") | **REUSE exists, plan does not name it:** `PersonsEnteredTodaySensor` / `PersonsExitedTodaySensor` publish `entries` (last 20), `sensor.py:5029-5165`, `:5172-5313`. | M2 |
| Camera "not trusted" match | **REUSE exists, plan does not name it:** phone-left-behind sensors publish `last_camera_sighting_at` / `last_sighting_camera` / `_room` / `_census_veto` (display only; PRESENCE state of play §3). | M2 |
| Spent today / saved | `sensor.ura_energy_cost_today` (`sensor.py:11894-11919`), `sensor.ura_arbitrage_savings_today` (`:12233`), HVAC `sensor.ura_hvac_ac_ramp_savings_today` (`:14992`). **No "cost today without URA" entity**; only monthly `predicted_bill_without_arbitrage` / `_without_solar_battery` (`sensor.py:12176`, `:12213`). | H5 |

The plan's Institutional context table also omits four rows it needs: the weather hourly/daily source, the
zone-preset control path, the Vacation control path, and the per-room agreement-icon sources.

---

## 2. Coverage: genF FINAL boards vs D0-D6

Boards (genF `F` list, lines 315-320): Home, Home·why, Home·car, Quick actions, Rooms, Rooms·quick sheet, Room page,
Climate, Security, People (owner), People (wall, Guest), House health, Camera live, Devices offline, How it moves,
Energy, All 47 rooms, All cameras.

| Element | Deliverable | Source named? | Problem |
|---|---|---|---|
| Home hero narrative, mode pill, 5 actions | D3.1 | partly ("house state + battery strategy") | narrative is JS re-derivation of URA logic (M6) |
| Home Next-up chips + "why" sheet (charge to 60% at 2:30, peak buffer, window opens, peak 5-9 8.6¢) | D3.1 | yes (`charge_window_opens_at`, `next_decision_boundary` exist, `sensor.py`) | "why" sheet line "the battery covers the peak instead of the grid" is prose: template or attribute? unspecified |
| Car sheet: tyres ×4 psi, oil life, "service was due 20 Oct", "0 of 7 warnings", doors/trunk/fuel lid, Refresh / Flash lights / Warm cabin | D3.1 sheets | **no** | none of these Mazda entities/services is named; Warm cabin may not exist (H5) |
| Quick actions (4 groups, "Front · Locked 2:37") | D3.2 | no (generic) | fine via D0 map |
| Rooms 16 cards: occupancy, motion/radar/camera icons, agreement text, offline count, chips, egress chip, temp/humidity bars, "next ~2 PM" | D3.3 | partly | budget (H3); icon classification (M7); which `next` source per room |
| Rooms filters incl. "Needs attention · 6" | D3.3 | **no** | count definition unnamed |
| Room page / quick sheet ("empties in 4:58", "in use 26% of the week", lights, fan speed, URA switches) | D3.3 | partly | `get_occupancy_percentage` exists but window ≠ "of the week"; "empties in" = `Occupancy Timeout Remaining` (stepped 30 s) |
| All 47 rooms by zone | D3.3 | genF reads static `rooms47.txt` / `rooms47_live.txt` | generator must derive from registry, never these files (M3) |
| Climate zones: preset pills, range slider, "idle", why line | D3.4 | **control path missing** | H1 |
| Vacation · all zones | D3.4 | **no entity** | H2 |
| 10 behaviours with switch + live stat | D3.4 | **no** (stats: "8 fast entries · 5 quick returns", "40% likely · off-season", "1.5 kWh avoided this cycle", "2 manual changes today") | H5 |
| Saved by climate ($ cycle / $ "lifetime") | D3.4 | implicit | the "lifetime" sensor is a trailing 30-day sum, renamed "(30 days)" (HVAC state of play, 2026-10-26 entry) — label is wrong (H5) |
| Watch tile (manual changes, HVAC anomaly) | D3.4 | yes (anomaly sensor; override counts exist) | — |
| Energy posture: now/next, spent, "$5.01 without URA", saved, cycle, bill forecast | D3.5 | partly | "without URA" (H5) |
| Energy flow, 2 statistics-graphs, strategy, inclement, EV, microgrid (8 units, SPAN, Envoy, Emporia, Generac, UPSs), savings, controls | D3.5 | mostly generic | fine via D0 map |
| Security hero, openings, doors today, garage remotes, 8 stills, All cameras, live view | D3.6 | partly | live-view "closes after 2 minutes on wall panels" and "Talk" button have no deliverable (M8) |
| People census strip (in house, residents of 4, guests, outside, mode + since, Guest left) | D3.7 | partly | "Outside" source unnamed (exterior unidentified persons sensor exists); fine |
| Person cards (place, distance, signal, phone with them, last room, camera tag) | D3.7 | partly | F4 not declared (M2) |
| How URA knows (Phones x of 4, Bluetooth 57 of 62, Cameras 19 of 19, Headcount confidence, last 3 crossings) | D3.7 | **no** | "57 of 62" proxies and "19 of 19" cameras unnamed (H5) |
| People kiosk variant: "Resident N", "Away", **"Rooms in use" tile replacing How URA knows** | D3.7 | partly | the replacement tile is not in the plan (M8) |
| House health: 9 rows, owner switches, CPU/temperature row | D3.8 | partly | panel CPU/temperature rows rely on Kiosk Satellite sensors; fine |
| Devices offline page ("9 devices in 9 rooms", "4 readings offline") | D3.8 + D1.3 | D1.3 | device vs entity grouping undefined (H6) |
| How it moves: Home swipe track, tap vs hold, Away hold-to-confirm + hidden on guest-facing panels | D3 (implicit) | — | hold-to-confirm and guest-panel Away hiding dropped (H2, G-finding) |

Hard-coded values in genF are mock data by construction; the plan must forbid carrying any of them. The ones a builder
is most likely to copy as literals: the 4×4 room grid of 16 named rooms (which 16? ordering rule unspecified), "47",
"16 cameras" / the CAMS name lists (genF lines 265-266), "8 units", "10 behaviours | 9 on", "of 4" residents, the
range-bar bands 68-78 °F / 30-60 % (genF `room_cardF`, line 147) and the 60-90 / 20-80 scales, the climate slider
scale 60-85. The bands are behavioural display thresholds: they need knob rows (M5).

---

## 3. Findings

### HIGH

**H1. Zone preset pills and range slider have no control path, and the obvious one fights URA.**
The FINAL Climate board renders Home/Away/Sleep/Wake pills and draggable heat/cool handles per zone (genF 199-209);
D3.4 says "3 zones with presets ... plus range". URA has no per-HVAC-zone preset control. A builder will bind the
pills to `climate.set_preset_mode` and the handles to `climate.set_temperature` on the thermostat. Per HVAC state of
play §9e, S1 takes the zone back to its house-state target on the next tick (5 min, or a fast run) unless a §9e gate
holds; a raw setpoint write lands as a Carrier `manual` hold that the arrester books as a human override and
reverts/compromises (§7). So a tap either silently reverts within minutes or starts an arrester episode. Fix in the
plan: pick ONE of (a) pills are display-only (the current preset, from the adapter-read preset on the zone status
sensor), (b) operator rules on a sanctioned per-zone control, which is a new URA feature and out of this plan's
"no behaviour change" scope. Recommend (a) for v9 and card (b). The range handles likewise display-only.

**H2. "Vacation · all zones" is a house-state change, not a climate switch; and two FINAL-board guards are dropped.**
No Vacation switch exists (section 1). The real control is the house-state override select set to `vacation`, which
also engages the SC garage-remote lockouts (PRESENCE state of play §1 table, `SIGNAL_HOUSE_STATE_CHANGED` row: SLEEP /
VACATION engage) and changes every house-state consumer, not only HVAC. Putting it as a bare toggle on the wall
Climate page invites a guest or child to lock out the garage remotes. The design record (§ "Vacation is
phone-only", `away_on_wall_panels` knob) and genF's own "How it moves" board ("Away is hold-to-confirm and hidden on
guest-facing panels", genF 295) both carry guards that the plan silently drops (no knob row, no deliverable, no
acceptance). This is a goal-fidelity miss (silent deferral) and a safety gap. Fix: Vacation and Away both
hold-to-confirm; Vacation owner/phone-only or confirm-gated on walls (operator ruling: genF shows it on the wall
Climate page, the design record said phone-only, so ask); restore the `away_on_wall_panels` knob; label it
"Vacation (whole house)".

**H3. The Rooms (and Home) view will blow the design record's own render budget; the plan has no per-view budget.**
Design record §7 rule 5: "≤12 button-cards per wall view ... ≤40 entities per view". Rooms FINAL = 16 button-card
tiles, each reading occupancy, 1-3 motion/radar/camera inputs, egress, temperature, humidity, the offline count,
blinds/pause/lock chips and a next-use time: roughly 8-12 entities each, ~130-190 entities, plus 6 filter buttons.
button-card re-renders a card on every tracked entity change, so this is exactly the CPU-gate risk. D0.3 measures
change rates but sets no cap, and I3 is only tested after the build (D4). A builder will build all 16 as specced and
discover the failure at D4. Fix: carry the budget into D2/D3 acceptance (generator asserts per-view card and entity
counts), name the fallback before build (e.g. one stack-in-card per row, agreement icons from the fused room
entities only: `binary_sensor.<room>_occupied` plus the fused `binary_sensor.<room>_camera_person_detected`, which
every room has), and make D0.3's "1 change per minute" a named knob (M5).

**H4. Guest-mode name hiding is specified with the wrong mechanism, and the kiosk rule is ambiguous.**
D0.2 lists "button-card's `user` template variable (for Guest-mode name hiding)". Guest mode is a HOUSE STATE
(`guest`), not a user; the user variable tells you which account is viewing, not whether guests are present. The
correct inputs are both: viewer is not the owner AND house state reads `guest` (from the presence house-state sensor,
not the override select, which reads `auto` most of the time). Also undefined: does a non-owner PHONE hide names in
Guest mode; does the owner's phone; is `show_names_on_wall` "off in Guest mode" meaning shown otherwise (genF kiosk
note says names hidden "in Guest mode" only, but its kiosk board also shows "Resident N" and "Away" for everyone).
Fix: a truth table (viewer class × house state → names / places / camera matches) in the plan, and the test asserts
each cell.

**H5. Several FINAL elements have no named source, and at least two have none at all (I1 as written will fail).**
- Weather "hourly" and "next days": since HA 2024.x forecasts are not state attributes; the feasibility audit (D6
  row) says the curve needs a trigger template sensor calling `weather.get_forecasts`. That is a NEW HA entity,
  which I1 ("existed in the registry before this build, or D1") forbids. Either use the native
  `weather-forecast` card (no new entity) or list the template sensor as an operator-approved exception.
- "Spent today ... $5.01 without URA": no today counterfactual exists. If it is `cost_today + savings_today`,
  say so, name both savings components (arbitrage, AC ramp, others?) and accept that it is a sum, not a model.
- "Saved by climate ... lifetime": the source is a trailing 30-day sum (HVAC state of play, 2026-10-26 entry,
  "renamed (30 days)"). Fix the label.
- How URA knows: "Bluetooth 57 of 62 up" (Bermuda active / total proxy counts exist, registry unique_ids
  `BERMUDA_GLOBAL_ACTIVE_PROXY_COUNT` / `BERMUDA_GLOBAL_PROXY_COUNT` per PRESENCE §3) and "Cameras 19 of 19 up"
  (no named source) and "Headcount low confidence" (census confidence?) are unnamed.
- Behaviour live stats (fast entries / quick returns, pre-cool "40% likely", AC nudge "0 today · 0 resets",
  "2 manual changes today"): unnamed; each needs a verified attribute or the stat is cut.
- Car sheet (tyres, oil, service date, warnings, Warm cabin, Flash lights): unnamed.
D0's entity_map would catch these, but the plan presents itself as complete and lists only three NEW items, so a
builder will meet them mid-build with no rule. Fix: add these rows to the institutional table now, each with
REUSE file/entity or "cut".

**H6. D1.3 rollup ignores `house_status.health()` and leaves "device" undefined.**
The plan's NEW verdict ("no house rollup found") is wrong (section 1). Building a second walk over
`*_unavailable_entities` creates two derivations of one value (producer/consumer asymmetry risk). Also the per-room
sensor counts ENTITIES, while genF says "9 devices in 9 rooms" and "4 readings offline" per device, i.e. grouped by
registry device. Grouping is a new derivation the plan does not specify (device_id of each unavailable entity;
entities with no device?). Fix: extract one pure helper from `house_status.health()` and have both the NM reply and
the new sensor call it; state the state value (entities or devices) and the de-dup rule; the test
`test_devices_offline_rollup_*` must pin parity with `house_status.health()`.

**H7. `schedule_today` names the wrong source and misses the implicit off-peak.**
Plan: "rates live in `PEC_TOU_RATES`". The sensor's rates come from `TOURateEngine._rates`, which may be a loaded
tariff file. And `get_current_period` returns `off_peak` when no period matches (`energy_tou.py:468-479`), so a
loaded table need not list off-peak hours; emitting the `hours` tuples verbatim drops gaps. A builder reading the
plan will import `PEC_TOU_RATES`. Fix: build it by walking the 24 hours through `energy.tou_engine` (extend
`get_today_high_rate_transitions` or add a sibling next to it), merge runs, rate = `import_rate` (state which: base
or effective), and test summer, winter AND shoulder (shoulder's top is `mid_peak`), plus a file-loaded tariff and the
boundary minute. Mark it unrecorded (static per day).

### MEDIUM

**M1. `decision_summary` inputs do not live where the plan implies, and the preset read is a trap.**
`retreat_reason` is on `HVACZonePresetSensor` (`sensor.py:14297-14316`); `zones_pre_arrival`,
`zones_energy_precool`, `zones_runtime_limited` are house-level on `HVACZoneIntelligenceSensor`
(`sensor.py:15176-15190`). The composer must read the coordinator objects, never other sensors' attributes. The
preset must be the adapter read (`preset_of_for`, HVAC state of play §4.4), not the raw `preset_mode`, which lags and
can read `manual` on Carrier (§5, §9.1); the summary needs an explicit `manual` / unreadable case, a live-borrow case
(pre-arrival, banking, nudge; genF itself shows "a pre-arrival borrow returned"), the egress pause, and the
pending-arm hold. Use absolute times only ("since 10:40"), never relative ones, so it does not churn the recorder.

**M2. Identity model (F1-F5) declared wrong.** The plan says "People is display-class, F1 + F2 only". The FINAL People
board also consumes F3 (last 3 door crossings, `PersonsEnteredToday`/`ExitedToday` `entries`) and F4 (camera tag
"not trusted", phone-left-behind `last_camera_sighting_*`). All display class (consumer floor 0 per manual §5.5(b)),
so this is fine, but the plan must state it, and name those REUSE sources.

**M3. Generator inputs.** genF's All-rooms board reads `rooms47.txt` and `rooms47_live.txt`; nothing in the plan
forbids the builder from reusing them. Require: room list, zone grouping and order from config entries + registry
only; the 16 Rooms-page cards chosen by a named rule (zone order? in-use first?), not by genF's literal list.

**M4. Storage mode decision is not reconciled with the design record and has no overwrite guard.** The design record
defaulted to YAML mode (`ARCHIVE_...` line 468); the plan picks storage mode without saying it overrides that.
Storage dashboards are editable in the HA UI; the next generator run silently discards any UI edit. Fix: record the
choice, have the generator store a hash of what it last saved and refuse to overwrite if the live config differs
(print the diff), and name the credential the generator uses for `lovelace/config/save` (admin long-lived token,
where stored, not committed).

**M5. Numbers without knobs.** D0.3 "1 change per minute"; range-bar bands 68-78 °F and 30-60 %; bar scales; the
camera live-view 2-minute auto-close; the stills refresh "every minute"; `stale_after_min` is listed but the other
thresholds are not. Each needs a knob row with a rung (dashboard variable is fine) and one line of why. The
temperature band in particular should come from existing comfort settings if URA has them, not a literal.

**M6. Narrative text re-derives URA decisions in the frontend.** Home hero and the Energy posture paragraph ("Solar
is carrying the house ... at 2:30 PM URA tops it up from the grid to 60%") would be composed in button-card JS from
several entities. That is a second derivation of battery-strategy reasoning that can contradict URA. Prefer an
existing URA prose attribute (`optimization_summary`, the battery strategy reason) verbatim; else keep the sentence
template to direct attribute substitution with no branching logic, and list which attribute fills each slot.

**M7. Agreement icons must classify by capability.** "motion · radar · camera" per room: per SENSOR_FLEET_CLASSES
rule 3 the radar/motion split is by capability (`sensor_capability`), not by CONF list name or entity name (ZV units
are motion-class though named `…_presence`; the MS600 `…_presence_motion` bits are radar-derived though filed in
`motion_sensors`). I4 covers registry resolution but not classification. Fix: the generator classifies each input
with `sensor_capability` semantics (or reads URA's own room attributes that already expose them), and the plan says
so.

**M8. Elements without a deliverable.** Camera live view auto-close after 2 min on walls and the "Talk" button; the
kiosk People board's "Rooms in use" tile (it replaces How URA knows); Home tap-vs-hold behaviour (tap = sheet, hold =
page) for wall panels; the "Needs attention · N" filter count definition. Add them to D3 or list them as explicit
cuts.

**M9. Privacy invariant overclaims (I2).** View `visible` and card `visibility` are display filters: the dashboard
JSON goes to every user who opens it, and every HA user can read `person.*` and proximity entity states over the
websocket or a more-info dialog. "No off-property place ... renders for any HA user except the owner" is true for
rendering only. Fix: reword I2 to "is rendered", add the falsifier "tap any People/Home tile as Wall Kiosk and get
no more-info on a `person.*` or proximity entity" (tap actions `none` on kiosks), and state that HA offers no
per-user entity permission, so this is a display rule, not access control. Also note: HA docs say a view hidden with
`visible` is still reachable by URL; verify in D0.2 and add a URL check to the I2 test.

### LOW

**L1. Sequencing.** D2's "no template reads an entity not in `entity_map.json`" assertion will fail until D1 has
deployed and D0 is re-run, so D3 must wait for the D1 release, not just the D1 build. Say so.

**L2. Acceptance discrimination.** "Matches its FINAL board, no clipped text" is a visual judgment: add a screenshot
diff or a named reviewer checklist. "20/20 sampled values traceable" passes a hard-coded literal that happens to
equal the live state: add a flip test (change one source entity's state on a test instance, or wait for one live
change, and see the tile move). I3 (70 % for 10 min) and D4 (late mean ≤ 45 %) are two different gates; say which
blocks fleet rollout.

**L3. Recorder churn.** Mark `decision_summary` and `schedule_today` as unrecorded attributes (precedent: the
house-state sensor's `_unrecorded_attributes`), or show they change only on real edges.

**L4. "Next up" room chip.** "room `next_occupancy_time`" does not say which room (soonest across all? across rooms
in use?). Name the rule.

---

## 4. Invariants: falsifiable?

| Inv | Falsifiable as written? | Concrete check to add |
|---|---|---|
| I1 no new data | Mostly. Needs the pre-build registry snapshot committed BEFORE D1 deploys (else D1's own sensor muddies it) and the weather/forecast exception decided (H5). | `entity_map.json` diffed against `entity_registry` snapshot taken at D0; generator assertion; flip test (L2) |
| I2 privacy | Only for rendering (M9). | Wall Kiosk login: People, Home, Security, URL-typed owner view, tile taps → no place/distance/map/interior camera, no more-info on `person.*` |
| I3 panels calm | Yes, by the gate harness. Two thresholds (L2). | D4 harness per view per panel |
| I4 no name guessing | Yes. Add: classification by capability (M7). | generator test: an entity renamed in a fixture registry still resolves; a name-only match fails the build |

## 5. Goal fidelity (framing G)

Delivered as asked: census shown; "How URA knows" rename; text scale bump (D2 sizes match genF lines 11-15); egress
state on room cards; Quick actions loses its row; last 3 crossings; X5 as a peer; spent today shown; owner-only
places.
Risk reductions that change WHAT is delivered: none deliberate, but H1 forces one (zone pills display-only) and that
needs the operator's word, since "presets plus range" reads as a control.
Silently deferred or dropped: Away hold-to-confirm and guest-panel hiding (H2); live-view auto-close, Talk, kiosk
"Rooms in use" tile (M8); the design record's per-view render budget (H3); weather forecast curve has no legal
source under "No new data sources. Zero." (H5).

## 6. Build-prediction summary (what the builder will get wrong)

1. Bind zone pills/sliders to the thermostat and fight S1/the arrester (H1).
2. Make Vacation a plain toggle and lock the garage remotes from a wall panel (H2).
3. Build 16 full room cards, fail the CPU gate at D4 (H3).
4. Hide names with the `user` variable and miss the house-state condition (H4).
5. Import `PEC_TOU_RATES` (H7); write a second unavailable-entities walk (H6); read `preset_mode` raw (M1).
6. Copy genF literals: room list, camera names, bands, counts (M3, section 2).
7. Overwrite a UI edit on the next generator run (M4).

## 7. Summary table

| Severity | Found | IDs |
|---|---|---|
| CRITICAL | 0 | — |
| HIGH | 7 | H1-H7 |
| MEDIUM | 9 | M1-M9 |
| LOW | 4 | L1-L4 |

Bug classes touched: #53 one-missed-site (H6 two derivations), stale/wrong data source #7 (H7, M1), producer/consumer
asymmetry (H6), registry-not-names (M7), silent deferral (H2, M8).

## Dispositions (orchestrator, 2026-12-05)

All 20 findings folded into the revised plan:
- H1 → P1 (display + tap to the thermostat; HVAC-ZONE-PRESET-CONTROL-1 carded).
- H2 → P2 (Vacation whole-house, hold-to-confirm, owner-only; Away guard + `away_hidden_panels`).
- H3 → measured per-view budget (≤16 cards / ≤220 tracked entities, from the 12-05 gate), a generator assertion, and
  a named fallback.
- H4 → truth table.
- H5 → source rows; P4 native `weather-forecast`; "30 days" label; "+ saved" definition; unresolvable stats are cut,
  not invented.
- H6 → reuse `house_status.health()` via an extracted helper; state = entities, devices as an attribute.
- H7 → `tou_engine` full-day walk, implicit off-peak, shoulder + tariff-file tests, unrecorded.
- M1 → composer reads coordinator objects, adapter preset, case list, absolute times.
- M2 → F1-F4 section.
- M3 → generator inputs + 16-card rule.
- M4 → P3 + hash guard + env token.
- M5 → knob table.
- M6 → verbatim URA text, slot substitution only.
- M7 → I4 capability via fused room entities.
- M8 → live-view knob, Talk cut, kiosk "Rooms in use", tap/hold, Needs-attention definition.
- M9 → I2 reworded as a display rule, plus tap/URL checks.
- L1 → sequencing.
- L2 → screenshot checklist, flip test, which gate blocks.
- L3 → unrecorded attributes.
- L4 → room chip rule.
