# v5.108.62 — Per-room night-light quiet hours; the bed sensor holds Master Bedroom through the night (12 h cap)

**Cards:** NIGHT-LIGHT-QUIET-HOURS-1 (Tier 2), BED-SENSOR-P22-STILL-HOLDER-1 (Tier 2-DB).

## Why

**Quiet hours.** Operator 2026-12-18: "The Kitchen hallway garage - can we configure the night light to not turn on from
1am to waking. Just in case a sleepy person needs to use that bathroom?" They chose: keep it fully OFF. URA had no per-room
night-light time window, and room rules can only add actions after URA's defaults (an on-then-off flash).

**Bed sensor.** The P22 "continuous-on" rule (v3.6.14, `_p22_stuck_sensor_set`) excludes any input that reads on for 4 h,
with no sensor class. It dropped the Master Bedroom bed sensor (ElevatedSensors BedPresenceMk1, the only bed in the house)
while someone slept on it: 6 times since May, 5 of them right_slow in sleep. Audit:
`docs/planning/AUDIT_bed_sensor_long_on_drop.md`. Operator: "Just the bed sensor. Narrow is good. Make it can't be stuck on
forever though"; cap "12 hours"; grace "4 more hours after the house wakes, never more than 12 hours total".

## What

### Night-light quiet hours (per room, options flow)
- Two new room settings next to "night lights by day": **Quiet night lights** (on/off, default off; the kill switch) and
  **Quiet from** (time, default 01:00). Shown only for rooms with night lights.
- Quiet is active from the start time until the house is `waking`, `home_day`, `away` or `arriving`, and never longer than
  `NIGHT_LIGHT_QUIET_MAX_HOURS = 10` (const.py). An unreadable house state counts as quiet; a bad start time turns it off.
  Re-entering sleep inside the window re-enters quiet (intended).
- One choke point: `RoomAutomation.light_hold_allowed` drops the room's night lights from every automatic ON (entry, sleep
  gate, sleep branch, picker, default, quick-return restore). Slot scenes still fire for the main lights (night lights
  removed from the scene hold check). The reconciler skips a night-light ON with reason `night_light_quiet` and never blocks
  an OFF.
- Manual control is untouched: a night light switched on by hand stays on; one already on at the start stays until the room
  empties (operator decisions 12-19).
- Automation Health attributes `night_light_quiet` (off/active/inactive) and `night_light_quiet_suppressed_today` (canonical
  suppressed dispatches, not recorded).
- Known residual: if a slot scene's own content includes the night light, the scene still lights it. Kitchen Hallway Garage
  has no scenes (config read 12-19).

### Bed sensor still-holder exemption with a hard cap
- The bed is recognised by the device registry only: new family `bed_pressure` (`FAMILY_BY_MODEL_ID["BedPresenceMk1"]`),
  occupancy device class required; an operator `kind: bed` override is honoured first. Radars and every other input are
  unchanged.
- A bed-class input past 4 h stays counted while the house is in sleep / waking / home_night, and for up to 4 h after the
  house last was (D2b grace). An unreadable house state is NOT exempt.
- **Hard cap:** `STUCK_P22_BED_MAX_HOURS = 12.0`. A bed reading on is excluded once 12 h have passed since its last observed
  `off`, in any house state. The cap clock is reset only by a real `off` (not unavailable, unknown or a restart) and is
  persisted in the room's stuck Store with the grace stamp (`STUCK_P22_HOLD_STAMP_PERSIST_QUANTUM_S = 300` limits Store
  writes to one per 5 min). One HIGH `p22_bed_cap` page per day when it fires (no duplicate MEDIUM page). Setting the cap at
  or below the 4 h threshold restores the old rule exactly.
- Exempt beds are never duty-cycle promoted. Automation Health now shows the producer's actual per-tick P22 set (it used to
  re-derive it) plus `p22_bed_exempt`.
- Docs: PRESENCE_ARCHITECTURE_STATE_OF_PLAY §4.3b/§5/§10 #44, SENSOR_FLEET_CLASSES "Bed sensors".

## Review

- Quiet hours (Tier 2): plan review REVISE → fixed; code reviews A and B SHIP; LOWs fixed (truthful decision text,
  per-event counter, away/arriving end quiet). 45 tests; 21 mutation drills RED. Record:
  `docs/reviews/code-review/night_light_quiet_hours.md`.
- Bed (Tier 2-DB): plan review REVISE (HIGH: cap clock reset by unavailable) → fixed; reviews A, B, C SHIP; fix-up closed
  B-M1 and C's six test gaps. 50 tests; 50 drills RED. Live 8-day replay: the bed's 3 nightly exclusions disappear, radars
  identical. Record: `docs/reviews/code-review/bed_sensor_p22_still_holder.md`.
- Release candidate `candidate/rel-1219-followup` full-suite name-diff vs the morning candidate: see Validated.

## Expected changes after deploy (not regressions)

- Automation Health `state` / stuck-sensor attributes now follow the producer's boot guards and `>=` (display only).
- First boot after deploy starts the bed cap clock fresh (once; still bounded at 12 h).

## Validated 2026-12-19 (restart 06:41:55 CST, up 06:44:33, house home_day)

| Criterion | Result | Evidence |
|---|---|---|
| Release installed | PASS | Marketplace websocket install v5.108.62 (HA MCP down); manifest on disk v5.108.62; `NIGHT_LIGHT_QUIET_MAX_HOURS` present in installed const.py; config check `valid`; PR #742 merged (34 files, +2667/-49) |
| Clean boot | PASS | Loki since 06:42:20: 0 ERROR/Traceback lines naming `universal_room_automation` (86 total, all other integrations) |
| New attributes present | PASS | `night_light_quiet` and `p22_bed_exempt` on all 47 room Automation Health sensors; `sensor.master_bedroom_automation_health` state `normal`, `p22_bed_exempt=[]` (no run past 4 h yet) |
| Kitchen Hallway Garage quiet ON + 01:00 | PASS | Options flow `options_lighting_behaviour` on entry 01KK0NSJX3HC9QVNNRHNZ4F1WE (backup `.claude/scratch/core.config_entries.bak-202612190645-khgquiet`); stored-options diff = exactly `night_light_quiet_enabled: True`, `night_light_quiet_start: 01:00:00`; `sensor.kitchen_hallway_garage_automation_health` `night_light_quiet=inactive` (daytime, house awake: correct), `suppressed_today=0` |
| Quiet hours overnight: no automatic ON 01:00-wake | PASS (validated 2026-12-21 overnight, night of 12-19/20) | HA recorder: `sensor.kitchen_hallway_garage_automation_health` attr `night_light_quiet` went `inactive` -> `active` at 01:00:26 12-20 (house `sleep` since 22:00:14) and the room entered occupancy (debouncing) at 01:04, 01:15, 01:39, 01:53 inside the window; `light.dimmer_tapo_wifi_matter_garagekitchenhallway` had NO state change between 01:00 and 09:00 (last automatic on/off 00:11:55/00:17:44, before the window; earlier 21:27, 22:28, 23:08, 23:14 ons all automation-context). Quiet back to `inactive` by 12-20 23:00. Night of 12-20/21: house `away` all night, no evidence either way. `night_light_quiet_suppressed_today` is not in the recorder (attribute not recorded), so the per-event counter was not read. |
| Bed: no nightly P22 exclusion | PENDING (not yet evaluable, checked 2026-12-21 overnight) | Night 12-19/20: `sensor.master_bedroom_automation_health` only `debouncing`/`normal`, never `stuck_sensor`; but no bed run reached 4 h (right side cycled off roughly hourly, longest on 02:45:55-03:50:05), so the exemption path was not exercised; night 12-20/21 the house was away. The anomaly_log criterion does not discriminate: zero `continuous`/stuck rows on any bed entity in 12-10..12-19 BEFORE the fix as well. `p22_bed_exempt` is not recorded, so it needs a live read during a >= 4 h run. Disposal rule on the card (BED-SENSOR-P22-STILL-HOLDER-1). |

## Live validation (as written pre-deploy)

- **Quiet hours:** set Kitchen Hallway Garage quiet ON + 01:00. Next night: no automatic ON of
  `light.dimmer_tapo_wifi_matter_garagekitchenhallway` between 01:00 and the house waking (recorder + ura_activity_log);
  Automation Health `night_light_quiet` = active in the window; the night light works again after wake.
- **Bed:** next night: no `continuous` anomaly_log row on a bed entity 21:00-06:00; Master Bedroom Automation Health not
  `stuck_sensor`; `p22_bed_exempt` populated once a run passes 4 h; no night-time off stretch for the room; zero
  `p22_bed_cap` rows.
- **Clean boot:** no URA ERROR/Traceback after restart in Loki.
