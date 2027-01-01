# Wigton — conditions to bring URA back online

Wigton (2nd home, HA 192.168.17.243) had URA fully disabled 2026-10-10 ~14:10 UTC after:
- room lights toggling on motion while room Automation switches read OFF (root cause: built-name switch lookup, ROOM-SWITCH-LOOKUP-BY-NAME-1);
- bulk room-create filling room configs with device-settings switches (anti_interference, detach…; ROOM-CREATE-AREA-PREFILL-DETRITUS-1);
- a flickery Tuya mmWave fleet (17 units);
- unexplained stalls seen locally by operator + Omonele (WIGTON-HA-UNRESPONSIVE-1).

Every gate below is binary and checked once, against live data. All gates in a stage must pass before that stage starts.

## Stage 0 — before re-enabling anything

| # | Gate | How to check | Pass when |
|---|---|---|---|
| G1 | Local stall vector known (Madrone->Wigton dropouts = Wigton IPS, fixed 2026-10-10) | `/tmp/hawatch.log` (local watcher, 5 s) + HA log with Profiler asyncio debug, across ≥1 stall the operator/Omonele report | Either (a) watcher shows HA froze AND the slow-callback log names a non-URA cause, or (b) watcher shows HA answered in ms during the stall (network/client side). Fail = HA froze with URA code in the slow-callback trace, or no stall captured yet. |
| G2 | Switch-lookup fix installed | Wigton `update.universal_room_automation_update` installed_version | ≥ the release carrying ROOM-SWITCH-LOOKUP-BY-NAME-1 (v5.103.48+) |
| G3 | Room configs clean | Re-read every room's options → devices lists (plan: scratchpad `wigton_detritus_plan.json`) | Zero entities with entity_category config/diagnostic or names matching anti_interference / detach / indicator / child_lock / led / relay_mode in any room list |
| G4 | Sensor fleet tuned | Live `number.*` values on all 17 mmWave units | motion ≤ 6, static ≤ 6, fading_time = 120 s, detection_distance ≤ 4 m except Master Bedroom + Living Room; anti_interference ON on all 17 (set ON on the last five 2026-11-28: Living Room, Chinenye, Up Guest, Kelechi, Master Bath) |
| G5 | Flicker actually down | Re-run the fleet audit script over >=24 h after G4 (method: `AUDIT_wigton_sensor_fleet_2026_11_28.md`) | Re-triggers (an `off` lasting < 30 s between two `on`s) per unit per day <= 50% of the BASELINE WEEK (operator 2026-11-28: the 10-10 baseline cannot be rebuilt, recorder starts 11-18; Thanksgiving 11-21..11-28 was a full house, median 2.0/day, Game room 14.1, Grandma 10.7. Baseline = the first ordinary 7 days after guests leave, measured with anti-interference ON on all 17), AND no unit > 20 sub-5 s flaps/day, AND no unit stuck on > 12 h. Raw on/off transitions are NOT the measure: they rise with household activity (11-28: median 70.9/day with no tuning change and no `on` shorter than 60 s). Operator 2026-11-28. Units failing -> reposition/retune before Stage 2, not a blocker for Stage 1 **Baseline week MEASURED 2026-12-07 (11-30..12-06, `AUDIT_wigton_g5_baseline_week_2026_12_07.md`), ACCEPTED as the baseline 2026-12-08 (default taken, no operator veto since 12-07; reversible if guests were in fact present): fleet median 2.4/day (pass line ~1.2), Game room 3.9 (1.95), Grandma 6.7 (3.35), Master Bath 32.6 = 3-day burst 11-30..12-02, not usable. G4 note: Living Room anti-interference found OFF since 12-01 11:41, so Living Room's week is NOT a valid baseline value (definition requires anti-interference ON); re-baseline that one unit once it is back ON.** |
| G5b | Every tracked person resolves (FRIGATE-FACE-MISLABEL-OJI-1, 2027-01-01) | For each slug in the integration `tracked_persons`, `person_ids.person_entity_for_slug` finds a live `person.*` (exact `person.<slug>`, or one person whose id / friendly name has the same slug) | Every slug resolves. A face for a tracked resident with no `person.*` now counts as NOT home (fail closed: no census, no egress attach, no perimeter demote or name). |

## Stage 1 — enable URA with every room OFF

1. Enable the entries: 🏠 Home → Zone Manager → Coordinator Manager → rooms.
2. **G6 gates resolve OFF:** for every room, the registry-resolved Automation + AI Automation switches read `off` (state check), and the room coordinator's gate reads them (log has no "room switch not found" warning).
3. **G7 no actuation:** one-shot logbook query for the 60 min after enable: zero light/switch/fan/cover service calls with URA context (`context_domain` homeassistant/light/switch from URA, "Room vacated / Turned off" activity lines). Any = disable again, investigate.
4. **G8 no stall regression:** watcher log over that hour shows no HA freeze (> 2 s responses) that wasn't present with URA disabled.

## Stage 2 — turn rooms on, one zone at a time

Order: Back Hallway → Upstairs → Entertainment → Master Suite (bedrooms last; operator may change).
For each zone: turn Automation ON for its rooms (AI Automation stays off), then one-shot check after 2 h:
- **G9** every URA light action in the zone has a matching occupancy edge (no off→on pairs < 10 s apart caused by sensor flicker);
- **G10** no complaints from the household for that zone.
Fail → turn that zone's rooms back off, retune its sensors, retry.

## Stage 3 — presence-dependent features (blocked on enrollment)

- **G11** Omonele enrolled (IRK capture tool / BLE tracker), `person.omonele` home ⇔ house state not `away` in a one-shot comparison over a day.
- Only then: HVAC coordinator (W1-C P3 test plan: observation mode first, Entertainment Zone thermostat), AI Automation, guest/away behaviours.

## Rollback (any stage)
Disable all URA entries (`config_entries/disable`, rooms first, 🏠 Home last). Before-state of every switch touched is saved in the session scratchpad (`wigton_*_before*.json`).

## Instrumentation to remove at the end
- Profiler asyncio debug (`profiler.set_asyncio_debug enabled:false`) once G1 is closed.
- `/tmp/hawatch.sh` in the SSH add-on (dies on add-on restart).

## Stage 3b — Garage (B4 of `PLANNING_garage_arc_completion.md`; config only, needs v5.109.1+)

Prerequisites: T8 (Security coordinator on at Wigton) and the household's answer on T13 (close all day vs shut-by only).
Nothing here is code; every step is a form or a device setting.

1. Fit the ratgdo32 disco; adopt in ESPHome. The cover must be `platform` `esphome` with `device_class` `garage`
   (INV-G6 discrete-door rule) before URA will command it.
2. Put the opener device in a `Garage` area; create the URA Garage room on it; ratgdo motion goes in `motion_sensors`.
   The laser ("vehicle detected" on the cover's device) is picked up automatically as a GARAGE-vehicle input: it is
   edge-only for close safety (INV-C6, a parked car never blocks) and never reaches the open score (INV-C1). Do not add
   it as an occupancy input.
3. CM → Security: add the cover to the garage entities. **T13 default until the household answers: leave
   `switch.ura_security_garage_auto_close` OFF** (D1 empty-close off). The shut-by close is independent of that switch.
   Sweep interval (`security_lock_check_interval`, minutes) per the household's answer.
4. Opener device: Closing Delay 5-10 s; calibrate "Vehicle distance target" with the car parked.
5. CM → Security → **Auto-open people**: tick Omonele and save (one step since v5.109.4, GARAGE-ONE-STEP-TURN-ON-1).
   URA derives her phone (`device_tracker.omonele_android`, the mobile_app tracker on `person.omonele`), her in-car
   sensor (`binary_sensor.omonele_android_android_auto`, by app key) and the door (the only door), and the same screen
   lists what it found and what is missing. Only if the screen says so: pick her car's Bluetooth name (offered after 2
   voted arrivals) or fix a disabled app sensor. Phone: Nearby devices + Physical activity permissions; High Accuracy
   Mode ring ~1500 m.
6. Shut-by time: the "Garage Shut-By Time" time entity on the Security Coordinator device (unique id
   `universal_room_automation_garage_shut_by_time`), or the Security form. Blank = off. Fires once per local day, retries for
   60 min on the 30 s tick, alerts once after 15 min with a Close button, never re-closes a door opened after the run.
7. Auto-open: after step 5, check the Security form shows Omonele as ready (acts at 0.80). Ask prompt:
   T9 says ask confidence 0 at Wigton = `garage_ask_min_confidence` 0 in the same form (config, no code).
8. Live checks when fitted: cover resolves as discrete; first close (empty or schedule) in the decision log through the
   helper; `garage_auto_vehicle_sources` lists the laser and `arrival_exterior_vehicle_sources` does not; a parked car
   does not block the shut-by close; Omonele's in-car flips on one drive.
