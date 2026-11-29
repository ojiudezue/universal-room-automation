# Wigton Zigbee mmWave fleet re-audit (read-only) - 2026-11-28

Generated 2026-11-28 23:25 CST by ura-prober. Follow-up to `AUDIT_wigton_sensor_settle_and_replay_2026_10_17.md` (same method, metric definitions and unit list). Nothing on Wigton was changed, restarted or called. Helper scripts were written to the SSH add-on `/tmp` and deleted (`ls /tmp` is empty of them). No Bermuda diagnostics were touched. Runbook gates: `RUNBOOK_wigton_ura_reenable.md:18-19`.

## Answer first

- **G4 (tuned fleet): still FAIL, 12 of 17 pass, same count as 10-17 but a different set.** The only remaining miss is `anti_interference` OFF on 5 units: Chinenye, Living Room, Master Bath (all three also OFF on 10-17), plus **Up Guest Bedroom and Kelechi, which were ON on 10-17 and are now OFF (new drift)**. The 10-17 numeric misses were corrected: Gym static 10->6 and anti-int ON, Master Bath fading 60->120, Master Bedroom motion 8->6.
- **G5 (flicker down): now FAIL on the median clause, PASS on the other two.** Fleet median is **70.9 transitions/unit/day** over 11-21..11-27, vs 37.5 settled on 10-17 (1.9x) and 84.2 recomputed pre-tune baseline (ratio 0.84; target <= 0.5, i.e. <= 42.1). Sub-5 s flaps are tiny (max 3.6/unit/day, Game Room; target 20). Longest continuous on among the 17 is 6.7 h (Receiving Room; target 12 h). The rise looks activity-driven rather than noise: the fleet daily median climbs 22 (11-19) -> 68 (11-27), no number/switch value changed inside the window, and no on-stretch is shorter than ~60 s. Not proven either way (no household ground truth).
- **Health: no unit is offline or silent.** All 20 Zigbee sensors published to Z2M at least hourly (max publish gap 55 min over 11-26 12:53..11-28 22:00) and every one has published since the 22:00 Z2M restart. **But Z2M `availability` is not configured, so HA can never mark these devices unavailable**; "no unavailable rows" proves nothing by itself. Battery lowest is 30% on an unbound spare unit (MorningRM).
- **Temp/humidity/lux: plausible everywhere with two real caveats.** Master Bedroom temperature has an evening heat source (up to 101.7 F on 11-24; 93.0 F on 11-28); Media Room lux is effectively flat (max 24 lx in 7 days). Four units show a simultaneous 7-12 h flat-temperature stretch starting ~11-21 17:55-18:08 that is suspicious but not provable.
- **Ecobee `*_occupancy` sensors: still long-holding, but no longer in any URA room's effective config.** Longest on: Study Hallway 21.9 h (11-21 22:24 -> 11-22 20:17), Game Room 11.2 h (11-19), Down Guest closet 8.8 h. On 41-46% of the time vs 5-12% for their own motion sensors. The three rooms' `options` (modified 2026-10-18 02:42 UTC, i.e. 30 min after the 10-17 audit) override `data` with `occupancy_sensors: []` / mmWave-only, and `{**entry.data, **entry.options}` (`coordinator.py:386`) makes options win. All URA entries are still `disabled_by: user`.

## Access and scope

- `ssh wigton` (plain). Recorder `file:/config/home-assistant_v2.db?mode=ro`; `.storage/core.config_entries`, `core.entity_registry` by Python read; Zigbee2MQTT state/log read from `/config/zigbee2mqtt/` (state.json, log dirs). Wigton host up 12 d 3 h.
- **Recorder only reaches back to 2026-11-18 04:12 CST (10.8 days), not 14.** The 14-day question is answered from 10 days of states plus 2.4 days of Z2M MQTT log (11-26 12:53 -> 11-28 22:00; older Z2M log dirs are 2-line restarts). Long-term `statistics` goes back to 09-06 but is hourly means, so I did not use it for stuck/dropout detection.
- Window for flicker = the 7 full local days 11-21 00:00 .. 11-28 00:00. Metric definitions as 10-17: transition = on<->off change (unknown/unavailable ignored), sub-5 s flap = two consecutive transitions < 5 s apart, longest-on = longest continuous `on` stretch. Fleet median = median over the 17 URA-bound units of each unit's mean transitions/day. The 10-17 baseline (84.2) was itself recomputed by the prior prober, not the original 10-10 figure.
- Same mapping as 10-17 (HA entity prefix -> Z2M friendly name -> room), taken from Z2M `configuration.yaml`: e.g. `0xa4c138422c672df2` = Guestrmdownstairs = Down Guest Bedroom, `..._zigbee_gym` = 0xa4c13838a227c4e0. Three unbound spares: `0xa4c1381877a8b9d2` (recievingRM), `0xa4c1381baa464a8c` (MorningRM), `0xa4c138c23b3f9433` (Scullery); none appears in any URA entry (grep of `core.config_entries`: False for all three).
- Models: Z2M reports every unit as ZG-204ZX HOBEIAN 24 GHz mmWave (EndDevice) (Z2M log 2026-11-28 22:01:00).

## 1. G4 tuning (live values)

Source: recorder last value of `number.<unit>_{motion_detection_sensitivity,static_detection_sensitivity,fading_time,detection_distance}` and `switch.<unit>_anti_interference`, cross-checked against Zigbee2MQTT `state.json` (device-reported, 11-28 23:20); the two agree for every unit. **No value changed inside the recorder window** (each entity has exactly one distinct value 11-18..11-28), so every difference from 10-17 predates 11-18 04:12 (exact time unknown; Z2M `configuration.yaml` mtime is Oct 14, no help).

Targets (runbook line 18): motion <= 6, static <= 6, fading = 120, distance <= 4 m except Master Bedroom + Living Room, anti-int ON.

| unit | room | motion | static | fading | dist | anti-int | G4 now | vs 10-17 |
|---|---|---|---|---|---|---|---|---|
| 0xa4c138422c672df2 | Down Guest Bedroom | 6 | 6 | 120 | 3.5 | on | PASS | same |
| 0xa4c138500115ac92 | Up Guest Bedroom | 5 | 6 | 120 | 4 | **off** | **FAIL** | **anti-int on -> off** |
| 0xa4c1386323f3a289 | Kelechi room | 5 | 6 | 120 | 4 | **off** | **FAIL** | **anti-int on -> off** |
| 0xa4c138a55ceaf91b | Chinenye | 5 | 6 | 120 | 4 | off | FAIL | same (off) |
| 0xa4c138e339839ae6 | Grandma | 5 | 6 | 120 | 4 | on | PASS | same |
| ..._fdining | Formal Dining | 5 | 6 | 120 | 4 | on | PASS | same |
| ..._gameroom | Game room | 5 | 6 | 120 | 4 | on | PASS | same |
| ..._gym | Gym | 5 | 6 | 120 | 4 | on | PASS | **fixed** (static 10->6, anti off->on) |
| ..._kitchen | Kitchen | 5 | 6 | 120 | 4 | on | PASS | same |
| ..._laundry | Laundry | 5 | 6 | 120 | 4 | on | PASS | same |
| ..._livingroom | Living Room | 6 | 6 | 120 | 5 (exempt) | off | FAIL | same (off) |
| ..._masterbath | Master Bathroom | 5 | 5 | 120 | 3 | off | FAIL | fading 60->120 fixed; anti-int still off |
| ..._masterbathshower | Master Bath shower | 5 | 6 | 120 | 4 | on | PASS | same |
| ..._masterbedroom | Master Bedroom | 6 | 6 | 120 | 5 (exempt) | on | PASS | **fixed** (motion 8->6) |
| ..._mediaroom | Media Room | 5 | 6 | 120 | 4 | on | PASS | same |
| ..._receivingroom | Receiving Room | 5 | 6 | 120 | 4 | on | PASS | same |
| ..._study | Study | 5 | 6 | 120 | 4 | on | PASS | same |

Unbound spares (informational, unchanged from 10-17): recievingRM static 8 / fading 60 / dist 5; MorningRM static 8 / fading 60 / dist 5; **Scullery motion 10, static 10, fading 26322 s (7.3 h), dist 5**. Scullery's presence sits `on` for days (stretches of 63.9 h, 44.4 h, 15.9 h, broken only by 2 s offs; 11-22 22:00 -> 11-28 02:06) - consistent with the 26322 s fading, not a hardware fault claim. It is bound to no room, so no URA effect.

Verdict: 12/17 PASS, 5 FAIL, all on anti-interference only.

## 2. Presence flicker, 11-21..11-27 (7 full days)

Per-unit table (all 17 URA-bound + 3 spares). `Oct post` is the 10-17 audit's post-tune per-day value (transitions / flaps / longest-on h) for comparison; blank = not in that table.

| unit (room) | tr/day | flaps<5s/day | longest on (h) | Oct post tr / flaps / max-on |
|---|---|---|---|---|
| Down Guest Bedroom | 16.3 | 0.71 | 2.6 | 46 / 1.5 / 1.4 |
| Up Guest Bedroom | 102.6 | 1.57 | 5.4 | 31 / 0.0 / 0.4 |
| Kelechi | 95.9 | 0.29 | 2.8 | 49 / 0.8 / 2.2 |
| Chinenye | 78.9 | 0.43 | 0.7 | 61 / 0.4 / 0.3 |
| Grandma | 121.1 | 2.29 | 3.9 | 162 / 3.7 / 2.9 |
| Formal Dining | 40.0 | 0.29 | 1.0 | 30 / 0.0 / 1.2 |
| Game room | 77.6 | **3.57** | 5.9 | 32 / 1.1 / 0.8 |
| Gym | 17.7 | 0.86 | 1.3 | 51 / 0.4 / 3.1 |
| Kitchen | 70.9 | 0.43 | 1.7 | 60 / 0.1 / 1.7 |
| Laundry | 2.9 | 0.00 | 0.1 | 17 / 0.0 / 0.3 |
| Living Room | 76.6 | 0.86 | 1.1 | 73 / 0.7 / 1.1 |
| Master Bath | 100.3 | 1.29 | 0.2 | 60 / 1.4 / 0.4 |
| Master Bath shower | 22.0 | 0.14 | 0.3 | 21 / 0.0 / 0.5 |
| Master Bedroom | 116.9 | 1.57 | 2.6 | 136 / 4.9 / 4.7 |
| Media Room | 4.0 | 0.00 | 0.1 | 1 / 0.0 / 0.1 |
| Receiving Room | 15.7 | 0.00 | **6.7** | 0 / 0.0 / 0.0 |
| Study | 10.0 | 0.00 | 5.7 | 31 / 0.0 / 5.2 |
| spare recievingRM | 26.7 | 0.43 | 13.8 | - |
| spare MorningRM | 37.0 | 0.57 | 13.0 | - |
| spare Scullery | 1.0 | 0.29 | 63.9 | - |

Fleet (17 URA-bound units):

| measure | 10-17 audit | now (11-21..11-27) | target | result |
|---|---|---|---|---|
| median transitions/unit/day | 37.5 settled (45.6 whole post-tune; baseline 84.2) | **70.9** (ratio to 84.2 = 0.84) | <= 50% of baseline (<= 42.1) | **FAIL** |
| max sub-5 s flaps/unit/day | 4.9 | 3.57 (Game room) | <= 20 | PASS |
| max longest continuous on | 5.2 h | 6.7 h (Receiving Room); 17 units only | <= 12 h | PASS |

Fleet daily median transitions per unit (all 17, local day): 11-18 24 (partial) / 11-19 22 / 11-20 36 / 11-21 34 / 11-22 43 / 11-23 59 / 11-24 60 / 11-25 60 / 11-26 49 / 11-27 68 / 11-28 56 (partial to 23:20). Its 10-17 equivalent was 22-38/day, so days 11-18..11-21 match the October settled level and the increase begins 11-22. 10-day median unit mean (11-18..now) is 65.6.

Interpretation (hypothesis, not verified): the median rise is concentrated in rooms where people plausibly were more present (Up Guest 31->103, Kelechi 49->96, Master Bath 60->100, Game room 32->78, Chinenye 61->79) while the formerly worst flappers improved (Down Guest 46->16, Gym 51->18, Study 31->10, Grandma 162->121, Master Bedroom 136->117). Evidence against pure sensor noise: zero on-stretches shorter than 60 s in any of the 17 units in the window (every `on` lasts >= the 120 s fading time minus detection jitter), and flaps/day are low. Evidence for a residual re-trigger problem: off-gaps under 30 s are frequent in Game room (91 of 272 on-cycles), Grandma (75/424), Up Guest (54/359), Master Bedroom (48/409) (new supplementary metric, no October comparison). I do not have household ground truth, so whether 70.9 is "real use" or sensor re-trigger is unknown. Falsifier for the "just activity" reading: Ecobee motion transitions/day in the same window (game room 51, closet 35, study hallway 25) or logbook light usage would not rise; I did not measure the October equivalents for them.

Top long `on` stretches (recorder 11-18..now, units >= 4 h): Study 8.8 h (11-18 18:54 -> 11-19 03:43); Receiving Room 6.7 h (11-21 23:53 -> 11-22 06:38); Game room 5.9 h (11-26 23:01 -> 11-27 04:55); Up Guest 5.4 h; Grandma 4.8 h. Spares: recievingRM 17.4 h (11-27 10:10 -> 11-28 03:32), MorningRM 23.6 h (11-27 11:02 -> 11-28 10:40, **ended 11-28 10:40**; no 24 h cap known), Scullery 63.9 h. None of the three spares drive anything.

## 3. Health

| check | result | source |
|---|---|---|
| unavailable/unknown in the Zigbee fleet, 11-18..now | only boot-time: 22:00:46-22:01:02 (Z2M bridge offline at 22:00:46, `zigbee2mqtt/bridge/state offline` in log.log) and 22:11:48-22:12:35 (HA restart). 281 fleet entities each, all < 1 min, then restored. | recorder, Z2M log |
| other unavailable | Ecobee Study Hallway climate + motion + 3 more, 32 s, 11-24 03:11:55-03:12:27 (cloud integration blip) | recorder |
| Zigbee last report | all 20 sensors + 3 routers published since the 22:00 restart; oldest last-publish 22:54 (Guestrmdownstairs) | Z2M log 2026-11-28.22-00-58/log.log |
| Z2M publish gaps (11-26 12:53 -> 11-28 22:00) | max per-device gap 25.4-55.1 min; slowest cadence Media Room 4.6 pub/h, recievingRM 13.3/h, Gym 20.8/h; none silent | Z2M log (3 files, 2.4 d) |
| LQI | median 148 for every unit; last values 136-164; single-report minima of 0 on Study, Gameroom, GuestRMUpstairs, Gym, Receivingroom, Receiving spare, recievingRM, MasterBedroom (isolated reports, medians unaffected). No unit persistently low. | Z2M log + state.json `linkquality` |
| Battery (Z2M `battery`) | 90% x3, 80% x4, 75% x7, 50% x5 (Down Guest, Up Guest, Kelechi, Formal Dining, Receiving Room), **30% MorningRM (unbound spare)**, recievingRM spare 30->50 over the log. Reported in coarse 5-step buckets. | state.json, Z2M log |
| Availability config | `/config/zigbee2mqtt/configuration.yaml` has no `availability` section (read in full, secrets filtered). HA therefore never marks a dead Zigbee sensor unavailable: a silently dead sensor would just freeze. Detection must rely on report cadence as above, not on `unavailable`. | configuration.yaml |
| Z2M restart at 22:00:49/22:00:58 and HA core restart 22:11:48 | cause not determined (not in scope). The Z2M log directory rotated at that time, which is why older log is gone. | Z2M log dir listing |
| URA entries | all 21 room/zone/coordinator/home entries `disabled_by: user` (unchanged: URA still off on Wigton) | `core.config_entries` |

LQI is not exposed as an HA entity for these units (only `sensor.0xa4c13850b85e79a0_linkquality` exists, the Study unit, last 136 at 22:31); I used Z2M's MQTT log.

Limitation: a device that died at, say, 11-20 and came back by 11-26 would only be visible through HA state rows, which exist daily for every unit (>= 14 temperature+humidity rows/day on every unit and day, minimum 14 for Media Room and Study) - so no multi-day outage in the 10 recorded days. I cannot prove sub-day outages before 11-26 12:53.

## 4. Temperature, humidity, lux (11-21..11-27)

HA reports temperature in F; Z2M in C. Update cadence from the Z2M log (changes per report, 2.4 d): temperature 33-333 changes, humidity 16-150; every unit also publishes at least hourly (illuminance heartbeat).

Fleet temp means (F): median of unit means 71.2; Ecobee thermostats in the same window: Game room 72.1, closet 70.4, study hallway 71.9. Every unit except Master Bedroom is within 69.3-73.4. Humidity unit means 46-65%, Ecobee 50-53%.

| unit | finding |
|---|---|
| **Master Bedroom** | mean 79.2 F, max **101.7 F** (11-24); daily max 11-18 97.9, 11-24 101.7, 11-27 91.0, 11-28 93.0; 241 of 808 readings > 85 F; hot readings cluster 18:00-23:00 (hour 19 peak) and 04-06; ramps ~0.36 F/min. Quiet days 11-20..11-23 and 11-26 read 69-77 F. Looks like a local heat source or sunlight next to the sensor (pattern, not verified); sibling rooms and Ecobee do not move like that. Humidity min 27% (fleet 37-45). **Do not feed this temperature to HVAC/comfort logic without checking placement.** |
| Master Bath shower | humidity max 88%, temp max 85.1 F: plausible (shower) |
| Kitchen | temp max 82.9 F, humidity 83%: plausible (cooking) |
| Media Room | illuminance only 4 rows/day, max 24 lx, no daytime reading above 22 lx; 14 presence-on cycles in 7 days. Plausibly a windowless dark room but indistinguishable from a frozen lux channel; temperature/humidity update normally (27 / 13 per day). Unknown. |
| spare recievingRM (0xa4c1381877a8b9d2) | illuminance 21 rows/day because `illuminance_interval` = 603 s (all others 1); temperature_calibration +1.3 |
| Down Guest Bedroom | temperature_calibration +1.2 (Z2M number), reads 71.2 F mean (in range); no other unit has a non-zero calibration besides recievingRM |
| flat-temperature stretches > 6 h | 11-21 17:55-18:08 start: Study 11.8 h at 74.3, Master Bedroom 11.9 h at 76.1, spare Scullery 10.1 h at 73.4, spare MorningRM 7.4 h at 73.76; also Receiving 9.2 h (from 21:15). The three Ecobee thermostats moved ~0.5-1 F over the same night (rows 326-417). Tuya reporting thresholds may explain it but the correlation across four units is notable. **Unproven; the Z2M log for 11-21 no longer exists.** Single-unit stretches: Kitchen 8.7 h (11-27 00:48) and 6.4 h, Living Room 8.3/7.3/6.4 h (11-20, 11-23, 11-21), Master Bath 7.3 h (11-20), Media 6.4 h (11-23), Study 8.2 h (11-27 17:18) and 6.4 h (11-28 01:33). |
| humidity flat > 18 h | Chinenye 20.2 h at 56% (11-23 01:24), Laundry 23.3 h at 55% (11-23 05:17), Master Bath 19.3 h, Master Bath shower 22.6 h, spare recievingRM 26.8 h, spare MorningRM 20.5 h; humidity reports on change so overnight stability is plausible; no unit is flat for 24 h+ except recievingRM (26.8 h). |
| lux | peaks 2.7-3.0 klx on most units in daytime (a ~3000 ceiling is hit by many units, probably the device range); Chinenye, Grandma, Study, Master Bedroom peak lower (indoor/shaded). Daytime rows exist on every day for every unit except Media Room. |

Stuck check verdict: no unit has a frozen temperature or humidity channel in the 10 recorded days (all show daily changes); the only >24 h flat value is recievingRM humidity (26.8 h, an unbound spare).

## 5. Ecobee `*_occupancy` binary sensors

| sensor (URA room) | on-hours per day 11-21..11-27 | 7-day on-hours / % of time | longest on (7 d / 10 d) | own `motion` on-hours (7 d) | current (22:12 restore) | October |
|---|---|---|---|---|---|---|
| `game_room_ecobee_upstairs_occupancy` (Game room) | 10.1, 8.4, 8.9, 8.4, 10.9, 10.7, 19.8 | 77.2 h / 46% | 6.7 h / **11.2 h** (11-19 08:10 -> 19:21) | 29.5 | on since 21:10 | 24.0 h longest |
| `master_closet_ecobee_downstairs_occupancy` (Down Guest hallway) | 14.7, 9.5, 5.6, 4.5, 8.6, 6.0, 9.7 | 58.6 h / 35% | 8.8 h (11-21 01:57 -> 10:43) | 16.2 | off since 22:00 | 19.6 h |
| `study_hallway_ecobee_master_suite_occupancy` (Study Hallway) | 4.9, **23.9**, 13.1, 4.9, 5.5, 8.9, 7.2 | 68.4 h / 41% | **21.9 h** (11-21 22:24 -> 11-22 20:17) | 9.7 | on since 21:08 | 12.6 h |

Still doing it: Study Hallway got worse than October (21.9 h vs 12.6 h, and 23.9 of 24 h on 11-22); Game room and Down Guest hallway improved from 24 h / 19.6 h to 11.2 h / 8.8 h. All three are far above their own motion sensor (occupancy on 2-6x as long). The three have 11-15 transitions/day, no sub-5 s flaps. How the Ecobee computes `occupancy` is not verified here (cloud integration).

Forward trace (consumer): `Down Guest bedroom hallway`, `Game room`, `Study Hallway` store the Ecobee occupancy sensors under `entry.data.occupancy_sensors`, but each entry's `options` (modified 2026-10-18 02:42 UTC) now sets `occupancy_sensors` to `[]` (hallway rooms) or the mmWave only (Game room), and `coordinator.py:386` merges `{**entry.data, **entry.options}` with options last. So in the running config the Ecobee occupancy sensors reach no room occupancy decision; the hallway rooms rely on the Ecobee `motion` sensor only. This is an inference from reading the code and `.storage`, not a live test (URA is disabled on Wigton).

## Recommended actions (read-only audit; none taken)

1. **Anti-interference:** decide whether OFF is intentional on Chinenye, Living Room, Master Bath (unchanged since 10-17) and Up Guest, Kelechi (changed since 10-17, by someone). If not intentional, set ON via Z2M and G4 passes 17/17; if intentional, record it in the runbook so G4 is not permanently failing.
2. **G5 median clause:** the number now fails, but the evidence points to more occupant activity (rise starts 11-22, no settings changed, no short pulses). Re-measure when the house is at normal occupancy, or define the clause on re-trigger rate (off-gap < 30 s per on-cycle) rather than raw transitions, since raw transitions track use.
3. **Master Bedroom sensor placement:** investigate the evening 85-102 F spikes before any HVAC/comfort feature trusts this temperature.
4. **Media Room lux:** one-shot check that it reports a non-zero lux in daylight (move a lamp in front of it); if it never moves, treat its lux as dead.
5. **Z2M availability:** enabling `availability` in Z2M would let HA flag a silently dead sensor (currently impossible); Z2M restart at 22:00 should be explained (host/add-on update?).
6. **Spares:** MorningRM battery 30% (replace/pull), Scullery fading 26322 s (reset to 120 if it is ever bound), 3 spares idle.
7. **Ecobee occupancy sensors:** keep them out of `occupancy_sensors` (they are already overridden); consider removing them from `data` so the intent is not hidden behind an override.

## Not verified / unknown

- Exact times and actors of the anti-interference changes on Up Guest and Kelechi (between 10-17 21:16 and 11-18 04:12).
- Whether the activity increase is real occupancy (no household ground truth, Thanksgiving week 11-26 not assumed).
- Why four units went flat-temperature together on 11-21 evening (Z2M log gone).
- 14-day outages (recorder holds 10.8 d; Z2M log 2.4 d).
- Cause of the 22:00 Z2M and 22:12 HA restarts.
- How the Ecobee `occupancy` flag is derived.
