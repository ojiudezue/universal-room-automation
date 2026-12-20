# Home Assistant Companion App: sensor catalog, commands, and value for URA

Generated Sun 2026-12-20 (CST) by a read-only docs pass. Source: local shallow clone at
`/private/tmp/claude-501/s/453826036758/scratchpad/research/companion.home-assistant/docs/`.
All 57 files were opened; the three big ones (core/sensors.md, core/location.md,
notifications/commands.md) were read line by line. Files with no sensor/commands content
(iOS-widgets, ios-reminders-sync, sounds, theming, most of live-activities, errors, networking,
beta-cleaning) were read or skimmed for relevance only.

**Scope caveat.** This is a docs-only pass. I did NOT read URA's
`PRESENCE_ARCHITECTURE_STATE_OF_PLAY.md` (1268 lines) or `SENSOR_FLEET_CLASSES.md` completely, so Part C
is NOT reconciled with what URA already consumes (Bermuda/IRK, geofence arrival, PersonPhoneLeftBehind,
etc.). Treat Part C as "what the app offers and how it maps to a job", and run the Institutional
Context and Prior-art scan before any card. Nothing here was validated against the operator's live
phones or HA.

Citation shorthand: `S` = core/sensors.md, `L` = core/location.md, `C` = notifications/commands.md,
`W` = wear-os/sensors.md, `WO` = wear-os/wear-os.md, `AA` = android-auto/android-auto.md,
`SH` = integrations/siri-shortcuts.md, `EV` = integrations/app-events.md, `DH` = data-handling/data-handling.md,
`TS` = troubleshooting/setup.md, `UL` = integrations/universal-links.md, `IDX` = core/index.md. Format `S:123` = line 123.

---------------------------------------------------------------------------------------------------

## Part A. Catalog

### A0. Global behaviour that applies to every sensor

- **Android update model.** All sensors poll on a 15-minute worker plus event-driven updates where
  stated per sensor; a low-priority foreground notification is created during the worker (S:103).
  Setting "Sensor Update Frequency": Normal / Fast While Charging / Fast Always (1 min); needs app
  restart (S:105).
- **Android defaults.** Most disabled; enabled by default: `battery_level`, `battery_state`,
  `charger_type`, plus anything granted permission during onboarding (S:99, DH:27). Sensors needing
  permissions cannot be enabled remotely from HA; the app posts a notification and the user must grant
  (DH:125). "Remotely control app & device" is per-server and ON by default; when OFF, sensor enabling
  from HA and device-control commands are ignored (DH:113-135).
- **iOS update model.** Sensors update only on: location change, periodically while foreground,
  pull-to-refresh, iOS-scheduled background fetch, "Update Sensors"/"Send Location" shortcut, push
  notification command; with Local Push (2022.6+) also periodic (S:30). Not all sensors are enabled
  by default since 2025.5 (S:35). When not foreground, sensor updates are tied to location updates, so
  location must be "Always" (TS:178). Background frequency is iOS-throttled by an opaque usage score
  (TS:180).
- **iOS multi-server.** Per-server sensor list; "Sensors Sent: None/All" (S:14-22). Android: per-sensor
  per-server toggles (S:24).
- **Location-gated.** On iOS none of the sensors work if location is disabled; on Android some do
  (L:22).
- **Android flavors.** `minimal` (no Play Services) lacks Activity sensors and all location tracking
  (core/android-flavors.md:10; IDX:131-195 table).
- **Wear OS.** Subset of Android sensors, no per-sensor settings (W:13).

### A1. Android phone/tablet (full flavor unless stated) - sensors and binary sensors

"Default" = disabled unless noted. "Perm" = special permission documented. Cadence = documented
update trigger. Entity suffix is shown where the docs name it; otherwise the docs heading is used and
the real entity_id suffix is **not stated in the docs**.

| Sensor / suffix | Reports (state; attributes) | Update trigger / cadence | Perm | Cite |
|---|---|---|---|---|
| `binary_sensor.interactive` | device interactive (screen on/off typically; varies by device) | immediate on change | none | S:112, 771-774 |
| `binary_sensor.doze` | in doze; attr `ignoring_battery_optimizations` | immediate | none | S:111, 650-652 |
| `binary_sensor.power_save` | power-saver mode on | immediate | none | S:114, 968-970 |
| `binary_sensor.nfc_state` | NFC adapter enabled | immediate | none | S:113, 859-862 |
| Activity sensors (detected activity) | `in_vehicle`, `on_bicycle`, `on_foot`, `running`, `still`, `tilting`, `walking`, `unknown`; attr `confidence` (Google Activity Recognition) | not stated | ACTIVITY_RECOGNITION; full flavor only | S:115, 188-198 |
| Sleep Confidence | Google Sleep API confidence | ~every 10 min | ACTIVITY_RECOGNITION (implied; Sleep API) | S:200-201 |
| Sleep Segment | Google Sleep API segment | ~once a day | same | S:200-201 |
| `binary_sensor.android_auto` | connected to Android Auto; attributes give "specific type of connection" (values not listed) | not stated | none stated | S:116, 203-205 |
| Car sensors: `car_battery`, `car_charging_status`, `car_ev_connector`, `car_fuel`, `car_fuel_type`, `car_name`, `car_odometer` (m), `car_range_remaining` (m), `car_speed` (m/s) | car data; state `unknown` plus `status` attribute when unsupported; `unavailable` unless HA app was started on the car screen this connection | not stated | none stated; AA/AAOS only | S:125, 513-534; AA:78-95 |
| Android OS: `android_os_version`, `android_os_security_patch` | OS release / patch | not stated | none | S:117, 207-214 |
| App data (sent/received) | bytes since reboot (Traffic Stats API) | not stated | none | S:118, 216-218 |
| App importance | `cached` / `foreground` / `foreground_service` / `service` / `visible` / `gone` etc. | on any other sensor update | none | S:119, 221-236 |
| `sensor.app_memory` | memory used; attrs free/available | not stated | none | S:120, 239-241 |
| App usage: `app_inactive` (binary), `app_standby_bucket` (`active`/`frequent`/`rare`/`restricted`/`working_set`/`never`) | how Android throttles the app | not stated | usage stats | S:121, 244-255 |
| Audio: `audio_mode` (`normal`, `ringing`, `call_redirect`, `communication_redirect`, `in_call`, `in_communication`, `assistant_conversation`, `unknown`) | audio mode | normal interval | none | S:378 |
| `is_headphones` | wired/BT headset connected | immediate | none | S:379 |
| `is_mic_muted` | mic muted | immediate (Android 10+) | none | S:380 |
| `is_music_active` | playing music | normal interval | none | S:381 |
| `is_speakerphone_on` | speakerphone | immediate (Android 10+) | none | S:382 |
| `ringer_mode` | `normal`/`vibrate`/`silent` (always `silent` with DND on Android 9+) | immediate | none | S:383 |
| `volume_level_*` (accessibility, alarm, assistant [Android 17+], call, dtmf, music, notification, ring, system); attrs `min`,`max` | stream volume | normal interval or on change | none | S:384-406 |
| Battery: `battery_level`, `battery_state`, `charger_type`, `is_charging`, `battery_health`, `battery_power` (W), `battery_temperature`, `battery_cycle_count` (Android 14+), `remaining_charge_time` (min, Android 9+) | battery data | `battery_state`/`charger_type`/`is_charging` on plug/unplug; others on any sensor update or low-battery event | none | S:413-425 |
| Bluetooth connection (count) | state = number of connected BT devices; attrs `Connected Paired Devices`, `Connected Not Paired Devices`, `Paired Devices` (entity suffix not stated) | immediate on BT state change | BT (not stated) | S:437-445 |
| `bluetooth_state` (binary) | BT on/off | immediate | none stated | S:445 |
| BLE Transmitter | broadcasts an iBeacon; attr = current UUID-Major-Minor; settings: UUID, Major, Minor, power Ultra Low/Low/Medium/High, advertise mode Low Power 1Hz / Balanced 3Hz / Low latency 10Hz, measured power @1m, "transmit only on Home WiFi SSIDs"; toggle via `command_ble_transmitter` | continuous while on | BT advertise | S:447-462; C:167-259 |
| Beacon Monitor | scans iBeacons; state = monitoring or not; attrs = beacons in range + distance; settings: scan period/interval, filter iterations, RSSI multiplier, UUID filter; foreground "Beacon Monitor Scanning" notification | on each new distance measurement | BT scan/location | S:464-471 |
| `sensor.current_time_zone` | tz; attrs `in_daylight_time`, `time_zone_id`, `time_zone_short`, `uses_daylight_time` | not stated | none | S:126, 589-598 |
| `sensor.current_version` | app version | not stated | none | S:127, 600-602 |
| Display: screen brightness (attr: auto-brightness), screen off timeout (ms), screen orientation (immediate on change when screen on), screen rotation (0/90/180/270) | display state | as stated | none | S:604-620 |
| Dynamic color: accent color (`rgb_color` attr), tonal palette | theme colors (Material 3) | not stated | none | S:628-648 |
| `sensor.do_not_disturb` | `off`/`priority_only`/`total_silence`/`alarms_only`/`unavailable`/`unknown` | immediate | none (reading) | S:130, 623-625 |
| `sensor.geocoded_location` | address string; attrs Location, Name, Country, ISOCountryCode, AdministrativeArea, SubAdministrativeArea, PostalCode, Locality, SubLocality, Thoroughfare, SubThoroughfare, phone, premises, url | with sensor update; with location updates in full flavor if "sync with location" is on (default off); min accuracy 200 m | fine/background location | S:131, 666-692 |
| Health Connect (36 sensors, `health_connect_*`: steps, distance, floors, elevation, hydration, heart rate, HRV, resting HR, SpO2, respiratory rate, BP, glucose, temps, weight/body composition, calories, VO2max, and sleep: duration/start/end/light/deep/REM/awake/awake_in_bed/out_of_bed/unspecified/unknown) | last 30 days data; `health_connect_sleep_duration` has `stageTypes`,`stageStartTimes`,`stageEndTimes` | not stated | Health Connect permissions; Android 9+ Play Store, Android 14+ all | S:132, 696-747 |
| `binary_sensor.high_accuracy_mode` | HA mode active; appears only after first enabled | immediate | none | S:133, 749-750 |
| `sensor.high_accuracy_update_interval` | interval seconds | immediate | none | S:134, 752-753 |
| `sensor.hinge_status` (BETA) | `closed`/`partially_open`/`fully_open` (Android 11+, foldables) | immediate, background too | none | S:135, 755-767 |
| Keyguard sensors | device locked / password set / requires password (entity names not stated) | periodic sensor interval | none | S:136, 776-779 |
| `sensor.last_reboot` | UTC timestamp; attrs `Local Time`, `Time in Milliseconds`; 1 min deadband | normal interval | none | S:137, 795-802 |
| `sensor.last_update` (Last Update Trigger) | intent that caused last send; supports registered custom intents that become `android.intent_received` events | on update | none | S:138, 805-810; EV:26 |
| `sensor.last_used_app` | package name of last used app; label attr | normal interval | usage stats (Android 6+) | S:139, 830-833 |
| `sensor.light` | ambient lux | normal interval + other sensor updates | none | S:140, 835-837 |
| Mobile data: `mobile_data`, `mobile_data_roaming` | on/off | not stated | none | S:141, 839-846 |
| `sensor.next_alarm` | UTC time of next alarm, `unavailable` if none; attrs `Local Time`, `Package`, `Time in Milliseconds`; optional package allow-list (default off) | as soon as alarm scheduled | none | S:142, 848-856 |
| Notification sensors: Last Notification, Last Removed Notification, Active Notification Count, Media Session | contents/attrs of other apps' notifications (title, text, package, category, post_time, ...); media session state/attrs; allow-list required or must be explicitly disabled (battery) | active count: with other sensor updates; media session: normal interval | Notification listener access | S:143, 864-912 |
| Phone: Data network type | radio tech of data SIM | not stated | none stated | S:144, 931-938 |
| Phone: `phone_state` | `idle`/`ringing`/`offhook` | immediate | READ_PHONE_STATE | S:941-944 |
| Phone: Signal strength | dBm; attrs quality, ASU; may be stale from power saving | not stated | none stated | S:946-949 |
| `sensor.pressure` | barometric hPa | normal interval | none | S:145, 973-977 |
| `sensor.proximity` | reading, or `near`/`far` | normal interval | none | S:146, 982-984 |
| `sensor.public_ip` | public IP via ipify (third party) | normal interval | none | S:147, 987-989; DH:63 |
| `sensor.sim_1`, `sensor.sim_2` | carrier; attrs Carrier Name, ISO Country Code, MCC, MNC, Carrier ID, Is Opportunistic, Data Roaming | on network change | READ_PHONE_STATE | S:148-149, 536-551 |
| `sensor.steps` | steps since reboot (use utility_meter for daily) | normal interval | ACTIVITY_RECOGNITION | S:150, 926 |
| `sensor.internal_storage`, `sensor.external_storage` | % free; attrs free/total | normal interval | none | S:1002-1017 |
| Traffic stats (total/mobile rx/tx) | bytes since reboot | not stated | none | S:152, 1020-1022 |
| Wi-Fi: `wifi_connection` (SSID), `bssid`, `frequency`, `wifi_ip_address`, `link_speed`, `signal_strength` (RSSI), `wifi_state`, `transport_type` (attr: metered), `hotspot_state`, `ip6_addresses` | Wi-Fi state; `bssid` has optional MAC-to-friendly-name rename settings (off by default) | on network state change | Background or Fine Location | S:153, 571-587 |
| `work_profile` | work profile active | not stated | none | S:154, 1025-1027 |
| Wear OS-only (see A3), Meta Quest `binary_sensor.in_use` | headset worn | immediate | none | meta-quest/meta-quest.md:33 |

### A2. iOS / iPadOS (and macOS where noted)

| Sensor | Reports | Trigger / cadence | Perm / note | Cite |
|---|---|---|---|---|
| `sensor.battery_level`, `sensor.battery_state` (`Charging`/`Not Charging`/`Full`; attr `Low Power Mode`) | battery | iOS update model (A0); Shortcuts "Charger" automation + "Update location" forces immediacy | none | S:41-42, 409-410; SH:190 |
| `sensor.bssid` | AP MAC; `Not Connected` off Wi-Fi | iOS update model | location "Always" (SSID access) | S:43; networking.md:40 |
| `sensor.ssid` | Wi-Fi name; `Not Connected` | same | same | S:48 |
| `sensor.connection_type` | `Wi-Fi`/`Cellular`/`No Connection`; attr `Cellular Technology` (4G/3G/2G...); macOS attrs `Name`,`Hardware Address` | same | none | S:44, 554-569 |
| `binary_sensor.focus` | whether Focus is on (which Focus: not stated); fails if HA is in Allowed Notifications | iOS 2021.10+ | none | S:45 |
| `sensor.geocoded_location` | same attrs as Android plus TimeZone, AreasOfInterest, Ocean, InlandWater; option to use active Zone name | location updates | location | S:46, 666-694 |
| `sensor.last_update_trigger` | cause: Manual, Launch, Periodic, Significant Location Change, Geographic Region Entered/Exited, Push Notification, Background Fetch, Siri, iBeacon Region Entered, Registration, Signaled | each update | none | S:47, 812-828 |
| `sensor.storage` | attrs Available, Available (Important), Available (Opportunistic), Total | iOS model | none | S:49, 991-1000 |
| `sensor.activity` | `Stationary`/`Walking`/`Running`/`Automotive`/`Cycling`/`Unknown`; attrs `confidence` Low/Medium/High, `types` (state = first of multiple) | iOS model | Motion | S:55, 171-186 |
| `sensor.app_version` | app version | iOS model | none | S:56 |
| Pedometer: `sensor.steps`, `distance` (m), `average_active_pace`, `floors_ascended`, `floors_descended` | since local midnight (pace unit stated two ways: m/s at S:58, s/m at S:922) | iOS model | Motion | S:58-62, 914-923 |
| `sensor.pressure` | barometer hPa via CMAltimeter | iOS model | Motion | S:974-979 |
| Apple Health sensors (all off by default; 4 value types: totals since midnight, most recent reading in a window, last night's sleep, activity rings) | `health_steps`, `walking_running_distance`, `active_energy`, `resting_energy`, `flights_climbed`, `exercise_time`, `vo2_max`, `move_goal`, `exercise_goal`, `stand_hours`, `stand_goal`; body: `weight`, `body_fat_percentage`, `lean_body_mass`, `height`; heart: `heart_rate` (24 h window), `resting_heart_rate`, `walking_heart_rate_average`, `heart_rate_variability`, `blood_pressure_systolic/diastolic`; `water`; `respiratory_rate`, `blood_oxygen`; sleep: `sleep_duration`, `in_bed`, `awake`, `core_sleep`, `deep_sleep`, `rem_sleep` (LAST NIGHT only; night = 6 PM to 6 PM; unchanged all day); vitals: `body_temperature`, `basal_body_temperature`, `blood_glucose` | regular updates + iOS wakes the app on new Health data, batched, max one update per 30 s; keeps old value while phone locked | Health permission per type; denied reads as `unavailable` | S:57, 258-370 |
| `binary_sensor.camera_motion` | front-camera motion (foreground only); attrs Frame Rate, Area Threshold, Clear Delay, Last Changed Ratio, Last Motion | frame-based | Camera | S:59, 473-491 |
| `sensor.camera_stream` | `streaming`/`idle`; attrs Stream URL, Port, Clients; serves MJPEG | while enabled | Camera | S:60, 493-511 |
| `sensor.hinge_angle`, `sensor.hinge_status`, `sensor.pose` | folding iPhone geometry, only while app open | app open | none | S:64-68, 755-769, 952-965 |
| Kiosk sensors: `binary_sensor.kiosk_mode`, `sensor.kiosk_brightness`, `binary_sensor.kiosk_screensaver`, `sensor.kiosk_volume` | kiosk state | kiosk | none | S:66, 781-793 |
| `sensor.location_permission` | current iOS location permission | iOS model | none | S:67 |
| `sensor.sim_1`, `sensor.sim_2` | carrier; attrs incl. Current Radio Technology, Allows VoIP | iOS model | none | S:69-70, 536-551 |
| `sensor.watch_battery_level`, `sensor.watch_battery_state` | 1 paired Apple Watch battery; needs a HA complication on the watch face | complication refresh | none | S:72-73 |

macOS-only (not relevant to phones; listed for completeness): `binary_sensor.active` (attrs Idle, Screensaver,
Locked, Screen Off, Fast User Switched, Sleeping, Terminating), `sensor.active_camera`, `active_audio_input`,
`active_audio_output`, `frontmost_app`, `camera_in_use`, `audio_input_in_use`, `audio_output_in_use`, `displays`,
`primary_display_id`, `primary_display_name` (S:75-89, 156-169, 655-664).

### A3. Wear OS (watch) sensors

Subset of Android sensors; **no sensor settings UI**, so BLE Transmitter/Beacon Monitor can only be enabled with defaults (W:13). Needs
SensorWorker notification (W:8).

| Sensor | Reports | Cite |
|---|---|---|
| Supported Android groups: App data/importance/memory/usage, Audio, Battery (only level/state/charger_type default on), Bluetooth (incl. BLE transmitter + Beacon Monitor), current_time_zone, current_version, DND, Doze, Interactive, Keyguard, last_reboot, Last Update, mobile data, NFC state, Network (Wi-Fi group), Next Alarm, Power Save, screen_brightness, screen_off_timeout, sim_1/2, Steps (since reboot), Storage, Traffic Stats | as Android | W:20-55 |
| `sensor.phone_state`, `sensor.light_sensor`, `sensor.pressure_sensor`, `sensor.proximity_sensor` | as Android | W:38-43 |
| `binary_sensor.bedtime_mode` | Bedtime mode (best with DND or Interactive enabled); Wear OS 3 only | W:26 |
| `binary_sensor.theater_mode` | Theater mode | W:54 |
| `binary_sensor.wet_mode` | Wet/Touch/Water lock | W:56 |
| `binary_sensor.on_body_sensor` | watch believes it is on the body (low-latency off-body sensor) | W:46 |
| `sensor.heart_rate` (attr Accuracy) | BPM | W:33 |
| Health Services (Wear OS 3+): `sensor.activity_state` (asleep/exercise/passive/unknown; attrs Exercise type, Time), `daily_calories`, `daily_distance`, `daily_floors`, `daily_steps` | W:59-73 |

### A4. Location entity (not a "sensor" entity but the core signal)

`device_tracker.<device>` attributes: `source`, `battery_level` (iOS), `latitude`, `longitude`, `gps_accuracy`, `altitude`, `course`
(deg), `speed` (m/s), `vertical_accuracy`, `floor` (iOS) (L:50-61).

---------------------------------------------------------------------------------------------------

## Part B. Beyond sensors

### B1. Location tracking modes

| Mode | Platform | Behaviour | Cite |
|---|---|---|---|
| Zone enter/exit (geofence) | iOS; Android (full) with "Location Zone" sensor | iOS sets geofences for all zones at launch; Android uses Google geofences, max 100 zones (2 extra per zone using trigger-range constraint) | L:9, 103-105, 151-157 |
| Significant location change | iOS | ~500 m / cell-tower change; "at minimum every 15 min wake"; Apple keeps real behaviour private | L:85-101 |
| Android Background Location | Android full | Fused location, typically 1-3 min, as fast as ~30 s while navigating | L:149 |
| High accuracy mode | Android full | GPS every N s (default 5, min 5); battery warning; can be limited by Bluetooth-connected-device constraint and/or zone constraint (with "trigger range" meters creating an expanded internal zone: HA mode ON between expanded zone and home, OFF inside home); constraints OR by default or AND via a switch; persistent notification | L:167-241 |
| Single Accurate Location | Android full | one-shot used when reported accuracy missed the threshold, and for `request_location_update` / intent; min 1 min between sends | L:159, 165 |
| Accuracy threshold | Android | default 200 m per location sensor | L:163 |
| Send on demand | both | `request_location_update` push (5 s window, "do not rely"); Android intent `io.homeassistant.companion.android.REQUEST_ACCURATE_UPDATE`; iOS URL handler `homeassistant://send_location/`, Shortcut "Update location" | C:667-694; L:131-143; url-handler.md:77; SH:121-123 |
| Location sent level | both | Exact / Zone Name Only (all matching zones incl. passive on Core 2026.6+) / Never-Disabled; per server | L:68-81 |
| iBeacon zone trigger | iOS | zone beacon block in YAML; used instead of GPS for enter (not exit) | L:111-125 |
| Duplicate suppression | Android | same location not re-sent for 15 min | TS:117 |
| Events | both | `ios.zone_entered/exited` (multi_region_zone_id if zone < 100 m); `android.zone_entered/exited` (full location data, full flavor) | EV:11-29 |

### B2. Notification commands (HA to phone)

Platform-wide: commands bypass rate limit (details.md:22); Android commands can be rejected if "Remotely control app & device" is
off (DH:122, 133). Android `clear_notification`, `command_stop_tts`, `remove_channel` always work (C:60).

| Command | Platform | What it does | Cite |
|---|---|---|---|
| `request_location_update` | both | ask for a location | C:667 |
| `command_update_sensors` | Android, Wear | send all enabled sensors whose state changed | C:819-833; WO:140 |
| `command_high_accuracy_mode` | Android | `turn_on`/`turn_off`/`force_on`/`force_off` (force overrides constraints until constraints flip); `high_accuracy_set_update_interval` with `high_accuracy_update_interval` >= 5 | C:494-529 |
| `command_ble_transmitter` | Android, Wear | `turn_on`/`turn_off`, `ble_set_advertise_mode`, `ble_set_transmit_power`, `ble_set_uuid`, `ble_set_major`, `ble_set_minor`, `ble_set_measured_power` | C:167-259 |
| `command_beacon_monitor` | Android, Wear | monitor on/off | C:261-280 |
| `command_bluetooth` | Android 12 or older | BT on/off | C:282-301 |
| `command_dnd`, `command_ringer_mode`, `command_volume_level`, `command_media`, `command_stop_tts` | Android | control DND (Android 15+: can only undo what HA set), ringer, per-stream volume, active media session, stop TTS | C:434-471, 635-665, 697-722, 783-798, 835-866 |
| `command_screen_on`, `command_screen_brightness_level`, `command_auto_screen_brightness`, `command_screen_off_timeout`, `command_flashlight` | Android | display/flash control | C:146-165, 473-492, 724-781 |
| `command_persistent_connection` | Android | `always`/`home_wifi`/`screen_on`/`never` | C:800-817 |
| `command_wake_word_detection` | Android | Assist wake word (battery-heavy) | C:868-891 |
| `command_activity`, `command_launch_app`, `command_broadcast_intent`, `command_webview`, `command_app_lock` | Android | launch activity / app / send broadcast intent to other apps / open dashboard / set app lock | C:62-143, 303-432, 616-633, 893-912 |
| `clear_badge`, `clear_notification`, `update_complications`, `update_widgets`, `kiosk_*` (10 commands) | iOS | badge, clear, watch complications (50/day), widget reload (40-70/day), kiosk control (foreground only) | C:10-28, 531-614; complications.md:67-69 |
| TTS message (`message: TTS`, `tts_text`, `media_stream: alarm_stream[_max]`) | Android | speak on phone | basic.md:493-568 |

### B3. Notification features relevant to alerts

- Actionable buttons (Android 3, iOS ~10), `REPLY`/`textInput`, `authenticationRequired`; reply fires `mobile_app_notification_action` with `action`,
  `reply_text`, `tag`, iOS `action_data` (actionable.md:25-269). Unique action ids per run via `context.id` (actionable.md:194-238).
- Android events: `mobile_app_notification_cleared` (cleared.md:8), `mobile_app_notification_received` with `confirmation: true` (received.md:8).
- iOS critical alerts bypass mute/DND and rate limit; critical is the only kind that shows on CarPlay's display (critical.md:10, 59). Android: `ttl: 0`,
  `priority: high`, optional `channel: alarm_stream` (critical.md:67-116).
- Android Auto: notifications only appear with `car_ui: true` (basic.md:745-760; AA:52-76).
- Camera/map attachments, image/video/audio (attachments.md:6-141; dynamic-content.md:6-67); persistent/sticky/timeout/tag replace/clear (basic.md:131-177,
  230-246, 370-424).
- Live Activities (iOS 17.2+, Core 2026.7+) and Android 16+ Live Updates via `live_update: true` + `tag` (live-activities.md:6-67).
- Local Push: no rate limit; iOS only on the internal URL + configured SSIDs (local.md:20-31).
- Rate limit 500/day per device (details.md:18).
- Shortcut from a notification: `data.shortcut.name` plus fires `ios.shortcut_run` (SH:146-181).

### B4. iOS Shortcuts / App Intents (SH)

- Actions: Perform action (any HA service, JSON data, returns response JSON; iOS 17+), Activate scene, Run Script, Trigger automation, Press button, Control
  light/switch/fan/cover, Assist prompt, Assist in app, Render template (admin), Get camera snapshot, Open Page/Entity/Camera List, **Update location**,
  **Update sensors**, Reload widgets (SH:41-131). Legacy "Call Service"/"Fire Event" deprecated (SH:36).
- **Personal Automations** can trigger HA actions from iOS events; docs name: alarm stopped/snoozed, workout start/end, **CarPlay connect/disconnect or car
  Bluetooth connect via an `input_boolean` ("perfect car presence")**, **Charger trigger + Update location** to force battery sensors, **NFC sticker scan**
  (SH:183-195). "21 triggers on iOS 17"; all run without confirmation except "Before I Commute" (SH:193-195). The docs do not list the 21 triggers.
- Caveat: automations that send "Update Sensors" always show a Shortcuts banner (TS:182). Whether Perform action does too is not stated.
- CarPlay app: no sensors. It is a controller (Quick access, Areas, Control, Settings). Domains: automation, button, cover, fan, humidifier, input_boolean,
  input_button, light, lock, scene, script, switch, valve, plus climate and vacuum screens (carplay.md:70-91). Covers sort first so garage doors are fast
  (controls.md:17, carplay.md:51); toggling a cover opens a closed door (controls.md:29); locks always confirm, others optional "Require confirmation"
  (controls.md:54-58); 10 s timeout and the action can still run later (controls.md:40-48). Assist in car needs iOS 26.4 (assist.md:16). Critical notifications are
  the only ones shown on the car screen (critical.md:59).
- URL handler / x-callback: `homeassistant://call_service/...`, `fire_event/...`, `send_location/` (iOS only; Android only Navigate) (url-handler.md:12-77).

### B5. NFC / QR tags (UL:5-43)

URL `https://www.home-assistant.io/tag/<id>` fires `tag_scanned` (Android silently; iOS shows a notification to tap). Tag trigger in automations. App reads and
writes tags (Settings, Companion App, NFC Cards).

### B6. Widgets, tiles, wearables, in-car apps

- Android widgets: action button, entity state, media player, picture, template, to-do (android-widgets.md:28-106); update every 30 min while screen on unless
  notification-listener access is granted (android-widgets.md:16-25). Quick Settings tiles (up to 40), Device Controls (Android 11+), shortcuts, media controls,
  home-app/launcher kiosk (integrations/android-quick-settings.md:8-36; android-device-controls.md:7-34; android-shortcuts.md:8-14; android-media-controls.md:8-47;
  android-home-app-launcher.md:8-97).
- iOS widgets: ~15 min best-case refresh, `update_widgets` command to force (iOS-widgets.md:59-69). iOS Kiosk mode and its commands (ios-kiosk-mode.md:6-179).
- Wear OS: entity list/tiles/complications/notifications; commands supported: BLE Transmitter, Beacon Monitor, clear, Stop TTS, Update Sensors (WO:134-140).
- Apple Watch: scripts/scenes/actions, complications updated about every 15 min (apple-watch.md:6-19; complications.md:61-65).
- Android Auto / Automotive: favorites incl. `binary_sensor`/`sensor` display, actionable domains (alarm_control_panel, button, cover, fan, input_boolean, input_button,
  light, lock, scene, script, switch), navigation to zone/person/device_tracker, `android.navigation_started` event, car sensors only while parked-enabled and when app
  started on head unit (AA:8-95; EV:27).
- Events fired: `ios.finished_launching`, `ios.entered_background`, `ios.became_active`, zone events, `android.intent_received`, `android.navigation_started`,
  `mobile_app.migration_failed` (EV:13-30); `mobile_app.share` (sharing.md:13).

---------------------------------------------------------------------------------------------------

## Part C. Value for URA, ranked

Rating scale: HIGH (directly closes a stated URA gap with documented, low-risk mechanism), MED (useful but with caveat or needs build), LOW (marginal).
Inference vs doc is marked "(doc)" or "(inference)".

### Ranked table

| Rank | Capability | URA job | Value | Platform | Why / caveat |
|---|---|---|---|---|---|
| 1 | Android High Accuracy Mode with zone trigger-range (expanded zone) and Bluetooth-device constraint, plus `command_high_accuracy_mode` force_on/force_off | Garage open/close; arrival/departure timing | HIGH | Android only | 5 s GPS updates (default, min 5) only while approaching home (outside original zone, inside expanded ring), so battery cost is bounded (doc L:174-222). The doc itself gives "connected to car via Bluetooth AND in zone" as the combination (L:230). Delivers `speed`, `course`, `gps_accuracy` in the device_tracker attributes (L:50-61) at 5 s cadence. Pure config, no code (Config-First). |
| 2 | `bluetooth` connection sensor (attrs list connected paired devices) | In-car evidence (phone connected to car head unit) | HIGH on Android | Android | Updates immediately on BT change (S:437). If the car name appears in `Connected Paired Devices`, that is "phone is in the car" with no Android Auto needed (inference: attribute contents are not shown in the docs, check live). Disconnect is the "car has stopped/parked" or "left car" edge. |
| 3 | iOS Shortcuts Personal Automation: CarPlay / car-Bluetooth connect, toggling an `input_boolean` (or Perform action) | In-car evidence on iPhone | HIGH-MED | iOS | Only documented in-car signal for iOS (SH:189). It is a user-built automation, runs unattended on iOS 17 (SH:195). Latency, reliability and the Shortcuts banner are not documented (TS:182 only for Update Sensors). |
| 4 | Zone enter/exit events (`android.zone_entered`, `ios.zone_entered`) with full location payload (Android) | Arrival/departure edge, garage trigger | HIGH (already core) | both | EV:18-29. Android event carries full location data; iOS event does not say so. Android geofence cap 100 (L:154). iOS geofences fire once per zone; zones < 100 m get `multi_region_zone_id` (EV:18). |
| 5 | `sensor.activity` / Android detected-activity `in_vehicle` / iOS `Automotive` with confidence | Driving vs walking, departure | MED | both | S:171-198. Update trigger for Android activity is not stated; on iOS it only updates in the limited situations in S:30. Good as corroboration, weak as a primary trigger. |
| 6 | Android car sensors (`car_speed`, `car_odometer`, `car_charging_status`, `car_fuel`...) and `binary_sensor.android_auto` | In-car speed/EV state, definitive "in this car" | MED-LOW | Android Auto/AAOS | State is `unavailable` unless the HA app is started on the head unit each connection (S:518-519); sensors can only be toggled while parked (AA:85). Also car data may be unavailable depending on car (S:516). `android_auto` binary sensor itself does not need the app started (inference; docs do not say). |
| 7 | BLE Transmitter (iBeacon) on the phone, optionally "only on Home WiFi SSIDs"; Wear OS transmitter | Room presence/identity | MED | Android (phone/watch) | Doc positions it for the HA iBeacon integration, room-assistant and ESP32-mqtt-room (S:448). Settings: per-phone Major/Minor identity, power, advertise rate 1/3/10 Hz (S:454-462). Battery warning (S:451). **Not in docs:** MAC-address randomization, Bermuda compatibility, whether UUID/Major/Minor survive. A watch beacon is attractive because identity follows the wearer, but the Wear OS app cannot change defaults (W:13). iPhones cannot transmit (no iOS equivalent in the sensor list; S:26-73). |
| 8 | Android Wi-Fi BSSID with rename settings, plus `wifi_connection`, `signal_strength`, `link_speed`, `frequency` | Coarse room/floor hint by access point; "home vs away" cross-check | MED | Android, iOS (`bssid`, `ssid` only) | Android BSSID updates on network change and can be renamed to friendly names (S:572, 587); requires location permission (S:587). Inference: AP-level resolution is coarse (floors/wings), the phone may stay joined to a farther AP, and Wi-Fi updates only on network change, so not a room-occupancy source. Complements, does not replace, URA's BLE room logic. iOS gets BSSID but updates only in the limited iOS windows (S:30). |
| 9 | Sleep inputs: Android Sleep Confidence (10 min), `interactive`, `is_charging`/`charger_type`, `do_not_disturb`, `next_alarm`, `keyguard`, `bedtime_mode` + `on_body_sensor` + Health Services `activity_state: asleep` (Wear OS) | Bedtime/wake detection | MED | Android, Wear | Each is a documented real-time or 10-min signal (S:201, 112, 130, 142-142; W:26, 46, 69). Wear `activity_state: asleep` plus `on_body_sensor` is the closest to a direct physiological signal that is live. iOS sleep sensors report LAST NIGHT only and do not change during the day (S:295, 349-362), so they are wake-confirmation after the fact, not live. Next alarm gives expected wake time (S:848) with allow-list to ignore non-wake alarms (S:850). |
| 10 | iOS Shortcut "Charger" trigger + "Update location" | Phone-plugged-in bedtime immediacy on iPhone | MED | iOS | Documented pattern to make battery_state immediate (SH:190). |
| 11 | `phone_state` (idle/ringing/offhook), `audio_mode`, `is_music_active`, `is_headphones`, `is_speakerphone_on`, `is_mic_muted` | Mute/pause media during calls, headphones-in-use, "on a call" privacy for announcements | MED | Android | Real-time for most (S:379-383, 943). The notification doc itself shows using these as TTS preconditions (basic.md:542-568). |
| 12 | Actionable notifications + critical notifications + `car_ui` | Security prompts ("close garage?"), arrival prompts, alerts that must break through | HIGH for alerts (already the core path) | both | Action ids unique per run (actionable.md:194-238); iOS critical bypasses DND and the 500/day limit (critical.md:10); on Android use `ttl:0` + `priority:high`/alarm channel (critical.md:67-116); Android 3 buttons vs iOS ~10 (actionable.md:27-28); reply text supported (actionable.md:47). Only critical notifications reach CarPlay's screen (critical.md:59). Android Auto needs `car_ui: true` (basic.md:745). |
| 13 | `request_location_update` / `command_update_sensors` | On-demand freshness | LOW-MED | both / Android | Documented as unreliable, 5 s window (C:674-694). Do not poll; "negative impact on battery" (C:692-694). |
| 14 | `sensor.pressure` (both) and iOS `floor` attribute / `floors_ascended` | Floor/level inference | LOW | both | Raw barometer exists (S:973-979; L:61). Whether it is accurate/stable enough is not in the docs. Speculative. |
| 15 | iOS `binary_sensor.focus`; Android DND state | Sleep/Do-not-disturb awareness for notification routing | LOW-MED | iOS (Focus type unknown), Android | S:45, 623-625. The Focus sensor does not say which Focus is active. |
| 16 | `sensor.last_update_trigger` (iOS) | Telemetry on why/when the phone reported ("Significant Location Change", "iBeacon Region Entered") | LOW-MED | iOS | Useful for diagnosing staleness (S:812-828), not a driver. |
| 17 | iOS zone iBeacon (enter only) | Arrival at a physical beacon at the garage | LOW-MED | iOS | Config in zone YAML; enter but not exit (L:111-125). Needs a stationary iBeacon at home; URA's BLE proxies could emit but that is a build. |
| 18 | NFC/QR tag scans (`tag_scanned`) | Explicit identity/intent in a room (bed, garage door, entry) | LOW-MED | both | UL:5-27. A deterministic, high-confidence human-initiated event: good for "I am in bed now" or "I am leaving". iOS needs a tap on a notification (UL:11). |
| 19 | Android `Last Update` custom intents -> `android.intent_received` | Ingest events from other Android apps (e.g. Sleep as Android) | LOW-MED | Android | Docs show registering intents (S:808, EV:26) and use Sleep as Android only as an outbound example (C:329-362). That Sleep as Android broadcasts usable intents is **not stated**. |
| 20 | Notification-listener sensors (Last Notification, Media Session) | Read other apps' notifications (2FA, delivery, etc.), media state | LOW for URA | Android | Heavy battery without allow-list, privacy-sensitive (S:871, 867). |

### C1. Garage auto-open on arrival / auto-close after departure

What the app gives that URA can use, by phone type.

**Android (strong).**
1. In-car evidence: Bluetooth connected to car (A1 row, S:437-445); Android Auto binary (S:203-205); optionally car speed (S:534, only if the HA app is
   started on the car screen, S:519); detected activity `in_vehicle` (S:189).
2. Approach geometry: `speed`, `course`, `gps_accuracy` in the tracker (L:50-61), updated every 5 s once High Accuracy Mode is ON (L:174), turned ON
   automatically by the expanded zone and/or BT constraint (L:190-230) or by URA through `command_high_accuracy_mode` `force_on` (C:498). Interval can be
   tuned live (C:515-529; minimum 5).
3. Edge events: `android.zone_entered` / `android.zone_exited` with full location data (EV:28-29), requiring "Location Zone" sensor on (L:151, 192).
4. Departure: BT disconnect / Android Auto disconnect / zone exit; speed away from home via tracker `speed` + `course`.

Honest limit (doc): no guaranteed latency number is documented; default Background Location is 1-3 min (L:149), which is why HA mode matters for a garage.

**iPhone (weak, doc-supported only through Shortcuts).**
- No high-accuracy mode, no BLE transmitter, no BT sensors, no car sensors in the list (S:26-73). Location comes from geofence events and significant location
  change (L:85-105); SLC is explicitly the least accurate and can lag (L:99).
- Best documented in-car evidence: Shortcuts Personal Automation on CarPlay or car-Bluetooth connect toggling an `input_boolean` (SH:189), plus `sensor.activity`
  `Automotive` (S:172-186) when it updates.
- `request_location_update` is not reliable (C:670-694).

**Config-First note.** Several of these are settings (High Accuracy Mode + zone trigger range + BT constraint; BSSID rename; enabling the BT sensors; Shortcuts automation),
no URA code. The operator's "deep well" claim is TRUE for Android, much shallower for iPhone.

### C2. Room-level presence and identity

- BLE Transmitter makes an Android phone (or Wear OS watch) a stable iBeacon: UUID/Major/Minor give a per-person identity and the app notes it can be detected by
  other proxies (S:448, 454). This is the only documented way the app helps house BT proxies see the phone.
- Not in docs: whether iBeacon advertisements use a stable MAC, whether ESPHome/Bermuda proxies resolve it. URA already uses Bermuda/IRK per the project notes; the
  relationship is unverified here.
- Wi-Fi BSSID is a coarse corroborator (A1, C8 above). `interactive` (screen on) is a "phone is being used" signal for presence-of-person-vs-phone (S:771).
- iPhone has no equivalent beyond `bssid`/`ssid`.

### C3. Sleep / bedtime / wake

Documented live signals (Android): `is_charging`/`charger_type` (plug-in event, S:413), `interactive` (screen), `do_not_disturb`, `ringer_mode`, `next_alarm`,
`sleep_confidence` (10 min, S:201), `keyguard`; Wear OS: `bedtime_mode`, `on_body_sensor`, `activity_state` asleep, `heart_rate` (W:26, 33, 46, 69). Wake-confirmation
(after the fact): iOS Apple Health sleep sensors (S:295, 349-362), Health Connect `health_connect_sleep_start/_end` (S:729-731), Wear OS `activity_state`.
Best combination (inference): charging + screen off + DND/Bedtime + (watch asleep) for bedtime; `next_alarm` for expected wake.

### C4. Away / arrival / departure prediction, travel

`device_tracker` attributes `speed`/`course`/`altitude` (L:50-61), zone events (EV:18-29), Android Background Location 1-3 min (L:149), iOS SLC ~500 m or cell change
(L:87-91), `geocoded_location` for human text (S:666-692), `sensor.activity` for mode (S:171-198). Location "Zone Name Only" privacy option reports all matching zones on Core
2026.6+ (L:80). Commute/ETA: not offered by the app; nothing in the docs. "Before I Commute" is only an iOS Shortcuts trigger that always needs confirmation (SH:195).

### C5. Notifications and actionable alerts

Strong and documented: actionable buttons + reply text (actionable.md:25-269), unique action ids, `mobile_app_notification_action` event, critical alerts (iOS bypass DND), Android alarm channel/TTS
alarm stream with max volume (critical.md:94-162; basic.md:493-568), `tag` replace/clear (basic.md:131-177), camera snapshots and dynamic attachments (attachments.md; dynamic-content.md),
Live Activities/Updates (live-activities.md), delivered-confirmation and cleared events on Android (received.md, cleared.md). Limits: 500/day, commands and critical exempt (details.md:18-22).

### C6. Other notable

- **Phone-left-behind** (URA already has a sensor per project notes, not re-read): complementary signals are `interactive` (screen idle), `is_charging`,
  `last_update`/`last_reboot` freshness, `bluetooth` connected devices (e.g. watch), Wear `on_body_sensor`, and `wifi_connection` still joined while the person is elsewhere.
- **Call state to mute media** (Android): `phone_state`/`audio_mode` (S:378, 943). **Headphones** (`is_headphones`), mic mute, speakerphone for "don't announce".
- **NFC tags** as deterministic intent events (UL:5-27).
- **Watch battery**: iOS `watch_battery_level` / `watch_battery_state` (S:72-73) as a "watch on charger" proxy (inference).
- **Wall panels**: Android Home launcher/kiosk, iOS kiosk with `camera_motion` as presence-like signal (foreground only, camera light on) (S:473-491; ios-kiosk-mode.md:94-106). Presence class
  ranking for this is not covered by docs. Check SENSOR_FLEET_CLASSES before treating as presence.

### C7. Battery, privacy, and platform-gap costs

| Item | Cost | Cite |
|---|---|---|
| High Accuracy Mode | continuous GPS, "battery will drain faster"; permanent notification | L:170-174, 232-234 |
| BLE Transmitter | "can impact battery life" esp. High power; can limit to Home Wi-Fi SSIDs | S:450-460 |
| Beacon Monitor | scan notification; battery depends on period | S:467-471 |
| Fast Always sensor frequency | 1 min updates | S:105 |
| Persistent connection | battery; "Never" recommended unless needed | TS:199; local.md:27 |
| Notification sensors w/o allow-list | heavy battery | S:871; TS:200 |
| Wake word | battery-intensive | C:875 |
| Single Accurate Location "include in sensor updates" | excess location + battery | TS:196 |
| Privacy: Last Notification | reads other apps' notifications (2FA etc.) | S:871 |
| Privacy: public IP | third-party ipify | S:147; DH:63 |
| Privacy: location "Exact" vs "Zone Name Only" | per-server choice | L:68-81 |
| Android over plain HTTP sends payloads in clear text; iOS encrypts payloads | transport | DH:34-37 |
| Android "Remotely control app & device" default ON | server can toggle sensors/commands | DH:113-135 |
| Camera sensors (iOS) | camera indicator, foreground only | S:477, 497 |

**Android vs iOS gaps (doc-supported).** iOS has NONE of: Bluetooth sensors, BLE transmitter, beacon monitor, interactive/screen, DND (only Focus, S:45), doze, power save, audio/volume/ringer,
phone state, next alarm, car/Android Auto, high accuracy mode, Wi-Fi link/speed/RSSI, public IP, notification sensors, or the Android-style commands (S:26-73 vs S:111-154; C:8-60).
iOS gets instead: Apple Health (broad), pedometer details, camera motion/stream, kiosk, Apple Watch battery, pose/hinge (S:51-73). Update cadence is the main iOS weakness (S:30, TS:180); Shortcuts
Personal Automations plus push commands are the doc's workaround (SH:183-195; TS:182).

---------------------------------------------------------------------------------------------------

## Not covered by the docs (state plainly)

1. **Bermuda / IRK / ESPHome Bluetooth Proxy compatibility** of the companion BLE transmitter, MAC randomization, advertisement payload beyond UUID/Major/Minor: not in the docs. The docs only name the HA iBeacon
   integration, room-assistant and ESP32-mqtt-room (S:448). Also the doc is internally inconsistent: caution says it advertises "every second" (S:451) while settings offer 1/3/10 Hz (S:458).
2. **A CarPlay-connected sensor** does not appear anywhere in this docs set (searched all 57 files); only the Shortcuts example (SH:189). Absence applies to these docs, not to the app source.
3. **Exact entity_id suffixes** for Bluetooth connection, Activity, Sleep Confidence/Segment, Keyguard, Phone: Data network, Signal strength, Traffic stats, App data, Wi-Fi group on iOS vs Android: docs give headings, not IDs. The live HA entity registry is the authority.
4. **Android Auto binary-sensor attribute values** (docs say "type of connection") and whether it requires the HA app to be launched on the head unit (docs require that only for the car sensors, S:519).
5. **Latency / reliability numbers** for geofence events, iOS background fetch, `android.zone_entered`, or Shortcuts automations: none given beyond "1-3 min", "~15 min", "5 s", "SLC ~500 m".
6. **Activity sensor update cadence** on both platforms; Android Auto car sensor cadence (`car_speed`); phone_state "immediate" is stated but not other phone sensors; many Android sensors say "not stated".
7. **Which Focus** the iOS `binary_sensor.focus` represents; whether Sleep Focus is distinguishable.
8. **Whether Shortcuts Personal Automations show a banner or run reliably unattended for CarPlay/Bluetooth triggers** (iOS 17 statement at SH:195 is general; TS:182 banner statement is specific to Update Sensors).
9. **Commute/ETA, travel mode, or driving direction** features: none in the app docs beyond tracker `course`/`speed`.
10. **Rate-limit contradiction:** commands are exempt from the 500/day limit (details.md:22), yet the Android launcher page says local push gives "unlimited commands" as a benefit (android-home-app-launcher.md:65). Unresolved from docs alone.
11. **Docs freshness.** References such as Core 2026.6/2026.7, iOS 26.4, Android 17 indicate a recent clone, but no version/date was checked for the clone itself.
12. **URA-side reconciliation** (what URA already consumes from mobile_app, Bermuda, geofence arrival, phone-left-behind) was NOT done; see scope caveat.

## Suggested next actions (not done; read-only task)

1. Ask which platforms the garage drivers actually use (Android vs iPhone). The answer changes C1 from "settings" to "Shortcuts build".
2. A measure-before-build pass on the live HA recorder: how often `device_tracker` updates and with what `speed`/`course`/`gps_accuracy` near the garage for each phone; whether `bluetooth` connection attributes list the car; whether `android_auto` exists and its attributes; fire counts per zone event.
3. Config-first trial on one Android phone: High Accuracy Mode + zone trigger range around the garage-approach ring + BT constraint, then observe tracker cadence; BSSID renaming for Wi-Fi; enable next_alarm, interactive, do_not_disturb, is_charging for sleep inputs.
4. For iPhone: build Shortcuts Personal Automation for CarPlay/Bluetooth connect/disconnect and the Charger trigger, and measure latency.
