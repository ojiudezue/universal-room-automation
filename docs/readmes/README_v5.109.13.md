# URA v5.109.13: one outdoor-person alert per visit, and the routing form now routes

Cards PERIMETER-ALERT-STORM-AWAY-1 (primary) and NM-ROUTING-FORM-UNREAD-1 (folded in). Plan:
`docs/planning/PLANNING_perimeter_alert_storm_and_routing.md`. Tier 2 under the 3-framing protocol plus framing G.

Operator decision 2026-12-22, verbatim: *"One visit becomes one alert, and outdoor-person alerts go only to push and
WhatsApp."*

## Why
Over the 7 days to 2026-12-22 Madrone sent 267 outdoor-person alerts at HIGH or above, plus 194 five-minute re-pages
(`[audit]` repeat rows) to all four phone channels. One visitor on 2026-12-21 produced 73 alerts over 92 minutes across
13 cameras. Three causes:
1. The only rate limit was per camera (300 s), so a person walking past several cameras paged on each one, and paged
   again on the same camera every 5 minutes.
2. The two NVR legs of one camera (Protect `_person_detected` and Frigate `_person_occupancy_2`) could both dispatch:
   the per-camera in-flight key was added only after the snapshot and LLM awaits (29 same-camera pairs < 10 s apart).
3. Every outdoor-person CRITICAL started the NM repeat ladder (every 5 min for an hour, then 30 min) until acked.

Separately, the Coordinator Manager "Notifications routing" form saved per-person overrides where the router never
looked, so no routing change could be made from the UI.

## What
- **One alert per visit (D1, `perimeter_alert.py`).** A house-wide visit opens on the first outdoor-person alert at
  HIGH or above. Later sightings on any camera at the same or a lower severity are folded (no alert, a gate row
  `gate: visit, suppressed: true`) until 15 minutes pass with no sighting or the visit is an hour old. A strictly higher
  severity (for example the house goes from home to away mid-visit) breaks through as "Person Escalated". A sighting
  that arrives while the opening alert is still being sent is held; if that send fails, the newest held sighting is
  sent instead, so a failure can never silence a visit. Folded sightings spend no LLM call and stamp no cooldown.
- **Race closed (D2).** The camera's in-flight key is reserved in the same step as the check, before any await, and
  released on every exit by its owner.
- **No repeat chain for outdoor-person alerts (D3, `notification_manager.py`).** The first alert still goes out at full
  CRITICAL (Pushover siren and companion critical sound unchanged) and still takes the ack slot; it then ends in the
  same state an ack reaches, with one outcome row `route_reason = repeat_skipped_one_per_visit`. A chain restored from
  before the upgrade is capped on its next tick. Intruder, smoke and every other life-safety alert keep their repeats;
  an active life-safety slot is never displaced.
- **Router reads the routing form (D4).** Per-person routing matrix, hazard overrides and DND-bypass severities saved by
  the form are now read by the router, the DND check, the audit label and the legacy materialization. Nothing saved =
  routing byte-identical to before.
- **Storm trip-wire (D6).** More than 6 outdoor-person alerts at HIGH or above in one hour sends one MEDIUM
  notification ("perimeter alert storm"), at most once per 24 hours.
- Diagnostics: `visits_opened`, `sightings_folded`, `visit_breakthroughs`, `visit_pending_transfers`, `visit_open`,
  `storm_tripwire_last` on the exterior open-tracks diagnostic sensor.

## Knobs (all rung 1, module constants in `const.py`; reviewed code change to turn)
| Name | Default | Kill switch |
|---|---|---|
| `PERIMETER_VISIT_GAP_S` | 900 | `0` = no visit gate and outdoor-person repeats restored (pre-cycle behaviour) |
| `PERIMETER_VISIT_MAX_S` | 3600 | `0` = no age cap |
| `PERIMETER_VISIT_MIN_SEVERITY` | `"HIGH"` | `"CRITICAL"` scopes visits to away/night |
| `PERIMETER_VISIT_STORM_ALARM` | 6 | `0` = off |
| `PERIMETER_VISIT_STORM_WINDOW_S` / `_RENOTIFY_S` | 3600 / 86400 | n/a |

## Operator actions
1. **Routing setting (D5, after install).** Settings → Universal Room Automation → Coordinator Manager → Configure →
   Notifications routing. In "Hazard overrides" save, for `person.oji_udezue`:
   ```
   person.oji_udezue:
     exterior_person:
       CRITICAL: {companion: true, whatsapp: true, pushover: false, imessage: false}
       HIGH: {companion: true, whatsapp: false, pushover: false, imessage: false}
   ```
   The form's keys are reload-suppressed, so the save applies without a reload. Routing is an intersection with the
   global channel floors: an override can only narrow. With today's floors (WhatsApp CRITICAL) HIGH outdoor alerts go to
   push only.
2. **Sonoff window camera:** add a Frigate required zone (homelab side; outside this build).

## Acceptance criteria
- **Test:** `test_perimeter_visit_gate.py` (14), `test_perimeter_visit_gate_fixup.py` (20, review fix-up), `test_perimeter_inflight_race.py` (11 incl. 8 exit cases),
  `test_nm_exterior_person_no_repeat.py` (9), `test_nm_routing_form_seam.py` (11). Every load-bearing site has a named
  test that goes red when that site is neutered (drill table in the build report).
- **Live:** `notification_log` shows one `exterior_person` CRITICAL summary row per visit and no `[audit]` repeat rows
  for `exterior_person` after it; the slot's outcome row is `repeat_skipped_one_per_visit` with `acknowledged = 1`.
- **Live:** at least one `perimeter_gate_decision` episode with `gate = visit, suppressed = true` on the next real visit;
  `sightings_folded > 0` on the exterior open-tracks diagnostic sensor (separates "working" from "no sightings").
- **Live:** "same-camera pairs < 10 s" over the next 7 days is 0 (baseline 29).
- **Live (after the routing setting above):** `button.ura_send_test_perimeter_alert` (or the next real alert) arrives
  on phone push (companion) and WhatsApp only; its summary row has `matrix_branch = hazard_override` and
  `channel = companion,whatsapp`.
- **Live:** `storm_tripwire_last` attribute present (null expected).

## Not done / deferred
- Accepted (review A-LOW): an outdoor-person CRITICAL that skips its repeat chain also ends any alert-lights pattern
  the first notify started, as an ack does (`_cap_repeat_home`). Per plan D3 the slot ends in the ack-equivalent state.
- Overrides widening past the global severity floor (HIGH to WhatsApp): parked per plan D5, config workaround documented
  there.
- Registry lookup for `_camera_key_for_sensor`: REGISTRY-NOT-NAMES-1 (unchanged, no new name inference added).
- In-visit "still there / now at X" updates: parked (revival: operator asks).

## Validated 2026-12-22 16:09 (live; both houses restarted 16:04)

| Check | Result | Evidence |
|---|---|---|
| Installed at both houses | PASS | manifest v5.109.13 at Madrone and Wigton; `_exterior_person_no_repeat` present in installed notification_manager.py |
| House states | PASS | Madrone `away`, Wigton `home_day` at restart |
| No new URA errors | PASS | Core log after restart: only two `RuntimeError: Executor shutdown has been called` lines at 16:04:31 for a Garage A sensor, during shutdown (HA executor closing; not URA code) |
| D5 routing override saved | PASS | CM options `nm_person_hazard_overrides` = person.oji_udezue → exterior_person CRITICAL {companion, whatsapp}, HIGH {companion}; all other channels false |
| Test button | as-expected | `button.ura_notification_manager_send_test_perimeter_alert` at 16:08:55 logs MEDIUM exterior_person → digest (delivered 0), `matrix_branch=legacy_fallback` (no MEDIUM override). The test button is MEDIUM, so it cannot exercise CRITICAL routing |
| One alert per visit, no 5-min repeats, CRITICAL to push + WhatsApp only | PENDING | Needs the next real away-house visit; check notification_log for one CRITICAL summary row per visit with `matrix_branch=hazard_override`, channel companion,whatsapp, and no `[audit]` repeat rows (due 12-23 09:00 on PERIMETER-ALERT-STORM-AWAY-1) |
