# AUDIT: Garage A / Garage B sensor chatter (read-only probe, 2026-12-20 13:06 CDT)

Window: recorder, 2026-12-13 13:05 to 2026-12-20 13:05 CDT (7.0 d). Source: HA recorder `/config/home-assistant_v2.db`
(read-only sqlite, `states` + `states_meta`), registries `/config/.storage/core.{device,entity}_registry`.
Read first: `docs/architecture/SENSOR_FLEET_CLASSES.md` (ZV = motion class). Input claim:
`AUDIT_garage_d0_t0_probe_2026_12_20.md` lines 245-251.

## Plain-language answer
1. **Garage A mmWave is the real chatterer, and it is not seeing people.** It is a Hobeian ZG-204ZV (motion class). It
   holds "on" for exactly 30-31 s (its fading time), drops for about 1.7 s, then fires again, around the clock. That
   loop runs with the garage empty and the door shut (01:00-05:00: 98 % of its flips had no opener-motion, camera,
   door or light event within 5 min). It does not follow the door, the EV charger, the light or the other sensor.
   Its output is not proof of a person. It also runs in bad spells: near-saturated on 12-13/14 and 12-16/17, nearly
   dead on 12-20 (4 % on). Cause is **not identified** (see end).
2. **Garage A opener motion (GDO blaQ) is mostly real motion, not noise.** Every pulse is a fixed 3 s; they repeat
   every ~5 s while something moves, which is what the Security notifier calls "chatter". Hourly counts track the
   UniFi camera motion (r 0.94) and person detection (r 0.89).
3. **Garage B is quiet and sane.** Opener motion is the same 3 s pulse type, 39 flips/d (vs 377 at A). `garage_b_occupied`
   is 12 flips/d, every on-episode ~5 min. It is motion-class only (cannot hold a still person).

## 1. Identity (registry, not names)
| Entity | Registry evidence |
|---|---|
| `binary_sensor.occupancy_lux_temp_humidity_garagea_presence` | platform mqtt (Z2M); device manufacturer HOBEIAN, model "Millimeter wave motion detection", model_id **ZG-204ZV**, area garage_a, device class occupancy. Confirms motion class. |
| `binary_sensor.garageopener_gdoblaq_wifi_garagea_motion` | esphome; device konnected `garage-door-gdov2-q`, sw 1.7.1 (ESPHome 2026.12.1), area garage_a, device class motion; protocol select = `security+2.0` |
| `binary_sensor.ratgdov25i_dbfe2a_motion` | esphome; device ratgdo `v25iboard_secplus2` (RATGDO 2.5i), area garage_b, class motion; `paired_devices` = 7 |
| `binary_sensor.garage_b_occupied` | platform universal_room_automation (URA room output, not a sensor); `garage_b_motion_4` is URA's derived motion |

## 2. Flip counts and timing (queries: `states` join `states_meta`, transitions only, local time CDT)
| Sensor | Flips (7 d) | Flips/d | on-episode median / p90 / max | off-gap median / p90 | Pulses <=2 s |
|---|---|---|---|---|---|
| A mmWave `..garagea_presence` | 11,097 | 1,591 | 31.0 s / 36.5 s / 224 s | 1.7 s / 2.0 s | 0 % on; 90 % of off-gaps <=2 s |
| A opener `..garagea_motion` | 2,496 | 377 | 3.0 s / 3.1 s / 4 s | 2.0 s / 48.5 s | 0 % on; 22 % of gaps <=2 s |
| B opener `ratgdov25i_dbfe2a_motion` | 256 | 39 | 3.0 s / 3.0 s / 4 s | 2.0 s / 16,740 s | 0 % |
| B `garage_b_occupied` (URA) | 81 | 12 | 314 s / 328 s / 501 s | 8,385 s / 43,051 s | 0 % |
| B `garage_b_motion_4` (URA) | 176 | 27 | 3.0 s / 3.0 s | 2.1 s / 20,012 s | 0 % |

- A mmWave on-episode histogram: 839 at 30 s, 3,620 at 31 s, of 5,549 episodes; only 81 exceed 60 s, none exceed 224 s.
  So no sub-second electrical chatter, and no long real-presence holds: a retrigger loop at fading time (30 s).
- A mmWave by day (flips): 12-13 2244, 12-14 2481, 12-15 **0**, 12-16 1778, 12-17 2019, 12-18 999, 12-19 1370, 12-20 206 (to 13:05).
  12-15 gap: entity `unavailable` 12-15 15:28 for 924 min (Z2M/device drop), and `off` for 22 h before that
  (12-14 17:33 to 12-15 15:28, longest off in the window).
- A mmWave on-fraction per 3 h block fell from ~0.95 (12-13 evening) to 0.04-0.14 (12-20 morning). Not constant.
- A mmWave by hour (flips, 7-day sum, hour 0-23): 357 508 376 267 457 233 259 459 **926 872** 658 543 680 554 412 355 366
  374 469 394 365 426 349 438. Round the clock; peak 08-10. Not night-only, not day-only.
- A opener by hour: 0 flips at 03, 05, 06; peak 12:00 (389), 18:00 (325). Real use pattern.
- B opener by hour: 100 of 256 flips in the 12:00 hour, all on 12-17 (door open 12:03-12:11, 48 pulses 12:03-13:45).
- Clusters (pulses <=60 s apart): A opener 116 (17/d, median 7 pulses each); B opener 42 (6/d, median 2); A mmWave 419 (61/d).

## 3. Correlations (fraction of flips within +-60 s; baseline = share of the week covered by those +-60 s windows)
| Flips of | Near A door transition (base 2.1 %) | Near other A sensor | Near A garage light change (base 3.2 %) | Near UniFi `garage_a_motion` change (base 3.8 %) | While EV >500 W |
|---|---|---|---|---|---|
| A mmWave | 2.6 % | 4.8 % | 4.6 % | 5.5 % | 6.8 % (EV >500 W is 20.8 % of time) |
| A opener | 50.4 % | 77.8 % | 36.5 % | **96.2 %** | 6.3 % |
| B opener (vs B door, base 0.4 %) | 11.7 % | - | - | - | - |
| B `garage_b_occupied` | 4.9 % | - | - | - | - |

- (a) Door: cover `cover.konnected_f0f5bd523b00_garage_door` (53 full cycles; 12-17 B door 6 cycles total). mmWave is at
  baseline, so the door is not driving it. Opener motion near-door 50 % is real use (the opener light and PIR react).
- (c) EV: `sensor.span_panel_garage_a_evse_power` (SPAN, A area; also `sensor.garage_a_evse_emporia_wifi_garagea_status`).
  Charging window ~00:00-02:00 and 13:00-16:00 (hourly fraction >500 W 0.86/0.67/0.27 at 00-02). mmWave on-flip rate
  39.3/h while EV >500 W vs 32.6/h otherwise, and 03-05 h (EV idle) still has 233-457 flips/h. Hourly r(mmWave, EV power) = 0.12.
  Not the charger fan.
- Other hourly correlations for mmWave ons (excluding the dead 12-14 17:00 to 12-16 07:00 span): lux 0.22, temp -0.17,
  opener 0.13, camera person 0.16, circuit power 0.12. Nothing explains it. Lux bins: 37/h dark, 28/h bright, no sunlight effect.
- (d) Garage light `light.konnected_f0f5bd523b00_garage_light` (172 transitions): see table; mmWave at baseline.
- Opener vs camera: hourly r with `garage_a_person_detected` 0.89, `garage_a_motion` 0.94, door transitions 0.69,
  `garage_a_vehicle_detected` 0.52. On 12-20 01:05, 01:53, 04:32-04:38 the opener pulsed every ~5 s alongside camera
  person detections at the same seconds: someone or something was there.

## 4. Flaps while the garage is known empty
- Definition: 01:00-05:00 CDT, door state `closed`, no door transition within +-30 min.
- A mmWave: 1,608 flips in 01-05 h, 1,562 of them under that definition (12-14 795, 12-17 422, 12-18 157, 12-19 162,
  12-20 26). 780 on-episodes, median 31.0 s, p90 32.7 s. Across all hours, 86 % of its on-edges had no opener-motion, camera
  motion/person/vehicle, door or light event within +-2 min (79 % within +-5 min; 98 % at 01-05 h).
  **That is false triggering with no person (measured), unless a person who triggers neither the camera nor the opener PIR was there.**
- A opener: 190 flips at 01-05 h, only 46 under the quiet definition, all on 12-20 and all matching camera detections.
  Not false; one real visitor at night (identity unknown).

## 5. Config values (current, recorder last row)
| Entity | Value | Set |
|---|---|---|
| `number.occupancy_lux_temp_humidity_garagea_fading_time` | **30 s** | 12-19 06:46 |
| `number.occupancy_lux_temp_humidity_garagea_motion_detection_sensitivity` | **16** | 12-19 06:46 |
| `switch.occupancy_lux_temp_humidity_garagea_indicator` | off | 12-19 06:46 |
| `number.occupancy_lux_temp_humidity_garagea_illuminance_interval` | 1 min | 12-19 06:46 |
| `sensor.occupancy_lux_temp_humidity_garagea_linkquality` / battery | 140 lqi / 50 % | 12-20 12:46 / 12-19 |
| `sensor.occupancy_lux_temp_humidity_garagea_temperature` | 66.0 F (range 54-72 F in week) | |
The 06:46 timestamps are a restore/re-publish of all values (21 rows each in 7 d, same pass as the device drops 06:38-06:46),
not evidence anyone changed them. The sensitivity scale and min/max are **unknown** (not in the state attributes; I did
not read Z2M's converter). Fading time 30 s matches the 30-31 s on-episodes exactly.
GDO blaQ: no motion-sensitivity entity exists on either opener (entity lists above); the only related ones are
`select.konnected_f0f5bd523b00_security_protocol` (`security+2.0`), `light.konnected_..._garage_light`, `binary_sensor.konnected_..._wall_button`,
obstruction/motor. RATGDO: `paired_devices` 7, no motion config. The motion bit is the opener head unit's own PIR, relayed.

## 6. Logs
Skipped (not cheap). Recorder also shows `pA` `unavailable`/`unknown` 13 times in 7 d (e.g. 12-13 21:32, 12-14 17:31,
12-15 15:28 for 924 min, 12-17 13:24, 12-19 06:38-06:46): Zigbee/Z2M drops, link quality otherwise 140.

## Likely cause per sensor
| Sensor | Cause | Status |
|---|---|---|
| A mmWave | A ZV with fading time 30 s that re-detects something in view within ~1.7 s of every drop, day and night, independent of door, EV, light, lux, other sensors. Candidate sources: a moving/vibrating object in its cone, sensitivity too high for the room, or a faulty unit. The "bad spell then quiet" (12-14/15 and 12-20) points at an intermittent external source. | Pulse shape MEASURED. Cause of the re-detection **INFERRED / UNKNOWN**. |
| A opener motion | Real motion from the opener PIR, 3 s fixed pulse repeated every ~5 s during movement. Security's "Chattering sensor" notice is a rate false-positive on real events. | MEASURED (r 0.94 vs camera). |
| B opener motion / `garage_b_occupied` | Real use (door open 12-17 12:03). 3 s pulses, ~5 min occupied timeout. | MEASURED. |

## Cheapest fix per sensor (setting first, then placement, then replacement)
- **A mmWave:** (1) Lower `number.occupancy_lux_temp_humidity_garagea_motion_detection_sensitivity` (16 now; check Z2M's
  range first) and re-measure the 01-05 h flips; raising fading time would only hide the loop. (2) Re-aim or move the sensor
  away from moving things (door, tarp, vehicle, vents) and check the 12-19 06:38 power/battery restarts (battery 50 %).
  (3) Replace with a ZG-204ZK/ZX presence radar if (1)-(2) fail, which is also the still-person class A lacks.
  Until fixed treat it as **untrusted**: it must not count as occupancy evidence.
- **A opener motion:** no fix needed on the sensor. Exempt it from "Chattering sensor" (pulses are a known 3 s fixed
  width; rate is not a fault), or raise its chatter threshold by cluster count rather than flip count. It is also
  motion-class only, with no still-person holder at A.
- **B:** nothing to fix.

## Is Garage B healthy enough to be "the one healthy input"?
- **As a motion/entry witness: yes.** B opener motion and `garage_b_occupied` behave (no chatter, bounded episodes, burst
  only with the real door open on 12-17). Caveats: motion-class only (cannot hold a still person), `garage_b_occupied`
  is derived from URA's own timeout, camera `garage_b_camera_person_detected` fired 0 times in the week (5 rows, all
  `off`), and `cover.ratgdov25i_dbfe2a_door` was `unavailable` 6 times (e.g. 12-17 13:23:42). So B has one healthy
  input kind, not a still-capable one.
- **Garage A has no healthy still-capable input today.** The opener motion is trustworthy as a motion witness; the
  mmWave is not.

## Not done / unknown
Quarantine time for the chatter notifications (unknown, per prior audit); sensitivity scale; Z2M logs; whether anyone
or anything moved in front of the A mmWave at 01-05 h (camera and opener say no).
