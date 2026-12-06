# v5.108.51 — ura-v9 display additions (URA-V9-DASHBOARD-1 D1)

**Tier 2, display only.** Plan `docs/planning/PLANNING_ura_v9_dashboard_build.md` D1; plan review
`docs/reviews/code-review/PLAN_REVIEW_ura_v9_dashboard_build.md` (H6, H7, M1, L3). Branch
`feat/ura-v9-display-attrs`. No decision, write site or stored state changed.

## What ships

1. **`decision_summary` on `sensor.ura_hvac_coordinator_zone_N_status`** (unrecorded attribute).
   One plain sentence composed by `HVACCoordinator.zone_decision_summary` from coordinator objects.
   The preset is the adapter read (`preset_of_for`). First match wins: thermostat not reporting →
   door-open pause → live borrow (pre-arrival / nudge / banking / pre-heat / compromise, with its
   start time) → preset unreadable → manual hold → run time capped → energy pre-cool → pending-arm
   hold → Sleep → Away (since the S1 away write) → Vacation → Home (rooms in use, else the Away
   time). Absolute local times only. A missing input gives no sentence. Wording:
   `hvac_const.DECISION_SUMMARY_TEXT`.
2. **`schedule_today` on `sensor.ura_tou_period`** (unrecorded attribute). List of
   `{start, end, period, rate}` built by `TOURateEngine.get_today_schedule`: the day's 24 hours
   walked through `get_current_period` (unlisted hours are `off_peak`), runs merged, `rate` = the
   period's BASE `import_rate`. Works for a file-loaded tariff.
3. **New `sensor.ura_coordinator_manager_devices_offline`** (CM device, unique_id
   `universal_room_automation_devices_offline`). State = offline entities, from
   `house_status.offline_rollup`, the same helper the NM health reply now calls. Attributes
   `rooms` (per room, entities grouped by registry `device_id`; no-device entities listed singly),
   `device_count` (distinct devices house-wide + each no-device entity once), `rooms_reporting`,
   `room_count`. Refreshed every 60 s (`house_status.DEVICES_OFFLINE_REFRESH_S`, rung 1).

## Knobs

| Knob | Rung | Why |
|---|---|---|
| `hvac_const.DECISION_SUMMARY_TEXT` / `DECISION_SUMMARY_TIME_FORMAT` | 1 | wording, reviewed change only |
| `house_status.DEVICES_OFFLINE_REFRESH_S` = 60 | 1 | display cadence; room sensors change on outages |

## Known limits

- The per-room `*_unavailable_entities` sensor is disabled by default; a room whose sensor is
  disabled does not report (same as the NM health reply, which shows "rooms reporting N/M").
- `_zone_away_since` is RAM only; after a restart an Away sentence omits the time until the next
  S1 away write.
- "Offline" follows the room sensor: it includes flapping / chattering entities, as the NM reply does.

## Tests

`test_hvac_decision_summary.py` (22), `test_tou_schedule_today.py` (6),
`test_devices_offline_parity.py` (5). Every load-bearing site, including the three wire-in sites
and the CM registration line, was mutated and turned a named test red.

## Live acceptance (prospective, from the plan)

- [ ] Each zone's `decision_summary` matches a hand read of its zone state (preset on the
  thermostat, rooms in use, any borrow / pause).
- [ ] `sensor.ura_tou_period` `schedule_today` matches the PEC winter table
  (00-05 off_peak, 05-09 mid_peak, 09-17 off_peak, 17-21 mid_peak, 21-24 off_peak; 0.043481 / 0.086442).
- [ ] `sensor.ura_coordinator_manager_devices_offline` state equals the sum of room counts in the
  NM health reply at the same moment.
- [ ] Neither new attribute appears in recorder `state_attributes` rows.

## Validated

(write-back after restart)

## Validated 2026-12-05 (restart 17:48 CST, house state guest)

Install: Marketplace `update.install` with version v5.108.51 (the HA MCP was disconnected); the manifest on disk reads v5.108.51 and `class DevicesOfflineSensor` is present. The config check was valid; the fan warnings predate this release.

| Criterion | Result | Evidence |
|---|---|---|
| Zone `decision_summary` present, one sentence | PASS | zone 1 "Home; in use: Living Room, Master Bedroom." · zone 2 "Away; no one in this zone." · zone 3 "Home; in use: Guest Bedroom 1, Kitchen." |
| Away time after restart | as expected | zone 2 shows no "since" time; the stamp starts at the next applied away write (documented) |
| `schedule_today` on `sensor.ura_energy_coordinator_tou_period` | PASS | 5 runs from 00:00 to 24:00, current `mid_peak` 17:00–21:00 at 0.086442, matching the live period |
| `sensor.ura_coordinator_manager_devices_offline` | PASS | 71 offline across 31 devices; rooms_reporting 21 of 47 = every room that has a per-room `_unavailable_entities` sensor (21 exist, all numeric) |
| `rooms` attribute kept out of the recorder | in suite | proven by `test_devices_offline_parity`; recorder exclusion is not observable from the states API |
| No boot zero | PASS | the first non-unknown reading after restart was 71, not 0 |
