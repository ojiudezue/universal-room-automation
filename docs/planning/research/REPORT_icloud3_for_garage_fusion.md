# iCloud3 (gcobb321) research report - garage auto-open/close fusion input

Date: 2026-12-20 (CST). Read-only. All 36 chapters under
`/private/tmp/claude-501/s/453826036758/scratchpad/research/icloud3_docs/docs/chapters/` were read end to end
(5_config-form-fields.md is a near-duplicate of 5_parameters-list.md; 9_index.md is a stale TOC pointing at old
chapter names). Source verified in `/private/tmp/claude-501/s/453826036758/scratchpad/research/icloud3/custom_components/icloud3/`
(manifest `version` 3.8.4, last commit Sat Dec 19 2026). Chapter paths below are abbreviated to the file name;
source paths are relative to `custom_components/icloud3/` (abbrev. `src/`).

## Bottom line

iCloud3 is a polling-based **phone-position-to-distance/ETA** tracker. It contributes exactly three useful things for a
garage decision: (1) a Waze-based travel time / ETA to Home, (2) a Towards/AwayFrom direction derived by comparing the
distance at consecutive polls, (3) a `went_3km`/`max_distance` "was really driving" latch. It has **no car, Bluetooth,
CarPlay, motion-activity, or speed/heading signal** (section 2). Its fastest cadence is a 15-second floor on a 5-second
loop, and the Apple data it polls is not instantaneous. It is an iPhone/iPad/Watch-only tool, needs an Apple ID
password + 2FA with ~90-day reauth, and is not in the HACS default list as far as I could determine. For an
arrival-by-car fusion, it is a derived-from-position signal we can already compute from the HA Companion app's
device_tracker, plus a Waze ETA we do not have.

## 1. Data sources

### From Apple (Find My / FamShr), per device
Raw location dict, shown in the source docstring (`src/apple_acct/icloud_data_handler.py:182-186`):
`isOld, isInaccurate, altitude, positionType ('Wifi' etc.), latitude, longitude, floorLevel, horizontalAccuracy, locationType,
timeStamp (ms), locationFinished, verticalAccuracy`. Device-level fields consumed: `batteryLevel, batteryStatus,
deviceStatus (201 = offline), lowPowerMode, lostModeCapable, deviceClass, rawDeviceModel`
(`src/const.py:631-643`; `src/apple_acct/apple_acct_device.py:260-265, 415, 496-498`). Accuracy comes from
`horizontalAccuracy` (`apple_acct_device.py:347`); 9999 if absent.
- **No speed, course/heading, or activity field** is in the Apple payload as shown or parsed (grep for speed/course/
  heading across `src/` returns nothing relevant).
- One request locates **all** devices in the Family Sharing list, not just the requester (3_apple-acct.md:340-343).
  Per account the user may restrict to "owner's devices only" (`Locate All Devices`, 3_apple-acct.md:344-358;
  5_parameters-list.md:61).
- Apple data is polled, not pushed (`manifest.json` `iot_class: cloud_polling`). Staleness is real: `Old Location
  Threshold` default 3 min (`src/const_config.py:292`), `GPS Accuracy Threshold` default 100 m (`const_config.py:294`);
  locations older/worse are discarded (5_parameters-list.md:296-299).

### From the HA Companion (Mobile App)
Reads the app's `device_tracker` entity (state, lat/lon, `gps_accuracy`, `altitude`, `vertical_accuracy`;
`src/mobile_app/mobapp_data_handler.py:75-80, 434-479`), plus three app sensors found via the entity registry:
`last_update_trigger` (iOS) / `last_update` (Android), `battery_level`, `battery_state`
(`src/mobile_app/mobapp_interface.py:341-356`). Monitored every 5 s (1_mobile-app.md:9; `icloud3_main.py:280`).
- Triggers it understands (from iOS `LocationTrigger.swift`, `src/const.py:567-600`): Background Fetch, Geographic/iBeacon
  Region Entered/Exited (mapped to Enter/Exit Zone), Significant Location Change/Update, Periodic, Signaled, Manual,
  Launch, Initial, Push Notification (location request). Zone enter/exit triggers are the fast path.
- A `speed` attribute appears in a docstring example of the app's tracker attrs (`mobapp_data_handler.py:43`), but
  **nothing reads it** (only hit for `speed` in the code besides comments).
- iCloud3 can also push a "request location" notification to the app (2_event-log.md:64; 8_service-calls.md:40).
- Without the app: no reaction to zone enter/exit until the next poll, no battery, no significant-change (1_mobile-app.md:36-44).

### Combination / who wins
Newest timestamp wins, ties and errors go to iCloud: `src/apple_acct/icloud_data_handler.py:457-477`
(`_AADev.location_secs >= _Device.mobapp_data_secs or old_loc_cnt > 0` -> iCloud; else MobApp). Poor-accuracy data on either
side is rejected first (`:452-455`; `mobapp_data_handler.py:75-100, 219-221`). Data-source mode config: ICLOUD & MOBILE APP
(default) / ICLOUD ONLY / MOBILE APP ONLY (5_parameters-list.md:292-295). Docs say Apple locate is "preferred" over
Mobile App request because the app may be asleep (6_tracking-issues.md:11-12). MobApp `periodic`/`signaled` triggers are
forcibly rejected as redundant when iCloud is also a source (`mobapp_data_handler.py:141-157`), and while driving, signaled
triggers (about every 5 min, `:232`) are discarded before next-update if moving away or moved < 1 km
(`const.py:353` `MOBAPP_TRIGGER_MIN_MOVED_KM = 1`). So the HA app's own driving updates are throttled by design.
Enter/Exit-zone triggers are never throttled that way.

## 2. Car / Bluetooth / CarPlay / activity / motion state: NO

Evidence: case-insensitive grep of all `*.py` for `bluetooth|carplay|automotive|driving|vehicle|activity|motion|cycling|
walking|speed|course|heading|bearing|ssid|connection_type|geocoded` found only: (a) comments saying "driving" as a
heuristic (`determine_interval.py:192,283`; `mobapp_data_handler.py:232`; `device.py:1256`), (b) the "zone activity log"
CSV feature, (c) `waze_route_calc_ic3.py:68` a commented-out Waze vehicle type, (d) Apple `AirTags`/`AirPods` device-class
labels. There is no read of the Companion app's activity, connection-type, SSID, Bluetooth, or CarPlay sensors. "Driving" is
**inferred** from distance: `went_3km` is set when the device has been >= 3 km from Home (`determine_interval.py:192-196`,
`device.py:197`), cleared on zone exit from Home (`determine_interval.py:230-232`). The docs sample uses `max_distance > 3
miles` the same way ("probably driving rather than ... walking around the neighborhood", 8_sample-automation-scripts.md:22).

## 3. Update cadence and Apple limits

Loop: HA calls it every 5 s (`icloud3_main.py:280`); per-device Apple polls are scheduled by `determine_interval.py`.
**Actual interval ladder in v3.8.4 code (`src/tracking/determine_interval.py:199-323`)**, not-in-zone, location good:
- Needs info (direction unknown): 150 s (`:273-275`)
- < 2 km and AwayFrom: old-location-threshold (3 min default) (`:277-279`)
- < 2 km and `went_3km` (driving home): **15 s** (`:281-283`); < 2 km otherwise: 60 s (`:285-287`)
- < 3.5 km: 90 s; Waze time > 5 min: waze_time x travel_time_factor; < 5 km: 120 s; < 8 km: 180 s; < 12 km: 300 s; < 20 km: 600 s;
  < 40 km: 900 s; > 150 km: 3600 s; else calc (`:289-323`)
- Default `travel_time_factor` .5 (`const_config.py:296`, UI 1/4..3/4 of travel time, 5_parameters-list.md:306-311).
- AwayFrom over 3 km with no Waze doubles the interval (`:330-337`); interval <= 60 s is never multiplied (`:367-368`).
- Mobile-app-triggered updates in 30-180 s are bumped to 180 s (`:348-353`). Max interval default 240 min, range 15-480
  (`const_config.py:288, 347`). Exit-zone interval default 3 min, range .5-10 (`const_config.py:290, 348`; used at
  `determine_interval.py:225-228, 238-243`). In-zone interval default 120 s for iPhone, 15 s for Watch/no-app
  (`const.py:213-224`). Stationary zones: default 30 min in-zone, 5-60 range (`const_config.py:323, 362`).
- **Doc/code disagreement:** 9_tech-info.md:10-37 lists a different, older ladder (15 s under 2.5 km, 30 s under 3.5 km,
  "near_zone 15 s"). The code above is what runs; I found no `near_zone` interval branch in `determine_interval.py`.
  Treat the doc table as stale.
- "Near home" / track-from-zone: Track-from-Zones computes the same sensors per extra zone (7_track-from-zone.md). The primary
  sensors switch to another zone only within 8 km of it and going towards it (7_track-from-zone.md:26-29;
  `CONF_TFZ_TRACKING_MAX_DISTANCE: 8`, `const_config.py:297`). There is also a "refresh" path for the last mile
  (`device.py:1185-1197`: next update <= 15 s, location older than 15 s, going towards, `went_3km` -> force a fresher location).
- Nearby devices: results of a device within a small distance are copied to others to avoid extra Waze/Apple calls
  (`determine_interval.py:1347-1440`; 5_parameters-list.md:300). v3.8.4 adds "Together" groups of co-traveling devices
  (release_notes_v3.8.4.md item 4; `src/tracking/together.py`).
- Waze: ETA/distance via Waze route service, local history DB in 100 m cells (5_waze.md:7). Default on.
- Apple limits: Apple counts requests (9_tech-info.md:5), login throttled with 503 (3_apple-acct.md:179-187, 363-389);
  Apple refuses locate with 450 and iCloud3 re-auths with a minimum gap (`src/apple_acct/apple_acct.py:78-114,144-146,760-791`).
  Trust token about 30 min, password re-sent when token expires (3_apple-acct.md:456-465); account re-auth about every 90 days
  (3_apple-acct-auth.md:5). Apple emails you on each password login (3_apple-acct.md:207-222). Docs say nothing on iOS 17/18
  specifics; grep for iOS version strings in the repo found nothing. Unknown beyond that.
- Latency honesty: the docs themselves state Apple locate can return an old location if devices are slow to locate
  (3_apple-acct.md:351) and that even good setups miss zone exits occasionally (6_tracking-issues.md:30-55). The sample garage
  automation is advertised "reliable as long as I have a good cell signal and the GPS accuracy is within limits"
  (8_sample-automation-scripts.md:33).

## 4. Sensors / attributes that matter for "arriving by car"

Creatable sensors (5_sensors.md:39-80; field list 5_parameters-list.md:445-487; definitions `src/const_sensor.py:231-290`):
- `_home_distance` (always created): Waze **driving** distance as state, attrs `calculated_distance` (straight line),
  `waze_route_distance`, `max_distance`, `went_3km`, `distance (meters)`, `distance_to_zone_edge (meters)`, and per-other-device
  distance (`const_sensor.py:261-275`; 8_attributes.md:41-49: the state is Waze driving distance, the nearby-device attribute is
  straight-line).
- `_zone_distance`, `_dir_of_travel` (Towards / AwayFrom / inZone / inStatZone / FarAway / unknown; `determine_interval.py:1116-1146`,
  `const.py:76-84`) with attrs travel_time, arrival_time.
- `_travel_time`, `_travel_time_min`, `_travel_time_hhmm`, `_arrival_time` (Waze ETA to Home) (5_sensors.md:52-57).
- `_moved_distance` (attrs moved from/to time, dir_of_travel, gps), `_interval`, `_next_update`, `_last_update`, `_last_located`,
  `_trigger` (last action that caused an update; "Exit Zone", "Bkgnd Fetch", etc.), `_zone`, `_zone_fname`, `_zone_datetime`,
  `_gps_accuracy`, `_altitude`, `_vertical_accuracy`, `_battery`, `_battery_status`, `_info` (5_sensors.md; 5_parameters-list.md:445-487).
- device_tracker attrs: location_source, trigger, zone, last_zone, home_distance, zone_distance, max_distance, calc/waze
  distance, distance_to_devices, next_update, last_timestamp (`src/device_tracker.py:538-559`).
- Direction is **derived from the change in distance (or Waze time) between two consecutive polls** (`determine_interval.py:1109-1146`),
  with a "last 3 were Towards and < 2 km and `went_3km`" override against GPS wobble (`:1148-1154`). It is not speed or heading.
  No speed sensor exists. At the 15 s floor, direction is at best a 15 s-resolution delta.
- Most useful for arrival-by-car: `_travel_time_min` (Waze ETA, the one thing HA lacks), `_dir_of_travel` = Towards,
  `max_distance` / `went_3km` (was far and driving), `_trigger`, `_last_located` (freshness), `_gps_accuracy`.
  For "just left by car": zone Home -> Away plus `_trigger` = Exit Zone (`mobapp_data_handler.py:184-211`), then distance growing.

## 5. Family Sharing / non-iPhone devices

- Tracks iPhone, iPad, Apple Watch, Mac, iPod, AirPods (inactive) via Family Sharing list and/or HA Mobile App
  (1_highlights.md:4; 3_devices.md; 5_parameters-list.md:196-205). Multiple Apple accounts supported
  (1_highlights.md:30; 3_apple-acct.md:327-352). Family members' devices are located when Location Sharing is on
  (3_apple-acct.md:316-325).
- Tracking Mode: Track (actively polled: iPhone, Watch), Monitor (iPad, Mac: updated when a tracked device updates), Inactive
  (AirPods, other) (1_installing.md:196-201).
- Watch: tracked via Family Sharing only (no location from the Watch app), short in-zone interval recommended (15 min or less
  per doc; default 15 s in code) (3_apple-acct.md:251-262; 1_mobile-app.md:59-61).
- **AirTags: cannot be tracked** (3_apple-acct.md:264-266). Source only labels the model (`apple_acct_device.py:148-150`).
- **Android: not supported as a tracked device in docs** ("iPhones, iPads and Apple Watches", 1_highlights.md:4;
  README.md:24). The source has partial Android-aware strings for battery state and the `last_update` sensor name
  (`const.py:538`; `mobapp_interface.py:346`), but there is no Apple data for an Android phone and no documented Android flow.
  Treat as not supported.

## 6. Built-in garage examples (quotes)

1_installing.md:249: "Opening your garage door when you get home or closing it when you leave."
8_sample-automation-scripts.md:3: "...these show how I open my garage door when I arrive home." Hardware: ESP32/ESPHome with
`switch.garage_door`, `cover.garage_door`, `sensor.garage_door_distance` (:7-9). Goals include "Open the garage door when I arrive
home... Close it if everyone is far away from Home" (:25-30).
Arrive trigger (:81-89 and YAML :92-115): state trigger on `sensor.gary_iphone_zone_name` to `Home`, **or**
`numeric_state sensor.gary_iphone_home_distance below 0.35` (miles), **condition** `home_distance` attribute `max_distance` above 3
(miles). Safeguards in `script.garage_door_open` (:262-306): HA running more than 2 min (`ha_started_flag`), door closed for 2 min,
and `sensor.someone_home` is not `AllFarAway`. Leave trigger (:121-161): zone_name Home -> Away, HA up 2 min, `home_distance` > 0.1.
Close scripts check door open for 15 s. Also close at 20:00 and when `someone_home` goes AllAway/AllFarAway (:379-452).
Note the example is pure position: no car, no speed, no confidence fusion.

## 7. Install requirements and gotchas

- HA minimum `2025.3` (`hacs.json`); Python deps `srp, fido2>=1.1.3, curl_cffi` (`manifest.json`); domain `icloud3`;
  `iot_class: cloud_polling`; after_dependencies include lovelace, recorder, ios, zone, mobile_app (`manifest.json`).
- Apple ID **username + real password** (app-specific passwords unsupported, 3_apple-acct.md:244-248; 6_apple-acct-issues.md:9)
  plus 2FA: push code, text, or YubiKey (3_apple-acct-auth.md:12-22). Reauth about every 90 days; other family members' accounts need
  their trusted device or a text-method workaround (3_apple-acct.md:327-336). A dashboard card for reauth exists (v3.8.0+,
  3_apple-acct-auth.md:67-96).
- Apple throttling: 503 SRP and 450 locate refusals; do not restart/re-enter repeatedly (3_apple-acct.md:363-389). Do not run the
  built-in HA iCloud integration or another tool on the same Apple ID (3_apple-acct.md:376).
- Location Sharing must be on and visible in Find My > People on each phone (3_apple-acct.md:316-325). Phone replacement changes
  Apple device_id and needs re-pairing (3_apple-acct.md:393-421).
- Distribution: docs say "available on the HACS" (1_installing.md:20) and HA 2026.11 replaced HACS with Marketplace
  (1_installing.md:82; `src/support/marketplace.py:7-9`). `marketplace.py:11-13` labels `gcobb321/icloud3` "(catalog repository)".
  README badge says "Marketplace" (README.md:5). A web search found no evidence of HACS default-list membership; secondary sources
  call it a custom repository, so I could not determine current default-list status. Treat as unknown. (Memory notes the house runs
  the built-in Marketplace.)
- Housekeeping noise: creates its own dashboard, event-log custom card in `/www`, a `.storage/icloud3*` config + cookie store, and many
  entities per device (excludable, 5_sensors.md:87-106). Sensor `_2` suffix collisions are a documented hazard
  (6_apple-acct-issues.md:54-66).
- Single maintainer; project is actively released (v3.8.4 on 2026-12-19).

## Could not determine

- Whether iCloud3 is in the HACS/Marketplace default catalog (conflicting: "catalog repository" wording in source vs
  secondary sources saying custom).
- Real-world latency of Apple's refresh vs the 15 s interval (no measurement in the docs; claim "real close = 15 s" is a polling
  schedule, not an observed data-freshness figure).
- iOS 17/18-specific Apple behavior (nothing in docs/source).
- Whether Apple's response ever contains speed/heading (code never reads such a field; I did not inspect raw payloads).
