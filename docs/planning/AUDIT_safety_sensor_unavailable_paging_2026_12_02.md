# AUDIT: should Safety page when a life-safety sensor stays unavailable? (SAFETY-SENSOR-FLEET-HEALTH-1)

Run 2026-12-02 ~02:10 CST, read-only. Sources: repo at the cited file:line; HA `/config/home-assistant_v2.db` (read-only, via `ssh ha`), `/config/.storage/core.config_entries`, `core.entity_registry`, `core.device_registry`. Times below are CST unless marked UTC (recorder times are UTC; CST = UTC-6). No STATE_OF_PLAY doc read: this is not HVAC/presence.

## Answer

Yes, page. Recommended N: **1 h for smoke/gas/CO, 6 h for water-leak**, one coalesced page per day per cause, re-paged at most every 7 days while still dead. Every observed boot transient was 2 min or less (max 222 s, any sensor), so even 1 h clears them by about 16x. Measurement caveat: the recorder keeps 7 days (`purge_keep_days: 7`), so the window is 11-24 04:12 to 12-02 02:00 CST, not the 41-day smoke outage. The 41-day facts come from long-term statistics.

## 1. Prior art (verdict: nothing pages on a dead Safety input today)

| Mechanism | File:line | Pages on a dead life-safety input? |
|---|---|---|
| Safety `_sensor_unavailable_since` | `safety.py:1044`, stamped `:1592-1599` and swept `:2948-2962` | No. Only a clear-path bookkeeping stamp. |
| `SENSOR_UNAVAILABLE_WINDOW_S = 900` | `safety.py:276` | No. Used only to DROP an unavailable contributor from comfort hazards (`_UNAVAILABLE_DROP_TYPES`, `:285`). Smoke/CO/leak are fail-safe keep (`:283-284`). |
| `count_available_sensors()` / diagnostics status | `safety.py:3313-3348`, exposed `sensor.py:7480` | No. Display attribute `sensors_available` vs `sensors_total`. `get_diagnostics_status` returns "degraded" for both the >=50% and <50% branches (`:3342-3347`) and nothing consumes it as a page. |
| Room `unavailable_entities` sensor | `sensor.py:1834`, `_get_unavailable_entities` `:2069`, attrs `:2081-2084` | No page. Display only; covers room-configured inputs and actuators. The global (Coordinator Manager) smoke/leak lists are not room-config, so they are not in it (inference from the room-scope definition; not traced line by line). |
| `_stuck_signal_nm.py` | `fire_stuck_signal(hass, kind, key, ...)` (signature around `:174-290`), per-(kind,key)/day latch `_LATCHES` (`:48`), optional `severity` name, fail-open (module docstring) | Not used for this. Callers: `coordinator.py:216/231/278`, `room_entities.py:148`, `room_rules_health.py:140`, `crossing_vision.py:1660`, `actuator_reconciler.py:1164`. None concern Safety inputs. Right shape to reuse. |
| `camera_stream_health.py` | `:115-137` (first-`unavailable` stamp `since`, plain-unavailable tracking) and its S1/S2 hold | Camera inputs only. It is the dwell-timer pattern to copy, not code to reuse. |
| Config surface | `safety.py:1441-1447` (`GLOBAL_KEYS`: smoke, leak, AQ, temp, humidity) | There is no gas/CO list; CO only via `global_aq_sensors`. |

Verdict: **REUSE** `fire_stuck_signal` (daily latch, severity, anomaly write, fail-open) as the emit path. **BUILD** one small detector: a per-sensor first-unavailable stamp for ALL configured smoke/leak/gas/CO ids, in Safety's existing tick, independent of any hazard being active. The `_sensor_unavailable_since` dict is only populated for hazard-raising sensors in the sweep (`:2948`), so it cannot be reused as is. Treat a configured id with no state object as unavailable (as `count_available_sensors` does, `:3317-3318`). Producer and consumer: producer = the new dwell timer; consumer = NM page (not display). Per the fire-check rule, this producer should itself carry a zero-fire trip-wire.

## 2. Live Safety config (core.config_entries, 2026-12-02)

Coordinator Manager (`01KJEC3FYPYAGBQKZWC94CR8GR`):
- `global_smoke_sensors` = `binary_sensor.kitchen_smoke_heiman_matter_kitchen_smoke`, `binary_sensor.gas_zigbee_kitchen_gas` (gas filed as smoke; there is no GAS HazardType).
- `global_leak_sensors` = dnguest, upguest, powder, jayabathroom_water_leak_2, kitchen, laundry, `ziribathroom_water_leak_2`.
- `global_aq_sensors` includes `sensor.apollo_air_1_a87420_carbon_monoxide`.
- Room `water_leak_sensor` keys: Guest 1 Bath, Guest 2 Bath, Kitchen, Ziri Bedroom (`..._ziribathroom_water_leak`), Jaya Bedroom (`..._jayabathroom_water_leak`), Jaya Bathroom (`_2`), Laundry, Master Bath Toilet (Shelly flood), Powder.

Config defects found (registry-resolved, not name-guessed):
- `binary_sensor.waterleak_sonoff_zigbee_ziribathroom_water_leak_2` is **not in the entity registry and has no recorder history**. It is a ghost entry in the global list.
- `binary_sensor.waterleak_sonoff_zigbee_jayabathroom_water_leak` (Jaya Bedroom's room key) is a stale duplicate on the same device as the live `_2` (device `a6698314...`). It stays unavailable (MQTT, no state), so Jaya Bedroom's room config watches a dead id.

## 3. Measured unavailable/unknown spells (recorder, 11-24 to 12-02)

Boot events (`homeassistant_start`, UTC): 11-25 04:39, 04:46, 05:30; 11-27 08:43, 17:48; 11-29 22:30; 11-30 20:05, 20:12, 21:04; 12-01 23:56 (10 starts). Note on method: spells begin at shutdown, about 30-60 s before the start event, so "within 5 min of a start event" had to be read as +/-5 min. The first pass misclassified them, so I listed every spell by hand.

Boot transients (all end by themselves):

| Entity (platform) | Spells | Boot-transient p50 / p90 / max |
|---|---|---|
| gas_zigbee_kitchen_gas (mqtt) | 11 boot | 74 s / 108 s / 119 s |
| dnguest, upguest, jaya_2 leak pucks (mqtt) | 10-11 boot each | 79 s / 108 s / 119 s |
| powder, kitchen leak pucks (mqtt) | 10-11 boot each | 78 s / 107 s / 120 s |
| kitchen_smoke_heiman (matter) | 8 spells since pairing 11-26 | 1-2 s mostly, max 50 s (11-27 18:37Z) |
| Shelly flood (toilet) | 2 | 0 s |
| Apollo CO (esphome) | 9, all non-boot | 8-222 s |

Real outages:

| Entity | Start (CST) | End (CST) | Duration | Note |
|---|---|---|---|---|
| gas_zigbee_kitchen_gas, dnguest, upguest, powder, jaya_2 leak pucks (5 together) | 12-01 11:18 | 12-01 18:52-18:54 | **7.6 h** | Same instant for 5 entities, so one cause. Kitchen leak puck was up. Apollo CO (esphome) flapped 3 min at 11:20-12:36 over the same hours. Cause unknown; not investigated. |
| binary_sensor.smoke_sensor_s1_smoke (old Heiman id) | 11-24 22:37 (window start) | 11-26 00:05 (entity deleted) | 25.5 h inside window; **41 days in total** per the card (10-15 to 11-26) | Confirms the card. |
| waterleak_hob_zigbee_laundry_water_leak | 11-24 22:38 | still unavailable | >=7 d in window | Device dead: battery sibling's last long-term stat is **2026-10-19 13:00 CST at 20%**, silent since. About **44 days, undetected**. Likely a dead battery (inference). |
| waterleak_sonoff_zigbee_ziribathroom_water_leak | 11-24 22:38 | still `unknown` | >=7 d | NOT a dead device: its battery reads 100% and reported 12-01 18:59 CST. Sonoff puck publishes the leak state only on a change, so it stays `unknown` after a restart. The other Sonoff pucks (dn, up, jaya_2) recover. |
| waterleak_sonoff_zigbee_jayabathroom_water_leak (stale dup) | 11-24 22:39 | still unavailable | >=7 d | Orphan id (section 2). |

Batteries (current, via device registry sibling entities): Heiman kitchen smoke 100% / 3.0 V (CR123A), dn/up guest 100%, powder 100%, kitchen leak 100%, Jaya `_2` 100%, Ziri 100%, Shelly flood toilet 89%. **Laundry puck: stat history ends at 20% on 10-19.** Apollo CO is wired/USB (battery not applicable).

Zero-fire note: no existing producer has ever paged on any of the above. Zero Safety "sensor unavailable" pages across the 41-day smoke outage, the 44-day laundry outage and the 7.6 h outage.

## 4. Recommendation

| N | Boot transient clears? (max seen 222 s, planner's 20-restart read 433 s) | Real outages caught in window |
|---|---|---|
| 15 min | marginal (433 s = 7 min worst case) | would also page flaps like Apollo's 3-4 min x5 if they chain |
| **1 h** | yes (about 8x margin on the worst 433 s) | 7.6 h group, laundry, ziri-unknown, jaya orphan, and a smoke-sensor outage |
| 6 h | yes | 7.6 h group (just), laundry, ziri-unknown, jaya orphan; NOT a 1-6 h smoke outage |
| 12 h | yes | misses the 7.6 h group |

- **Smoke / gas / CO: N = 1 h.** The kitchen smoke detector is a single point of coverage and its transients are seconds. A 6 h or longer N for smoke is not justified by the data.
- **Water-leak: N = 6 h.** Leak pucks have 100-120 s boot transients and cluster on a shared outage; 6 h still catches the one real group outage and all permanently dead ones.
- Dedup: one coalesced page per cause per day (list the entity_ids) via the `fire_stuck_signal` daily latch; re-page at most weekly for a still-dead sensor. Without that, 3 permanently dead sensors would produce about 30 pages a month. Page both `unavailable` and `unknown`, because Ziri's `unknown` hid a never-published state, and also configured ids with no state object (the ghost `ziribathroom_water_leak_2`).
- Severity: HIGH for smoke/gas/CO, MEDIUM-HIGH for leak. The fleet rule (NM digest vs push) is outside this audit.
- Discriminator for page copy: if the device's battery sibling is alive, say "reports battery but no leak state" (Ziri case); if the sibling is also dead, say "device silent, check battery" (laundry case).

Estimated page count at these N, from this 8-day window, which holds one real outage event (small sample; low confidence): about 1 coalesced outage page per 8 days, so **about 3-4 per month** in steady state once the three dead sensors are fixed, plus first-day pages for each dead sensor until fixed (3 now: laundry, ziri-unknown, jaya orphan; plus the ghost). Before the 11-30 smoke-id swap it would have paged about 1 h after the 10-15 loss and weekly after, instead of being silent for 41 days.

## 5. Open items for the operator (config, not code)

1. Remove the ghost `waterleak_sonoff_zigbee_ziribathroom_water_leak_2` from `global_leak_sensors`; decide Ziri's real entity (`..._ziribathroom_water_leak` is the live device but stays `unknown` until a wet/dry event).
2. Point Jaya Bedroom's room `water_leak_sensor` at `..._jayabathroom_water_leak_2` (the live id), or delete the stale duplicate.
3. Laundry leak puck: replace the battery (last report 10-19 at 20%).
4. Gas is still filed in the smoke list; a gas alarm pages as SMOKE (already on the card).

## Falsification checks done

- "Nothing pages on dead inputs": grepped `safety.py` for `unavailable|unknown`; every hit is clear-path bookkeeping or the display counter. No `fire_stuck_signal` call in `safety.py` (callers listed above come from a repo-wide grep).
- "Boot transients are short": all 10 boots checked; no boot-aligned spell exceeded 120 s on mqtt entities. The 433 s figure comes from the cited planner doc, not re-measured.
- Retention limit stated, not worked around: no entity-level long-window spell data exists beyond 7 days; battery long-term statistics used as a proxy for the laundry puck.
