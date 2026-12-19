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
| G4 | Radar tuning | **FAIL** (anti-interference OFF on 4) | me **[change]** | Kelechi, Chinenye, Grandma OFF since 12-16 (two within 40 s at 06:02, so likely a Z2M/firmware reset or a UI bulk action, not drift); Living Room since 12-01. Set ON via Z2M, then find what flips them (Z2M log from now on). |
| G5 | Flicker | **FAIL as written; gate is mis-specified** | operator PICK | Baseline (2.4/day) was measured AFTER tuning, so "halve it" asks for an improvement no step produces. Fleet is 1.86/day now (better than baseline). Proposal in §3. Real outliers: Master Bath (24.7/day, continuous since 12-13 14:00), Grandma (9.4/day). |
| G11 | People enrolled | **NOT MET** (half done) | me **[change]** + household | 4 IRK trackers exist (Omonele, Chienye, Grandma Joe, Kelechi; created 12-19). Only `person.omonele` exists and its IRK tracker is not attached; it carries 5 Madrone-owner mobile_app trackers reading `unknown`. |
| A1 | Notifications | **missing** | me **[change]** | NM is off; without it no alert (stuck radar, unavailable devices, camera person) reaches anyone. Enable NM + Companion app to Omonele's Android (+ operator). |
| A2 | Areas | gap | me **[change]** | 17 Shelly 2PM devices (34 channels) and 4 dimmers have no area; rooms and the dashboard cannot see them. Assign from the household's answers (Q list). |
| A3 | Health hygiene | open | me / household | 219 unavailable entities: JLR integration retired (64, remove), Music Assistant 57, Sonos 19, UniFi 19, Protect 18 (check). Overkiz needs re-auth (Master Bathroom + Chinenye blinds are in URA rooms). 3 blinds < 30% battery. |
| A4 | Dashboard cards | missing | me **[change]** | layout-card + kiosk-mode not installed (v9 needs both). |
| A5 | Stuck-radar no-page gap | open card | - | WIGTON-STUCK-ZX-NO-PAGE-1: the room-level P22 page (4 h) is the real backstop once NM is on; the house-level trip-wire becomes partly live with IRKs. Re-assess after Stage 3; no build needed to start. |
| A6 | Zoning | open | household | Gym and House have no zone; Formal Dining sits in Master Suite. Confirm (Q list). |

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
| Room lights | entry `none`, exit `turn_off`, night lights empty, sleep protection off | Nothing turns on by itself. Lights left on go off after the room is empty (occupancy timeout, 5 min default; confirm for radar rooms at Stage 2). |
| Fans / plugs / relays | `manual_devices` / `manual_switches` only; Fan Mode `off`; humidity fans unset | Off when the room empties; never on. |
| Covers (35 blinds) | no cover config in rooms; Cover Automation switch OFF | URA does not move blinds at all until asked. |
| Climate | HVAC coordinator ON, observation ON, **and** Override Arrester, AC Nudge, AC Reset OFF | Observation alone is not read-only (arrester/nudge/reset are not gated by it). One week of logged decisions per Ecobee zone with zero writes; then the household picks a level (Q list). |
| Presence | ON, kill switches at defaults (away veto ON) | Computes home/away/sleep from IRK phones + Bermuda (58 Shelly BLE proxies) + room radars. Drives nothing at Stage 1-2 because every consumer is off. |
| Security | ON, no locks/entries configured (none exist), observation off, perimeter alerts only if the household wants them | 9 Protect cameras can send "person at the front door / back yard" alerts through NM. Off until answered. |
| Health / safety | Safety ON (not observation), NM ON with one channel, stuck-sensor defaults | Stuck radar → excluded after 4 h + page; dead light/switch listed in `unavailable_actuators`; no smoke/leak sensors exist to watch. |
| Energy, music following | Energy OFF; music following default (no-op without a playing source) | No energy hardware. |

## 5. Wigton v9 dashboard (the new default)

Finding: the v9 generator builds rooms from the registry, but the house-level views are Madrone-hard-coded (energy,
cameras, cars, Kwikset locks, persons, weather, 3 HVAC zones, `/ura-v9/` paths, ssh host `ha`). A Wigton build is a
generator refactor, ~3-4 days, Tier 2 (dashboard code, no URA integration change).

- **Per-house config** `scripts/ura_v9/houses/wigton.yaml` (and `madrone.yaml` with today's values, so Madrone output is
  byte-identical): ws URL + token env, ssh host, url_path `ura-wigton-v9`, title, zone order (Back hallway, Upstairs,
  Entertainment, Master Suite), weather `the NWS weather entity (registry lookup)`, feature flags
  `energy/vehicles/garages/locks: false`, `cameras: protect`.
- **Views for Wigton:** Home (who's home from `person.*`, house state, weather, rooms needing attention), Rooms (by
  zone, room popups with lights/fans/blinds), Climate (3 Ecobee zones derived from the zone manager, not `zone_1..3`),
  Security-lite (Protect cameras + doorbell events, no locks), People, Health (unavailable devices, batteries, stuck
  radars, URA automation health). Dropped: Energy, Draws, Cars, Actions (until Wigton has its own scripts).
- **Registry, not names:** persons from `person.*`, cameras/covers/locks by platform + device_class, never by id
  pattern. Removes the remaining string guesses (`pages.py:576, 622`).
- **Default:** HA has a per-user/browser default dashboard setting; the generator has no "set default" step. Decide
  with the household which devices default to it (Q list) and set it after a visual review. No KS native panel at
  Wigton (`--only v9`).
- **Tests:** synthetic Wigton snapshot build asserting no `envoy|span|phalanx|camera.<madrone>` strings, feature-flag
  tests, Madrone output byte-identical before/after the refactor.
- **Dependency:** the generator needs URA's entities, so it can only build after Stage 1. Order: refactor + tests now →
  Stage 1 → build Wigton → visual review → household sees it.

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
- Climate: no change in week one (watch only); after that, only what they choose (e.g. setbacks when a zone or the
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
