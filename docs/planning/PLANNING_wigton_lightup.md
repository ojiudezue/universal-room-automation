# Wigton light-up: URA on at conservative settings + a Wigton v9 dashboard

Card: WIGTON-URA-REENABLE-1 (un-parked 2026-12-19). Runbook: `RUNBOOK_wigton_ura_reenable.md` (gates G1-G11).
Live audit this plan rests on: `AUDIT_wigton_lightup_2026_12_19.md` (read-only, 12-19 12:35 CST).

Operator 2026-12-19: "Wigton has irks now. So I'm preparing to light it up with Ura. Do an audit of what needs doing.
Plan a urav9 style dashboard custom to that house as the new default. Look at the sensor fleet tuning needed ... We'll
start on conservative setting ie turn things off (vs auto on), climate control, presence, security and health. We can
create a set of questions for the home operator on what they want to enable as well."

Nothing in this plan has been applied. Every step that changes Wigton is marked **[change]** and needs the operator's go.

## Institutional context verified

- Runbook + audits read in full: `RUNBOOK_wigton_ura_reenable.md`, `AUDIT_wigton_sensor_fleet_2026_11_28.md`,
  `AUDIT_wigton_g5_baseline_week_2026_12_07.md`, `AUDIT_wigton_lightup_2026_12_19.md` (new, ura-prober).
- Cards: WIGTON-URA-REENABLE-1, WIGTON-G5-BASELINE-WEEK-1, WIGTON-DASHBOARD-V8-REFRESH-1, WIGTON-HA-UNRESPONSIVE-1 (done
  10-20, no stall recurrence), WIGTON-STUCK-ZX-NO-PAGE-1 (revival trigger now firing), ROOM-SWITCH-LOOKUP-BY-NAME-1 and
  ROOM-CREATE-AREA-PREFILL-DETRITUS-1 (both shipped).
- Config surface (ura-prober code read, develop v5.108.62), all REUSED, nothing new proposed for URA itself:
  entry/exit light actions `CONF_ENTRY_LIGHT_ACTION` default `none` / `CONF_EXIT_LIGHT_ACTION` default `turn_off`
  (const.py:1252-1253); `manual_devices` / `manual_switches` (off-only) vs `auto_*` (on at entry) (const.py:1144-1147,
  automation.py:1728-1740); night lights turn on at entry when dark (automation.py:1805-1835); HVAC coordinator default off
  (const.py:4215), observation switch (hvac.py:726) does NOT gate the arrester / AC nudge / AC reset; NM default off
  (const.py:4216) and is the only alert path (manager.py:1081); P22 stuck-sensor exclusion 4 h + MEDIUM page
  (const.py:6649, 6757); Security actuations default off (away lock, garage lockout; const.py:4286, 4327).
- v9 generator read (ura-prober): rooms are registry-driven (`resolve.py:34-48`); house/energy/security/people/climate
  views are Madrone-hard-coded (`views.py`, `pages.py`, `rooms.py:13 ZONE_ORDER`, `generate.py:30-41`).
- Memory: project-wigton-not-fully-configured, feedback-no-restart-during-sleep, registry-not-name-guessing,
  sensor fleet classes (ZG-204ZX = presence radar).

**Correction to older Wigton notes:** Wigton is NOT camera-less. It has 9 UniFi Protect cameras (person/vehicle
detection, doorbell events), no Frigate, no indoor cameras. It has no locks, no door/window contacts, no smoke/CO/leak
sensors, no siren.

## 1. Audit: what needs doing (gate status 12-19)

| # | Item | Status | Owner | Action |
|---|---|---|---|---|
| G1 | Local stall vector | PASS (by record) | - | WIGTON-HA-UNRESPONSIVE-1 closed 10-20: 176k probes, max 1.1 s, cause was the Wigton UDM IPS. Remove the old watcher/Profiler debug if still present. |
| G2 | URA version | **PASS** | - | v5.108.62 installed = latest. |
| G3 | Room configs clean | **PASS** | me | 147 ids, none config/diagnostic. Tidy: two URA-own sensors in the `House` pseudo-room. |
| G4 | Radar tuning | **DONE 12-19** (operator "Do these for sure") | me | Anti-interference ON on Living Room, Chinenye, Grandma, Kelechi (registry-resolved). Master Bath 3 → 2.5 m, motion 5 → 4; its lights stay manual until it stops flapping. Grandma: retune only if still > 4 re-triggers/day once the filter is on (re-check 12-21). Still to learn: what flipped them OFF on 12-16. |
| G5 | Flicker | **Gate replaced 12-19** (operator "Sure") | me | Fixed limits: fleet ≤ 3 re-triggers/sensor/day, no sensor above 10. Passes everywhere except Master Bath (24.7/day), which stays out of automation until fixed. |
| G11 | People enrolled | **DONE 12-19** | operator + me | Operator created `person.chienye`, `person.kelechi`, `person.grandmaj` (each with its IRK tracker) and cleaned `person.omonele`. URA Home entry `tracked_persons` now lists all four (options flow). |
| A1 | Notifications | **missing** | me **[change]** | NM is off; without it no alert (stuck radar, unavailable devices, camera person) reaches anyone. Enable NM + Companion app to Omonele's Android (+ operator). |
| A2 | Areas | gap | me **[change]** | 17 Shelly 2PM devices (34 channels) and 4 dimmers have no HA area. Several are already in room configs (e.g. Gym `shelly2pmg4_..._output_0/1`), so URA sees them; the area matters for the dashboard and for future room creation. Assign from the household's answers. |
| A3 | Health hygiene | open | me / household | 219 unavailable entities. **The car:** `jlr_incontrol` is configured and enabled (Omonele's account, 63 enabled + 20 disabled entities) but every entity is unavailable. HA Repairs shows `config_entry_reauth_jlr_incontrol` since 12-07 and `incontrol_retired` since 12-19 12:19, i.e. the integration reports that JLR's InControl service was retired. Keep the car on the plan: re-auth if that is still possible, else move to the replacement integration (to confirm with the household / operator). Also Music Assistant 57, Sonos 19, UniFi 19, Protect 18 (check). Overkiz needs re-auth (Master Bathroom + Chinenye blinds are in URA rooms). 3 blinds < 30% battery. |
| A4 | Dashboard cards | **DONE 12-19** | me | layout-card v2.4.7 + kiosk-mode v16.1.0 installed via Marketplace; both registered as module resources. |
| A5 | Stuck-radar no-page gap | open card | - | WIGTON-STUCK-ZX-NO-PAGE-1: the room-level P22 page (4 h) is the real backstop once NM is on; the house-level trip-wire becomes partly live with IRKs. Re-assess after Stage 3; no build needed to start. |
| A6 | Zoning | **DONE 12-19** (operator) | me | Kitchen → Entertainment Zone only; Gym → Back hallway (Zone Manager options flow, room zone fields twin-written). House has no zone (correct). Back hallway and Entertainment still share the downstairs Ecobee. |

## 2. Staging (runbook stages, adjusted for what the operator asked)

The operator asked for climate, presence, security and health at conservative settings, so HVAC and security
notifications come forward from "Stage 3 after enrollment" into this plan, in watch-first form.

**Stage 0 (prep, ~1 h, no URA running)** — G4 anti-interference ON; Master Bath radar inspected (see §3); IRK trackers
attached to persons (create Chinenye, Kelechi, Grandma Joe persons if the household wants them tracked); 5 stray
Madrone trackers removed from `person.omonele`; areas assigned; layout-card + kiosk-mode installed; Overkiz re-auth.
Night lights cleared and `auto_*` devices moved to `manual_*` in every room (the only two "turn on" paths at default
settings).

**Stage 1 (enable, all rooms OFF, 1 h)** — enable entries (Home → Zone Manager → Coordinator Manager → rooms), every
room's Automation and Room Rules switches OFF (both default ON, so set explicitly). Coordinators: Presence ON, Safety ON,
NM ON, Security ON with nothing configured, HVAC ON in observation (§4), Energy OFF. Gates G6-G8 as in the runbook
(no actuation, no stall). Never restart Wigton HA while its household sleeps.

**Stage 2 (lights, zone by zone, 2 h check each)** — Automation ON per zone, entry action `none`, exit `turn_off`:
Back hallway → Upstairs → Entertainment → Master Suite (bedrooms last). G9 (every URA off matches a real vacancy) and
G10 (no household complaint). This is "turn things off, never on".

**Stage 3 (presence-driven, after G11 holds for a day)** — house state (home/away/sleep) live; climate moves from
observation to the household's chosen level (§4); camera person alerts if wanted.

## 3. Sensor fleet tuning

Targets unchanged: motion ≤ 6, static ≤ 6, fading 120 s, distance ≤ 4 m (Master Bedroom, Living Room 5 m), anti-
interference ON. All numbers pass on 17/17; only anti-interference fails (4 units).

| Unit | Now (rt/day, 12-12..18) | Action |
|---|---|---|
| Kelechi, Chinenye, Grandma, Living Room | anti-int OFF | **[change]** ON. Living Room needs a fresh baseline (its baseline week was invalid). |
| Master Bath | 24.7/day, 8-35 transitions every hour since 12-13 14:00, 6.3 sub-5 s flaps/day | Physical: something moving in range (exhaust fan, curtain, mirror/glass reflection, HVAC vent). Ask the household (Q list). Until fixed: distance 3 → 2.5 m, motion 5 → 4. If still flapping, keep Master Bathroom Automation OFF in Stage 2 (a flapping radar only delays auto-off; it never turns anything on). |
| Grandma | 9.4/day, 3.3 flaps/day, anti-int OFF | Anti-int ON first; if still > 4/day after 3 days, motion 5 → 4, then distance 4 → 3.5. |
| Game room, Gym, Kitchen | 3.0-3.4/day | Leave; re-check after anti-int fix. |
| Scullery spare | 30/day, fading 26322 s | Bound to nothing. Leave unbound; reset fading to 120 if it is ever placed. |

**G5 gate proposal (operator PICK).** Replace "≤ 50% of baseline" with absolute lines that match what a working fleet
looks like: fleet median ≤ 3 re-triggers/unit/day, no bound unit > 10/day, sub-5 s flaps ≤ 20/day, longest on ≤ 12 h.
Today that passes except Master Bath (24.7), which is excluded from Stage 2 until fixed. Rationale: the baseline was
already tuned, and at off-only settings a re-trigger can only delay an auto-off, never light a room.

## 4. Conservative settings (per area)

| Area | Setting at light-up | Why / what it does |
|---|---|---|
| Room lights | Already set in every room (read 12-19): entry `none`, exit `turn_off`, no night lights, timeouts 2-30 min. Keep. Sleep protection off. | The lights lists are small (0-2 per room); most loads are Shelly relays in `auto_switches`, see next row. |
| Relays / plugs (`auto_switches`) | **[change] HYBRID (operator 12-19 'We may do a hybrid')**, per room from the household's answers: (A) auto on+off - relay lights move to the room `lights` list (accepts switches, config_flow.py:2527), entry action turn on, dark-only on; (B) off-only - `lights` with entry `none` or `manual_switches`; (C) never touched - removed from room lists. Nothing stays in `auto_switches`. Fan Mode `off`; humidity fans unset. | `auto_switches` turn ON at every entry with no darkness check (automation.py:1723-1729, 1760-1790), so it is the wrong home for lights even in auto-on rooms. Verify dark-only gating on switch entities at apply time. |
| Covers (13 rooms have blinds configured, 35 blinds) | Cover Automation switch OFF in every room (keep the cover lists for the dashboard) | URA does not move blinds until the household asks. |
| Climate | HVAC coordinator ON and **actuating** (operator 12-19: "We will not just watch we will actuate but we will find the customers preferences like HVAC temp range") | Collect each zone's comfortable range and setback limits from the household first (Q list), set them as the zone presets, then enable. Arrester/nudge/reset stay OFF until ranges are set. |
| Presence | ON, kill switches at defaults (away veto ON) | Computes home/away/sleep from IRK phones + Bermuda (58 Shelly BLE proxies) + room radars. Drives nothing at Stage 1-2 because every consumer is off. |
| Security | ON, no locks/entries configured (none exist), observation off, perimeter alerts only if the household wants them | 9 Protect cameras can send "person at the front door / back yard" alerts through NM. Off until answered. |
| Health / safety | Safety ON (not observation), NM ON with one channel, stuck-sensor defaults | Stuck radar → excluded after 4 h + page; dead light/switch listed in `unavailable_actuators`; no smoke/leak sensors exist to watch. |
| Energy, music following | Energy OFF; music following default (no-op without a playing source) | No energy hardware. |

## 5. Wigton v9 dashboard (the new default)

Corrected 12-19 after reading Wigton's URA config: the house facts the dashboard needs are already in URA settings,
so there is no per-house settings file. The generator reads them from the config entries it already loads:

| Dashboard need | Where it lives in URA (Wigton values) |
|---|---|
| Zones, order, rooms per zone | Zone Manager `zones` (Back hallway, Entertainment Zone, Master Suite, Upstairs Zone) |
| Climate zones | Zone Manager `zone_thermostat` per zone (3 Ecobees; two zones share the downstairs unit) |
| Weather, outside temp/humidity | Home entry `weather_entity`, `outside_temp_sensor`, `outside_humidity_sensor` (NWS) |
| People | Home entry `tracked_persons` (today only Omonele; add the others at Stage 0) |
| Zone speakers | Zone Manager `zone_player_entity` |
| Which coordinators exist | Coordinator Manager `*_coordinator_enabled` (energy off -> no energy page) |
| Car | registry: the `jlr_incontrol` device's entities (range, fuel/charge, location), not id patterns |
| Cameras | registry: `unifiprotect` camera entities |

Generator changes: replace `ZONE_ORDER`, the hard-coded persons, weather, `zone_1..3` climate and the energy/camera/car
id lists with reads of the above; show a page only when its source exists (energy off -> no Energy/Draws; car page from
whichever vehicle integration the registry has); make the URL path and the ws/ssh host the only per-house arguments
(`--house wigton`). Madrone's output must stay byte-identical. Tier 2 dashboard code, about a day with tests.

- **Views for Wigton:** Home, Rooms by zone, Climate (3 Ecobees), Car (once the JLR integration works again),
  Cameras (Protect), People, Health. No Energy/Draws.
- **Default:** the generator has no "set default" step; set the HA default dashboard on the household's devices after
  a visual review (Q list). No KS native panel at Wigton (`--only v9`).
- **Tests:** Wigton snapshot build with no Madrone ids; Madrone byte-identical before/after.
- **Dependency:** builds after Stage 1 (needs URA's entities).

### Acceptance criteria
- **Verify:** Madrone `generate.py` output byte-identical before/after the refactor.
- **Verify:** Wigton build exits 0 with no unresolved entities and no Madrone ids.
- **Live:** dashboard `ura-wigton-v9` renders every view at 1280x800 and on a phone; operator signs off visually.

## 6. What the household will notice (conservative settings)

- Lights left on in empty rooms go off by themselves, a few minutes after the room empties, all over the house; and if
  a light is switched back on in an empty room by something other than a person, it goes off again.
- Fans and plug-in loads put on the "manual" list switch off when the room empties.
- Nothing turns on by itself: no surprise lights at night, no blinds moving.
- A dashboard built for Wigton: every room by zone, who is home, the three thermostats, cameras, and a health page that
  shows dead devices and low batteries before someone trips over them.
- An alert when a radar sticks, a light/switch goes dead, or (if they want it) a person is at the door.
- Climate: once they give their temperature ranges, URA holds each zone inside them and backs off empty zones within those limits; nothing outside what they choose (e.g. setbacks when a zone or the
  house is empty).

What they will NOT get yet: automatic lights on entry, automatic climate changes, automatic blinds, per-person comfort.

## 7. Questions for the household

Published separately as a shareable doc (link on the card). Summary of topics: who lives there / who should be tracked
(and consent), whose phone gets alerts, which rooms may turn lights off automatically (and timeouts), Master Bath radar
surroundings, the Shelly relays' rooms and loads, which loads must never be switched off (freezers, network, aquarium),
climate goals per zone, camera alerts, quiet hours, dashboard default devices, guests.

## Not done / deferred
- Auto-on lighting, night lights, blinds, AI room rules, guest mode, per-person comfort: deferred until the household
  asks (Q list).
- WIGTON-STUCK-ZX-NO-PAGE-1 camera-less trip-wire: not built; P22 room page is the backstop; re-assess after Stage 3.
