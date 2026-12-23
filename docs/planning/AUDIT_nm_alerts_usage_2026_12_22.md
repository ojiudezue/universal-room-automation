# AUDIT: NM / alerts usage, last 30 days, both houses (card NM-ALERTS-SIMPLICITY-1)

Measured 2026-12-22 16:23-16:55 CST by `ura-prober`. Read-only. HA MCP was down, so every number comes from `ssh ha` / `ssh wigton` (sqlite3/python read-only on the URA DB, `core.config_entries`, supervisor `/core/api/states`, `automations.yaml`).
Times are CST (UTC-6). `date` on both hosts says CST, not CDT. DB timestamps are UTC and were shifted by -6 h.

## 0. Windows and how to read the log

| House | Rows in `notification_log` | First row | Last row | Real window |
|---|---|---|---|---|
| Madrone (`ssh ha`) | 8,931 | 2026-11-22 17:02 CST | 2026-12-22 16:08 CST | 30.0 days (the log holds exactly ~30 days; whether a purge job trims it is unverified) |
| Wigton (`ssh wigton`) | 613 | 2026-12-19 16:23 CST | 2026-12-22 16:17 CST | **3.0 days only**. All Wigton rates below are 3-day rates. |

I did not verify why Wigton starts 12-19 (the card/memory say URA was disabled there). All 22 URA config entries at Wigton are currently enabled.

Row kinds. A "row" is not an "alert", so I separated them (classifier: `message='[audit]'`, `recipient_id`, `channel`, `bucket_outcome`):

| Kind | How identified | Madrone | Wigton | What it is |
|---|---|---|---|---|
| **Alert event** (audit twin) | `message='[audit]'`, `recipient_id` set, bucket in accepted / digest_queued / no_channel_fired / quiet_hours_suppressed | 3,524 | 290 | One per alert per recipient. This is the unit I count as "an alert". |
| Per-channel send (real) | `message!='[audit]'`, channel = companion / imessage / pushover / whatsapp | 1,839 | 223 | One real push at first fire. Madrone 939 companion + 300 each imessage / pushover / whatsapp. |
| Digest queue row (real) | `channel='digest'` | 2,616 (48 of them are "Repeats stopped" rows with no alert twin) | 51 | An item waiting for the morning/evening digest. |
| Repeat audit rows | bucket `repeat` | 838 rounds sent (each round = 4 channels at Madrone = 3,352 pushes) | 44 rounds (1 channel) | Re-sends of the same open alert. Plus 80 `repeat_capped_home` / `repeat_skipped_home_budget` rows (suppressed repeats) at Madrone, 5 at Wigton. |
| [ACK] rows | bucket `ack` or title `[ACK]` | 32 | 0 | Operator acks (31 by safe word with global security authority, 1 by button). |
| Test / dry_run | `*_test` coordinator or `dry_run=1` | 2 (excluded) | 0 | `Perimeter Alert - TEST`, written 16:08 CST today. |

## 1. What reached a person (30 days Madrone, 3 days Wigton)

### 1a. By coordinator / hazard / severity (alert events, Madrone)

| Coordinator / hazard | Sev | Events | Immediate | Digest only | Suppressed or no channel | To all 4 channels |
|---|---|---|---|---|---|---|
| stuck_signal | M | 606 | 0 | 606 | 0 | 0 |
| energy / circuit_anomaly | M | 520 | 0 | 520 | 0 | 0 |
| perimeter / exterior_person | H | 482 | 482 (companion) | 0 | 0 | 0 |
| perimeter / exterior_person | M | 358 | 0 | 358 | 0 | 0 |
| presence (arrived/left/came in) | L | 356 | 0 | 356 | 0 | 0 |
| perimeter / exterior_person | C | 283 | 283 | 0 | 0 | 283 |
| stuck_signal | L | 255 | 0 | 255 | 0 | 0 |
| safety / low_humidity | L, M | 216 + 26 | 0 | 242 | 0 | 0 |
| security / lock_unverified | H | 98 | 98 (companion) | 0 | 0 | 0 |
| perimeter / exterior_person | L | 74 | 0 | 64 | 10 (7 no_channel_fired, 3 quiet) | 0 |
| energy / evse_fill_priority | L | 41 | 0 | 41 | 0 | 0 |
| security (periodic lock check, no hazard) | M | 37 | 0 | 37 | 0 | 0 |
| stuck_signal | H | 25 | 25 | 0 | 0 | 0 |
| safety / freeze_risk | L, M | 24 + 11 | 0 | 35 | 0 | 0 |
| safety / high_co2 | M | 17 | 0 | 17 | 0 | 0 |
| hvac / temp_arrester_override | L | 12 | 0 | 12 | 0 | 0 |
| energy / envoy_offline | H | 11 | 11 | 0 | 0 | 0 |
| energy / envoy_write_verification | C | 11 | 11 | 0 | 0 | 11 |
| energy / generator | C | 5 | 5 | 0 | 0 | 5 |
| safety / water_leak | H | 7 | 7 | 0 | 0 | 0 |
| perimeter / exterior_vehicle (deep-night) | H | 7 | 0 | 0 | 7 quiet_hours_suppressed | 0 |
| hvac / hvac_override | H, M | 5 + 5 | 5 | 5 | 0 | 0 |
| ~20 other energy / hvac / optimization / security hazards | mixed | ~45 | ~30 | ~15 | 0 | 2 |
| **Total** | | **3,524** | **939** (27%) | **2,568** (73%) | **17** | **300** (all CRITICAL) |

Wigton (3 days, 290 events): perimeter / exterior_person H 213 immediate (companion) + C 5 + M 1; exterior_vehicle H 21 (all suppressed); stuck_signal M 34 + H 2 digest/immediate; safety overheat 8 (2 immediate, 6 digest), low_humidity 4, freeze_risk H 1.

### 1b. Per day (alert events; CST day)

Madrone: 11-22 5 (partial day); 11-23 99; 11-24 99; 11-25 190; 11-26 202; 11-27 122; 11-28 101; 11-29 115; 11-30 146; 12-01 111; 12-02 132; 12-03 67; 12-04 93; 12-05 105; 12-06 70; 12-07 66; 12-08 130; 12-09 133; 12-10 122; 12-11 111; 12-12 133; 12-13 120; 12-14 138; 12-15 92; 12-16 150; 12-17 160; 12-18 133; 12-19 165; 12-20 77; 12-21 107; 12-22 30 (to 16:08).
Alert events/day: median ~ 120 in total (digest and immediate combined). Immediate (non-digest) alert events/day: median 29, max 91 (12-21).
Real first-fire pushes/day: median 41, max 340 (12-21). 12-21 is the storm day: 340 first-fire pushes plus 54 repeat rows.
Wigton: 12-19 7 (partial), 12-20 53, 12-21 120, 12-22 110 (to 16:17). Immediate events/day: median 64, max 94.

### 1c. Per hour of day (CST)

Madrone alert events (all routes), hour 00-23: 105 73 69 59 64 46 119 133 156 202 189 221 240 221 291 282 174 211 154 107 108 116 101 83.
Madrone real first-fire pushes by hour: 25 20 47 41 49 10 25 43 86 53 255 147 114 130 161 158 51 111 59 48 37 57 56 56 (00-23). 192 of 1,839 (10%) landed between 00:00 and 06:00. The 10:00 spike (255) is not explained by the log alone.
Wigton alert events by hour (00-23, only hours with events): 00 8, 01 5, 02 1, 03 1, 04 4, 05 4, 06 5, 07 3, 08 9, 09 19, 10 17, 11 22, 12 21, 13 49, 14 27, 15 21, 16 17, 17 12, 18 10, 19 13, 20 9, 21 3, 23 10.

### 1d. Delivered vs not, acknowledged

| Measure | Madrone | Wigton |
|---|---|---|
| Per-channel real sends with `delivered=1` | 1,839 of 1,839 | 223 of 223 |
| Rows with `delivered=-1` (failed send) | 0 | 0 |
| Digest queue rows delivered (`delivered=2`) | 2,609 of 2,616 (7 pending since this morning, waiting for the 18:00 digest) | 35 of 51 (16 pending; Wigton person has evening digest disabled, morning 08:00 only) |
| CRITICAL alert events | 300 | 5 |
| Explicit operator acks ([ACK] rows) | 32 (10.7% of CRITICAL events; one ack can clear the whole backlog, NM-ACK-CLEARS-ALL, `notification_manager.py:4164`, so this understates per-alert acking) | 0 |
| Time to ack, from the `created_at` in the [ACK] title (n=32) | median 914 s (15 min); min 32 s; max 18,462 s (5.1 h) | n/a |
| Acked types | Person Detected 29, Person Escalated 2, Envoy write not applied (charge_from_grid) 1 | none |
| HIGH alerts (companion only) | 639 events, 0 acked. Ack machinery is CRITICAL-only (`database.py:5046` selects `severity = 'CRITICAL'`); HIGH has no ack path. | 218, 0 acked |

Caveat on the `acknowledged` column: all 1,200 per-channel CRITICAL rows carry `acknowledged=1` with median ack_time-timestamp 3,610 s (Wigton 5 rows, median 3,603 s). That is not the human ack time. The 32 [ACK] rows are the only evidence of an operator ack. Why the flag is set on the rest (bulk sweep, repeat-chain end) is unverified. I did not trace it.

Operator action other than an ack ("followed by an operator action you can see"): not measurable from this log. Unknown.

## 2. Per alert type (families; room, entity and number normalised)

### 2a. Top 15 noisiest by alert events (Madrone, 30 d)

| # | Type | Events | Route | Dup within 10 min (same title) | First-fire pushes | Repeat pushes | [ACK] rows |
|---|---|---|---|---|---|---|---|
| 1 | Perimeter Alert, Person Detected (C248 / H371 / M322 / L74) | 1,015 | 619 immediate, 386 digest | 587 (58%) | 1,363 | 2,532 | 29 |
| 2 | Circuit Anomaly: <circuit> (about 25 circuits; Grinder pump 176, Master/Pool plugs 128, Double Oven 116, Fridge 104) | 520 | all digest | 0 | 0 | 0 | 0 |
| 3 | Chattering sensor: <room/entity> (Garage A sensors = 269 of the 320 events) | 320 | all digest | 1 | 0 | 0 | 0 |
| 4 | Safety alert: Low humidity (about 12 rooms) | 242 | all digest | 8 | 0 | 0 | 0 |
| 5 | Stuck signal recovered: chatter | 199 | all digest | 0 | 0 | 0 | 0 |
| 6 | Perimeter Alert, Person Escalated (C35 / H111 / M36) | 182 | 146 immediate, 36 digest | 60 (33%) | 251 | 312 | 2 |
| 7 | Someone arrived | 136 | digest | 0 | 0 | 0 | 0 |
| 8 | Someone left | 136 | digest | 0 | 0 | 0 | 0 |
| 9 | Stuck signal: dutycycle | 122 | digest | 0 | 0 | 0 | 0 |
| 10 | Stuck signal: continuous | 57 | digest | 0 | 0 | 0 | 0 |
| 11 | Lock not verified | 49 | immediate (companion) | 0 | 49 | 0 | 0 |
| 12 | Locks offline together | 49 | immediate (companion); fires 1:1 with #11 | 0 | 49 | 0 | 0 |
| 13 | EVSE Paused for Battery Fill | 41 | digest | 2 | 0 | 0 | 0 |
| 14 | Named-person left (Ziri / Oji / Ezinne) | 38 | digest | 0 | 0 | 0 | 0 |
| 15 | Safety alert: Freeze risk (Patio) | 35 | digest | 2 | 0 | 0 | 0 |

By real pushes at the phone (first fire + repeats), the ranking is different. Person Detected 3,895; Person Escalated 563; Envoy write not applied charge_from_grid 212; Generator Running 168; Envoy write reverted 96; Optimizer comfort 48; Envoy write not applied reserve_soc 48; Lock not verified 49; Locks offline together 49; Camera dead N min 15; Envoy Offline 11. Perimeter (Detected + Escalated) is 4,458 of 5,191 pushes (86%).
Totals: 5,191 pushes (1,839 first fire + 3,352 repeat) plus 2,616 digest items, across 81 title families.

Wigton, 3 days: Person Detected 207 events (206 immediate; 151 = 73% dup within 10 min; 44 repeat rounds; 0 acked); Stuck signal dutycycle 28 (digest); Vehicle deep-night 21 (all suppressed); Person Escalated 12; overheat 8; others 1-4.

### 2b. Went to every channel
300 Madrone events (all CRITICAL) fanned to companion + imessage + pushover + whatsapp: Person Detected 248, Person Escalated 35, Envoy write not applied charge_from_grid 7, Generator Running 5, Envoy write reverted 2, Optimizer comfort 1, Envoy write self-heal loop 1, Envoy write not applied reserve_soc 1. Wigton has one channel (companion), so 0.

### 2c. Types that fired 0-2 times in 30 days (Madrone; types that never fired do not appear in the log, so "0" needs the code catalog and is unknown here)
2 times: Stuck signal interior_path_zero; Lock check retry cap; Battery command failed (charge_from_grid); EVSE Power Sensor Unavailable (garage_a, garage_b); Stuck signal ble_hold_cap; Temp Arrester Override restored across restart; Stuck signal room_rule_silent; Envoy write reverted charge_from_grid; Pool circuit anomaly; Wine cooler circuit anomaly.
1 time: Stuck signal music_follow_silent; Battery command churn (reserve_soc); Carrier climate stale (age-only); Governed borrow restore failed + its recovery; Battery export schedule armed outside URA; Optimizer sensor_health; Event loop stalled; HVAC data offline; Overnight grid fill fell short; Temp Arrester ending soon (context changed); Envoy write self-heal loop; Optimizer comfort (C); Battery SOC cloud/local divergence; Envoy write not applied reserve_soc (C); Back Hallway blower stopped; Battery reserve not following URA; crossing_vision_direction_zero; Garage auto-open setup; HVAC Override Back Hallway.
Wigton: 7 of 12 families fired 1-2 times in 3 days (room_entity_unresolved 2, dutycycle_excluded 2, freeze_risk 1, dutycycle recovered 1, "Repeats stopped" 0 events).

## 3. Sent but reached nobody

| House | Type | Count | Mechanism | Evidence |
|---|---|---|---|---|
| Madrone | Perimeter, exterior_person, LOW | 7 | `no_channel_fired`, route_reason `enriched_llmvision`; no per-channel row and no digest row | `notification_log` ids via bucket query |
| Madrone | Perimeter, exterior_person, LOW | 3 | `quiet_hours_suppressed`, `dnd_suppressed_security_image`; no digest row | same |
| Madrone | Perimeter, exterior_vehicle (deep-night), HIGH | 7 of 7 | `quiet_hours_suppressed`, delivered=0; no per-channel and no digest row | same |
| Wigton | Perimeter, exterior_vehicle (deep-night), HIGH | 21 of 21 | `quiet_hours_suppressed`, delivered=0; no digest row | same |
| Madrone | stuck_signal M | 1 of 606 | `digest_queued` but no digest row found within 5 s | one-off |

Total: 17 at Madrone (0.5% of 3,524), 21 at Wigton (7.2% of 290).
Pending, not lost: 7 digest rows at Madrone (4 EVSE Paused, 1 stuck M, 1 stuck L, 1 perimeter L) and 16 at Wigton (stuck 4, overheat/low_humidity 12), all dated this morning, waiting for the next scheduled digest.
HVAC (the HVAC-S10-NOTIFY-UNDELIVERED-1 concern): every HVAC alert event that reached the log has a real send or digest row. A notification that never reached NM would not appear in this log. That half stays unknown here.

## 4. Live NM configuration (Coordinator Manager entry, `core.config_entries`)

Entry total options: Madrone 315 keys, Wigton 190 keys. `nm_*` keys actually set: 31 at each house. Of the 63 `nm_*` constants in `const.py`, the rest are absent and run on code defaults. Absent at both houses: `nm_dry_run`, `nm_bucket_capacity`, `nm_bucket_refill_per_min`, `nm_mute_default_duration_minutes`, `nm_person_routing_matrix`, `nm_person_dnd_bypass_severities`, `nm_extra_life_safety_hazards`, every `nm_a1`-`nm_a5` knob except the discovery blocklist, `stuck_signal_nm_enabled`.

| Key | Madrone live | Wigton live | Code default (file:line) | Differs from default? |
|---|---|---|---|---|
| `notification_manager_enabled` | true | true | n/a | none |
| `nm_pushover_enabled` | true | false | False (`config_flow.py:9709`) | Madrone differs |
| `nm_pushover_severity` | CRITICAL | MEDIUM | MEDIUM (`const.py:5212`) | Madrone differs |
| `nm_pushover_service` | notify.madronehapushover | notify.pushover | notify.pushover (`config_flow.py:9720`) | Madrone differs |
| `nm_companion_enabled` | true | true | False (`config_flow.py:9723`) | both differ |
| `nm_companion_severity` | HIGH | HIGH | HIGH (`const.py:5213`) | none |
| `nm_whatsapp_enabled` | true | false | False (`config_flow.py`, same step) | Madrone differs |
| `nm_whatsapp_severity` | CRITICAL | HIGH | HIGH (`const.py:5214`) | Madrone differs |
| `nm_imessage_enabled` | true | false | False | Madrone differs |
| `nm_imessage_severity` | CRITICAL | HIGH | HIGH (`const.py:5215`) | Madrone differs |
| `nm_tts_enabled` / `nm_tts_severity` | false / CRITICAL | false / CRITICAL | False / CRITICAL (`const.py:5216`) | none |
| `nm_tts_speakers` | 5 players | [] | [] | Madrone differs |
| `nm_lights_enabled` / `nm_lights_severity` | false / HIGH | false / HIGH | False / HIGH (`const.py:5217`) | none |
| `nm_alert_lights` | 1 light | [] | [] | Madrone differs |
| `nm_cooldown_smoke / co / flooding / water_leak / freeze / intrusion / default` | 2 / 2 / 5 / 10 / 15 / 3 / 10 | same | 2 / 2 / 5 / 10 / 15 / 3 / 10 (`const.py:5220-5226`) | none (7 keys stored, all at default) |
| `nm_quiet_use_house_state` | true | true | True (`config_flow.py:9941`) | none |
| `nm_quiet_manual_start / end` | 22:00:00 / 07:00:00 | 22:00 / 07:00 | 22:00 / 07:00 (`config_flow.py:9946,9951`) | equivalent |
| `nm_life_safety_repeat_schedule` | absent | standard | standard (`const.py:5378`) | none |
| `nm_safe_word` | set (value not reproduced here) | "" | "" | Madrone differs |
| `nm_silence_duration` | 30.0 | 30.0 | 30 (`const.py:5428`) | none |
| `nm_security_ack_persons` | 1 person | [] | [] | Madrone differs |
| `nm_person_hazard_overrides` | exterior_person for oji_udezue: CRITICAL = companion + whatsapp only; HIGH = companion only (set 12-22) | absent | {} (`const.py:5437`) | Madrone differs |
| `nm_a5_safety_discovery_blocklist` | 1 entry | 3 entries | 2 entries (`const.py:6682-6685`) | both differ |
| `routine_change_notification_mode` | weekly_digest | not listed | not checked | unknown |
| `nm_persons` | 1 person (digest pref = digest; digest channels whatsapp + imessage; morning 08:00, evening 18:00 on) | 1 person (digest; channel companion; morning 08:00, evening off) | none | n/a |

Count of knobs that differ from code default: Madrone 15 of the 31 keys set (pushover x3, companion enabled, whatsapp x2, imessage x2, tts speakers, alert lights, safe word, security ack persons, hazard overrides, blocklist; plus `nm_persons`). Wigton 3 (companion enabled, blocklist, `nm_persons`); its other 28 stored keys are at default.
Note the single routing override (Madrone, set 12-22) was written after the last CRITICAL row in the log (15:24 CST), so its effect is not in this data.
Both houses hold one `nm_persons` entry for a single person, while presence shows several residents (`presence` events name Ziri, Jaya, Oji, Ezinne). I did not check whether other residents are meant to receive alerts.

### Settings an operator can touch (counted from the options flow schemas)

| Screen (step) | Field count | Source |
|---|---|---|
| Notifications: channels, severity per channel, service, speakers, lights | 15 | `config_flow.py:9676-9790` (`async_step_coordinator_notifications`) |
| Persons (per person) | 12 (1 required + 11 optional) per person | `config_flow.py:9790-9914` |
| Quiet hours / safe word / ack / repeat schedule | 7 | `config_flow.py:9914-10004` |
| Cooldowns | 7 | `config_flow.py:10004-10054` |
| Volume (humidity bands, TVOC, CO2, breaker, lock dedup, stuck-signal switches, optimizer allowlist, discovery blocklist) | 15 | `config_flow.py:10054-10425` (`..._volume`) |
| Routing (matrix, per-hazard overrides, DND bypass, mute duration, extra life-safety hazards) | 5 fields, but 3 are free-form tables. Matrix = person x severity x 6 channels; overrides = person x hazard x severity x 6 channels | `config_flow.py:10425-10700` |
| **House-level total** | **49 fields** across 6 screens, plus 12 per person | |

Not counted: `default_notifications` step (`config_flow.py:11555`), per-room alert fields, and the dashboard-side NM controls. Not audited in this pass.

## 5. Channel health (log-derived)

| Channel | House | Real sends (first fire + repeat rounds) | `delivered=-1` failures | Last success (CST) |
|---|---|---|---|---|
| companion (phone app) | Madrone | 939 + 838 | 0 | 2026-12-22 15:24 |
| pushover | Madrone | 300 + 838 | 0 | 2026-12-22 15:24 |
| whatsapp | Madrone | 300 + 838 | 0 | 2026-12-22 15:24 |
| imessage (BlueBubbles) | Madrone | 300 + 838 | 0 | 2026-12-22 15:24 |
| companion | Wigton | 223 + 44 | 0 | 2026-12-22 10:17 |
| pushover / whatsapp / imessage | Wigton | 0 (not enabled) | n/a | never |
| tts, lights | both | 0 (disabled) | n/a | never |

Zero failures does not prove the channels are healthy. `NM_DELIVERED_FAILED = -1` is defined at `notification_manager.py:469` but I found only one write site (`:2356`, the WhatsApp digest path). A send that fails elsewhere may not be written as -1. Silent delivery (the card's "WhatsApp alerts arrive silently") would also show as delivered=1. Unknown from this data.
Config entries present at Madrone: one `pushover` entry (MadroneHAPushover), one `bluebubbles` entry, 22 `mobile_app` entries. Disabled_by: none on any of these.

## 6. HA-side automations that send notifications (compete with URA alerts)

Madrone: 78 automations, 28 `on`. Wigton: `automations.yaml` is empty (0 automations).
Source: `/config/automations.yaml` (walked every `service` / `action` value) plus `/core/api/states` for state and `last_triggered`.

| Automation | State | Notify call | last_triggered (UTC) | In 30-day window? |
|---|---|---|---|---|
| All Outside Lights - Sunset to Sunrise with Time Backup | on | notify.mobile_app_phalanxiphone15promax | 2026-12-22 13:30 | yes |
| Office Leave Automation | on | persistent_notification.create | 2026-12-20 10:37 | yes |
| URA v9: wall panel CPU trip-wire | on | notify.MadroneHAPushover | 2026-12-10 04:05 | yes |
| Frigate2: power-cycle after a hard freeze | on | mentions BlueBubbles; call path not a `notify.*` service (not traced) | 2026-11-21 04:25 | just outside |
| Frigate2 Recording Tripwire (FRIGATE-RETIRE-1) | on | mentions WhatsApp (not traced) | 2026-11-17 12:30 | no |
| Planka WhatsApp Alerts | on | mentions WhatsApp (not traced) | 2026-06-28 | no |
| Doorbell Detection WhatsApp Alert | off | WhatsApp | 2026-11-09 | no |
| Phase 1: Known Person / All Detections - Dual System (x2) | off | WhatsApp | 2026-02-17 / 2026-02-18 | no |
| Back Hallway - Guest Detection System v1 | off | notify.MadroneHAPushover | never | no |
| Master Bedroom Light + Energy Mgmt; Master Bedroom Energy Mgmt Manual; Master Closet Smart Light; Smart Laundry Room Light; Complete Outdoor Lighting 1 (x5) | off | notify.mobile_app_phalanxiphone15promax | 2025-06 to 2026-01 | no |
| Kitchen Plugs - Nighttime Energy Saving | off | persistent_notification.create | 2026-02-04 | no |
| Front Door Auto-Relock (test) | off | notify via a variable target | 2025-06-02 | no |
| Butler Pantry Automation v3.2.1 (blueprint, has notify inputs) | off | blueprint inputs | 2026-05-16 | no |
| Script `reliable_light_control_with_verification_for_tuya_outside_lights` | n/a | notify.mobile_app_phalanxiphone15promax | never recorded | no |

Only 3 enabled automations that fired in the window send anything. Their volume is not in `notification_log` (they bypass NM), so I cannot count their messages. The outside-lights automation fires daily at sunset or sunrise, so about 30 phone notifications in the window if it sends each time (not verified per run).
Generac blueprints (`generac_fault_dealer_alert`, `generac_storm_readiness_digest`) and `event_summary` exist in `/config/blueprints` but no automation in `automations.yaml` instantiates them (checked for `use_blueprint` paths).

## 7. What the numbers say (10 bullets)

1. **Three quarters of what URA says never interrupts anyone.** 2,568 of 3,524 alert events (73%) went to the digest, and only 939 (27%) were immediate pushes. The digest rule is already carrying most of the load.
2. **One alert type is the whole phone-buzz problem.** Perimeter "Person Detected" and "Escalated" account for 4,458 of 5,191 pushes (86%). The next largest, Envoy write not applied, is 212. No other type comes close.
3. **Most of that is repeats and duplicates, not new events.** 3,352 of 5,191 pushes (65%) were repeat rounds of an alert already open. 587 of 1,015 Person Detected events (58%) were the same title inside 10 minutes of the previous one. At Wigton it is 73% in 3 days.
4. **Critical means four phones.** All 300 CRITICAL events went to all four channels, and each repeat round goes to all four again. Hourly CRITICAL fan-out is how one visitor became hundreds of messages. The Madrone routing override set today (CRITICAL to companion + whatsapp only) is not yet visible in the log.
5. **Almost nobody answers.** 32 operator acks against 300 CRITICAL events (11%), median 15 minutes to answer. HIGH alerts (639) have no ack path at all. A setting for "how often to repeat until acked" has little value when the ack rate is this low.
6. **The digest is the real inbox, and it is noisy in a different way.** 2,616 digest items in 30 days (about 87 a day) from a handful of sources: stuck_signal 861, circuit anomaly 520, low humidity 242, presence 356. Chattering Garage A sensors alone are 269 events. These would be flat noise in any 2-per-day digest and need a "collapse by device" default, not another threshold.
7. **Some alerts reach nobody by design.** 17 at Madrone and 21 at Wigton (every deep-night vehicle alert there) were suppressed in quiet hours with no digest row. For Wigton that is 7% of all alerts. Whether that is wanted is an operator decision; the log shows it was silent.
8. **The settings surface is much bigger than the used surface.** 49 house-level fields over 6 screens plus 12 per person, 63 `nm_*` constants. Wigton runs on defaults for 28 of its 31 stored `nm_*` keys; Madrone differs on 15. The 7 cooldown keys sit at their defaults at both houses, and 7 other knobs (dry-run, bucket, mute, DND bypass, extra hazards, routing matrix, `nm_a*`) are not set anywhere.
9. **One channel at Wigton, four at Madrone, one person at each.** Wigton reaches the operator by companion only and runs 3 days of data. Both houses hold a single `nm_persons` entry. Adding a second recipient or channel today needs the persons screen (12 fields) plus the routing tables.
10. **HA-side automations are a small second voice.** Only 3 enabled automations that fired in the window send notifications (outside-lights, office-leave, CPU trip-wire), and 15 more are off but still carry notify calls. They bypass NM quiet hours, cooldowns and digest rules, so they cannot be silenced from the NM screens.

## 8. Limits and unknowns

- Madrone's 30 days mostly predate v5.109.13 (shipped 2026-12-22, git 16:10 CST: one outdoor-person alert per visit; routing form now read). Bullets 2-4 describe the pre-fix behavior. I did not separate pre/post, so I cannot yet say how much of the repeat volume is gone.
- The `acknowledged` flag on per-channel rows is not a human-ack signal (section 1d). Only [ACK] rows were used.
- Alert types that never fired do not appear in the log, so "0 fires" needs the code-side catalog. That is the other half of the card.
- Failed sends: only one `delivered=-1` write site found, so zero failures is a lower bound.
- HA-side notify automations were found by static read of `automations.yaml` (service/action values). Variable-target and blueprint notifies, and the three "mentions WhatsApp/BlueBubbles" ones, were not traced.
- Wigton data is 3 days (12-19 to 12-22). Treat its rates as indicative only.
- Operator actions other than an [ACK] (turning a light off, opening a door after an alert) were not correlated.
