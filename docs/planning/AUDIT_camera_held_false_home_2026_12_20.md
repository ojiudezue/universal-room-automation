# AUDIT: camera-held false "home" at Madrone (CENSUS-STATIONARY-CAMERA-PHANTOM-1 go/no-go)

Probe run 2026-12-20 18:00-18:25 CST by ura-prober. Read-only. Card: `docs/planning/kanban.data.yaml:986`.
All times CST unless marked UTC. House-state timestamps in the URA DB are UTC and were converted.

## Answer

**NO-GO on a new D1 fast path as specified (active_count / persistence rule).** Revisit on the triggers at the end.
The numbers show a real, repeatable defect, but it is one camera on one day, its measured actuator cost is zero, and the
proposed rule would remove only a third to a half of the hold time while leaving the dominant symptom (flapping) untouched.

## Method and limits (read these before trusting a number)

- Recorder (`/config/home-assistant_v2.db`, `?mode=ro`) holds only **2026-12-13 04:12 -> now** (7 days, measured). Per-camera
  attribution is therefore possible for 7 days only. The 30-day window (from 2026-11-20 00:00) uses the URA DB:
  `memory_episodes` (`house_state_transition` with snapshot, `person_arrival`, `person_departure`), `house_state_log`
  (9393 rows from 2026-03-12), `occupancy_events`, `anomaly_log`, `notification_log`.
- Residents confirmed from `core.entity_registry` (platform `person`): person.oji_udezue, person.ezinne, person.ziri,
  person.jaya (plus person.wall_kiosk, not a resident).
- Interior cameras were taken from the URA CM option `camera_person_entities` and per-room `room_cameras` in
  `core.config_entries` (not from names): master_hallway, playroom, staircase, stairs_top, foyer_fisheye, family_room,
  upstairs_hall. Count sensors and their area resolved through the registry device (`platform: frigate`, device name,
  area). Perimeter set = `perimeter_cameras` + `egress_cameras` options (exterior). Area corroboration sensors = the
  motion/presence/occupancy lists of the URA room whose `area_id` equals the camera's registry area. The Upstairs Hall room's
  own `up_hallway_panel_person_occupancy` is a Frigate camera sensor, so I excluded it as non-independent.
- "All residents away" has two definitions and they differ today. **Raw** = every `person.*` state != home (episodes).
  **URA-effective** = `all_tracked_persons_away` in the transition snapshot. Today person.ezinne read `home` (stale tracker)
  from 04:52 to 17:45 while URA's snapshot said all away all day, so I report both.
- No ground truth for "a real person was there". Corroboration (room sensor entry, BLE) is the proxy.
- PRESENCE state-of-play was read for sections 0-2 (header through guest gate), 7, 8, 9 and the lock/arrival rows of the section
  1 table. **Not read completely** (section 3-6 and the section 10 corrections ledger skimmed by header only). Stated per the
  read-first rule; nothing here depends on the unread sections except the lock-regime cost claim, which cites section 1.

## 1. False-home spans (all residents away, house state home-type)

Home-type = home_day, home_evening, home_night, sleep, arriving, guest, waking. 30 days from 2026-11-20 00:00:

| Class | Spans | Hours | Median min | Max min | >=10 min | >=60 min |
|---|---|---|---|---|---|---|
| A. raw-away, no room-sensor entry anywhere in the house during the span | 48 | 3.6 | 1.1 | 39 | 3 | 0 |
| B. raw-away, room sensors/BLE active (real guests or sensor phantoms) | 87 | 49.3 | 8.0 | 561 | 30 | 14 |
| C. URA-away but raw resident home (today, Ezinne's stale tracker) | 14 | 4.0 | 7.7 | 78 | 7 | 1 |
| All | 149 | 56.8 | 3.0 | 561 | | |

Context: raw all-away time since 11-20 = 126.3 h of 738.1 h; house=away time = 85.4 h.

- Class B is dominated by 12-01..12-08 (house state `guest`, 20+ room-sensor entries per span, e.g. 12-04 07:30-16:51 561 min with
  44 distinct rooms entered). That is a real visitor with residents away, not a phantom. Not attributable to a camera.
- Class A outside 12-01..12-08: 11-22 (7 spans), 11-28 (5), 11-29, 11-30, 12-13, 12-15, 12-16 (1 each). The recorder does not
  reach them, so **camera attribution is unknown** for these. All 48 ended with the house going to away.
- Full list of spans: reproducible with the queries in the Appendix; the 149 rows are in the probe output, not repeated here.

**Per-camera attribution exists for today only (recorder).** Every one of the 14 `away -> arriving` flips on 12-20 had
exactly one camera with a person count > 0 at the flip instant, and it was always **Master Hallway** (sensor.master_hallway_person_count = 1;
interior; Frigate; area master_hallway). No exterior camera was > 0 at any of the 14. Run table (count > 0, CST):

07:39:14-08:56:55 (78 min), 09:16:47-09:17:42 (1), 09:34:10-09:56:11 (22), 09:57:42-10:09:45 (12), 10:15:22-10:32:07 (17),
10:59:31-11:00:24 (1), 14:41:44-15:17:02 (35), 15:20:38-15:21:05, 15:25:50-15:28:23 (3), 15:37:11-15:40:55 (4),
15:42:15-15:44:59 (3), 16:04:50-16:06:00 (1), 16:08:07-16:22:45 (15), 17:10:42-17:47:57 (37).
Total count>0 since the 04:53 departure = **228.2 min (3.8 h)**.

Corroboration for those 14 runs: Master Hallway room sensors (`rgbw_motion_lux_3rd_zigbee_masterhallway_occupancy`,
`mmwave_temp_lux_hum_masterhallway_presence`) were **on in 0 of 14** runs. Before the 04:52 departure (residents home) the same
sensors were on during nearly every Master Hallway run overnight (checked 00:02-04:39: all but 3 sub-minute runs). That contrast is what
makes today's runs phantom rather than real. `person_active_count_2` was > 0 at some point in 8 of the 14 runs, so the camera is not
perfectly "stationary".

Falsifier I went to get: a real person in the hallway would switch the room's motion/mmWave sensors. They never did while
residents were away. What would still disprove it: a hidden occupant who never triggers either sensor (accepted loss per
PLANNING_stuck_signal_watchdog.md as quoted in the card). Not re-verified: the card's 17:46 snapshot (empty hallway).

## 2. Per-camera summary

### 2a. Observed holds with all residents away (30 d)

| Camera | Spans attributed | Hours | Median / max span | Ended by camera clearing | Ended by D1 discount | Ended by resident return |
|---|---|---|---|---|---|---|
| Master Hallway | 13 (12-20 only) | 3.8 count>0 (4.0 h house false-home) | 7.7 / 78 min | 13 (camera 1->0 within 2 min of AWAY; 16:30:25 AWAY lagged the 16:22:45 clear by 7.7 min) | 0 | 0 (the 17:45 Ezinne `not_home` came 3 min before the clear) |
| Every other interior camera | 0 in the 7-day recorder window | 0 | n/a | n/a | n/a | n/a |
| Camera unknown (11-20..12-12) | 48 class-A spans, 3.6 h | 3.6 | 1.1 / 39 | all 48 ended to away | 0 | 0 |

- D1 never ended a false-home span. `anomaly_log` has 5 `camera_stuck` rows since 11-20; 2 fall inside a class-B span (12-04
  stairs_top, count=5 for 7.2 h, inside a guest span that ended 16:51 for another reason) and none inside class A or C.
- Why D1 could not see the 12-20 holds: `_watchdog_stuck_cameras` pops the stuck record on any zero reading
  (`camera_census.py:3106-3110`), and Master Hallway's count returned to 0 between every run (shortest gaps under a minute to
  several minutes). The longest single run was 78 min against the 180 min window (`DEFAULT_STUCK_CAMERA_HOURS` 3.0).

### 2b. Phantom proneness of each interior camera, 7-day recorder (residents mostly home, so harmless then; this is exposure if all away)

Runs of count > 0 merged across gaps <= 60 s; "uncorr" = no area room sensor on within +-60 s of the run:

| Camera (area) | Runs | Hours >0 | Max run | >=15 min | >=15 min uncorr | >=60 min uncorr | >=180 min uncorr |
|---|---|---|---|---|---|---|---|
| Master Hallway (master_hallway) | 587 | 13.0 | 78 | 5 | 5 | 1 | 0 |
| Playroom (game_room) | 228 | 38.7 | 395 | 37 | 9 | 2 (89, 143 min, 12-14/12-15) | 0 |
| Family Room (living_room) | 391 | 26.4 | 88 | 22 | 0 | 0 | 0 |
| Staircase (garage_hallway) | 342 | 5.4 | 11 | 0 | 0 | 0 | 0 |
| Upstairs Hall (upstairs_hallway) | 166 | 3.3 | 25 | 1 | 0 | 0 | 0 |
| Stairs Top (stairs) | 132 | 1.0 | 4 | 0 | 0 | 0 | 0 |
| Foyer Fisheye (foyer) | 132 | 0.7 | 3 | 0 | 0 | 0 | 0 |

D1 `camera_stuck` history (a longer lens, `anomaly_log`, 2026-09-23 -> 12-14, 28 rows; unchanged-rule and never-zero rows of one
episode are both counted): Family Room 11, Playroom 11, Master Hallway 4 (last 10-29), Stairs Top 2 (12-04). Since 11-20: 5 rows
(family_room 1, stairs_top 2, playroom 2). So three cameras have shown multi-hour phantoms in the past quarter, but each
occurred while residents were home or could not be attributed to an all-away span, and Playroom is the only other camera with a
recent uncorroborated >60 min run.

## 3. Today's 15 AWAY entries (house_state_log, 2026-12-20 CST) and what pulled the house back

`house_state_log` shows 15 rows with state `away` since 00:00 CST: 04:53:14, 08:57:03, 09:17:48, 09:56:11, 10:10:06, 10:32:07,
11:00:32, 15:17:02, 15:22:01, 15:29:26, 15:40:55, 15:45:34, 16:06:04, 16:30:25, 17:48:27. The first (04:53:14, from sleep) is the
real departure (Oji, Ziri, Jaya `not_home` at 04:52). The other 14 are flip-flops.

Every one of the 14 re-entries (`away -> arriving`, trigger `census_update`; 07:39:26, 09:16:47, 09:34:10, 09:58:24, 10:15:22,
10:59:31, 14:41:44, 15:21:00, 15:26:24, 15:37:11, 15:42:32, 16:05:04, 16:09:04, 17:10:42) carried snapshot
`all_tracked_persons_away: true`, `census_count 1`, `unidentified_count 1`, `veto_path none`, source `inference`, and **Master Hallway
count = 1 from 0-60 s before the flip** as the only camera > 0. Then `arriving -> home_day` by `deferred_retry` 60 s later (or
`arriving -> away` by `deferred_retry` when the camera had cleared: 09:17:48, 11:00:32, 15:22:01). Today: 38 house-state
transitions, 14 false arrivals, about 240 min in a home-type state with all trusted residents away.

Each `away` exit coincided with Master Hallway going 1 -> 0 (8 to 30 s before, e.g. 08:56:55 -> 08:57:03; 17:47:57 -> 17:48:27),
except 04:53:14 (departure) and 16:30:25 (camera cleared 16:22:45; house away 7.7 min later; cause not isolated).

`census_awareness_series` at 17:10:42 UTC: `count_provenance: camera`, `aware_agreement: single_source`, `total 1`, `ledger_state unknown`
(unknown_reason boot: the card's red herring, not read by trust census).

## 4. Cost of those holds

| Actuator | Observed | Evidence |
|---|---|---|
| HVAC presets | **No cost observed.** After the real departure there is zero `preset_change` / `climate_write` in `ura_activity_log` from 04:53:15 CST to now (zones 1, 2, 3 all moved to `away` at 04:53 and stayed). The 14 false-home flips did not move any zone back. | `ura_activity_log` coordinator=hvac, 13 preset_change rows total today, last 10:53:15 UTC |
| Away lock / garage lockout | **No cost by design, not independently observed.** Away-lock ENGAGE reads raw `person.state` dwell (300 s), not house state; a HOME_* / ARRIVING edge releases only on an operator trigger, otherwise `house_edge_ignored`. The `Periodic lock check ... closing garage door` ran 04:43 CST. I did not read the lock-regime episode rows. | `PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md` section 1 table rows `SIGNAL_HOUSE_STATE_CHANGED`, `person.*`; `decision_log` security rows |
| Notifications | 38 house-state transitions of churn today; no arrival notification from them found. | `notification_log` today |
| Vacation-mode override | **Unknown, not measured.** Card says the same failure would end vacation mode silently on an inferred transition. I did not verify this. | |
| Forward exposure | Residents have been away since 04:52 on 12-20 (operator travel). If the Master Hallway phantom recurs each day, expect ~4 h/day of flapping home_day. | extrapolation, not measured |

## 5. Rule simulation (Master Hallway, today since 04:53, 5 s steps, recorder)

Rules tested against the real count / `person_active_count_2` series (area sensors were never on, so corroboration never blocked):

| N min | B: count>0 and active_count==0 for N min | A: count>0 held N min (any active) |
|---|---|---|
| 5 | 10 fires, 151 min discounted | 7 fires, 181 min |
| 10 | 8 fires, 105 min | 7 fires, 146 min |
| 15 | 5 fires, 76 min | 5 fires, 114 min |
| 20 | 5 fires, 51 min | 4 fires, 92 min |
| 30 | 2 fires, 17 min | 3 fires, 60 min |

Of 228 min of count>0: the card's proposed active-count rule at N=15 discounts 76 min (33 percent); a plain persistence rule at 15 min
discounts 114 min (50 percent). Neither removes the 14 arriving flips, because most runs are shorter than N and the camera returns
to 0 and back to 1 within minutes. The failure is churn, not a single long hold.

## 6. Verdict

Numbers that decide it:

1. **Cameras with a demonstrated all-away hold: 1 (Master Hallway). Days: 1 (12-20).** 14 of 14 pull-backs were that one camera.
2. **Duration: median 7.7 min, max 78 min across 14 spans; total about 4 h.** Only 3 of 14 spans exceeded 30 min. D1's 3 h window is not
   the shape of the problem; the camera flaps.
3. **Measured actuator cost: HVAC 0 preset moves, away lock 0 by design.** The visible cost is house-state churn and possible vacation-override
   erosion (unmeasured).
4. **The proposed fast path would cut only 33 percent (active rule) to 50 percent (persistence rule) of the hold minutes** and none of the flips.
5. Other cameras: Playroom is the only other candidate (2 uncorroborated >60 min runs in 7 days), but while residents were home. No other
   camera has an all-away hold on record. The 30-day class-A population (3.6 h) cannot be attributed to a camera.

Under the parsimony rule (new code only if the numbers show it is worth it), a narrow D1 extension is not justified by these numbers. The simplest
thing that addresses the measured symptom is not a stuck-signal rule at all; a Frigate-side or camera-side fix was ruled out by the operator
(no mask), and a house-state-side flap damper would be its own card with its own review cost. I did not design either.

Revisit (build) if any of:
- a second interior camera produces an all-away, area-uncorroborated hold of >= 30 min while residents are away (recorder or D1 row);
- the same Master Hallway pattern recurs on >= 3 separate days while residents are away;
- the vacation-mode override is shown to be cleared by one of these false `arriving` edges (VACATION-MODE-FRAGILE-1), or an away-state
  actuator (HVAC, lockout) is shown to be released by one.

## Appendix: sources

- URA DB `/config/universal_room_automation/data/universal_room_automation.db` (mode=ro): `house_state_log`, `memory_episodes`
  (`house_state_transition`, `person_arrival`, `person_departure`, `census_awareness_series`), `occupancy_events`, `anomaly_log`
  (`metric_name='camera_stuck'`), `notification_log`, `ura_activity_log`, `decision_log`.
- Recorder `/config/home-assistant_v2.db` (mode=ro): person.* states, sensor.<camera>_person_count, sensor.<camera>_person_active_count_2,
  room motion/mmWave binary sensors.
- Registry/config: `/config/.storage/core.entity_registry`, `core.device_registry`, `core.config_entries`.
- Code: `custom_components/universal_room_automation/camera_census.py:3035-3225` (`_watchdog_stuck_cameras`).
- Scratch probe scripts: `/private/tmp/claude-501/s/453826036758/scratchpad/p6.py` to `p22.py`.
