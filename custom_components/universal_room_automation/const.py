"""Constants for Universal Room Automation."""
#
# Universal Room Automation vv5.109.22
# Build: 2026-03-20
# File: const.py
# v3.3.5.1: Fixed OptionsFlow abort messages (no_zones_configured), expanded device sensors,
#           improved cross-platform music transfer handling, added Denon platform detection
# v3.3.5: BUG-008a FIX - Entity registry platform detection for music following
#         - WiiM entities no longer misdetected as Linkplay
#         - Added PLATFORM_WIIM constant and wiim.play_url transfer method
# v3.3.4: BUG-008 FIX - Platform-agnostic music transfer (WiiM/Linkplay support)
# v3.3.3: Added "Manage Zones" to integration options menu
# v3.3.3: Zone configuration now accessible from integration entry
# v3.3.2: Zone entries now properly set up in __init__.py enabling zone OptionsFlow
# v3.3.1.4: Fixed timestamp string parsing in pattern_learning.py
# v3.3.1.3: Fixed pattern learning sensor __init__ signature mismatch
# v3.3.1.2: Fixed missing Optional/AggregationEntity imports in sensor.py
# v3.3.1.2: Added database WAL mode for concurrency
# v3.3.1: Added music following configuration (room/zone media player settings)
# v3.3.1: Renamed ReconfigureButton to ReloadRoomButton
# v3.3.1: Fixed Optional import in database.py
# v3.3.1: Fixed missing person_tracking strings
# v3.2.9: Fixed zone sensor race condition with deferred initialization
#

from datetime import timedelta
from typing import Final

# Integration domain
DOMAIN: Final = "universal_room_automation"

# Integration info
NAME: Final = "Universal Room Automation"
VERSION: Final = "v5.109.22"

# EC-LOADED-VS-INSTALLED-VERSION-1 — how often the on-disk manifest is re-read
# to detect an installed-but-not-restarted deploy. Rung 1 (module constant):
# a protocol cadence, not operator policy; hourly is cheap (one small file read
# in the executor) and a pending restart is informational, not urgent.
VERSION_CHECK_INTERVAL_S: Final = 3600

# v5.107.3 external-URL self-check (external_url_check.py). Rung 1 (module
# constants): protocol values, not operator policy.
# Interval: the URL changes rarely (DNS/proxy/cert edits); daily catches a
# break within a day at one tiny GET per day.
EXTERNAL_URL_CHECK_INTERVAL_S: Final = 86400
# Timeout: a healthy proxy answers manifest.json in well under a second; 10 s
# tolerates a slow WAN hop while never holding a socket for aiohttp's 300 s.
EXTERNAL_URL_CHECK_TIMEOUT_S: Final = 10

# Platforms
PLATFORMS: Final = ["binary_sensor", "sensor", "switch", "button", "number", "select"]

# Update intervals
UPDATE_INTERVAL: Final = 30  # seconds - used by person_coordinator
SCAN_INTERVAL_OCCUPANCY: Final = timedelta(seconds=30)  # Responsive occupancy checks
SCAN_INTERVAL_ENERGY: Final = timedelta(minutes=5)      # Energy calculations
SCAN_INTERVAL_PREDICTIONS: Final = timedelta(minutes=15) # Prediction updates
SCAN_INTERVAL_ENERGY_HISTORY: Final = timedelta(minutes=15)  # v3.1.6: Energy history logging

# ============================================================================
# v3.0.0 ENTRY TYPE CONSTANTS
# ============================================================================

ENTRY_TYPE_INTEGRATION: Final = "integration"
ENTRY_TYPE_ROOM: Final = "room"
ENTRY_TYPE_ZONE: Final = "zone"
ENTRY_TYPE_ZONE_MANAGER: Final = "zone_manager"
ENTRY_TYPE_COORDINATOR_MANAGER: Final = "coordinator_manager"
CONF_ENTRY_TYPE: Final = "entry_type"
CONF_INTEGRATION_ENTRY_ID: Final = "integration_entry_id"
CONF_OVERRIDE_NOTIFICATIONS: Final = "override_notifications"

# ============================================================================
# v3.1.0 AGGREGATION & ZONES CONSTANTS
# ============================================================================

# Zone configuration
CONF_ZONE: Final = "zone"
CONF_ZONE_NAME: Final = "zone_name"
CONF_ZONE_ROOMS: Final = "zone_rooms"
CONF_ZONE_DESCRIPTION: Final = "zone_description"  # No runtime reader; kept for stored data. Options form shows it only in Advanced mode or when set.
# v5.7.0 WS-A4: per-zone outdoor flag. An outdoor zone (e.g. "Outside",
# "Front Porch") still tracks raw occupancy but is EXCLUDED from the
# indoor-occupancy aggregation that gates the v5.7.0 AWAY path β. An
# occupied doorbell-camera zone must not block AWAY when everyone is away.
CONF_ZONE_IS_OUTDOOR: Final = "zone_is_outdoor"
DEFAULT_ZONE_IS_OUTDOOR: Final = False
CONF_SHARED_SPACE: Final = "shared_space"
CONF_SHARED_SPACE_AUTO_OFF_HOUR: Final = "shared_space_auto_off_hour"
# SHARED-SPACE-AUTO-OFF-FAILSAFE-1: retired — no effect. The T-5 warning
# flash was removed because the night sweep now fires only on a VACANT
# room, so a flash would warn of nothing. Key kept so stored options load.
CONF_SHARED_SPACE_WARNING: Final = "shared_space_warning"
# SHARED-SPACE-AUTO-OFF-FAILSAFE-1 (rung 2, options flow): the night
# failsafe retries on every vacant-check tick from the auto-off hour until
# this hour (exclusive; may wrap midnight, e.g. 23 -> 5). Setting it EQUAL
# to the auto-off hour gives the one-hour window (old behaviour).
CONF_SHARED_SPACE_AUTO_OFF_CUTOFF_HOUR: Final = "shared_space_auto_off_cutoff_hour"

# ============================================================================
# v3.3.1 MUSIC FOLLOWING CONFIGURATION
# ============================================================================

# Room-level music following
CONF_ROOM_MEDIA_PLAYER: Final = "room_media_player"
CONF_MUSIC_FOLLOWING_ENABLED: Final = "music_following_enabled"

# Zone-level music configuration
CONF_ZONE_PLAYER_ENTITY: Final = "zone_player_entity"
CONF_ZONE_PLAYER_MODE: Final = "zone_player_mode"

# Zone player mode options
ZONE_PLAYER_MODE_INDEPENDENT: Final = "independent"  # Use zone player only
ZONE_PLAYER_MODE_AGGREGATE: Final = "aggregate"      # Use all room players
ZONE_PLAYER_MODE_FALLBACK: Final = "fallback"        # Try zone player, then rooms

# Water leak sensor
CONF_WATER_LEAK_SENSOR: Final = "water_leak_sensor"

# Alert lights
CONF_ALERT_LIGHTS: Final = "alert_lights"
CONF_ALERT_LIGHT_COLOR: Final = "alert_light_color"

# Alert light color presets
ALERT_COLOR_AMBER: Final = "amber"
ALERT_COLOR_RED: Final = "red"
ALERT_COLOR_BLUE: Final = "blue"
ALERT_COLOR_GREEN: Final = "green"
ALERT_COLOR_WHITE: Final = "white"

# RGB values for alert colors
ALERT_COLOR_RGB: Final = {
    ALERT_COLOR_AMBER: [255, 191, 0],
    ALERT_COLOR_RED: [255, 0, 0],
    ALERT_COLOR_BLUE: [0, 0, 255],
    ALERT_COLOR_GREEN: [0, 255, 0],
    ALERT_COLOR_WHITE: [255, 255, 255],
}

# Security alert thresholds (minutes)
DEFAULT_DOOR_ALERT_THRESHOLD: Final = 10  # Normal hours
DEFAULT_WINDOW_ALERT_THRESHOLD: Final = 30  # Normal hours
SLEEP_DOOR_ALERT_THRESHOLD: Final = 1  # During sleep for shared/egress
SLEEP_WINDOW_ALERT_THRESHOLD: Final = 5  # During sleep for shared/egress

# Shared space defaults
DEFAULT_SHARED_SPACE_AUTO_OFF_HOUR: Final = 23  # 11 PM
DEFAULT_SHARED_SPACE_AUTO_OFF_CUTOFF_HOUR: Final = 5  # 5 AM (window 23 -> 5)

# Aggregation sensor entity IDs (base names)
AGGREGATION_ANYONE_HOME: Final = "anyone_home"
AGGREGATION_ROOMS_OCCUPIED: Final = "rooms_occupied"
AGGREGATION_SAFETY_ALERT: Final = "safety_alert"
AGGREGATION_SECURITY_ALERT: Final = "security_alert"
AGGREGATION_CLIMATE_DELTA: Final = "climate_delta"
AGGREGATION_PREDICTED_COOLING: Final = "predicted_cooling_need"
AGGREGATION_PREDICTED_HEATING: Final = "predicted_heating_need"

# v3.1.6: New aggregation sensors
AGGREGATION_HUMIDITY_DELTA: Final = "humidity_delta"
AGGREGATION_TEMP_DELTA_OUTSIDE: Final = "temp_delta_outside"
AGGREGATION_HUMIDITY_DELTA_OUTSIDE: Final = "humidity_delta_outside"
AGGREGATION_HVAC_DIRECTION: Final = "hvac_direction"
AGGREGATION_OCCUPANT_COUNT: Final = "occupant_count"
AGGREGATION_PREDICTED_ENERGY_TODAY: Final = "predicted_energy_today"
AGGREGATION_PREDICTED_ENERGY_WEEK: Final = "predicted_energy_week"
AGGREGATION_PREDICTED_ENERGY_MONTH: Final = "predicted_energy_month"
AGGREGATION_PREDICTED_COST_TODAY: Final = "predicted_cost_today"
AGGREGATION_PREDICTED_COST_WEEK: Final = "predicted_cost_week"
AGGREGATION_PREDICTED_COST_MONTH: Final = "predicted_cost_month"
AGGREGATION_WHOLE_HOUSE_POWER: Final = "whole_house_power"
AGGREGATION_WHOLE_HOUSE_ENERGY: Final = "whole_house_energy_today"
AGGREGATION_ROOMS_ENERGY_TOTAL: Final = "rooms_energy_total"
AGGREGATION_ENERGY_COVERAGE_DELTA: Final = "energy_coverage_delta"

# ============================================================================
# v3.2.0 PERSON TRACKING CONSTANTS
# ============================================================================

# Person tracking configuration
CONF_TRACKED_PERSONS: Final = "tracked_persons"
CONF_PERSON_DATA_RETENTION: Final = "person_data_retention_days"  # No runtime reader; kept for stored data. Options form shows it only in Advanced mode or when set.
CONF_TRANSITION_DETECTION_WINDOW: Final = "transition_detection_window"  # No runtime reader; kept for stored data. Options form shows it only in Advanced mode or when set.

# v3.2.8: Presence decay configuration
CONF_PERSON_DECAY_TIMEOUT: Final = "person_decay_timeout"
DEFAULT_PERSON_DECAY_TIMEOUT: Final = 300  # 5 minutes - time before person location becomes "stale"

# v3.2.8: Tracking status states
# PATH-ALPHA rev-3.5.1 comment-lattice update (D2d):
#   ACTIVE — set by matrix rows 1-14 (S1/S2/S3/S4) via person_coordinator. Was
#     "Bermuda-only"; now ALSO includes case-(a) confidently-away (rows 6/9/11/
#     13/14) and case-(b) BLE-silent-at-home (rows 2/3/5/10) per the unified
#     matrix classifier. See docs/planning/AUDIT_tracking_status_consumers.md
#     §1 six-state summary.
#   STALE  — O2 decay overlay on top of a prior ACTIVE stamp. Last-known
#     location preserved; last-known "away" counts as case-(a) affirmative per
#     I-α source 3.
#   LOST   — S5 (`no_signal`, matrix row 16) OR S6 (`entity_missing`, pre-matrix
#     guard). REFUSES to vote either way; residual all-LOST across trusted
#     persons is the intentional vacuity fail-safe. Instrumented by the D5
#     `away_transition_blocked` writer. Historical lineage: v4.7.14.1 H3
#     origin — MUST NOT be widened back to include case-(a) or case-(b), or
#     the AWAY-BLOCK-1 defect returns. See AUDIT §historical lineage.
TRACKING_STATUS_ACTIVE: Final = "active"
TRACKING_STATUS_STALE: Final = "stale"
TRACKING_STATUS_LOST: Final = "lost"

# PATH-ALPHA rev-3.5.1 (D2d): canonical `tracking_reason` vocabulary — the
# fine-grained "why" attribute stamped alongside `tracking_status` by the
# unified-matrix classifier. WARN-gated: any emit of a value NOT in this
# frozenset raises at test time (and logs WARN at runtime) so vocabulary
# drift is caught early. Retired values: `bermuda_degraded` and
# `home_gps_only` — both folded into `home_ble_silent` per rev-3.5.1 semantic
# unification (rows 2/3/10 all represent the same operator-legible state:
# "affirmative non-BLE home evidence, BLE not contributing positive
# presence"). See docs/planning/PLANNING_path_alpha_lost_dissolution.md
# §THE UNIFIED MATRIX and AUDIT_tracking_status_consumers.md §1.
TRACKING_REASON_VALUES: Final = frozenset({
    "bermuda",                          # S1 (row 1)
    "home_ble_silent",                  # S2 — canonical case-(b) name; covers
                                        #      rows 2, 3, 5, 10 (formerly
                                        #      bermuda_degraded, home_gps_only)
    "away_all_agree",                   # S3 row 6
    "away_wifi_silent_local",           # S3 row 11
    "away_wifi_only",                   # S3 row 13
    "away_gps_only",                    # S3 row 9
    "away_ble_silent_only",             # S3 row 14 (BLE-only away; conf 0.82)
    "anomalous_gps_stale_local_gone",   # S4 row 4
    "anomalous_gps_lag_arrival",        # S4 row 8
    # Row 5 collapse (C-HIGH-2, 2026-08-16): the row-5 tuple
    # `GPS=home, WiFi=not_home, BLE=visible@home_room` is intercepted
    # UPSTREAM by the Bermuda-authoritative branch at
    # person_coordinator.py:506-525, which stamps
    # `tracking_reason="bermuda"` + ACTIVE + <room location> —
    # producing the same outcome row 5 specified (blocks away,
    # home-affirmed). The `anomalous_wifi_gone_local_home` value was
    # therefore dead vocabulary with no emission site. Removed from
    # the frozenset to prevent future authors writing dead code.
    # See test_row5_collapses_into_bermuda_authoritative.
    "phone_left_behind_confirmed",      # S3+O1 row 7
    "phone_left_behind_suspected",      # S3+O1 row 12
    "no_signal",                        # S5 row 16 (epistemic null fail-safe)
    "no_trackers_configured",           # S5 sub-case (0 configured trackers)
    "entity_missing",                   # S6 pre-matrix guard
})

# PATH-ALPHA rev-3.5.1 (D2d): calibration knob for matrix row 14
# (`away_ble_silent_only`) — the ONE cell where a single BLE-only person
# (typically Ziri) contributes an away-vote. Default 0.82 is intentionally
# < path-α threshold (0.9) so a solo BLE-only person CANNOT flip the house
# to away without corroboration. If path-α threshold is lowered, this value
# MUST be re-adjudicated. Historical lineage: this knob replaces the
# v4.7.14.1 H3 blanket LOST-exclusion which erroneously suppressed ALL
# BLE-only away evidence. Rung 1 (module constant) per "Numbers Get Knobs":
# governs a protocol-level fail-safe; any change requires code review.
# Kill-switch: set to 0.0 to prevent any solo BLE-only away vote from ever
# clearing the path-α threshold (row 14 becomes effectively vetoing).
# See docs/planning/AUDIT_tracking_status_consumers.md §6.
# CORRECTION (2026-10-24, presence doc §10 #24): path α does NOT read
# confidence, so the "< 0.9 cannot flip the house" claim above is wrong;
# this value is a label on the away stamp, not a gate.
BLE_SILENT_ONLY_AWAY_CONFIDENCE: Final = 0.82

# PERSON-BLE-WINS-OVER-STALE-GPS-1 (plan docs/planning/
# PLANNING_presence_gps_assistive.md §4.2-4.3). Rung 1, review-only: both
# are safety bounds against a degraded or unproven BLE fleet. The rule
# "own BLE trackers all not_home overrule a GPS-led person.state home" runs
# only while Bermuda's Active Proxy Count (sensor resolved by unique_id
# BERMUDA_GLOBAL_ACTIVE_PROXY_COUNT) has read >= BLE_LEADS_MIN_ACTIVE_PROXIES
# continuously for >= BLE_LEADS_ARM_S, measured from the later of process
# start and the last below-floor / unknown / unavailable reading.
# Floor 30: below the measured p1 (44), above every non-boot partial
# reading. 0 = any numeric count passes (NOT a kill switch: the boot latch
# and unavailable still protect). Arm 360 s: covers every measured
# app-user restart recovery (14/14). Kill switch = the presence switch
# "BLE Leads Home/Away" (`_ble_leads_enabled`).
BLE_LEADS_MIN_ACTIVE_PROXIES: Final = 30
BLE_LEADS_ARM_S: Final = 360
BERMUDA_ACTIVE_PROXY_COUNT_UNIQUE_ID: Final = "BERMUDA_GLOBAL_ACTIVE_PROXY_COUNT"
# PERSON-BLE-WINS-OVER-STALE-GPS-1 residual (plan docs/planning/
# PLANNING_ble_rearm_and_fleet_fraction.md rev 2 §2.2, D2). The fleet floor
# is a FRACTION of the remembered fleet size, not a fixed 30:
#   F = max(BLE_LEADS_ABS_MIN_PROXIES, ceil(BLE_LEADS_FLEET_FRACTION x R))
# where R = max daily total (Bermuda Total Proxy Count, unique_id
# BERMUDA_TOTAL_PROXY_COUNT_UNIQUE_ID) over the last
# BLE_LEADS_FLEET_MEMORY_DAYS local days, persisted in a Store. The total
# shrinks with an outage, so the memory is what keeps the floor up. Until
# the memory holds a slot from a completed prior local day (first deploy,
# store missing / corrupt, total entity missing) the legacy
# BLE_LEADS_MIN_ACTIVE_PROXIES (30) applies. All rung 1 (safety bounds on
# the BLE-overrules-GPS rule). FRACTION 0 -> floor = ABS_MIN (not a kill;
# the "BLE Leads Home/Away" switch is the kill).
BLE_LEADS_FLEET_FRACTION: Final = 0.5
BLE_LEADS_ABS_MIN_PROXIES: Final = 3
BLE_LEADS_FLEET_MEMORY_DAYS: Final = 7
BERMUDA_TOTAL_PROXY_COUNT_UNIQUE_ID: Final = "BERMUDA_GLOBAL_PROXY_COUNT"

# v3.2.8: Stale threshold (shorter than decay timeout)
STALE_THRESHOLD_SECONDS: Final = 60  # 1 minute - time before "stale" status

# v3.2.8: Path tracking
MAX_RECENT_PATH_LENGTH: Final = 10  # Number of recent room transitions to track

# Default values
DEFAULT_PERSON_DATA_RETENTION: Final = 90  # days (0 = infinite)
DEFAULT_TRANSITION_WINDOW: Final = 120  # seconds

# Person tracking update intervals
SCAN_INTERVAL_PERSON_TRACKING: Final = timedelta(seconds=15)  # Person location updates
SCAN_INTERVAL_PERSON_SNAPSHOTS: Final = timedelta(minutes=15)  # Database snapshots

# Person confidence levels
CONFIDENCE_HIGH: Final = 0.9   # 3+ scanners agree
CONFIDENCE_MEDIUM: Final = 0.6  # 2 scanners agree
CONFIDENCE_LOW: Final = 0.3     # 1 scanner or disagreement

# v3.2.0.1: BLE distance thresholds for confidence calculation
CONF_PERSON_HIGH_CONFIDENCE_DISTANCE: Final = "person_high_confidence_distance"
CONF_PERSON_MEDIUM_CONFIDENCE_DISTANCE: Final = "person_medium_confidence_distance"
DEFAULT_HIGH_CONFIDENCE_DISTANCE: Final = 10.0  # feet - close enough to be in room
DEFAULT_MEDIUM_CONFIDENCE_DISTANCE: Final = 25.0  # feet - detected but maybe not in room

# Detection methods
DETECTION_METHOD_BERMUDA: Final = "bermuda_ble"
DETECTION_METHOD_GPS: Final = "phone_gps"
DETECTION_METHOD_COMBINED: Final = "combined"

# Room-level person sensor keys
SENSOR_CURRENT_OCCUPANTS: Final = "current_occupants"
SENSOR_OCCUPANT_COUNT: Final = "occupant_count"
SENSOR_LAST_OCCUPANT: Final = "last_occupant"
SENSOR_LAST_OCCUPANT_TIME: Final = "last_occupant_time"

# Integration-level person sensor keys
SENSOR_PERSON_LOCATION: Final = "person_location"
SENSOR_PERSON_PREVIOUS_LOCATION: Final = "person_previous_location"
SENSOR_PERSON_PREVIOUS_SEEN: Final = "person_previous_seen"

# State keys for aggregation
STATE_ZONES_OCCUPIED: Final = "zones_occupied"
STATE_OCCUPIED_ROOMS: Final = "occupied_rooms"
STATE_SHARED_SPACES_OCCUPIED: Final = "shared_spaces_occupied"
STATE_HOTTEST_ROOM: Final = "hottest_room"
STATE_COLDEST_ROOM: Final = "coldest_room"
STATE_TEMP_DELTA: Final = "temp_delta"
STATE_MOST_HUMID_ROOM: Final = "most_humid_room"
STATE_LEAST_HUMID_ROOM: Final = "least_humid_room"
STATE_HUMIDITY_DELTA: Final = "humidity_delta"
STATE_ALERT_ROOMS: Final = "alert_rooms"
STATE_ALERT_TYPES: Final = "alert_types"
STATE_OPEN_DOORS: Final = "open_doors"
STATE_OPEN_WINDOWS: Final = "open_windows"
STATE_FORECAST_HIGH: Final = "forecast_high"
STATE_FORECAST_LOW: Final = "forecast_low"
STATE_PREDICTED_KWH: Final = "predicted_kwh"
STATE_OCCUPIED_ZONES: Final = "occupied_zones"

# ============================================================================
# v3.1.6 ENERGY SETUP CONSTANTS
# ============================================================================

# Solar/Grid sensors
CONF_SOLAR_EXPORT_SENSOR: Final = "solar_export_sensor"
CONF_GRID_IMPORT_SENSOR: Final = "grid_import_sensor"
CONF_GRID_IMPORT_SENSOR_2: Final = "grid_import_sensor_2"
CONF_BATTERY_LEVEL_SENSOR: Final = "battery_level_sensor"
CONF_WHOLE_HOUSE_POWER_SENSOR: Final = "whole_house_power_sensor"  # Legacy singular
CONF_WHOLE_HOUSE_ENERGY_SENSOR: Final = "whole_house_energy_sensor"  # Legacy singular
CONF_WHOLE_HOUSE_POWER_SENSORS: Final = "whole_house_power_sensors"  # v4.1.0: plural
CONF_WHOLE_HOUSE_ENERGY_SENSORS: Final = "whole_house_energy_sensors"  # v4.1.0: plural

# v4.1.0: Zone-level and house-level energy attribution
CONF_ZONE_POWER_SENSORS: Final = "zone_power_sensors"  # Added to the zone Total Power + Cost Per Hour sensors (skips entities already in a member room). Options form shows it only in Advanced mode or when set.
CONF_ZONE_ENERGY_SENSORS: Final = "zone_energy_sensors"  # Read by the zone Energy Today sensor and the house coverage zone tier.
CONF_HOUSE_DEVICE_POWER_SENSORS: Final = "house_device_power_sensors"  # No runtime reader; kept for stored data. Options form shows it only in Advanced mode or when set.
CONF_HOUSE_DEVICE_ENERGY_SENSORS: Final = "house_device_energy_sensors"

# Energy rate fields
CONF_DELIVERY_RATE: Final = "delivery_rate"
CONF_EXPORT_REIMBURSEMENT_RATE: Final = "export_reimbursement_rate"

# Energy setup defaults
DEFAULT_DELIVERY_RATE: Final = 0.05  # $/kWh transmission
DEFAULT_EXPORT_REIMBURSEMENT_RATE: Final = 0.08  # $/kWh net metering credit

# Energy confidence level thresholds
ENERGY_CONFIDENCE_HIGH: Final = 75
ENERGY_CONFIDENCE_MEDIUM: Final = 50
ENERGY_CONFIDENCE_LOW: Final = 25

# Confidence level labels
CONFIDENCE_LEVEL_HIGH: Final = "high"
CONFIDENCE_LEVEL_MEDIUM: Final = "medium"
CONFIDENCE_LEVEL_LOW: Final = "low"
CONFIDENCE_LEVEL_VERY_LOW: Final = "very low"
CONFIDENCE_LEVEL_COLLECTING: Final = "collecting"

# Coverage rating thresholds (% unaccounted)
COVERAGE_EXCELLENT_THRESHOLD: Final = 10
COVERAGE_GOOD_THRESHOLD: Final = 20
COVERAGE_FAIR_THRESHOLD: Final = 30

# Minutes after LOCAL MIDNIGHT during which a negative delta_percent is
# treated as a tier re-anchor artifact (INCOMPLETE) rather than a
# unit-of-measurement mismatch (ANOMALOUS).
#
# Rung 1 (module constant) per Numbers-Get-Knobs: this is a diagnostic
# classification boundary, not operator policy — widening it silently
# suppresses a real Bug Class #30 signal, so changing it should require
# code review.
#
# Sized from measurement (2026-09-23, 10 days of recorder history for
# sensor.universal_room_automation_energy_coverage_delta): midnight
# re-anchor ANOMALOUS runs ended by 01:20 local at the latest, while the
# separate sustained evening-drift negative pattern never began before
# 14:00 local. 120 minutes separates the two classes with a wide margin.
COVERAGE_MIDNIGHT_REANCHOR_WINDOW_MIN: Final = 120

# Coverage rating labels
COVERAGE_RATING_EXCELLENT: Final = "Excellent"
COVERAGE_RATING_GOOD: Final = "Good"
COVERAGE_RATING_FAIR: Final = "Fair"
COVERAGE_RATING_INCOMPLETE: Final = "Incomplete"
# Coverage rating returned when delta_percent is out of bounds (negative,
# >100%, or None). Distinct from INCOMPLETE so post-deploy auditors can
# grep for it as a telemetry signal. See PLANNING_energy_unit_normalization
# D3 + Bug Class #30 recurrence on the energy device class.
COVERAGE_RATING_ANOMALOUS: Final = "Anomalous"

# Energy baseline schema-version sentinel (D1 migration). When the persisted
# version is < ENERGY_BASELINE_SCHEMA_VERSION on first boot of new code,
# all rows in room_energy_baselines are reset (because legacy rows may
# hold raw Wh values that would produce hugely-negative deltas vs the
# new kWh-normalized current_value).
ENERGY_BASELINE_SCHEMA_VERSION: Final = 2
# Reserved sentinel room_id / sensor_id used to track the schema version
# inside the existing room_energy_baselines table (no new schema needed).
ENERGY_BASELINE_VERSION_ROOM_ID: Final = "__schema_version__"
ENERGY_BASELINE_VERSION_SENSOR_ID: Final = "energy_baseline_version"

# Minimum data days for predictions
MIN_DATA_DAYS_PREDICTION: Final = 14

# HVAC direction values
HVAC_DIRECTION_COOLING: Final = "cooling"
HVAC_DIRECTION_HEATING: Final = "heating"
HVAC_DIRECTION_NEUTRAL: Final = "neutral"

# ============================================================================
# CONFIGURATION KEYS - Organized by Config Flow Step
# ============================================================================

# --- Step 1: Basic Setup ---
CONF_ROOM_NAME: Final = "room_name"
CONF_ROOM_TYPE: Final = "room_type"
CONF_AREA_ID: Final = "area_id"
CONF_OCCUPANCY_TIMEOUT: Final = "occupancy_timeout"
CONF_OCCUPANCY_DEBOUNCE: Final = "occupancy_debounce"

# v4.7.2 D4: Per-room guest designation + occupancy threshold
CONF_ROOM_IS_GUEST_ROOM: Final = "room_is_guest_room"
CONF_ROOM_GUEST_OCCUPANCY_THRESHOLD_MIN: Final = "room_guest_occupancy_threshold_min"

# HIGH fix-up (2026-08-16): boot-seed residual-dwell floor for the
# guest-room sustained-occupancy clock. When _discover_guest_rooms
# boot-seeds first_seen from the occupancy entity's pre-restart
# last_changed, this constant guarantees at least this many seconds
# of residual dwell remain before threshold at the moment of boot —
# giving the person substrate (person_coordinator._tracked_persons)
# time to populate so the runtime gate's live identity re-check can
# distinguish resident-in-guest-room from a real guest before the
# gate could otherwise fire immediately on a hours-old seed.
# Rung 1 (module constant): this is a safety margin against a
# false-GUEST class; changing it should require review.
# Default 300s (5 min): empirically sufficient for person_coordinator
# to settle after HA restart in this deployment; leaves 25/30 of the
# genuine-guest credit intact at the default 30-min threshold.
# Kill-switch: setting >= threshold_s effectively disables the boot
# seed (first_seen collapses to ~now); 0 disables the clamp entirely
# and restores the raw last_changed seed (the pre-fix shape).
GUEST_BOOT_SEED_MIN_RESIDUAL_S: Final = 300

# GUEST-CENSUS 2026-08-17: sticky window (seconds) for the
# `_is_known_person_in_room` exclusion. Bermuda BLE `location` for a
# stationary resident can momentarily resolve elsewhere or to "unknown"
# (documented behaviour — Jaya Bedroom flap history). Without a latch,
# a transient BLE dropout in the exact moment `_guest_room_gate_armed`
# runs its live re-check would un-exclude a known resident and fire
# GUEST on them. This constant caches the last True per (person, room)
# so a momentary flap does not cross the exclusion boundary.
# Rung 1 (module constant): safety margin against a false-GUEST class.
# Kill-switch: 0 disables the latch (returns to raw live read).
GUEST_KNOWN_STICKY_S: Final = 120

# GUEST-MODE-SPLIT-VISITORS-1 (plan PLANNING_guest_mode_split_2026_11.md
# rev 4 §7). All rung 1 (reviewed code change): they decide house-state
# entry. Read as `const.X` at call time, never imported by name.
#
# Kill switch: False = today's 30-min guest-room gate enters GUEST
# (byte-identical: guest_armed, guest_reason, confidence, infer result);
# no DB walk is scheduled.
GUEST_NIGHT_STAY_RULE_ENABLED: Final = True
# Night qualifies iff a guest room was occupied by non-resident time for at
# least this share of the house sleep window. Fitted to the replay plateau
# 0.20-0.30 (plan §5.3). 0 = any non-resident occupied time qualifies
# (resident time is subtracted first, review A-L2); > 1 = never.
GUEST_NIGHT_MIN_FRACTION: Final = 0.25
# Rev 5 (operator 2026-11-09, "sustained occupancy during the day and an
# overnight should suffice"): the latch turns on at an ENTRY-QUALIFIED night
# (night >= GUEST_NIGHT_MIN_FRACTION AND the same room's day window >=
# GUEST_STAY_DAY_MIN_FRACTION) with at least ENTRY night-qualifying nights
# among the last LOOKBACK; off after min(GUEST_STAY_EXIT_MAX_NIGHTS, n)
# straight non-qualifying nights, n = qualifying nights in the stay so far
# (rev 6 + operator cap; LOOKBACK when GUEST_STAY_EXIT_SCALES_WITH_STAY is
# False).
# ENTRY is the second-night GUARD: 1 = the entry-qualified night alone
# suffices; 2 removes every single-night entry in the replay at a cost of two
# stay days (plan §5.4, §7). ENTRY is clamped to 1..LOOKBACK, LOOKBACK >= 1.
GUEST_STAY_ENTRY_NIGHTS: Final = 1
GUEST_STAY_LOOKBACK_NIGHTS: Final = 3
# Rev 6: the exit length scales with the stay: min(GUEST_STAY_EXIT_MAX_NIGHTS,
# n) straight empty nights end it, n = qualifying nights since the stay
# started (counted from the entry night's lookback count). One-night visits
# are held 1 day instead of 3. A house-state policy fitted on
# one stay, so a reviewed change. False = rev 5 fixed exit (LOOKBACK straight
# misses), byte-identical.
GUEST_STAY_EXIT_SCALES_WITH_STAY: Final = True
# Operator ruling 2026-11-09: a stay ends after at most this many straight
# empty nights (the scaled exit is min(this, n)). Replay at 2: the October
# stay ends after the empty nights 10-13/10-14 (active 09-28..10-14, 17 of 21
# days; was 20 at 3). Separate from LOOKBACK,
# which still sets the entry count window. Clamped >= 1. Only used when
# GUEST_STAY_EXIT_SCALES_WITH_STAY is True (False = rev 5, LOOKBACK misses).
GUEST_STAY_EXIT_MAX_NIGHTS: Final = 2
# Re-entry grace (operator 2026-11-09): for this many days after a stay ENDS
# BY EMPTY NIGHTS (not by the Guest Left button), ONE qualifying night alone,
# in any guest room, re-enters GUEST (no day test): a guest away overnight who
# sleeps in the room again is the same stay. Counted from the night that
# ended the stay. 0 = off. Ignored when GUEST_STAY_EXIT_SCALES_WITH_STAY is
# False (that path stays rev 5 exactly).
GUEST_STAY_REENTRY_GRACE_DAYS: Final = 7
# Exit day veto (operator 2026-11-10, AUDIT_guest_onset_thresholds_and_hvac_
# evidence_states_2026_11_10.md §1.4-§1.5): the stay does NOT end on empty
# nights while any guest room's non-resident day fraction (the same 10:00 ->
# sleep_start day window as the day test) is >= this on a day paired with a
# night inside the exit window. Replay: recovers 10-17 (19 of 21 stay days),
# 0 false days 10-19..11-08. A day that starts before a "Guest left" press
# never vetoes (the press always wins). Kill switch: > 1 = veto off (rev 6
# exit, byte-identical). Ignored when GUEST_STAY_EXIT_SCALES_WITH_STAY is
# False (that path stays rev 5 exactly). Module constant: a house-state exit
# policy fitted on one stay, so a reviewed change.
GUEST_STAY_EXIT_DAY_VETO_FRACTION: Final = 0.10
# Day test (rev 5). Fitted: replay plateau 0.03-0.20 at day start 10; above
# 0.21 the October stay is never entered (recall cliff). 0 = day test off;
# > 1 = never enters (exit unaffected).
GUEST_STAY_DAY_MIN_FRACTION: Final = 0.10
# Day window start, local hour (clamped 0..23); the window ends at the house
# sleep_start_hour. If it leaves < 1 h before the night window, the day
# window is the 1 h before the night (no empty window).
GUEST_STAY_DAY_START_HOUR: Final = 10
# True = the day must precede the night. False = the day after the night also
# counts (judged at the walk after the next night; widens entry, never exit).
GUEST_STAY_DAY_BEFORE_NIGHT: Final = True
# A failed stay walk (DB error) is retried after this many seconds instead of
# waiting for the next morning (build reviews A-M1 / B-M2). Fixed backoff;
# the WARNING is still logged once per local day.
GUEST_STAY_ERROR_RETRY_S: Final = 900
# How many nights back the deterministic DB walk starts. Clamped at read to
# >= GUEST_STAY_LONG_NM_DAYS + GUEST_STAY_LOOKBACK_NIGHTS (else the stay's
# `since` is re-dated inside the walk every morning and the D4 trip-wire can
# never fire; plan review R16), and >= LOOKBACK.
GUEST_STAY_REPLAY_NIGHTS: Final = 35
# D4 trip-wire: one HIGH stuck-signal NM when the stay latch has been on for
# more than this many days (the one real stay was 21). 0 = off.
GUEST_STAY_LONG_NM_DAYS: Final = 28
# visitors_present camera leg (Path A). D0 measured it noisy (plan §3.1).
# False = legs.cam always False.
VISITORS_CAM_LEG_ENABLED: Final = True

# Room types
ROOM_TYPE_BEDROOM: Final = "bedroom"
ROOM_TYPE_CLOSET: Final = "closet"
ROOM_TYPE_BATHROOM: Final = "bathroom"
ROOM_TYPE_MEDIA_ROOM: Final = "media_room"
ROOM_TYPE_GARAGE: Final = "garage"
ROOM_TYPE_UTILITY: Final = "utility"
ROOM_TYPE_COMMON_AREA: Final = "common_area"
ROOM_TYPE_GENERIC: Final = "generic"
ROOM_TYPE_INFRASTRUCTURE: Final = "infrastructure"  # v4.2.0: Always-on equipment rooms
# HVAC-ZONE-CONDITIONING-DEMAND-1 D4 (2026-09-16): "hallway" enum — a
# CIRCULATION exclusion for the HVAC-occupancy denomination. Hallways carry
# transit occupancy that MUST NOT arm zone conditioning. All non-HVAC surfaces
# treat this exactly like any other room type (lighting, fans, covers unchanged).
ROOM_TYPE_HALLWAY: Final = "hallway"

# ROOM-TYPE-TRIMMED-MENU-1 (rung 1): room options menu steps, in render
# order, and the steps each room type shows by default.
# Applies in Simple AND Advanced mode (2026-11-05); Advanced mode only
# reveals Advanced fields inside steps. A hidden step still appears when it
# holds a non-default value, and "More settings" shows every step
# (config_flow.py async_step_init room branch).
ROOM_MENU_STEPS_ALL: Final = (
    "basic_setup", "sensors", "devices",
    "options_lighting_behaviour", "options_covers",
    # AI-ROOM-RULES-TRUST-REPAIR-1 §7: one "Room rules" entry replaces
    # "Automation Chaining" and "AI Rules".
    "room_rules",
    "climate", "sleep_protection", "music_following",
    "energy", "notifications",
)
_ROOM_MENU_CORE = ("basic_setup", "sensors", "devices", "options_lighting_behaviour")
ROOM_MENU_STEPS_BY_TYPE: Final = {
    ROOM_TYPE_COMMON_AREA: ROOM_MENU_STEPS_ALL,
    ROOM_TYPE_BEDROOM: ROOM_MENU_STEPS_ALL,
    ROOM_TYPE_MEDIA_ROOM: ROOM_MENU_STEPS_ALL,
    ROOM_TYPE_GENERIC: ROOM_MENU_STEPS_ALL,
    ROOM_TYPE_BATHROOM: _ROOM_MENU_CORE + ("options_covers", "climate", "notifications"),
    ROOM_TYPE_GARAGE: _ROOM_MENU_CORE + ("energy", "notifications"),
    ROOM_TYPE_INFRASTRUCTURE: _ROOM_MENU_CORE + ("climate", "energy", "notifications"),
    ROOM_TYPE_CLOSET: _ROOM_MENU_CORE + ("options_covers",),
    ROOM_TYPE_HALLWAY: _ROOM_MENU_CORE + ("options_covers",),
    ROOM_TYPE_UTILITY: _ROOM_MENU_CORE,
}

# --- Step 2: Sensors ---
CONF_MOTION_SENSORS: Final = "motion_sensors"
CONF_MMWAVE_SENSORS: Final = "presence_sensors"  # Note: blueprint calls them presence_sensors
CONF_OCCUPANCY_SENSORS: Final = "occupancy_sensors"  # Combined motion+presence sensors

# URA-SENSOR-TUNING-1 Phase A (Rev 2): per-room "Radar settings" block for
# Hobeian ZK/ZX presence radars. Shape:
#   {binary_sensor_entity_id: {field_name: raw_value}}
# A field whose UI value was "Leave as is" is OMITTED from the per-entity
# dict (absence = never written). See domain_coordinators/radar_tuning.py.
CONF_RADAR_SETTINGS: Final = "radar_settings"

# Presence provenance-split cycle: Tier-1 occupancy provenance vocabulary.
# Used by ZonePresenceTracker._room_provenance keys and the entity classifier.
# Order is intentional — mmwave preferred over motion when an entity matches
# both substrings (e.g. "mmwave_motion"). See _classify_entity_kind in
# domain_coordinators/presence.py.
TIER1_KINDS: Final = ("motion", "mmwave", "occupancy")

# --- SENSOR-CAPABILITY-1 (plan: docs/planning/PLANNING_sensor_capability_vs_role.md) ---
# CAPABILITY layer sits ABOVE the three CONF lists. The CONF lists remain the
# WIRING declaration (what URA is subscribed to) and their kinds remain
# TIER1_KINDS-valued for the substrate dispatch channel (I3). Capability is
# resolved at the CONSUMPTION site via `sensor_role.resolve_role`, NOT at the
# substrate dispatch site — this bounds blast radius per new kind to O(1)
# instead of O(N sites iterating TIER1_KINDS). Extending TIER1_KINDS itself
# is deliberately OUT of scope; `presence._audit_provenance_invariants`
# RAISES on kinds outside TIER1_KINDS ∪ {"tier1"} and that is the desired
# failure mode when a capability kind leaks onto the legacy channel.
#
# Capability kind vocabulary (rung 1 — module constant; changing it is a
# schema change that must go through code review, never operator config).
CAPABILITY_KIND_MOTION: Final = "motion"
CAPABILITY_KIND_MMWAVE: Final = "mmwave"
CAPABILITY_KIND_OCCUPANCY: Final = "occupancy"
CAPABILITY_KIND_PIR: Final = "pir"
CAPABILITY_KIND_BED: Final = "bed"
CAPABILITY_KIND_CAMERA_PRESENCE: Final = "camera_presence"
CAPABILITY_KIND_BLE_PRESENCE: Final = "ble_presence"
CAPABILITY_KIND_PIR_SPLIT: Final = "pir_split"

# TIER1_CAPABILITIES is a SUPERSET of TIER1_KINDS. Consumers that ask role
# questions may see any of these values; consumers of the legacy substrate
# dispatch channel see ONLY TIER1_KINDS members.
TIER1_CAPABILITIES: Final = TIER1_KINDS + (
    CAPABILITY_KIND_PIR,
    CAPABILITY_KIND_BED,
    CAPABILITY_KIND_CAMERA_PRESENCE,
    CAPABILITY_KIND_BLE_PRESENCE,
    CAPABILITY_KIND_PIR_SPLIT,
)

# Trust class vocabulary (rung 1) — closed set; open strings would defeat
# the role-query matrix's testability. Strong-evidence sensors are DEMOTED
# from stuck-candidate lists and ELEVATED into the corroborator set.
TRUST_CLASS_STRONG_EVIDENCE: Final = "strong_evidence"
TRUST_CLASS_WITNESS: Final = "witness"
TRUST_CLASS_WEAK_WITNESS: Final = "weak_witness"
TRUST_CLASSES: Final = (
    TRUST_CLASS_STRONG_EVIDENCE,
    TRUST_CLASS_WITNESS,
    TRUST_CLASS_WEAK_WITNESS,
)

# Failure-mode vocabulary (rung 1) — enumerates whether the failure of this
# sensor is INDEPENDENT of another sensor's failure. Used later by the
# corroboration/independence logic; carried through capability today.
FAILURE_MODE_PHYSICAL_INDEPENDENT: Final = "physical_independent"
FAILURE_MODE_CORRELATED_WIRELESS: Final = "correlated_wireless"
FAILURE_MODE_CORRELATED_BRIDGE: Final = "correlated_bridge"
FAILURE_MODE_UNKNOWN: Final = "unknown"
FAILURE_MODES: Final = (
    FAILURE_MODE_PHYSICAL_INDEPENDENT,
    FAILURE_MODE_CORRELATED_WIRELESS,
    FAILURE_MODE_CORRELATED_BRIDGE,
    FAILURE_MODE_UNKNOWN,
)

# Per-room operator-declarable capability overrides. Absent key = empty
# dict = byte-identical fallback (I1). Rung 2 (options flow).
#
# Shape: {entity_id: {"kind": <TIER1_CAPABILITIES>,
#                     "trust_class": <TRUST_CLASSES>,
#                     "failure_mode": <FAILURE_MODES>}}
#
# Only "kind" is required in a declaration; trust_class and failure_mode
# default per capability (see sensor_capability.DEFAULT_TRUST_BY_KIND /
# DEFAULT_FAILURE_MODE_BY_KIND).
CONF_SENSOR_CAPABILITIES: Final = "sensor_capabilities"

# v3.2.4: CONF_PHONE_TRACKER deprecated - use person tracking with Bermuda instead
CONF_PHONE_TRACKER: Final = "phone_tracker"  # DEPRECATED in v3.2.4 - kept for migration
# v3.2.4: Scanner areas for sparse scanner homes (optional override)
CONF_SCANNER_AREAS: Final = "scanner_areas"  # List of HA area_ids where BLE scanners are
# v4.7.16 D4: Per-room opt-out for camera-presence Tier 2 signal contribution.
# When True, presence.py discovery skips tracker.register_camera() for the
# zone owning this room's area_id. Use for rooms with chronic camera
# person-classifier false positives (TV reflections, sun-glare hallways).
# The room still appears in URA; only its camera signal is muted. Lazy
# default per v4.7.4.4 Bug Class #46 doctrine — no migration helper,
# absent key reads as False.
CONF_DISABLE_CAMERA_PRESENCE: Final = "disable_camera_presence"
DEFAULT_DISABLE_CAMERA_PRESENCE: Final = False

# v4.7.16 D3: BLE evidence weight for rooms borrowing a scanner via
# CONF_SCANNER_AREAS (ble_tier=2). Tier 1 rooms (own scanner) implicitly
# weight 1.0; Tier 0 rooms (no BLE) weight 0.0. Operator-tunable constant —
# raise toward 1.0 for high-confidence borrowed scanners; lower toward
# 0.3 for noisier shared scanners. Not exposed via options flow in
# v4.7.16; see PLANNING_v4.7.16 §2 D3 rationale.
BLE_TIER_2_WEIGHT: Final = 0.6

# ble_extend_not_create — BLE-extends-occupancy predicate multiplier.
#
# History:
#   - 2026-07-17: introduced as the window-width multiplier for the
#     recent-motion confirmation leg (b) of the two-leg admission
#     predicate in the coordinator BLE block. Admission required
#     `_last_motion_time` within (multiplier x occupancy_timeout) OR
#     chain-unbroken (leg (a)).
#   - 2026-08-10 (BLE-WARM-CREATE-1): leg (b) was measured admitting
#     BLE-only CREATE events off adjacent-room bleed and was DELETED.
#     Admission is now CHAIN-ONLY.
#
# In the BLE block this constant no longer scales a window; it is
# purely the ON/OFF kill switch for the chain-based BLE hold. In the
# D2 mmWave-fan demotion block (also in coordinator.py) the same
# constant is still read as a PIR-staleness multiplier — do NOT
# interpret the constant as pure-kill globally. Read the two blocks
# together before changing this value.
#
# Rung: module constant (Numbers Get Knobs rung 1). Safety/trust bound
# on a truth-source-elevation predicate; not operator-tuned per-deployment.
# Kill semantics: setting to 0 disables the BLE hold path entirely
# (chain-leg predicate always false → BLE can neither create nor
# extend) AND disables the D2 mmWave-fan demotion block entirely via its
# own outer `MULT > 0` guard (coordinator.py; the staleness arithmetic
# never runs at 0 — it is NOT a threshold-collapse).
# --- MULT clean-break split 2026-08-10 (MULT_SPLIT_APPROVED_2026_08_10) ---
# Single-user, no back-compat: the ambiguous multi-purpose
# BLE_MOTION_CONFIRM_MULTIPLIER is REPLACED by two purpose-named
# constants. No deprecated alias. Both remain rung-1 module constants
# because they are safety/trust bounds; changing either should require
# code review.
#
# 1) BLE_CHAIN_HOLD_ENABLED — bool KILL SWITCH for the BLE chain-hold
#    admission gate in the coordinator BLE block. Post-BLE-WARM-CREATE-1
#    (v5.66.0) that block is a pure on/off gate; MULT>0 semantics
#    collapse to "enabled". Setting False disables the BLE hold path
#    entirely (chain-leg predicate always false → BLE can neither
#    create nor extend). Kill semantics: `False`.
BLE_CHAIN_HOLD_ENABLED: Final = True

# BLE-LOCATION-QUALITY-1 (plan docs/planning/PLANNING_ble_rearm_and_fleet_
# fraction.md rev 2 §1.3, D1). While a room is held by BLE alone (chain
# unbroken, `_ble_only_hold_since` set), ONE absent BLE stretch per BLE-only
# hold episode is bridged for up to this many seconds from the first empty
# read, so a one-tick Bermuda blip into the hallway does not end the session.
# Never creates occupancy (needs the chain). 90 s covers 84 % of measured
# short returns (D1.0 probe, 2026-11-01). Rung 1: a trust bound on a BLE
# hold, same governance as BLE_CHAIN_HOLD_ENABLED. Kill semantics: 0.
BLE_ABSENCE_GRACE_S: Final = 90

# 2) D2_PIR_STALENESS_MULTIPLIER — INT multiplier consumed by the D2
#    mmWave-fan demotion block: PIR staleness threshold =
#    `D2_PIR_STALENESS_MULTIPLIER × occupancy_timeout`. Also guards the
#    outer `MULT > 0` predicate that disables the D2 block entirely
#    (mirrors the historical MMWAVE_FAN_CORROBORATION guard). Kill
#    semantics: `0` disables the whole D2 predicate (outer guard);
#    this is NOT a threshold-collapse (staleness arithmetic never
#    runs at 0). Value 2 = 2× room's motion timeout (bedroom 60min,
#    closet 8min).
D2_PIR_STALENESS_MULTIPLIER: Final = 2

# v4.7.16 D3 (post-review B MEDIUM #1): kill switch for the per-room
# weighted veto block in _run_inference. Default ON because D3 is the
# scaffolding for the v4.7.15 helper integration; future cycles will
# flip it from diagnostic → gating. Operator can set False to skip the
# per-cycle work (~1200 string normalizations / cycle on a 30-room
# install) when the diagnostic data is not in use. Module-level
# constant rather than an options-flow field because this is a
# performance kill-switch, not a user-facing knob.
D3_DIAGNOSTIC_ENABLED: Final = True

# HOUSE-STATE-AWAY-FLAP-UNTRACKED-OCCUPANT-1 (plan
# PLANNING_house_state_sleep_mask_ble_memory_observability.md Rev 2).
# Rung 1 (review-only): both change the house-state AWAY decision, so a
# flip must go through review, not a dashboard slider.
#
# D1 kill switch. True: the nobody-home branch of the inference engine
# reads a SLEEP-mode zone's raw ("night") occupancy instead of treating
# the SLEEP-pinned zone as empty, and (D1b) after the sleep window ends
# that raw occupancy counts as people so SLEEP can discharge via WAKING.
# False: today's masked behaviour (every SLEEP-pinned zone reads empty).
# The Rev 2 fan-loop breaker was dropped by stress test P5 (parked).
PRESENCE_NOBODY_HOME_READS_RAW_IN_SLEEP: Final = True
# D1 trip-wire (Rev 2.1, AUDIT_census_arc_and_away_holistic.md §P5): one
# stuck-signal NM when the house is STILL in SLEEP, census 0, held ONLY by
# raw occupancy, more than this many seconds after the sleep window ENDS
# (the D1b wake discharge failed). An overnight raw hold is normal on a
# census-0 house and never fires. Rung 1: review-only safety bound.
# Kill switch: 0 disables.
SLEEP_RAW_HOLD_NM_BOUND_S: Final = 5400
# D2 kill switch. True: a person whose Bermuda room fix is STALE (younger
# than CONF_PERSON_DECAY_TIMEOUT) counts as home in the path-α/β trusted
# denominator. False: STALE persons are excluded (pre-cycle behaviour).
# CONF_PERSON_DECAY_TIMEOUT = 0 also makes D2 inert (STALE never assigned).
PRESENCE_STALE_RESIDENT_COUNTS_HOME: Final = True
# Sleep-mask cycle Rev 3 (plan §R3 / §R3.1 / §R3.2, ZONE-TRACKER-PER-SENSOR-
# WIPE-1). Rung 1: a correctness fix on a SHARED primitive (occupancy
# substrate + zone tracker); flipping it must be reviewed.
# True: a zone room is occupied iff ANY registered Tier-1 sensor reads `on`
#   — the substrate's per-kind bool is the OR over the room's entities of
#   that kind (seed AND live, one rule `_kind_on_now`), an off-edge clears
#   only its own kind in the tracker, a deleted entity / removed room /
#   boot-settle change discharges exactly, and the D4d trip-wire runs.
# False: byte-identical to the reviewed branch dad3bf6e7 — last-writer per
#   (room, kind), full-room clear on any off-edge, and the D-H1 night
#   live-sensor limb + WAKING forcing line in presence.py (the workaround).
# READ RULE (plan §R3.2.2): every reader does `_ura_const.
# ZONE_OCCUPANCY_PER_ENTITY_ENABLED` at call time (attribute read on the
# const module) — never `from ..const import` — so ONE test patch reaches
# presence.py, occupancy_substrate.py and __init__.py. Lint-enforced.
ZONE_OCCUPANCY_PER_ENTITY_ENABLED: Final = True
# D4d trip-wire bound (plan §R3.6 / §R3.1.7, PICK R3-3): one HIGH
# stuck-signal NM when the house is held out of AWAY by Tier-1 room sensors
# alone (census 0, every trusted tracker away, no BLE) for longer than this.
# In practice it pages only while the Frigate fleet is dark (otherwise path
# alpha discharges the empty house). Rung 1 (review-only safety bound).
# Kill switch: 0 disables. Only runs while ZONE_OCCUPANCY_PER_ENTITY_ENABLED.
ZONE_HOLD_ALL_AWAY_NM_BOUND_S: Final = 7200

# Fan-noise mitigation D1 (Layer-1 silent interference-conditioned discount
# + decay). Per-Presence-Coordinator hold duration applied when a room is
# fan-interference-suspect AND the BLE corroboration ladder says
# not-corroborated. The hold can only EXTEND occupancy via the derived
# `_room_occupied` view — it NEVER shortens a genuinely-occupied room.
# Default mirrors the camera-tier 300s convention
# (`_CAMERA_OCCUPANCY_TIMEOUT_SECONDS` at presence.py:71). Range 60-1800.
# The whole feature (observation diagnostic + gate hold) is kill-switched
# by `D3_DIAGNOSTIC_ENABLED` above — operator collapsed the proposed
# `CONF_FAN_INTERFERENCE_GATE_ENABLED` into the existing flag per the
# locked decision 2026-06-04.
CONF_FAN_INTERFERENCE_HOLD_S: Final = "fan_interference_hold_s"
DEFAULT_FAN_INTERFERENCE_HOLD_S: Final = 300

# Fan-noise mitigation D1: per-room adjacency list for Layer-2 BLE
# corroboration ("probably the same person drifting" — bathroom <-> bedroom).
# Stored as a list of OTHER room entry_ids. Empty list is SAFE — L2 simply
# does not fire and the gate falls back to L1 + L3. No migration helper
# per Bug Class #46 lazy-derivation doctrine: readers use
# ``entry.options.get(CONF_ADJACENT_ROOMS, [])``.
CONF_ADJACENT_ROOMS: Final = "adjacent_rooms"

# Fan-noise Mode-2 mitigation (room-tier BLE-gated fan-pause + clean recheck).
# Master kill switch per PresenceCoordinator; default False = opt-in.
CONF_FAN_RECHECK_ENABLED: Final = "fan_recheck_enabled"
DEFAULT_FAN_RECHECK_ENABLED: Final = False

# Per-room opt-in. Default True — operator wants the recheck broadly active
# (Exercise + Jaya + Ziri are the motivating rooms); find-and-disable per room
# rather than find-and-enable. Master switch + sleep gate still bound behaviour.
CONF_ROOM_FAN_RECHECK_ENABLED: Final = "room_fan_recheck_enabled"
DEFAULT_ROOM_FAN_RECHECK_ENABLED: Final = True

# Per-room Tier-1-only weak-authorize via L2 adjacent-empty path. Default True
# (advanced/collapsed) — a user is unlikely to discover and flip this, so a
# False default would leave it inert; find-and-disable instead. Ignored in
# Tier-2 (where L2 is an unconditional safety veto, never flag-gated).
CONF_FAN_RECHECK_L2_ALLOWED: Final = "fan_recheck_l2_allowed"
DEFAULT_FAN_RECHECK_L2_ALLOWED: Final = True

# Per-room still-capability attestation for Tier-0/2 rooms. With no scanner,
# BLE absence cannot authorize a drop — the drop rests on the physical recheck.
# Safe ONLY if the room's mmwave can see stillness. Default True (advanced/
# collapsed) — find-and-disable per room. Ignored for Tier-1 rooms (BLE
# backstops the recheck).
CONF_FAN_RECHECK_TRUST_SENSORS_OK: Final = "fan_recheck_trust_sensors_ok"
DEFAULT_FAN_RECHECK_TRUST_SENSORS_OK: Final = True

# Settle time before pausing — gives L1/L2 a chance to fire and cancel.
CONF_FAN_RECHECK_ARM_DELAY_S: Final = "fan_recheck_arm_delay_s"
DEFAULT_FAN_RECHECK_ARM_DELAY_S: Final = 60

# Fan spin-down window. Long enough for airflow to stop so mmwave sees a clean field.
CONF_FAN_RECHECK_SPINDOWN_S: Final = "fan_recheck_spindown_s"
DEFAULT_FAN_RECHECK_SPINDOWN_S: Final = 30

# After spin-down, hold fan off while observing mmwave. Drops -> fan-coupled,
# release; persists -> real presence, restore.
CONF_FAN_RECHECK_WINDOW_S: Final = "fan_recheck_window_s"
DEFAULT_FAN_RECHECK_WINDOW_S: Final = 60

# Per-room rate limit. Fan-noise Rev 2 C4: 1800 -> 900 (a false negative
# no longer eats 30 min; operator may raise it on the CM options form).
CONF_FAN_RECHECK_COOLDOWN_S: Final = "fan_recheck_cooldown_s"
DEFAULT_FAN_RECHECK_COOLDOWN_S: Final = 900

# Fan-noise Rev 2 C4: scale the recheck window by the room's dominant
# presence-sensor family (sensor_capability.SENSOR_FAMILY_RECHECK_FACTOR).
# Rung 2 (CM options, Advanced). Kill switch: False -> family factor 1.0
# everywhere (byte-identical pre-C4 window).
CONF_FAN_RECHECK_FAMILY_SCALING_ENABLED: Final = "fan_recheck_family_scaling_enabled"
DEFAULT_FAN_RECHECK_FAMILY_SCALING_ENABLED: Final = True

# Hard ceiling per room per hour. 0 disables.
CONF_FAN_RECHECK_MAX_PER_HOUR: Final = "fan_recheck_max_per_hour"
DEFAULT_FAN_RECHECK_MAX_PER_HOUR: Final = 2

# HVAC handshake duration. Sized as SPINDOWN + WINDOW + 2*margin.
CONF_FAN_RECHECK_HVAC_SUPPRESS_S: Final = "fan_recheck_hvac_suppress_s"
DEFAULT_FAN_RECHECK_HVAC_SUPPRESS_S: Final = 600
# Fan-noise Rev 2 review B-1 (rung 1): the HVAC / room-tier suppress window
# must outlast the pause itself (spindown + effective window) by this
# margin, else the HVAC tier books URA's own pause as a manual OFF.
FAN_RECHECK_SUPPRESS_MARGIN_S: Final = 60
# Fan-noise Rev 2 review A-M2/B-2 (rung 1): a fan entity held at its last
# known-good ON belief while unavailable decays to OFF after this long
# continuously unavailable (measured flaps are ~20-40 s; a dead / wall-
# powered-off fan must not hold "fan on" forever).
FAN_BELIEF_UNAVAILABLE_TTL_S: Final = 120

# FIX C (room-tier fan manual-off cooldown).
# Duration (seconds) that a manually-off fan is held OFF against re-arm
# by the room-tier temperature-fan path (automation.py
# handle_temperature_based_fan_control) after an external actor turns
# the fan off. Mirrors the HVAC-tier manual-off cooldown at
# hvac_fans.py:207-217 (which previously hard-coded 1h inline).
#
# Rung: module constant per CLAUDE.md "Numbers Get Knobs" — safety
# cooldown that protects manual actions; misconfiguring it re-creates
# the exact re-arm bug, so tuning requires reviewed code change.
#
# Kill switch: 0 = feature disabled (pre-fix behavior). Use if a bad
# interaction with a specific room config appears live and needs
# reversal without a rollback.
DEFAULT_FAN_MANUAL_OFF_COOLDOWN_S: Final = 3600

# FAN-MANUAL-1 (2026-08-10). Symmetric ON-side of the manual-off
# cooldown. When URA detects an external actor turning a fan ON, honor
# that intent for this many seconds before allowing any URA
# ``turn_off`` to fire against the fan (temperature-below-threshold
# revert, vacancy sweep, FAN_SLEEP_OFF, HVAC vacancy/temp OFF).
# Discharge conditions (bounded runtime + external OFF + allowlisted
# trigger paths + safety + fan_control_enabled off) enumerated in
# docs/planning/PLANNING_fan_manual_on_override.md §5.3.
#
# Rung: module constant per CLAUDE.md "Numbers Get Knobs". The value
# governs whether a comfort revert can fire against a human's explicit
# ON action; misconfiguring re-creates the original "system overrules
# the human" complaint. Tuning should require a reviewed code change.
#
# Kill switch: 0 = feature disabled (no hold ever opens; pre-fix
# behavior). Mirrored on the per-room CONF (explicit 0 in the
# per-room override disables the feature for that room only).
DEFAULT_FAN_MANUAL_ON_HOLD_S: Final = 3600
CONF_FAN_MANUAL_ON_HOLD_S: Final = "fan_manual_on_hold_s"

# ---------------------------------------------------------------------------
# FAN-LAYER-1 D2 (2026-08-10) — Trigger-path vocabulary for FanPolicyOracle.
# ---------------------------------------------------------------------------
#
# Closed enum per PLAN §7.2 (mitigates Bug Class #22 — enum drift). Every
# writer that consults ``FanPolicyOracle.may_turn_*`` MUST pass one of the
# strings below as ``trigger_path``.
#
# String VALUES are the canonical policy tokens per PLAN §7.2. Session 1
# adds only the constants (this file) and the oracle module; no writer
# currently emits these strings. Later sessions (D3-D7) migrate writers;
# at that point the enum value MUST be string-identical to any pre-existing
# log literal the writer emitted for the same policy — the per-writer
# parity fixture is the check.
#
# Session-1 grep confirmation: none of the strings below currently exist as
# bare literals in ``automation.py`` / ``hvac.py`` / ``hvac_fans.py`` /
# ``hvac_predict.py`` / ``actuator_reconciler.py`` / ``presence_fan_recheck.py``
# (searched 2026-08-10). They therefore BECOME the canonical policy tokens
# once wired; log-literal parity is enforced per-writer at D3+ migration.
#
# Rung 1 (module const) per CLAUDE.md "Numbers-Get-Knobs".
FAN_TRIGGER_TEMP_ROOM: Final = "temp_room"                     # W1 room-tier OFF (temp threshold + vacancy)
FAN_TRIGGER_SLEEP_OFF: Final = "sleep_off"                     # W2 room-tier sleep policy OFF (room-window axis)
FAN_TRIGGER_SLEEP_ONSET_ON: Final = "sleep_onset_on"           # W3 room-tier sleep-onset ON (room-window axis)
FAN_TRIGGER_TEMP_ROOM_ON: Final = "temp_room_on"               # W3 room-tier temperature ON
FAN_TRIGGER_TEMP_HVAC: Final = "temp_hvac"                     # W4 HVAC-tier OFF chokepoint
FAN_TRIGGER_HVAC_SLEEP_ONSET_ON: Final = "hvac_sleep_onset_on" # HVAC-tier sleep-onset ON (house_state axis)
FAN_TRIGGER_KILL_SWITCH: Final = "fan_control_disabled"        # W5 operator kill switch (mass OFF)
FAN_TRIGGER_RECONCILE_ON: Final = "reconcile_on"               # W7 actuator reconciler ON
FAN_TRIGGER_RECONCILE_OFF: Final = "reconcile_off"             # W7 actuator reconciler OFF
FAN_TRIGGER_HVAC_VACANCY: Final = "hvac_vacancy_sweep"         # W8 HVAC zone-vacancy sweep OFF
FAN_TRIGGER_HVAC_PREARRIVAL: Final = "hvac_prearrival"         # W9 HVAC pre-arrival OFF
FAN_TRIGGER_HVAC_PREARRIVAL_ON: Final = "hvac_prearrival_on"   # W12 HVAC pre-arrival ON
FAN_TRIGGER_RECHECK_PAUSE: Final = "recheck_pause"             # W10 recheck pause OFF
FAN_TRIGGER_RECHECK_RESTORE: Final = "recheck_restore"         # W10 recheck restore ON
FAN_TRIGGER_SAFETY: Final = "safety"                           # legacy freeze / point-source safety
FAN_TRIGGER_SAFETY_STOP: Final = "safety_stop"                 # W11 mass safety fan stop (smoke/CO)
# NOTE: humidity fans are FULLY OUTSIDE the layer per PLAN §13 M2.
# There is intentionally NO FAN_TRIGGER_HUMIDITY_ON.

FAN_TRIGGER_ALL: Final = frozenset({
    FAN_TRIGGER_TEMP_ROOM, FAN_TRIGGER_SLEEP_OFF, FAN_TRIGGER_SLEEP_ONSET_ON,
    FAN_TRIGGER_TEMP_ROOM_ON, FAN_TRIGGER_TEMP_HVAC,
    FAN_TRIGGER_HVAC_SLEEP_ONSET_ON, FAN_TRIGGER_KILL_SWITCH,
    FAN_TRIGGER_RECONCILE_ON, FAN_TRIGGER_RECONCILE_OFF,
    FAN_TRIGGER_HVAC_VACANCY, FAN_TRIGGER_HVAC_PREARRIVAL,
    FAN_TRIGGER_HVAC_PREARRIVAL_ON,
    FAN_TRIGGER_RECHECK_PAUSE, FAN_TRIGGER_RECHECK_RESTORE,
    FAN_TRIGGER_SAFETY, FAN_TRIGGER_SAFETY_STOP,
})

# Trigger requires occupancy_source == "mmwave" for N consecutive ticks.
CONF_FAN_RECHECK_MMWAVE_HISTORY_TICKS: Final = "fan_recheck_mmwave_history_ticks"
DEFAULT_FAN_RECHECK_MMWAVE_HISTORY_TICKS: Final = 3

# room_type as a conservatism DIAL (D1.5): high-still-risk types extend the
# recheck window and force L3-only in Tier-1. NOT an eligibility gate.
ROOM_TYPE_RECHECK_FACTOR: Final = {
    "bedroom": 2.0,
    "media_room": 2.0,
}
DEFAULT_RECHECK_FACTOR: Final = 1.0

# STATE_OCCUPANCY_SOURCE value set when the room-tier fan-recheck releases.
OCCUPANCY_SOURCE_FAN_RECHECK_RELEASE: Final = "fan_recheck_release"

# mmWave fan-corroboration demotion (Tier-3 D2 — planning doc
# docs/planning/PLANNING_mmwave_corroboration_tier3.md §D2). Passive
# backstop to the pause-based fan-recheck (v5.23.0): when a room's
# occupancy is sustained by mmwave-alone AND fans have been on for
# ≥GRACE seconds AND no PIR motion in ≥MULT×occupancy_timeout AND no
# BLE-trustworthy person is present, demote the room to vacant (mmwave
# cannot SUSTAIN past its natural timeout under these conditions).
#
# Truth-preserving invariant: NEVER fires while any of {motion=True,
# occupancy(non-mmwave)=True, BLE person in room, camera-person in
# covered room} holds. Worst-case failure mode = a fan-suspect room
# reads vacant slightly earlier.
#
# Ordering vs recheck (v5.23.0): the pause-based recheck gets first
# crack; D2 does NOT evaluate while a recheck is in-flight for the
# room. D2's staleness bar (MULT×timeout) is deliberately HIGHER than
# recheck's trigger bar. D2 is the backstop for recheck-ineligible /
# rate-capped rooms.
#
# Kill switches (rung-1 module constants):
#   1) MMWAVE_FAN_CORROBORATION_ENABLED — disables the whole predicate.
#   2) D2_PIR_STALENESS_MULTIPLIER=0 — also disables the derived
#      staleness gate (mirrors the ble_extend_not_create kill).
#   3) D3_DIAGNOSTIC_ENABLED — third UPSTREAM kill switch: D2's
#      _compute_mmwave_fan_demoted_rooms wraps _compute_fan_interference_rooms,
#      which short-returns [] when D3_DIAGNOSTIC_ENABLED is False. Reuse
#      of the D3 primitive is BY DESIGN (single interference-conditional
#      reliability primitive); D2 is NOT decoupled from D3.
# MMWAVE_FAN_CORROBORATION_GRACE_S values below 300 are clamped to 300
# in the wrapper (fail-safe floor; see D-MED-2). Setting it very low
# does NOT disable the feature — use ENABLED=False for that.
MMWAVE_FAN_CORROBORATION_ENABLED: Final = True
MMWAVE_FAN_CORROBORATION_GRACE_S: Final = 600
OCCUPANCY_SOURCE_MMWAVE_FAN_DEMOTED: Final = "mmwave_fan_demoted"

# Fan-transition coincidence gate (rung-1 module constant).
#
# Separability probe (docs/planning/AUDIT_fan_signature_separability_probe.md,
# 2026-08-01) found that mmWave phantom-occupancy onsets align to the exact
# second (Δt ≤ 1-2s) of a fan power/speed TRANSITION, while steady-state fan
# runtime of 20+ hours produces zero phantom edges. Two independent rooms,
# two fan types, exact-second alignment.
#
# Semantics: when a room's occupancy would be NEWLY CREATED with source =
# mmwave (mmwave-sole rising edge) AND (now - fan_last_transition) <=
# FAN_TRANSITION_SUSPECT_WINDOW_S, the CREATION is suppressed. PIR / BLE /
# camera evidence inside the window still creates occupancy normally — only
# the mmwave-sole creation path is gated. The suppression does NOT extend
# an existing occupancy hold and does NOT interfere with D2 (sustain) or
# fan-recheck (test-under-fan). It gates CREATION only — the one direction
# nothing else covers.
#
# Kill switch: 0.0 disables the gate (matches other rung-1 kill-switch
# semantics in this file).
#
# RETIRED 2026-10-11 (PLANNING_fan_noise_running_rejection.md Rev 2, C5):
# 0.0. The gate only delayed creation by <=5 s while radars latch 55-240 s
# after a fan starts, and 23/27 of its fires were availability flaps (C3).
# Code kept; `_fan_transition_suppressed_count` stays readable (frozen).
FAN_TRANSITION_SUSPECT_WINDOW_S: Final = 0.0

CONF_DOOR_SENSORS: Final = "door_sensor"
CONF_DOOR_TYPE: Final = "door_type"
CONF_WINDOW_SENSORS: Final = "window_sensor"
# v4.7.8 D1: Per-room egress-window flag. When True (default), an opened
# window for this room counts toward the canonical HVAC zone's egress-pause
# threshold. Lazy default per v4.7.4.4 Bug Class #46 doctrine: no migration
# helper — readers must default to True when key is absent.
CONF_IS_EGRESS_WINDOW: Final = "is_egress_window"
DEFAULT_IS_EGRESS_WINDOW: Final = True
CONF_TEMPERATURE_SENSOR: Final = "temperature_sensor"
CONF_HUMIDITY_SENSOR: Final = "humidity_sensor"
CONF_ILLUMINANCE_SENSOR: Final = "illuminance_sensor"

# Door types
DOOR_TYPE_INTERIOR: Final = "interior"
DOOR_TYPE_EGRESS: Final = "egress"

# --- Step 3: Devices ---
CONF_LIGHTS: Final = "lights"
CONF_LIGHT_CAPABILITIES: Final = "light_capabilities"
CONF_FANS: Final = "fans"
CONF_HUMIDITY_FANS: Final = "humidity_fans"
CONF_COVERS: Final = "covers"
CONF_COVER_TYPE: Final = "cover_type"
# v4.5.9: per-room opt-out from HVAC solar-gain cover management. Default True
# preserves pre-v4.5.9 behavior; setting to False removes the room's covers
# from CoverController's discovery so HVAC won't close/open them. Per-room
# automation (timed open/close, exit close, entry open) is unaffected.
CONF_COVER_HVAC_MANAGED: Final = "cover_hvac_managed"

# v3.2.8.2: Multi-domain auto/manual devices (backward compatible)
CONF_AUTO_SWITCHES: Final = "auto_switches"  # Legacy - still supported
CONF_MANUAL_SWITCHES: Final = "manual_switches"  # Legacy - still supported
CONF_AUTO_DEVICES: Final = "auto_devices"  # New - supports switch, light, fan, input_boolean
CONF_MANUAL_DEVICES: Final = "manual_devices"  # New - supports switch, light, fan, input_boolean

# Supported device domains for auto/manual control
AUTO_MANUAL_SUPPORTED_DOMAINS: Final = ["switch", "light", "fan", "input_boolean"]

# Light capabilities
LIGHT_CAPABILITY_BASIC: Final = "basic"
LIGHT_CAPABILITY_BRIGHTNESS: Final = "brightness"
LIGHT_CAPABILITY_FULL: Final = "full"

# === v3.2.2.5: NIGHT LIGHT CONFIGURATION ===
# Night lights are a subset of CONF_LIGHTS used during sleep hours
CONF_NIGHT_LIGHTS: Final = "night_lights"
CONF_NIGHT_LIGHT_SLEEP_BRIGHTNESS: Final = "night_light_sleep_brightness"
CONF_NIGHT_LIGHT_SLEEP_COLOR: Final = "night_light_sleep_color"
CONF_NIGHT_LIGHT_DAY_BRIGHTNESS: Final = "night_light_day_brightness"
CONF_NIGHT_LIGHT_DAY_COLOR: Final = "night_light_day_color"

# NIGHT-LIGHT-ACTION-SELECTOR-1 (REV 3): one boolean knob — when True, night
# lights also come on at entry during the day (sleep=False, is_dark=False).
# Default False preserves the shipped behaviour for rooms whose night lights
# are purely dusk/sleep accents. Membership in CONF_NIGHT_LIGHTS wins over
# any CONF_LIGHTS_ON_ENTRY picker: an explicit on-entry list cannot force a
# night light on by day — this boolean does.
CONF_NIGHT_LIGHTS_BY_DAY: Final = "night_lights_by_day"
DEFAULT_NIGHT_LIGHTS_BY_DAY: Final = False

# NIGHT-LIGHT-QUIET-HOURS-1 (PLANNING_night_light_quiet_hours.md): per-room
# "night lights stay off from HH:MM until the house wakes". The toggle is
# the kill switch (default False = today's behaviour); the start time is
# ignored while it is off. Quiet ends at house_state waking/home_day, or at
# start + NIGHT_LIGHT_QUIET_MAX_HOURS, whichever comes first.
CONF_NIGHT_LIGHT_QUIET_ENABLED: Final = "night_light_quiet_enabled"
DEFAULT_NIGHT_LIGHT_QUIET_ENABLED: Final = False
CONF_NIGHT_LIGHT_QUIET_START: Final = "night_light_quiet_start"
DEFAULT_NIGHT_LIGHT_QUIET_START: Final = "01:00:00"
# Rung 1 (module const): safety cap against a stuck quiet (house never
# reports waking). Changing it should need review. Must be 1..23.
NIGHT_LIGHT_QUIET_MAX_HOURS: Final = 10
# House states that end quiet: "morning" by the state machine's own account
# (SLEEP -> WAKING -> HOME_DAY), plus post-sleep departures / returns (AWAY,
# ARRIVING), which are not sleepy-bathroom states. Re-sleep (WAKING -> SLEEP)
# re-entering quiet inside the window is intended. Semantic, not tunable.
NIGHT_LIGHT_QUIET_WAKE_STATES: Final = ("waking", "home_day", "away", "arriving")

# Night light defaults
DEFAULT_NIGHT_LIGHT_SLEEP_BRIGHTNESS: Final = 15  # 15% during sleep
DEFAULT_NIGHT_LIGHT_SLEEP_COLOR: Final = 2000  # Warm red (Kelvin)
# Operator 2026-10-02: sleep night lights default to the deep red the
# house's own night automations use (RGB 255,30,10 — red light is the least
# disruptive to sleep). Applies to colour-capable lights; white-only lights
# keep DEFAULT_NIGHT_LIGHT_SLEEP_COLOR (2000 K, the warmest kelvin).
CONF_NIGHT_LIGHT_SLEEP_HUE: Final = "night_light_sleep_hue"
NIGHT_LIGHT_SLEEP_HUE_RED: Final = "red"
NIGHT_LIGHT_SLEEP_HUE_WARM_WHITE: Final = "warm_white"
DEFAULT_NIGHT_LIGHT_SLEEP_HUE: Final = NIGHT_LIGHT_SLEEP_HUE_RED
NIGHT_LIGHT_SLEEP_RED_RGB: Final = (255, 30, 10)
DEFAULT_NIGHT_LIGHT_DAY_BRIGHTNESS: Final = 100  # Full brightness
DEFAULT_NIGHT_LIGHT_DAY_COLOR: Final = 4000  # Cool white (Kelvin)

# ROOM-LIGHTING-SETUP-REDESIGN-1 Slice E (v5.103.29) — time-of-day slots.
# Slot boundaries REUSE existing URA time notions — no new timers:
#   sleep = ``RoomAutomation.is_sleep_mode_active()`` (per-room sleep clock
#           + HouseState=="sleep" precedence from Slice D)
#   evening = NOT sleep AND ``is_dark == True`` (room lux, borrowed lux,
#             configured outdoor illuminance, or sun elevation <
#             ``SUN_DARK_ELEVATION_DEG`` — the ladder Slice B/B′ built)
#   day = otherwise
# See ``lighting/resolver.py::resolve_slot``. ABSENT new keys ⇒ today's
# behaviour exactly (resolver-equivalence tests still green).
# The Day and Sleep slots REUSE the existing night-light day/sleep settings
# above; Slice E adds ONLY the Evening slot's settings + optional per-slot
# scenes. Absent evening keys ⇒ the slot resolves to today's day/sleep
# behaviour depending on sun state, i.e. no visible change.
CONF_LIGHT_EVENING_BRIGHTNESS_PCT: Final = "light_evening_brightness_pct"
CONF_LIGHT_EVENING_COLOR_KELVIN: Final = "light_evening_color_kelvin"
CONF_NIGHT_LIGHT_EVENING_BRIGHTNESS: Final = "night_light_evening_brightness"
CONF_NIGHT_LIGHT_EVENING_COLOR: Final = "night_light_evening_color"
CONF_LIGHT_SCENE_DAY: Final = "light_scene_day"
CONF_LIGHT_SCENE_EVENING: Final = "light_scene_evening"
CONF_LIGHT_SCENE_SLEEP: Final = "light_scene_sleep"

# Slot names (used as dict keys in the resolver + call sites).
LIGHT_SLOT_DAY: Final = "day"
LIGHT_SLOT_EVENING: Final = "evening"
LIGHT_SLOT_SLEEP: Final = "sleep"

# Slice E D6 — no extra scene quiet-window needed:
#   Verified against installed HA 2026.2.3 that ``scene.async_activate``
#   propagates the caller's context via
#   ``async_reproduce_state(context=self._context)`` (scene.py:369) and
#   the ``apply`` service does the same (scene.py:224). Because URA calls
#   ``scene.turn_on`` with the URA parent_id context (via
#   ``URA_LIGHT_WRITE_DOMAINS`` including "scene"), the light.* /
#   switch.* state_changed events fired by the reproduce path already
#   carry the URA parent_id and the existing D2 listener filter
#   (``is_ura_context``) ignores them. A per-scene quiet-window would
#   only add value if HA stopped propagating context; document + defer.

# Cover types
COVER_TYPE_SHADE: Final = "shade"
COVER_TYPE_TILT: Final = "tilt"

# --- Step 4: Automation Behavior ---
# Lighting
CONF_ENTRY_LIGHT_ACTION: Final = "entry_light_action"
CONF_EXIT_LIGHT_ACTION: Final = "exit_light_action"
CONF_ILLUMINANCE_THRESHOLD: Final = "illuminance_dark_threshold"
CONF_LIGHT_BRIGHTNESS_PCT: Final = "light_brightness_pct"
CONF_LIGHT_TRANSITION_ON: Final = "light_transition_seconds_on"
CONF_LIGHT_TRANSITION_OFF: Final = "light_transition_seconds_off"

# ROOM-LIGHTING-SETUP-REDESIGN-1 Slice B (v5.103.28) — darkness fallback.
# When the room's primary illuminance sensor returns None (no sensor
# configured, or state unavailable / unknown), the room falls through
# to (a) an optional borrowed lux source, then (b) sun elevation.
# Kill-switch default TRUE per operator P0 ruling (2026-09-29). A room
# whose stored options set this to False preserves today's
# `is_dark(None) == False` behaviour.
CONF_LIGHT_DARK_USE_SUN_FALLBACK: Final = "light_dark_use_sun_fallback"
CONF_LIGHT_DARK_LUX_SOURCE: Final = "light_dark_lux_source"

# ROOM-LIGHTING-SETUP-REDESIGN-1 Slice B' (v5.103.28) — role pickers.
# Additive: ABSENT ⇒ today's behaviour (CONF_LIGHTS ∪ CONF_NIGHT_LIGHTS
# entry union, unconditional exit sweep). Present ⇒ resolver honours the
# per-role list. Same keys survive a picker MOVE from Devices step; no
# stored-data migration needed. See PLANNING_room_dialog_cleanup_and_lighting_roles.md
# §D1 fields 2/3/5 and REV 2.2 / REV 2.3.1.
CONF_LIGHTS_ON_ENTRY: Final = "lights_on_entry"
CONF_LIGHTS_ON_ENTRY_DARK_ONLY: Final = "lights_on_entry_dark_only"
CONF_LIGHTS_LEAVE_ON_WHEN_EMPTY: Final = "lights_leave_on_when_empty"
# Per-room Away-turn-off-leave-on toggle. Default TRUE; meaningful only
# when CONF_LIGHTS_LEAVE_ON_WHEN_EMPTY is non-empty.
CONF_AWAY_TURN_OFF_LEAVE_ON: Final = "away_turn_off_leave_on"
# ROOM-LIGHTING-SETUP-REDESIGN-1 Slice C (v5.103.28) — D2 light manual hold.
# Rung 2 (room options, Lighting behaviour step); module-const defaults.
# A person's light change while the room is occupied opens a per-light
# hold. ON hold: URA does not turn that light OFF until the room counts as
# empty (the hold is released at the vacancy transition, then the normal
# vacancy sweep applies) or the window elapses. OFF cooldown: URA does not
# turn that light back ON for the window (survives the vacancy transition;
# protects the OFF choice against a re-triggered entry). 0 = that kind of
# hold is off (kill switch per kind).
# Slice D (v5.103.29): CONF_* keys retained; the Lighting-step fields are
# now ADVANCED (hidden unless the user's profile Advanced mode is on).
# Defaults live below and are the rung-1 module constants.
CONF_LIGHT_MANUAL_ON_HOLD_S: Final = "light_manual_on_hold_s"
CONF_LIGHT_MANUAL_OFF_COOLDOWN_S: Final = "light_manual_off_cooldown_s"
DEFAULT_LIGHT_MANUAL_ON_HOLD_S: Final = 3600
DEFAULT_LIGHT_MANUAL_OFF_COOLDOWN_S: Final = 900
# Slice D (v5.103.29): boot-settle window for the Away leave-on sweep.
# No new listener/timer — the sweep additionally gates on the presence
# coordinator's existing `_boot_settle_done` primitive (fan_veto.py:111).
# This numeric bound is retained as a rung-1 documentation constant.
AWAY_LEAVE_ON_BOOT_SETTLE_S: Final = 60
# Module-const safety bound (civil dusk). Sun elevation strictly less
# than this ⇒ dark for fallback purposes. Not exposed as a knob —
# safety bound per the knob-rung ladder in the plan.
SUN_DARK_ELEVATION_DEG: Final = -6.0
# Slice B' (v5.103.28) REV 2.4 — weather-adjusted outdoor illuminance
# tier. Integration-level (Global Sensors) config: the operator picks
# ONE outdoor lux sensor (any illuminance sensor works; the pnbruckner
# `illuminance` integration is one common source). No silent runtime
# auto-discovery — the darkness code reads ONLY this configured field.
# The form pre-fills with an enabled `illuminance`-platform entity as a
# SUGGESTED value when unset. Threshold is a rung-2 config, default 400.
CONF_OUTDOOR_LIGHT_SENSOR: Final = "outdoor_light_sensor"
CONF_OUTDOOR_DARK_LUX: Final = "outdoor_dark_lux"
DEFAULT_OUTDOOR_DARK_LUX: Final = 400.0

# Light actions
LIGHT_ACTION_NONE: Final = "none"
LIGHT_ACTION_TURN_ON: Final = "turn_on"
LIGHT_ACTION_TURN_ON_IF_DARK: Final = "turn_on_if_dark"
LIGHT_ACTION_TURN_OFF: Final = "turn_off"
LIGHT_ACTION_LEAVE_ON: Final = "leave_on"

# Covers
CONF_ENTRY_COVER_ACTION: Final = "entry_cover_action"
CONF_EXIT_COVER_ACTION: Final = "exit_cover_action"
CONF_OPEN_TIMING_MODE: Final = "open_timing_mode"
CONF_OPEN_TIME_START: Final = "open_time_start"
CONF_OPEN_TIME_END: Final = "open_time_end"
CONF_SUNRISE_OFFSET: Final = "sunrise_offset"
CONF_CLOSE_TIMING_MODE: Final = "close_timing_mode"
CONF_CLOSE_TIME: Final = "close_time"
CONF_SUNSET_OFFSET: Final = "sunset_offset"
CONF_TIMED_CLOSE_ENABLED: Final = "timed_close_enabled"

# Cover actions (legacy — kept for backwards compat)
COVER_ACTION_NONE: Final = "none"
COVER_ACTION_ALWAYS: Final = "always"
COVER_ACTION_SMART: Final = "smart"
COVER_ACTION_AFTER_SUNSET: Final = "after_sunset"

# v3.6.39: Cover open modes (replaces entry_cover_action + open_timing_mode)
CONF_COVER_OPEN_MODE: Final = "cover_open_mode"
COVER_OPEN_NONE: Final = "none"
COVER_OPEN_ON_ENTRY: Final = "on_entry"
COVER_OPEN_AT_TIME: Final = "at_time"
COVER_OPEN_ON_ENTRY_AFTER_TIME: Final = "on_entry_after_time"
COVER_OPEN_AT_TIME_OR_ON_ENTRY: Final = "at_time_or_on_entry"

# v3.6.39: Cover open time source
CONF_COVER_OPEN_TIME_SOURCE: Final = "cover_open_time_source"
TIME_SOURCE_SUNRISE: Final = "sunrise"
TIME_SOURCE_SPECIFIC_HOUR: Final = "specific_hour"
CONF_COVER_OPEN_HOUR: Final = "cover_open_hour"
DEFAULT_COVER_OPEN_HOUR: Final = 7

# v3.6.39: Cover close time source
CONF_COVER_CLOSE_TIME_SOURCE: Final = "cover_close_time_source"
TIME_SOURCE_SUNSET: Final = "sunset"
CONF_COVER_CLOSE_HOUR: Final = "cover_close_hour"
DEFAULT_COVER_CLOSE_HOUR: Final = 21

# Cover timing modes (legacy — kept for backwards compat)
TIMING_MODE_SUN: Final = "sun"
TIMING_MODE_TIME: Final = "time"
TIMING_MODE_BOTH_LATEST: Final = "both_latest"
TIMING_MODE_BOTH_EARLIEST: Final = "both_earliest"

# --- Step 5: Climate & Fans ---
CONF_CLIMATE_ENTITY: Final = "climate_entity"
CONF_HVAC_COORDINATION_ENABLED: Final = "hvac_coordination_enabled"
CONF_TARGET_TEMP_COOL: Final = "target_temp_cool"
CONF_TARGET_TEMP_HEAT: Final = "target_temp_heat"
CONF_FAN_CONTROL_ENABLED: Final = "fan_control_enabled"

# ----------------------------------------------------------------------------
# HVAC Batch D (v5.103.24, operator ruling "option C"): ONE per-room "Fan Mode"
# choice decides who drives a room's COMFORT fans. It replaces the two toggles
# above (CONF_HVAC_COORDINATION_ENABLED "Enable HVAC-Managed Fans" and
# CONF_FAN_CONTROL_ENABLED "Enable Comfort Fan Control"); those stay READABLE
# for one release only, through `fan_mode_from_legacy` (a room whose options
# carry no CONF_ROOM_FAN_MODE yet). The one-time per-room migration lives in
# __init__._migrate_room_fan_mode.
#
#   Fan Mode (stored value)  | label               | owner (fan_owner)
#   -------------------------+---------------------+-------------------------
#   follow_thermostat        | Follow thermostat   | "hvac"  HVAC tier: zone
#                            |                     |         setpoint + fan assist
#   room_temperature         | Room temperature    | "room"  room tier: the
#                            |                     |         room's °F thresholds
#   off                      | Off                 | None    person-owned: URA
#                            |                     |         never touches the fan,
#                            |                     |         including the recheck
#
# "Follow thermostat" is offered only to a room in an HVAC zone
# (`room_in_hvac_zone`). A stored "Follow thermostat" on a room that is no
# longer in one is shown and run as "Room temperature" (one WARNING) — see
# select.RoomFanModeSelect and the room-tier fallback below.
#
# Consumers of `fan_owner` (each keeps its own extra conditions):
#   * HVAC tier (hvac_fans FanController sites, the zone sweep and pre-arrival
#     fans in hvac.py / hvac_predict.py) acts only for "hvac".
#   * Room tier (automation.handle_temperature_based_fan_control,
#     automation._is_hvac_managing_fans, actuator_reconciler._resolve_fan)
#     acts for "room" — or for "hvac" when the HVAC tier is not actually
#     running the room (HVAC coordinator off / room not in an HVAC zone).
#   * Fan recheck (presence_fan_recheck) is eligible only when the owner is
#     not None; its pause/restore writes pass the FanController chokepoint
#     under the same rule. The recheck follows the owner.
# Humidity (exhaust) fans are NOT covered — always room-owned.
# Lives in const.py because it is the one module every fan writer AND every
# fan test harness already loads.
# ----------------------------------------------------------------------------
CONF_ROOM_FAN_MODE: Final = "room_fan_mode"
FAN_MODE_FOLLOW_THERMOSTAT: Final = "follow_thermostat"
FAN_MODE_ROOM_TEMPERATURE: Final = "room_temperature"
FAN_MODE_OFF: Final = "off"
FAN_MODE_OPTIONS: Final = (
    FAN_MODE_FOLLOW_THERMOSTAT, FAN_MODE_ROOM_TEMPERATURE, FAN_MODE_OFF,
)
FAN_MODE_LABELS: Final = {
    FAN_MODE_FOLLOW_THERMOSTAT: "Follow thermostat",
    FAN_MODE_ROOM_TEMPERATURE: "Room temperature",
    FAN_MODE_OFF: "Off",
}
FAN_OWNER_HVAC: Final = "hvac"
FAN_OWNER_ROOM: Final = "room"
_FAN_MODE_OWNER: Final = {
    FAN_MODE_FOLLOW_THERMOSTAT: FAN_OWNER_HVAC,
    FAN_MODE_ROOM_TEMPERATURE: FAN_OWNER_ROOM,
    FAN_MODE_OFF: None,
}


def fan_mode_from_legacy(room_config, in_hvac_zone: bool = True) -> str:
    """Map the two retired toggles to a Fan Mode (the migration rule).

    hvac_coordination_enabled on  -> "follow_thermostat" (or
    "room_temperature" when the room is not in an HVAC zone); else
    fan_control_enabled on -> "room_temperature"; else "off". Missing keys
    read as off. Never raises (unreadable -> "off").
    """
    try:
        cfg = room_config or {}
        if bool(cfg.get(CONF_HVAC_COORDINATION_ENABLED, False)):
            return (
                FAN_MODE_FOLLOW_THERMOSTAT if in_hvac_zone
                else FAN_MODE_ROOM_TEMPERATURE
            )
        if bool(cfg.get(CONF_FAN_CONTROL_ENABLED, False)):
            return FAN_MODE_ROOM_TEMPERATURE
    except Exception:  # noqa: BLE001
        pass
    return FAN_MODE_OFF


def room_fan_mode(room_config) -> str:
    """The room's stored Fan Mode; legacy toggles when not yet migrated.

    An unknown stored value reads as "off" (URA writes nothing). Never
    raises.
    """
    try:
        cfg = room_config or {}
        mode = cfg.get(CONF_ROOM_FAN_MODE)
        if mode is None:
            return fan_mode_from_legacy(cfg)
        return mode if mode in _FAN_MODE_OWNER else FAN_MODE_OFF
    except Exception:  # noqa: BLE001
        return FAN_MODE_OFF


def fan_owner(room_config) -> str | None:
    """Return "hvac", "room" or None (person-owned) for a room's comfort fans.

    Fed by the room's Fan Mode (``room_fan_mode``). ``room_config`` is the
    room entry's MERGED ``{**data, **options}`` — callers read it LIVE (the
    Fan Mode select writes options without a room reload). Never raises; an
    unreadable config is person-owned (URA writes nothing).
    """
    try:
        return _FAN_MODE_OWNER.get(room_fan_mode(room_config))
    except Exception:  # noqa: BLE001
        return None


def room_automation_paused(room_coord) -> bool:
    """True iff the room's Automation switch is OFF (or Manual Mode is ON).

    ROOM-OVERRIDE-SWITCH-FORGOTTEN-1 (operator 2026-10-18: "Paused rooms
    should stop with lights and fans automation based on occupancy"). The
    ONE read the HVAC tier and the fan recheck use to skip a paused room's
    occupancy-driven lights / fans. Delegates to the room coordinator's own
    ``_is_automation_enabled`` (Manual Mode ON -> paused; switch off ->
    paused; switch missing -> enabled).

    True only when ``room_coord`` exposes a callable ``_is_automation_enabled``
    that returns exactly ``False``. ``None``, a missing method or an
    exception -> False (fail-open = today's behaviour). A missing switch
    reads enabled. NOT fail-open: a switch that reads ``unavailable`` /
    ``unknown`` reads as paused (``_get_room_switch_state`` tests
    ``state == "on"``), the room tier's own pre-existing semantics.
    Never raises.
    """
    if room_coord is None:
        return False
    try:
        check = getattr(room_coord, "_is_automation_enabled", None)
        if not callable(check):
            return False
        return check() is False
    except Exception:  # noqa: BLE001
        return False


def room_in_hvac_zone(hass, room_entry_id: str) -> bool:
    """True iff a Zone Manager zone WITH a thermostat lists this room.

    The same source the HVAC tier discovers from
    (``hvac_zones.ZoneManager.async_discover_zones``: ZM ``zones`` ->
    ``zone_thermostat`` + ``zone_rooms`` entry ids). Decides whether
    "Follow thermostat" is offered. Never raises (False on any error).
    """
    try:
        for entry in hass.config_entries.async_entries(DOMAIN):
            if entry.data.get(CONF_ENTRY_TYPE) != ENTRY_TYPE_ZONE_MANAGER:
                continue
            merged = {**entry.data, **entry.options}
            for zone_cfg in (merged.get("zones") or {}).values():
                if not zone_cfg.get(CONF_ZONE_THERMOSTAT):
                    continue
                rooms = zone_cfg.get(CONF_ZONE_ROOMS) or []
                if isinstance(rooms, list) and room_entry_id in rooms:
                    return True
    except Exception:  # noqa: BLE001
        return False
    return False


def fan_mode_options(in_hvac_zone: bool) -> list[str]:
    """Fan Mode choices actually possible for a room."""
    if in_hvac_zone:
        return list(FAN_MODE_OPTIONS)
    return [FAN_MODE_ROOM_TEMPERATURE, FAN_MODE_OFF]


CONF_FAN_TEMP_THRESHOLD: Final = "fan_temp_threshold"
CONF_FAN_SPEED_LOW_TEMP: Final = "fan_speed_low_temp"
CONF_FAN_SPEED_MED_TEMP: Final = "fan_speed_med_temp"
CONF_FAN_SPEED_HIGH_TEMP: Final = "fan_speed_high_temp"
CONF_HUMIDITY_FAN_THRESHOLD: Final = "humidity_fan_threshold"
CONF_HUMIDITY_FAN_TIMEOUT: Final = "humidity_fan_timeout"
CONF_HUMIDITY_FAN_MAX_RUNTIME: Final = "humidity_fan_max_runtime"
CONF_FAN_VACANCY_HOLD: Final = "fan_vacancy_hold"

# --- Comfort-fan house-AWAY veto (mmwave-corroboration Tier-3 cycle, D3) ---
# Rung 2 (options-flow) kill switch. When True (default), comfort-fan
# `turn_on` service calls at all three comfort-fan actuation sites
# (room-tier automation.py, HVAC-tier hvac_fans.py, actuator_reconciler.py)
# are SUPPRESSED when house_state ∈ {AWAY, VACATION} AND the room lacks
# trusted presence (recent motion within occupancy_timeout, BLE-trustworthy
# person in room, or camera-person in a camera-covered room). mmWave is
# EXCLUDED from trusted presence — that is the whole point (an empty house
# with a phantom mmwave firing should NEVER cool itself).
#
# KILL SWITCH SEMANTICS: setting this False at the options-flow makes the
# veto helper return False unconditionally — behavior becomes byte-identical
# to pre-cycle. Humidity fans / safety fans / sleep path are NEVER touched
# by this veto regardless of setting.
#
# Per-room knob (default ON) so per-integration override is a simple
# options-flow toggle. Rationale for rung-2 placement: operators may
# legitimately want AWAY comfort fans (e.g. pet-cooling); the knob is
# infrequently changed but IS operator-legitimate to change.
# See PLANNING_mmwave_corroboration_tier3.md D1/D3.
CONF_COMFORT_FAN_AWAY_VETO_ENABLED: Final = "comfort_fan_away_veto_enabled"
DEFAULT_COMFORT_FAN_AWAY_VETO_ENABLED: Final = True

# Camera-coverage map (rung-1 module constant per PLANNING Amendment 1).
# Only rooms in this frozenset consult the camera-person leg of the
# comfort-fan veto's trusted-presence check. Uncovered rooms (all
# private bedrooms, most rooms) rely on PIR + BLE only — camera person
# signals for uncovered rooms are ignored to prevent common-area camera
# traffic from spuriously "corroborating" a private room via zone-scope.
#
# TODO-REVIEWED: initial population is Study A only (per operator: cameras
# exist only in common areas + Study A). The camera-census common areas
# should be appended here once D0 audit produces the mapping — candidates
# by area name (from camera_census.py:678 area→camera map): "Kitchen",
# "Great Room", "Foyer", "Front Entry", "Backyard" — reviewer to confirm
# room-name spellings against live config before adding. Changing this
# constant should require code review, not a dashboard toggle.
CAMERA_COVERED_ROOMS: Final = frozenset({"Study A"})

# --- Room-camera fusion cycle (2026-08-01) ---
# NEW per-room key: multi-select of any camera-related entities. Resolved
# to physical camera devices by camera_resolver.CameraResolver. Sidesteps
# the v3.4.5 CONF_CAMERA_PERSON_ENTITIES migration (which strips its own
# key from room entries) by intentionally using a distinct identifier.
CONF_ROOM_CAMERAS: Final = "room_cameras"

# D4 auto-enable of per-integration person-detect switches. Person YES,
# face NEVER (invariant).
CONF_AUTO_ENABLE_PERSON_DETECTION: Final = "auto_enable_person_detection"
DEFAULT_AUTO_ENABLE_PERSON_DETECTION: Final = True

# --- Bathroom-exhaust intelligence (humidity-fan unification cycle) ---
# Toggle #3: master enable for humidity-fan automation (D4/D5).
# Default True — preserves behavior for entries without the new field.
CONF_HUMIDITY_FAN_CONTROL_ENABLED: Final = "humidity_fan_control_enabled"
DEFAULT_HUMIDITY_FAN_CONTROL_ENABLED: Final = True

# Wet-room flag (D4). Defaults to True iff room_type == bathroom; else False.
# Operator opts in for laundry/mudroom. Gates D2/D3 default-on + the
# sleep-policy exemption in automation.py.
CONF_WET_ROOM: Final = "wet_room"

# BLE hold cap (ble-bleed-extend-corroboration cycle). Per-room boolean
# gating the BLE chain-extend from holding occupancy past a cap after
# initial entry. Defaults are room-type driven via
# ROOM_TYPE_BLE_HOLD_CAP_DEFAULT (bathroom / closet True, others False)
# so existing rooms activate immediately with no options migration.
# When True and the current occupancy session has been sustained past
# BLE_HOLD_CAP_DURATIONS[room_type] (or DEFAULT_BLE_HOLD_CAP_SECONDS)
# WITHOUT body corroboration, a BLE-only tick is REFUSED as the
# extender and a stuck-signal NM ("ble_hold_cap") is fired (per-day
# latched, per room_name). Fails OPEN when _became_occupied_time is
# unset so restart pins are preserved.
CONF_BLE_HOLD_CAP_ENABLED: Final = "ble_hold_cap_enabled"

# D2 — EMA-baseline humidity-spike detection.
CONF_HUMIDITY_FAN_SPIKE_ENABLED: Final = "humidity_fan_spike_enabled"
CONF_HUMIDITY_FAN_SPIKE_DELTA_PCT: Final = "humidity_fan_spike_delta_pct"
CONF_HUMIDITY_FAN_SPIKE_EMA_ALPHA_S: Final = "humidity_fan_spike_ema_alpha_s"
CONF_HUMIDITY_FAN_SPIKE_BASELINE_MODE: Final = "humidity_fan_spike_baseline_mode"
HUMIDITY_FAN_SPIKE_MODE_EMA: Final = "ema"
HUMIDITY_FAN_SPIKE_MODE_WINDOW_MIN: Final = "window_min"
DEFAULT_HUMIDITY_FAN_SPIKE_DELTA_PCT: Final = 10  # pp above baseline
DEFAULT_HUMIDITY_FAN_SPIKE_EMA_ALPHA_S: Final = 2700  # ~45 min time constant
DEFAULT_HUMIDITY_FAN_SPIKE_BASELINE_MODE: Final = HUMIDITY_FAN_SPIKE_MODE_EMA

# D3 — Presence/usage-proportional post-vacancy runtime.
CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_ENABLED: Final = "humidity_fan_presence_runtime_enabled"
CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_BASE_S: Final = "humidity_fan_presence_runtime_base_s"
CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_PER_MIN_S: Final = "humidity_fan_presence_runtime_per_min_s"
CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_CAP_S: Final = "humidity_fan_presence_runtime_cap_s"
DEFAULT_HUMIDITY_FAN_PRESENCE_RUNTIME_BASE_S: Final = 60
DEFAULT_HUMIDITY_FAN_PRESENCE_RUNTIME_PER_MIN_S: Final = 30
DEFAULT_HUMIDITY_FAN_PRESENCE_RUNTIME_CAP_S: Final = 600

# Bathroom-exhaust occupancy-dwell + resend-fix cycle (D2/D3) ---
# D2: transition-gated re-assert + manual-OFF respect (module constants —
# rung 1: changing these requires code review, not an operator knob).
HUMIDITY_FAN_REASSERT_INTERVAL_S: Final = 180  # 3 min between relay-drop re-asserts
HUMIDITY_FAN_MANUAL_OFF_RESPECT_S: Final = 1800  # 30 min silence after human OFF
# D3: occupancy-dwell "number-2" trigger (per-room knobs — rung 2:
# config/options flow). Default enabled for wet rooms; dwell default 60 s
# (measured basis — see PLANNING_bathroom_exhaust_occupancy_and_resend.md).
CONF_HUMIDITY_FAN_OCCUPANCY_DWELL_ENABLED: Final = "humidity_fan_occupancy_dwell_enabled"
CONF_HUMIDITY_FAN_OCCUPANCY_DWELL_S: Final = "humidity_fan_occupancy_dwell_s"
DEFAULT_HUMIDITY_FAN_OCCUPANCY_DWELL_S: Final = 60

# --- Step 6: Sleep Protection ---
CONF_SLEEP_PROTECTION_ENABLED: Final = "sleep_protection_enabled"
CONF_SLEEP_START_HOUR: Final = "sleep_start_hour"
CONF_SLEEP_END_HOUR: Final = "sleep_end_hour"
CONF_SLEEP_BYPASS_MOTION: Final = "sleep_bypass_motion_count"
CONF_SLEEP_BLOCK_COVERS: Final = "sleep_block_covers"
CONF_FAN_SLEEP_POLICY: Final = "fan_sleep_policy"
FAN_SLEEP_OFF: Final = "off"
FAN_SLEEP_REDUCE: Final = "reduce"
FAN_SLEEP_NORMAL: Final = "normal"
DEFAULT_FAN_SLEEP_POLICY: Final = "reduce"

# --- feature/sleep-fans-and-flash: sleep-onset bedroom fan activation ---
# CM/HVAC-level threshold. On house-state transition INTO "sleep", each
# HVAC-managed bedroom room that is (a) OCCUPIED and (b) at/above this
# room-temp threshold gets its comfort fan turned ON at the policy-capped
# speed with trigger="sleep_onset". Master kill switch: 0 disables the
# feature entirely. One-shot per sleep entry (latched until house leaves
# FAN_TRUST_STATES). Per-room opt-out is CONF_FAN_SLEEP_POLICY=off
# (which the sleep-onset activator already respects).
CONF_SLEEP_FAN_ON_TEMP_F: Final = "sleep_fan_on_temp_f"
DEFAULT_SLEEP_FAN_ON_TEMP_F: Final = 72.0

# feature/sleep-fans-and-flash rung-1 module constants ("Numbers Get Knobs").
# Scar-cited by operator 2026-08-03:
#   - SLEEP_FAN_ON_REARM_S: minimum seconds between successive sleep-onset
#     fires per FanController / per RoomAutomation instance. Guards against
#     the 2026-08-03 06:00-class spurious sleep->waking->home_day->sleep
#     dawn re-entry re-transitioning every bedroom fan. 0 disables the
#     re-arm guard (fires on every sleep edge). Default 6h.
#   - SLEEP_FAN_ON_STAGGER_S: sequential delay between per-room fan
#     turn-ons during a single sleep-onset burst. mmWave fan-transition
#     excitation is exact-second — simultaneous multi-room transitions
#     are the worst radar case. 0 disables the stagger (simultaneous
#     activation, mirrors pre-cycle behavior).
# Rung-1 rationale: changing either affects mmWave-radar interaction and
# should require review (not a dashboard-level tune).
SLEEP_FAN_ON_REARM_S: Final = 21600  # 6 hours
SLEEP_FAN_ON_STAGGER_S: Final = 5

# --- Step 7: Energy Monitoring ---
CONF_POWER_SENSORS: Final = "power_sensors"
CONF_ENERGY_SENSOR: Final = "energy_sensor"  # Legacy singular — kept for migration
CONF_ENERGY_SENSORS: Final = "energy_sensors"  # v4.1.0: plural, multiple=True
CONF_ELECTRICITY_RATE: Final = "electricity_rate"
CONF_NOTIFY_DAILY_ENERGY: Final = "notify_daily_energy_summary"

# --- Step 8: Notifications ---
CONF_NOTIFY_SERVICE: Final = "notification_service"
CONF_NOTIFY_TARGET: Final = "notification_target"
CONF_NOTIFY_LEVEL: Final = "notification_level"

# Notification levels
NOTIFY_LEVEL_OFF: Final = "off"
NOTIFY_LEVEL_ERRORS: Final = "errors"
NOTIFY_LEVEL_IMPORTANT: Final = "important"
NOTIFY_LEVEL_ALL: Final = "all"

# --- Integration-Level (Shared) ---
CONF_OUTSIDE_TEMP_SENSOR: Final = "outside_temp_sensor"
CONF_OUTSIDE_HUMIDITY_SENSOR: Final = "outside_humidity_sensor"
CONF_WEATHER_ENTITY: Final = "weather_entity"
CONF_SOLAR_PRODUCTION_SENSOR: Final = "solar_production_sensor"
CONF_ELECTRICITY_RATE_SENSOR: Final = "electricity_rate_sensor"

# ============================================================================
# DEFAULT VALUES
# ============================================================================

DEFAULT_OCCUPANCY_TIMEOUT: Final = 300  # 5 minutes
DEFAULT_OCCUPANCY_DEBOUNCE: Final = 150  # milliseconds (UI) — converted to seconds in coordinator
DEFAULT_DARK_THRESHOLD: Final = 20      # lux (from blueprint v3.5.1)
DEFAULT_ELECTRICITY_RATE: Final = 0.15  # $/kWh

# Lighting defaults
DEFAULT_LIGHT_BRIGHTNESS: Final = 100  # %
DEFAULT_LIGHT_TRANSITION_ON: Final = 1  # seconds
DEFAULT_LIGHT_TRANSITION_OFF: Final = 3  # seconds

# Climate defaults
DEFAULT_TARGET_TEMP_COOL: Final = 76  # °F
DEFAULT_TARGET_TEMP_HEAT: Final = 68  # °F
DEFAULT_FAN_TEMP_THRESHOLD: Final = 80  # °F
DEFAULT_FAN_SPEED_LOW: Final = 69  # °F
DEFAULT_FAN_SPEED_MED: Final = 72  # °F
DEFAULT_FAN_SPEED_HIGH: Final = 75  # °F
DEFAULT_HUMIDITY_THRESHOLD: Final = 60  # %
DEFAULT_HUMIDITY_FAN_TIMEOUT: Final = 600  # 10 minutes (min-runtime gate — not an off-delay)
DEFAULT_HUMIDITY_FAN_MAX_RUNTIME: Final = 3600  # 60 minutes — force-off cap for stuck sensors
DEFAULT_HUMIDITY_FAN_HYSTERESIS: Final = 10  # % RH — OFF threshold = ON threshold − hysteresis
DEFAULT_FAN_VACANCY_HOLD: Final = 300  # 5 minutes extra after occupancy timeout

# Cover defaults
# v4.5.4: DEFAULT_OPEN_TIME_START/END and DEFAULT_CLOSE_TIME removed —
# never referenced anywhere; .get(CONF_OPEN_TIME_START, 7) calls in
# automation.py use literals. The CONFs themselves (CONF_OPEN_TIME_START
# etc.) and helpers (_is_in_open_time_range, _is_after_close_time) are
# still alive in the legacy fallback chain inside _is_cover_open_time
# and _is_cover_close_time — leave those for a future migration cycle.
DEFAULT_SUNRISE_OFFSET: Final = 0  # minutes
DEFAULT_SUNSET_OFFSET: Final = 0  # minutes

# Sleep protection defaults
DEFAULT_SLEEP_START: Final = 22  # 10 PM
DEFAULT_SLEEP_END: Final = 7  # 7 AM
DEFAULT_SLEEP_BYPASS_COUNT: Final = 3  # motion events needed to bypass

# Room type timeout defaults
ROOM_TYPE_TIMEOUTS: Final = {
    ROOM_TYPE_BEDROOM: 900,      # 15 minutes
    ROOM_TYPE_CLOSET: 120,       # 2 minutes
    ROOM_TYPE_BATHROOM: 300,     # 5 minutes
    ROOM_TYPE_MEDIA_ROOM: 1800,  # 30 minutes
    ROOM_TYPE_GARAGE: 600,       # 10 minutes
    ROOM_TYPE_UTILITY: 600,      # 10 minutes
    ROOM_TYPE_COMMON_AREA: 900,  # 15 minutes
    ROOM_TYPE_GENERIC: 300,      # 5 minutes
    ROOM_TYPE_INFRASTRUCTURE: 120,  # 2 minutes (rarely visited)
    ROOM_TYPE_HALLWAY: 120,      # 2 minutes (transit only)
}

# ============================================================================
# HVAC-ZONE-CONDITIONING-DEMAND-1 D3/D8 (2026-09-16): per-room HVAC vacancy
# tail-hold. The D1 producer at hvac_zones.py rides grace-held STATE_OCCUPIED
# and, on a falling edge, extends `hvac_occupied` for a room-type-tuned tail
# window before releasing the zone's HVAC-occupancy denomination. Distinct
# from ROOM_TYPE_TIMEOUTS (motion-clear grace) and CONF_FAN_VACANCY_HOLD
# (fan-off-delay). Never fires for hallway (D1 rejects hallway upstream).
# ============================================================================
DEFAULT_HVAC_VACANCY_HOLD: Final = 60         # 1 minute (daytime baseline)
# NIGHT default MUST be >= day default (monotonicity — fix-up round 2
# A-MED/B-HIGH-3): the night tail is an INSURANCE window for unmeasured
# rooms; a shorter night tail would produce instant night retreats.
DEFAULT_HVAC_VACANCY_HOLD_NIGHT: Final = 60   # 1 min baseline (rare fallback).
# HVAC fast occupancy response (v5.103.20, PLANNING_hvac_fast_occupancy_response
# REV 3 §4.6): EVIDENCE-RULE hold, counted from the room's LAST HVAC EVIDENCE
# (motion / presence / camera / phone / override), NOT from the lighting
# timeout. Used only in HVAC_EVIDENCE_RULE_STATES (home_day, home_evening) and
# OR-ed with the shadow tail in HVAC_NIGHT_HOLD_STATES. Rung 1 (module
# constant): values are OPERATOR RULINGS R1/R2 (plan §0.6 — "Shorter ... 3mins"
# for common areas) that overrode the planner's margin sizing; changing one
# re-opens the still-person trade and needs review. The live check on this
# choice is the quick-return trip-wire (HVAC_QUICK_RETURN_NM_PER_DAY), not a
# soak. Every non-hallway type is explicit; DEFAULT_HVAC_VACANCY_HOLD is the
# fallback for unknown types only.
ROOM_TYPE_HVAC_HOLD: Final = {
    ROOM_TYPE_CLOSET: 60,            # 1 min
    ROOM_TYPE_INFRASTRUCTURE: 60,    # 1 min
    ROOM_TYPE_GENERIC: 120,          # 2 min
    ROOM_TYPE_UTILITY: 120,          # 2 min
    ROOM_TYPE_MEDIA_ROOM: 120,       # 2 min
    ROOM_TYPE_GARAGE: 120,           # 2 min
    ROOM_TYPE_BATHROOM: 180,         # 3 min
    ROOM_TYPE_COMMON_AREA: 180,      # 3 min — operator ruling R2 "3mins"
    ROOM_TYPE_BEDROOM: 240,          # 4 min
    ROOM_TYPE_HALLWAY: 0,            # never — hallway is CIRCULATION EXCLUSION
}
# FROZEN v5.103.19 day tail — read ONLY by the SHADOW machine
# (`_effective_hvac_hold_seconds`, the pre-v5.103.20 state machine that still
# runs byte-for-byte on every pass and owns `_hvac_armed` /
# `_hvac_prev_state_occupied` / `_hvac_tail_until`). Keeping the shadow on
# this table is what makes home_night / guest / arriving / away behave exactly
# as v5.103.19 (plan INV-5). Rung 1; MUST NOT be tuned — every type explicit
# so a table lookup can never silently fall to DEFAULT_HVAC_VACANCY_HOLD.
ROOM_TYPE_HVAC_TAIL_LEGACY: Final = {
    ROOM_TYPE_BEDROOM: 60,
    ROOM_TYPE_MEDIA_ROOM: 120,
    ROOM_TYPE_COMMON_AREA: 60,
    ROOM_TYPE_GENERIC: 60,
    ROOM_TYPE_CLOSET: 60,
    ROOM_TYPE_BATHROOM: 60,
    ROOM_TYPE_GARAGE: 60,
    ROOM_TYPE_UTILITY: 60,
    ROOM_TYPE_INFRASTRUCTURE: 60,
    ROOM_TYPE_HALLWAY: 0,
}
# Night-side variant (fix-up round 2, A-MED/B-HIGH-3): MUST cover
# every non-hallway room type AND every type's night value MUST be
# >= its day value (monotonicity — no shorter night tail). Sized
# as an insurance tail for unmeasured rooms whose mmwave can drop
# a still body mid-sleep.
ROOM_TYPE_HVAC_HOLD_NIGHT: Final = {
    ROOM_TYPE_BEDROOM: 1800,        # 30 min  (>= day 60)
    ROOM_TYPE_MEDIA_ROOM: 1800,     # 30 min  (>= day 120)
    ROOM_TYPE_COMMON_AREA: 900,     # 15 min  (>= day 60)
    ROOM_TYPE_GENERIC: 600,         # 10 min  (>= day default 60)
    ROOM_TYPE_CLOSET: 300,          # 5 min   (>= day default 60)
    ROOM_TYPE_BATHROOM: 600,        # 10 min  (>= day default 60)
    ROOM_TYPE_GARAGE: 600,          # 10 min
    ROOM_TYPE_UTILITY: 600,         # 10 min
    ROOM_TYPE_INFRASTRUCTURE: 300,  # 5 min   (rarely visited)
    ROOM_TYPE_HALLWAY: 0,           # never — circulation excluded
}

# Per-room HVAC vacancy tail-hold — table defaults live in the two
# ROOM_TYPE_HVAC_HOLD[_NIGHT] tables above. HVAC-DEMAND-KNOBS-AND-OBS-
# GAPS-1 D1/D2 (v5.103.8) reintroduces optional per-room overrides with
# a real ROOM options-flow UI (`config_flow.py:async_step_climate`).
# Blank/None means "use the room-type default" (NEVER coerce blank to 0
# — 0 is the legitimate hallway never-hold at `ROOM_TYPE_HVAC_HOLD[
# ROOM_TYPE_HALLWAY]`). Round-1's inert CONF was dropped in F5; this
# reintroduction wires the CONF names to a real config surface and to
# `_effective_hvac_hold_seconds` (Numbers-Get-Knobs discipline).
CONF_HVAC_VACANCY_HOLD: Final = "hvac_vacancy_hold"
CONF_HVAC_VACANCY_HOLD_NIGHT: Final = "hvac_vacancy_hold_night"
# v5.103.20 fix-up round 1 (operator ruling 3): per-room "Skip entry wait" —
# rooms whose sensor only gives short pulses arm HVAC occupancy at once on
# the away->home edge instead of waiting knob 47 (the D5 transit filter).
# Read each producer pass from `{**entry.data, **entry.options}`
# (hvac_zones.update_room_conditions), so an options write needs no room
# reload — it is on `_ROOM_SUPPRESS_KEYS`. Default False.
CONF_HVAC_SKIP_ENTRY_WAIT: Final = "hvac_skip_entry_wait"
DEFAULT_HVAC_SKIP_ENTRY_WAIT: Final = False

# HVAC-DEMAND-KNOBS-AND-OBS-GAPS-1 D6 (v5.103.8): the complete
# vocabulary of `reason=` strings passed to `emit_set_preset_mode` at
# the 11 URA-side preset-write sites. The chokepoint captures reason
# per zone; the zone-preset sensor exposes it as `retreat_reason`.
# Any new emission site adding a reason string outside this set fails
# the vocabulary-completeness mutation test.
#
# - 6 S1-ladder reasons from `hvac.py:2273-2306` (assigned to
#   `preset_change_reason`, passed as `reason=preset_change_reason`
#   at `hvac.py:2360`).
# - 8 static per-site literals passed at the 8 non-S1 emission sites
#   that spell out a literal string (see per-site citations below).
# - `hvac_excursion.py:667` passes `reason=trigger`, where `trigger`
#   is an INDEPENDENT string argument (NOT the token's `kind`) passed
#   by the callers of `_auto_return`. The full set of live triggers
#   reaching that emission today is: `lease_expiry`
#   (`hvac_excursion.py:750`) and `stale_boot_release`
#   (`hvac_excursion.py:1188-1190`). Any new `_auto_return` caller
#   introducing a novel trigger string must add it here or fail the
#   completeness test.
# - `hvac_override.py:4632` (soft-nudge restore) passes an explicit
#   `reason="soft_nudge_preset_restore"` as of v5.103.8 A-MED-4 fixup.
# - Sentinel `unknown` covers the pre-hydration boot window.
HVAC_PRESET_REASONS: Final[frozenset[str]] = frozenset({
    # S1 ladder (hvac.py:2273-2306)
    "stale_occupancy",
    "vacant_past_grace",
    # HVAC-D5-REFRAME-AND-OCCUPANCY-GATE-1 (D-b1): renamed
    # `runtime_exceeded` -> `energy_shed_cap_reached`. D5 is not
    # compressor protection; it is EC coast/shed energy-shed policy.
    # No alias per Single-User-No-Back-Compat.
    "energy_shed_cap_reached",
    # D-b2: D5 defer-on-occupied reason (coast + fused-occupied →
    # no force-away, ledger-only defer).
    "energy_shed_cap_deferred_occupied",
    "pre_arrival",
    "house_state_transition",
    "comfort_delay_active",
    # Static site literals
    "egress_resume",                       # hvac_egress.py:803
    "severe_override_revert",              # hvac_override.py:3555
    "ac_reset_preset_restore",             # hvac_override.py:4121
    "soft_nudge_preset_restore",           # hvac_override.py:4632 (A-MED-4)
    "cancel_nudge_preset_restore",         # hvac_override.py:5841
    "startup_ramp_audit_restore",          # hvac_override.py:6244
    "banking_release",                     # hvac_predict.py:1036
    "preheat_boundary",                    # hvac_predict.py:1556
    "startup_audit_nudge_preset_restore",  # hvac_excursion.py:1139
    # Dynamic `_auto_return(trigger=...)` values that reach the
    # `reason=trigger` at hvac_excursion.py:675.
    "lease_expiry",                        # hvac_excursion.py:750
    "stale_boot_release",                  # hvac_excursion.py:1190
    # Sentinel
    "unknown",
})

# v4.5.15: Room-type-specific failsafe durations. Caps the maximum time
# a room can stay "occupied" before URA forces vacancy, regardless of
# motion sensor state. Distinct from ROOM_TYPE_TIMEOUTS (which is the
# normal motion-clear delay) — this is the upper bound that fires even
# when motion sensors continuously trigger (stuck sensor, false
# positive, fan-driven air movement reading as motion, etc.).
#
# Rooms NOT in this dict use DEFAULT_FAILSAFE_DURATION_SECONDS (4 hr).
# Closet + bathroom get 60-min lazy auto-off per v4.5.15 — typical
# usage of these spaces never approaches an hour, and the failsafe
# catches the "light left on with fan running" + "stuck sensor"
# patterns that motion-clear can miss.
DEFAULT_FAILSAFE_DURATION_SECONDS: Final = 4 * 3600  # 4 hours
ROOM_TYPE_FAILSAFE_DURATIONS: Final = {
    ROOM_TYPE_CLOSET: 3600,    # 60 min lazy auto-off
    ROOM_TYPE_BATHROOM: 3600,  # 60 min lazy auto-off
}

# BLE hold cap defaults (ble-bleed-extend-corroboration cycle).
# Room-type-keyed boolean default for CONF_BLE_HOLD_CAP_ENABLED and the
# per-type cap seconds. Bathrooms + closets ship cap-ON at 120 min
# (matches the failsafe body of the 2026-07-17 Master Bathroom strobe
# and closet BLE-bleed class); everything else ships cap-OFF, using the
# 120 min default only if opted in.
ROOM_TYPE_BLE_HOLD_CAP_DEFAULT: Final = {
    ROOM_TYPE_BATHROOM: True,
    ROOM_TYPE_CLOSET: True,
}
DEFAULT_BLE_HOLD_CAP_SECONDS: Final = 120 * 60  # 2 hours
BLE_HOLD_CAP_DURATIONS: Final = {
    ROOM_TYPE_BATHROOM: 120 * 60,
    ROOM_TYPE_CLOSET: 120 * 60,
}

# ============================================================================
# ONBOARDING-SIMPLIFY-1 — D2 / D9 (Slice 1)
# Room-type feature defaults. SOFT defaults applied on room CREATE only
# (single producer for room-type-conditioned flags). Operator-explicit
# submissions in Options always win on re-edit. See PLANNING_onboarding_simplify.md
# §D2 and §D9. This subsumes the prior bathroom->CONF_WET_ROOM cascade at
# config_flow.py:2035-2042 (deleted this cycle) so CONF_WET_ROOM has ONE
# producer.
#
# D9 anchor row: CONF_HUMIDITY_FAN_SPIKE_ENABLED consumer fallback in
# automation.py:2550 is False, but the schema default at
# config_flow.py:2079-2081 was `wet_default` (True for bathroom). Seeding
# it here preserves the pre-cycle effective post-create value for new
# bathroom rooms once that field leaves the essentials path.
# ============================================================================
ROOM_TYPE_FEATURE_DEFAULTS: Final = {
    ROOM_TYPE_BATHROOM: {
        CONF_WET_ROOM: True,
        CONF_HUMIDITY_FAN_SPIKE_ENABLED: True,
        # P3 (Tier-3 fix-up): the humidity-fan presence-runtime enable is
        # the third leg of the bathroom humidity-fan story. Pre-cycle the
        # schema default at config_flow.py (bathroom row) was True; the
        # essentials collapse dropped the field. Seed here so the effective
        # post-create for a new bathroom room matches pre-cycle.
        CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_ENABLED: True,
    },
}

# ============================================================================
# ONBOARDING-SIMPLIFY-1 phase 2 (S2) — area name -> room type guess.
# Ordered (keyword, room_type) pairs; first lowercase-substring match wins,
# no match -> ROOM_TYPE_GENERIC. Order matters: "closet" and "bath" sit
# before "bed" so "Bedroom Closet" -> closet and "Guest Bath" -> bathroom.
# Rung 1 module constant: a heuristic table whose change should be
# reviewed, not tuned live. The guess is shown on the review screen.
# ============================================================================
ROOM_TYPE_AREA_KEYWORDS: Final = (
    ("closet", ROOM_TYPE_CLOSET),
    ("pantry", ROOM_TYPE_CLOSET),
    ("bath", ROOM_TYPE_BATHROOM),
    ("powder", ROOM_TYPE_BATHROOM),
    ("toilet", ROOM_TYPE_BATHROOM),
    ("shower", ROOM_TYPE_BATHROOM),
    ("bed", ROOM_TYPE_BEDROOM),
    ("nursery", ROOM_TYPE_BEDROOM),
    ("garage", ROOM_TYPE_GARAGE),
    ("workshop", ROOM_TYPE_GARAGE),
    ("laundry", ROOM_TYPE_UTILITY),
    ("utility", ROOM_TYPE_UTILITY),
    ("mudroom", ROOM_TYPE_UTILITY),
    ("hall", ROOM_TYPE_HALLWAY),
    ("theater", ROOM_TYPE_MEDIA_ROOM),
    ("theatre", ROOM_TYPE_MEDIA_ROOM),
    ("media", ROOM_TYPE_MEDIA_ROOM),
    ("living", ROOM_TYPE_COMMON_AREA),
    ("family", ROOM_TYPE_COMMON_AREA),
    ("dining", ROOM_TYPE_COMMON_AREA),
    ("kitchen", ROOM_TYPE_COMMON_AREA),
)

# ============================================================================
# ONBOARDING-SIMPLIFY-1 — D1 (Slice 1)
# Ranking backstop for `_rank_area_candidates` — entities whose entity_id
# lowercased contains any of these substrings are ranked LAST regardless
# of registry category. Safety-quality bound; module-constant (Rung 1),
# not operator-tunable. Extend cautiously — every entry is a heuristic.
# ============================================================================
AUTODETECT_NAME_DENYLIST: Final = (
    "chip_temperature",
    "internal_temperature",
    "cpu_temperature",
    "device_temperature",
    "firmware",
    "rssi",
    "signal_strength",
    "linkquality",
    "battery",
    "uptime",
    "restart",
    "identify",
)

# ROOM-CREATE-AREA-PREFILL-DETRITUS-1 (D1): name-token backstop applied as a
# GATE in `_get_area_entities` (prefill) and in `_actuatable_ids` (runtime
# guard). Matched as a whole `_`-delimited token on the entity_id object_id
# via `re.search(rf"(^|_){re.escape(tok)}($|_)", oid)` — NOT as a substring.
# Rung 1 (module constant): adding a token is a reviewed code change by
# design (D0 showed every token has blast radius; see planning doc §
# knob ladder). Separate from AUTODETECT_NAME_DENYLIST which is a RANKING
# tiebreak with different semantics.
AUTODETECT_NAME_DENYLIST_PREFILL: Final = (
    "detach",            # Sonoff minir4m relay-mode knob (D0: 17 main)
    "anti_interference", # Z2M mmWave config switch (D0: 8 main / 17 Wigton)
    "do_not_disturb",    # Alexa / Tuya / Roborock quiet-mode
    "child_lock",        # Dreo / appliance child-locks
    "indicator",         # Z2M status-LED enables with entity_category=None
)

# Shared pre-compiled whole-token regex — ONE production object imported
# by every call site (config_flow._get_area_entities, automation guard,
# __init__ boot scan). Tests pin against this object, not a rebuilt copy.
import re as _re_prefill_detritus
PREFILL_DETRITUS_TOKEN_RE: Final = _re_prefill_detritus.compile(
    "|".join(
        rf"(?:^|_){_re_prefill_detritus.escape(_t)}(?:$|_)"
        for _t in AUTODETECT_NAME_DENYLIST_PREFILL
    )
) if AUTODETECT_NAME_DENYLIST_PREFILL else None

# ============================================================================
# STATE KEYS (for coordinator data)
# ============================================================================

# Phase 1: Core
STATE_OCCUPIED: Final = "occupied"
STATE_MOTION_DETECTED: Final = "motion_detected"
STATE_PRESENCE_DETECTED: Final = "presence_detected"
STATE_TEMPERATURE: Final = "temperature"
STATE_HUMIDITY: Final = "humidity"
STATE_ILLUMINANCE: Final = "illuminance"
STATE_DARK: Final = "dark"
STATE_TIMEOUT_REMAINING: Final = "timeout_remaining"
STATE_BLE_PERSONS: Final = "ble_persons"
STATE_OCCUPANCY_SOURCE: Final = "occupancy_source"
# OCCUPANCY-SOURCE-FOLLOWS-CAPABILITY-1 D1b: per-tick bool — the room's
# Tier-1 on-set is non-empty AND every on entity is radar-bearing by
# capability (override > CONF kind mmwave > device family). Trust gates read
# this, never the occupancy_source LIST label.
STATE_RADAR_SOLE_TICK: Final = "radar_sole_tick"

# Phase 2: Energy
STATE_POWER_CURRENT: Final = "power_current"
STATE_ENERGY_TODAY: Final = "energy_today"
STATE_ENERGY_COST_TODAY: Final = "energy_cost_today"
STATE_ENERGY_MONTHLY: Final = "energy_monthly"
STATE_ENERGY_COST_MONTHLY: Final = "energy_cost_monthly"
STATE_ENERGY_WEEKLY: Final = "energy_weekly"
STATE_ENERGY_COST_WEEKLY: Final = "energy_cost_weekly"
STATE_COST_PER_HOUR: Final = "cost_per_hour"
STATE_LIGHTS_ON_COUNT: Final = "lights_on_count"
STATE_FANS_ON_COUNT: Final = "fans_on_count"
STATE_SWITCHES_ON_COUNT: Final = "switches_on_count"
STATE_COVERS_OPEN_COUNT: Final = "covers_open_count"
STATE_COVERS_POSITION_AVG: Final = "covers_position_avg"

# Phase 3: Predictions
STATE_NEXT_OCCUPANCY_TIME: Final = "next_occupancy_time"
STATE_NEXT_OCCUPANCY_IN: Final = "next_occupancy_in"
STATE_OCCUPANCY_PCT_7D: Final = "occupancy_percentage_7d"
STATE_PEAK_OCCUPANCY_TIME: Final = "peak_occupancy_time"
STATE_PRECOOL_START_TIME: Final = "precool_start_time"
STATE_PREHEAT_START_TIME: Final = "preheat_start_time"
STATE_PRECOOL_LEAD_MINUTES: Final = "precool_lead_minutes"
STATE_PREHEAT_LEAD_MINUTES: Final = "preheat_lead_minutes"

# Phase 4: Advanced
STATE_COMFORT_SCORE: Final = "comfort_score"
STATE_ENERGY_EFFICIENCY_SCORE: Final = "energy_efficiency_score"
STATE_ENERGY_WASTE_IDLE: Final = "energy_waste_idle"
STATE_TIME_SINCE_MOTION: Final = "time_since_motion"
STATE_TIME_SINCE_OCCUPIED: Final = "time_since_last_occupied"

# RECORDER-CHURN-DIAG-SENSORS (2026-10-20): publish quanta for diagnostic
# elapsed/remaining sensors. Rung 1 (module const): display granularity only,
# no automation reads the published value (coordinator.data keeps the raw
# second-resolution value). A value <= 1 disables quantization (raw seconds).
# Why: each distinct published value is one recorder `states` row; the raw
# per-refresh seconds wrote ~600 rows/hr/room (measured 2026-10-20).
# Time Since Motion: floor to whole minutes (unit stays seconds).
DIAG_TIME_SINCE_MOTION_QUANTUM_S: Final = 60
# Census Validation Age: floor to whole minutes (dashboard thresholds are
# 300 s and above, so a 60 s step never moves a band edge by more than 59 s).
DIAG_CENSUS_VALIDATION_AGE_QUANTUM_S: Final = 60
# Occupancy Timeout Remaining: ceil to 30 s so a live countdown never reads 0
# while time remains.
DIAG_OCCUPANCY_TIMEOUT_REMAINING_QUANTUM_S: Final = 30
STATE_DAYS_SINCE_OCCUPIED: Final = "days_since_occupied"
STATE_TIME_IN_COMFORT: Final = "time_in_comfort_zone_today"
STATE_TIME_UNCOMFORTABLE: Final = "time_uncomfortable_today"
STATE_OCCUPANCY_PATTERN: Final = "occupancy_pattern_detected"
STATE_OCCUPANCY_CONFIDENCE: Final = "occupancy_confidence"
STATE_LAST_TRIGGER_SOURCE: Final = "last_trigger_source"
STATE_LAST_TRIGGER_ENTITY: Final = "last_trigger_entity"
STATE_LAST_TRIGGER_TIME: Final = "last_trigger_time"
STATE_LAST_ACTION_DESCRIPTION: Final = "last_action_description"
STATE_LAST_ACTION_ENTITY: Final = "last_action_entity"
STATE_LAST_ACTION_TYPE: Final = "last_action_type"
STATE_LAST_ACTION_TIME: Final = "last_action_time"
STATE_LAST_ACTION_DEVICES: Final = "last_action_devices"
STATE_LAST_ACTION_RESULT: Final = "last_action_result"
STATE_LAST_ACTION_TRIGGER: Final = "last_action_trigger"

# Automation state
STATE_SLEEP_MODE_ACTIVE: Final = "sleep_mode_active"
STATE_HVAC_COORDINATED: Final = "hvac_coordinated"

# ============================================================================
# ATTRIBUTE KEYS
# ============================================================================

ATTR_LAST_MOTION: Final = "last_motion"
ATTR_LAST_CHANGED: Final = "last_changed"
ATTR_TIMEOUT: Final = "timeout"
ATTR_SENSOR_COUNT: Final = "sensor_count"
ATTR_CONFIDENCE: Final = "confidence"
ATTR_CONFIDENCE_LEVEL: Final = "confidence_level"
ATTR_BASED_ON: Final = "based_on"
ATTR_PREDICTION_TIME: Final = "prediction_time"
ATTR_DEVICES: Final = "devices"
ATTR_UNAVAILABLE: Final = "unavailable_entities"
ATTR_ISSUES: Final = "configuration_issues"
ATTR_AUTOMATION_ENABLED: Final = "automation_enabled"
ATTR_LAST_TRIGGERED: Final = "last_triggered"
ATTR_DATA_DAYS: Final = "data_days"
ATTR_METHOD: Final = "method"
ATTR_VALUE: Final = "value"
ATTR_UNIT: Final = "unit"

# v3.2.8: Path tracking attribute
ATTR_RECENT_PATH: Final = "recent_path"
ATTR_TRACKING_STATUS: Final = "tracking_status"
# PATH-ALPHA rev-3.5.1 (D2d): fine-grained "why" attribute stamped alongside
# `tracking_status` by the unified-matrix classifier. Values are constrained
# to `TRACKING_REASON_VALUES` (see above). Consumed by:
#   - aggregation.py (person-info passthrough + zone-level display attribute)
#   - sensor.py (per-person status sensor attribute)
#   - presence.py :5136 (guest-FP D3 exact-match classifier — rev-3.5.1)
ATTR_TRACKING_REASON: Final = "tracking_reason"
# PATH-ALPHA rev-3.4/3.5.1 (D2d): dynamic-inventory diagnostic — the set of
# tracker sources actually consulted for this person on THIS tick (never
# cached). Values drawn from {"gps", "wifi", "ble"}. Enables per-person
# matrix-cell observation in Review-D and dashboards.
ATTR_TRACKER_SOURCES: Final = "tracker_sources"
ATTR_LAST_BERMUDA_UPDATE: Final = "last_bermuda_update"
ATTR_PREVIOUS_LOCATION_TIME: Final = "previous_location_time"

# ============================================================================
# DEVICE INFO
# ============================================================================

MANUFACTURER: Final = "Universal Room Automation"
MODEL: Final = "Smart Room"

# ============================================================================
# ICON MAPPINGS
# ============================================================================

# Phase 1: Core
ICON_OCCUPIED: Final = "mdi:home-account"
ICON_VACANT: Final = "mdi:home-outline"
ICON_MOTION: Final = "mdi:motion-sensor"
ICON_PRESENCE: Final = "mdi:account-details"
ICON_TEMPERATURE: Final = "mdi:thermometer"
ICON_HUMIDITY: Final = "mdi:water-percent"
ICON_ILLUMINANCE: Final = "mdi:brightness-6"
ICON_TIMEOUT: Final = "mdi:timer-sand"
ICON_DARK: Final = "mdi:weather-night"

# Phase 2: Energy
ICON_POWER: Final = "mdi:flash"
ICON_ENERGY: Final = "mdi:lightning-bolt"
ICON_COST: Final = "mdi:currency-usd"
ICON_DEVICES: Final = "mdi:devices"

# Phase 3: Predictions
ICON_PREDICTION: Final = "mdi:crystal-ball"
ICON_OCCUPANCY_FORECAST: Final = "mdi:calendar-clock"
ICON_PRECONDITIONING: Final = "mdi:thermostat-auto"

# Phase 4: Advanced
ICON_COMFORT: Final = "mdi:home-heart"
ICON_EFFICIENCY: Final = "mdi:leaf"
ICON_PATTERN: Final = "mdi:chart-line"
ICON_ANOMALY: Final = "mdi:alert-circle"
ICON_DIAGNOSTIC: Final = "mdi:information"
ICON_CONFIG_STATUS: Final = "mdi:check-circle"
ICON_LAST_TRIGGER: Final = "mdi:history"
ICON_LAST_ACTION: Final = "mdi:robot"
ICON_ROOM_ALERT: Final = "mdi:alert-circle"

# v3.1.6: Energy icons
ICON_HVAC_DIRECTION: Final = "mdi:hvac"
ICON_COOLING: Final = "mdi:snowflake"
ICON_HEATING: Final = "mdi:fire"
ICON_SOLAR: Final = "mdi:solar-power"
ICON_BATTERY: Final = "mdi:battery"
ICON_GRID: Final = "mdi:transmission-tower"
ICON_COVERAGE: Final = "mdi:chart-pie"

# v3.2.0.1: Person tracking icons
ICON_PERSON: Final = "mdi:account"
ICON_PERSON_LOCATION: Final = "mdi:account-arrow-right"
ICON_OCCUPANTS: Final = "mdi:account-multiple"

# v3.2.8: Tracking status icons
ICON_TRACKING_ACTIVE: Final = "mdi:account-check"
ICON_TRACKING_STALE: Final = "mdi:account-clock"
ICON_TRACKING_LOST: Final = "mdi:account-off"

# Automation
ICON_SLEEP_MODE: Final = "mdi:sleep"
ICON_HVAC_COORD: Final = "mdi:hvac"
ICON_RECONFIGURE: Final = "mdi:cog-refresh"

# ============================================================================
# DATABASE
# ============================================================================

DATABASE_DIR: Final = "universal_room_automation/data"
DATABASE_NAME: Final = "universal_room_automation.db"

# Data retention (days)
RETENTION_DETAILED: Final = 7    # Keep all events for 7 days
RETENTION_AGGREGATED: Final = 30  # Keep hourly summaries for 30 days
RETENTION_ARCHIVE: Final = 365    # Keep daily summaries for 1 year
RETENTION_PREDICTIONS: Final = 365 # Keep all predictions for learning
RETENTION_DEBUG: Final = 30       # Keep debug events for 30 days
RETENTION_ENERGY_HISTORY: Final = 90  # v3.1.6: Energy history for predictions
# DB-SIZE-GROWTH-1 (operator 2026-10-17): age-based retention for the four
# per-room history tables (environmental_data, energy_snapshots,
# occupancy_events, room_transitions). Module-constant rung: deleting history
# is irreversible, so changing it requires a reviewed code change.
# 0 = keep forever (kill switch: the nightly prune issues no DELETE).
# Longest in-repo reader look-back is 90 d (bayesian_predictor days=90).
RETENTION_ROOM_HISTORY_DAYS: Final = 365
# Per-table, per-night cap on DELETE batches (x batch_size 1000 rows). Bounds
# write-queue occupancy (2026-06-09 write-flood incident); any remainder is
# carried to the next night. Steady state needs ~13 batches/table/night.
ROOM_HISTORY_PRUNE_MAX_BATCHES: Final = 100

# ----------------------------------------------------------------------------
# Room occupancy-anomaly on a dwell model (BAYES-OCCUPANCY-ANOMALY-NEVER-
# EVALUATES-1, plan docs/planning/PLANNING_occupancy_anomaly_dwell_model.md §6).
# All rung 1 (module constants): the sensor is a diagnostic with no consumer,
# and the parsimony rule keeps its timing off the options flow. Tune after the
# post-deploy D0 replay (scripts/probe_occupancy_dwell_backtest.py).
# ----------------------------------------------------------------------------
# Kill switch for the whole dwell path. False: the sensor stays off with
# learning_status "disabled"; no model refresh, no DB read.
OCC_ANOMALY_DWELL_ENABLED: Final = True
# Training window in days (8 weeks ~ 8 samples per weekend cell). Clamped to
# RETENTION_ROOM_HISTORY_DAYS when that is non-zero.
OCC_ANOMALY_WINDOW_DAYS: Final = 56
# The room is "unusually occupied" when its learned share of occupied time for
# this local (hour, day type) is STRICTLY below this. 0.0 disables firing.
OCC_ANOMALY_SHARE_THRESHOLD: Final = 0.02
# Learning gate: a cell may fire only when samples came from at least this
# many distinct local days. Day-based so weekend cells can learn: a 56-day
# window has ~16 weekend days but only 16 x 12 = 192 samples per weekend
# cell (the old 200-sample gate could never pass for weekends).
OCC_ANOMALY_MIN_CELL_DAYS: Final = 4
# Sample floor under the day gate (half an hour-cell's 12 samples x 4 days):
# a cell whose days are mostly outage gaps stays "learning".
OCC_ANOMALY_MIN_CELL_SAMPLES: Final = 24
# Continuous occupancy required before firing; a pass-through is not an
# anomaly. 0 = fire on the first qualifying tick. 1800 not the plan's 900:
# the 7-day D0 replay (2026-10-21) at 900 gave a house median of 5 fires a
# day; at 1800 a median of 0 with at most 2 per room (passes G1).
OCC_ANOMALY_DEBOUNCE_S: Final = 1800
# Nightly model rebuild, local time (one bounded GROUP BY read).
OCC_ANOMALY_REFRESH_LOCAL_TIME: Final = "03:40"
# First rebuild this long after integration setup (keeps it out of boot).
OCC_ANOMALY_SETUP_REFRESH_DELAY_S: Final = 120
# At most one anomaly_log row (and signal) per room per this many seconds.
# 0 = one per rising edge. Was the literal 1800 in the old sensor.
OCC_ANOMALY_LOG_COOLDOWN_S: Final = 1800
# No anomaly_log row / signal for this long after the entity is created; the
# sensor state still evaluates. Was the literal 300 in the old sensor.
OCC_ANOMALY_STARTUP_GRACE_S: Final = 300
# Bound on the person_visits rows read per refresh for usual_people (display).
# Live 2026-10-21: ~66k closed visits in 56 days (50000 truncated); parsing
# runs in the executor.
OCC_ANOMALY_USUAL_PEOPLE_MAX_VISITS: Final = 200000
# One retry this long after a failed (or no-database) first model build.
OCC_ANOMALY_RETRY_DELAY_S: Final = 600
# Longest single occupancy episode the occupancy_events readers will count
# (get_occupancy_time_today / get_occupancy_percentage). Rung 1: bounds the
# damage of a missing exit row; also the prior-event look-back.
OCC_EPISODE_MAX_S: Final = 43200
# Visits longer than this are ignored for usual_people (stale open-ended rows).
OCC_ANOMALY_USUAL_PEOPLE_MAX_VISIT_S: Final = 86400
# Room "today" DB sensors (Occupancy Pct Today, Time Occupied Today, Time
# Uncomfortable Today, Avg Time To Comfort): at most one DB refresh per
# sensor per this many seconds, triggered from the coordinator update
# (their async_update was never called). Values are quantized to
# TODAY_SENSOR_MINUTES_QUANTUM (minutes) / TODAY_SENSOR_PCT_QUANTUM (%) so
# they add no recorder churn (v5.103.78 pattern).
TODAY_SENSOR_REFRESH_S: Final = 300
TODAY_SENSOR_MINUTES_QUANTUM: Final = 5
TODAY_SENSOR_PCT_QUANTUM: Final = 1

# ----------------------------------------------------------------------------
# Room forecasts on the dwell model + hourly dwell_share scoring + next room
# from the current room (PREDICT-MODEL-DWELL-MIGRATION-1, plan
# docs/planning/PLANNING_predict_dwell_migration.md §6). All rung 1: display /
# record mechanics on diagnostic surfaces; weights come from the measured
# backtest (scripts/probes/predict_dwell_backtest.py), not from tuning.
# Deliberately NOT the OCC_ANOMALY_* constants: same numbers would be a
# coincidental equality hiding two concepts.
# ----------------------------------------------------------------------------
# Kill switch for D2. False: the room Bayesian Occupancy Forecast / Pattern
# sensors read the Bayesian arrival model exactly as before.
FORECAST_DWELL_SOURCE_ENABLED: Final = True
# Weight of the last completed hour's occupied fraction in the +1 h / +4 h
# forecasts (P1-R runtime-alignment sweep). 0.0 = cell share only; 1.0 =
# persistence only.
FORECAST_PERSISTENCE_WEIGHT_1H: Final = 0.5
FORECAST_PERSISTENCE_WEIGHT_4H: Final = 0.25
# Cells listed in the pattern sensor's top_cells attribute (~30 bytes each).
# 0 = attribute omitted.
FORECAST_TOP_CELLS_COUNT: Final = 5
# Kill switch for D3 (hourly dwell_share rows). False: no tick registered, no
# read, no write; the forecast blend falls back to weight 0.
DWELL_SHARE_PRODUCER_ENABLED: Final = True
# Minute of each hour the producer runs: it scores the finished hour after its
# last 5-min sample has landed and freezes the new hour's expected share.
# Valid 0-14 (the freeze must happen inside the hour); an out-of-range value
# is clamped to 2 at registration with one WARNING (never raises at import).
DWELL_SHARE_TICK_MINUTE: Final = 2
# An hour with fewer environmental_data samples than this is skipped, not
# scored (HA down / stalled coordinator). 0 = score any hour with >= 1 sample.
DWELL_SHARE_MIN_ACTUAL_SAMPLES: Final = 6
# Kill switch for D4: True = likely_next_room predicts from the room the
# person is in now (PatternLearner first-order chain) before the Bayesian
# arrival model. False = old order (Bayesian -> away_typical -> frequency).
NEXT_ROOM_CURRENT_ROOM_PRIMARY: Final = True
# Evidence bound only (no behaviour gate): the share of transitions the
# from-room scoring gate may drop before a person's top-1 gain stops counting
# as evidence. Read by the accuracy sensor's skip_ratio_ok. 1.0 = never flags.
NEXT_ROOM_MAX_SKIP_RATIO: Final = 0.30
# Skill-vs-baseline (PREDICT-SCORER-BASELINE-SKILL-1): a next-room row is a
# flap when the same person's next scored row comes less than this many
# seconds later; the accuracy sensors also report skill with those dropped.
# 0 = no dedupe (the *_dedup attributes equal the raw ones).
NEXT_ROOM_FLAP_DEDUPE_S: Final = 60
# Retention for prediction_results, all types (nightly prune). Must cover the
# 37-day next_room window regime_detector reads (30 + 7).
PREDICTION_RESULTS_RETENTION_DAYS: Final = 45

# ============================================================================
# COMFORT & ENERGY THRESHOLDS
# ============================================================================

# Comfort thresholds (defaults)
COMFORT_TEMP_MIN: Final = 68  # °F
COMFORT_TEMP_MAX: Final = 76  # °F
COMFORT_HUMIDITY_MIN: Final = 30  # %
COMFORT_HUMIDITY_MAX: Final = 60  # %

# Energy thresholds
IDLE_POWER_THRESHOLD: Final = 5  # Watts (below this is considered idle waste)

# HVAC direction thresholds
HVAC_COOLING_THRESHOLD: Final = 5  # degrees above comfort max
HVAC_HEATING_THRESHOLD: Final = 5  # degrees below comfort min

# Zone-level thermostat (v3.6.23): consumed by HVACCoordinator zone
# auto-discovery (Writer A). NOTE 2026-08-06: the v3.3.5.9 Writer-B preset
# override constants (CONF_ZONE_VACANT_PRESET / CONF_ZONE_OCCUPIED_PRESET /
# DEFAULT_ZONE_*_PRESET / HVAC_PRESET_SKIP) were deleted with the Writer-B
# code path — none were set in live config, none had a config-flow surface,
# and their only consumer was `ZoneAnyoneBinarySensor._handle_zone_occupancy_change`.
CONF_ZONE_THERMOSTAT: Final = "zone_thermostat"

# Alert type to color mapping
ALERT_TYPE_COLORS: Final = {
    "water_leak": ALERT_COLOR_RED,
    "temperature": ALERT_COLOR_AMBER,
    "humidity": ALERT_COLOR_BLUE,
    "security": ALERT_COLOR_RED,
    "safety": ALERT_COLOR_AMBER,
}

# ============================================================================
# v3.5.0 Camera Census
# ============================================================================

CONF_CAMERA_PERSON_ENTITIES: Final = "camera_person_entities"
CONF_EGRESS_CAMERAS: Final = "egress_cameras"
CONF_PERIMETER_CAMERAS: Final = "perimeter_cameras"
CONF_CAMERA_PLATFORM: Final = "camera_platform"

SCAN_INTERVAL_CENSUS: Final = timedelta(seconds=30)

CAMERA_PLATFORM_FRIGATE: Final = "frigate"
CAMERA_PLATFORM_UNIFI: Final = "unifiprotect"

CENSUS_CONFIDENCE_HIGH: Final = "high"
CENSUS_CONFIDENCE_MEDIUM: Final = "medium"
CENSUS_CONFIDENCE_LOW: Final = "low"
CENSUS_CONFIDENCE_NONE: Final = "none"

CENSUS_AGREEMENT_BOTH: Final = "both_agree"
CENSUS_AGREEMENT_CLOSE: Final = "close"
CENSUS_AGREEMENT_DISAGREE: Final = "disagree"
CENSUS_AGREEMENT_SINGLE: Final = "single_source"
# EGRESS-IDENTITY-JOIN-GAP-1 (2026-08-28): distinct sentinel for
# kill-switch traffic so it does NOT pollute abstain/ambiguity
# observability (L3 discriminator).
CENSUS_AGREEMENT_DISABLED: Final = "disabled"
# IDENTITY-FUSION-PRODUCER-1 (2026-09-04) D2: BLE + face cross-engine
# corroboration on the same RESIDENT slug — distinct from BOTH (multi-
# camera face agreement) so the observability writer can tell them apart.
CENSUS_AGREEMENT_TWO_ENGINES: Final = "two_engines"

CONF_CENSUS_CROSS_VALIDATION: Final = "census_cross_validation"

# Census fusion policy (divergence-aware confidence) — 2026-08-01 cycle.
# When two camera platforms cover the same interior zone and DIVERGE (one>0,
# other==0), the merge currently picks max (see camera_census
# ``_cross_validate_platforms``). If no corroborating signal is present
# (no face-ID, no BLE person, no zone-occupied predicate), the uncorroborated
# higher source is downgraded to ``min`` (== 0) tagged ``DISAGREE`` (which
# maps to LOW confidence and does not clear the guest-flip bar).
# ``False`` = fire-axe restore to pre-cycle max-wins behavior.
CONF_CENSUS_DIVERGENCE_DOWNGRADE: Final = "census_divergence_downgrade"
DEFAULT_CENSUS_DIVERGENCE_DOWNGRADE: Final = True
# Kinds of corroboration that suppress the divergence downgrade. Rung-1
# (module constant): changing the set redefines the invariant and requires
# review, not operator tuning.
CENSUS_DIVERGENCE_CORROBORATION_KINDS: Final = frozenset(
    {"face", "ble", "zone_occupied"}
)

# ============================================================================
# v3.5.1 Perimeter Alerting & Zone Aggregation
# ============================================================================

# Perimeter alert config keys.
#
# CONSOL-1 (v-next) §D6: the legacy person+vehicle-shared "alert hours"
# keys are RENAMED to vehicle-scoped keys (person path no longer consults
# hours — contextual severity §6 replaces the existence window). Values
# migrate at setup_entry so operator tuning is preserved. The retired
# notify_service/target keys are STRIPPED from the config flow but read
# with `_migration_only_get` if still present in old options blobs.
CONF_PERIMETER_VEHICLE_HOURS_START: Final = "perimeter_vehicle_hours_start"
CONF_PERIMETER_VEHICLE_HOURS_END: Final = "perimeter_vehicle_hours_end"

# Legacy names — retained as constants for the one-shot options-migration
# read path in __init__.py. Do NOT reference from runtime code paths; use
# CONF_PERIMETER_VEHICLE_HOURS_* instead.
CONF_PERIMETER_ALERT_HOURS_START: Final = "perimeter_alert_hours_start"
CONF_PERIMETER_ALERT_HOURS_END: Final = "perimeter_alert_hours_end"
CONF_PERIMETER_ALERT_NOTIFY_SERVICE: Final = "perimeter_alert_notify_service"
CONF_PERIMETER_ALERT_NOTIFY_TARGET: Final = "perimeter_alert_notify_target"

# Perimeter alert defaults
DEFAULT_PERIMETER_ALERT_START: Final = 23   # 11 PM
DEFAULT_PERIMETER_ALERT_END: Final = 5      # 5 AM
DEFAULT_PERIMETER_VEHICLE_HOURS_START: Final = DEFAULT_PERIMETER_ALERT_START
DEFAULT_PERIMETER_VEHICLE_HOURS_END: Final = DEFAULT_PERIMETER_ALERT_END
PERIMETER_ALERT_COOLDOWN_SECONDS: Final = 300  # 5 minutes

# PERIMETER-ALERT-STORM-AWAY-1 (PLANNING_perimeter_alert_storm_and_routing.md
# §6). Rung 1 (module const): these suppress security-adjacent alerts, so a
# change must be a reviewed code change, never a live slider.
# One house-wide "visit": after the first exterior_person dispatch at >=
# PERIMETER_VISIT_MIN_SEVERITY, further sightings at <= the visit's highest
# dispatched severity fold (no alert) until PERIMETER_VISIT_GAP_S passes
# with no accepted sighting, or the visit is PERIMETER_VISIT_MAX_S old.
# Kill switch: PERIMETER_VISIT_GAP_S = 0 -> no visit gate AND the NM
# exterior_person no-repeat branch is skipped (byte-identical to pre-cycle).
PERIMETER_VISIT_GAP_S: Final = 900  # §1 measured: curve flattens after 15 min
PERIMETER_VISIT_MAX_S: Final = 3600  # 0 = no age cap
PERIMETER_VISIT_MIN_SEVERITY: Final = "HIGH"  # producer-owned; "CRITICAL" = away/night only
# D6 trip-wire: > this many >= HIGH exterior_person dispatches in
# PERIMETER_VISIT_STORM_WINDOW_S sends one NM MEDIUM, at most once per
# PERIMETER_VISIT_STORM_RENOTIFY_S. 0 = off.
PERIMETER_VISIT_STORM_ALARM: Final = 6
PERIMETER_VISIT_STORM_WINDOW_S: Final = 3600
PERIMETER_VISIT_STORM_RENOTIFY_S: Final = 86400
# PERIMETER-VISIT-SWALLOWS-NEW-ARRIVAL-1 (PLANNING_perimeter_visit_new_arrival
# .md §7). Rung 1 (module const): they decide what reaches a phone on a
# security path, so a change is a reviewed code change. Inside an open visit a
# person on a FAR camera (not in the visit and, at reach 2, not adjacent to it)
# or a car arriving on one sends ONE follow-up.
# Follow-ups per visit. 0 = feature off (byte-identical to pre-cycle).
PERIMETER_VISIT_FOLLOWUP_MAX_PER_VISIT: Final = 2  # operator 2026-12-31: "2"
# Person reach: 2 = camera neither in the visit nor adjacent to it; 1 = any
# camera new to the visit. Anything else logs once and uses 2.
PERIMETER_VISIT_FOLLOWUP_PERSON_REACH: Final = 2
# Car reach: 0 = car follow-ups off (person follow-ups unaffected); 1 / 2 as
# above. Operator 2026-12-31: "only far cameras".
PERIMETER_VISIT_FOLLOWUP_VEHICLE_REACH: Final = 2
# Follow-ups per camera per visit (person or car). Operator's words; do not
# change without the operator.
PERIMETER_VISIT_FOLLOWUP_PER_CAMERA: Final = 1
# D4 trip-wire: a far sighting that was NOT alerted (cap / lookup failure /
# pending window / reserved elsewhere) pages one NM MEDIUM, at most once per
# this many seconds. 0 = trip-wire off.
PERIMETER_VISIT_FAR_UNALERTED_RENOTIFY_S: Final = 86400
PERIMETER_VISIT_FOLLOWUP_TITLE_PERSON: Final = (
    "Perimeter Alert — Person, now also at {camera}"
)
PERIMETER_VISIT_FOLLOWUP_TITLE_VEHICLE: Final = (
    "Perimeter Alert — Car arrived at {camera}"
)
PERIMETER_VISIT_FOLLOWUP_MESSAGE_PERSON: Final = (
    "Now also at {camera} · {hhmm} · same visit as the {first_camera} alert "
    "at {opened_hhmm}."
)
PERIMETER_VISIT_FOLLOWUP_MESSAGE_VEHICLE: Final = (
    "Car arrived at {camera} at {hhmm} during the visit that started at "
    "{first_camera} {opened_hhmm}."
)
PERIMETER_VISIT_FAR_UNALERTED_TITLE: Final = "Perimeter: far sighting not alerted"
PERIMETER_VISIT_FAR_UNALERTED_MESSAGE: Final = (
    "Perimeter: a far-camera sighting was not alerted ({reason}, {camera})"
)
# NM audit-row route_reason for the two follow-up kinds (NM persists
# route_reason on the per-recipient [audit] row; no schema change).
NM_ROUTE_REASON_VISIT_FOLLOWUP_PERSON: Final = "visit_followup_person"
NM_ROUTE_REASON_VISIT_FOLLOWUP_VEHICLE: Final = "visit_followup_vehicle"
# NM outcome-row reason for an exterior_person CRITICAL that takes the ack
# slot but starts no repeat chain (D3).
NM_REPEAT_SKIPPED_ONE_PER_VISIT: Final = "repeat_skipped_one_per_visit"
# EC-ENPHASE-CONNECTIVITY-RESILIENCE-1 D2: NM outcome-row reason for an
# Envoy write-episode CRITICAL that takes the ack slot but starts no repeat
# chain (operator 2026-12-25 "Page once. Page when resolved").
NM_REPEAT_SKIPPED_ONE_PER_EPISODE: Final = "repeat_skipped_one_per_episode"

# ----------------------------------------------------------------------------
# CONSOL-1 (v-next) — universal llmvision enrichment (D3 + D4).
# Rung placement per plan §9 / CLAUDE.md Numbers-Get-Knobs:
#   Rung 1 (module const): kill switch, pinned provider defaults.
#   Rung 2 (config flow) : per-deployment enable + camera allowlist.
#   Rung 3 (Number entity): operator-tunable timeout (perimeter_enrichment_timeout_s).
# ----------------------------------------------------------------------------
# Hard kill switch. True → adapter no-ops → identical to _ENABLED=False.
LLMVISION_ENRICHMENT_KILL: Final[bool] = False

# Pinned llmvision defaults (D0 probe verdicts).
# gpt-4o-mini + max_tokens=1500 → observed max ~2.0s, zero errors in 25 calls.
# gpt-5-mini reasoning model silently returns "" when max_tokens < ~1000, so
# the adapter's INV-ENRICH-NON-EMPTY check MUST fall through on empty text.
DEFAULT_PERIMETER_ENRICHMENT_MODEL: Final[str] = "gpt-4o-mini"
DEFAULT_PERIMETER_ENRICHMENT_MAX_TOKENS: Final[int] = 1500
DEFAULT_PERIMETER_ENRICHMENT_TIMEOUT_S: Final[float] = 4.0
MIN_PERIMETER_ENRICHMENT_TIMEOUT_S: Final[float] = 1.0
MAX_PERIMETER_ENRICHMENT_TIMEOUT_S: Final[float] = 15.0

# Config-flow keys (rung 2).
CONF_PERIMETER_ENRICHMENT_ENABLED: Final = "perimeter_enrichment_enabled"
CONF_PERIMETER_ENRICHMENT_PROVIDER: Final = "perimeter_enrichment_provider"
CONF_PERIMETER_ENRICHMENT_PERSON_SENSORS: Final = "perimeter_enrichment_person_sensors"
CONF_PERIMETER_ENRICHMENT_MODEL: Final = "perimeter_enrichment_model"
CONF_PERIMETER_ENRICHMENT_MAX_TOKENS: Final = "perimeter_enrichment_max_tokens"
CONF_PERIMETER_ENRICHMENT_PROVIDER_ID: Final = "perimeter_enrichment_provider_id"

# Ship defaults OFF (see D4 §M4 promote gate — flipping to True requires
# 14 days of ledger data proving the cost/quality budget).
DEFAULT_PERIMETER_ENRICHMENT_ENABLED: Final[bool] = False
DEFAULT_PERIMETER_ENRICHMENT_PROVIDER: Final[str] = "llmvision"
DEFAULT_PERIMETER_ENRICHMENT_PERSON_SENSORS: Final[list[str]] = []

# Base-message template (CONSOL-1 §D3 rev-2 L3). Enrichment slot is
# appended with "\n\n" — never a trailing separator on empty text.
PERIMETER_ENRICHMENT_BASE_TEMPLATE_PERSON: Final[str] = (
    "Perimeter Alert — Person Detected on {entity_id} at {hhmmss}."
)
PERIMETER_ENRICHMENT_BASE_TEMPLATE_VEHICLE: Final[str] = (
    "Perimeter Alert — Vehicle (deep-night) on {entity_id} at {hhmmss}."
)

# CONSOL-1 §D8 — zone_monitoring in-code tripwire NM notification type.
STUCK_SIGNAL_NM_HAZARD_TYPE_ZONE_MONITORING_LEAK: Final = (
    "zone_monitoring_leak"
)

# ----------------------------------------------------------------------------
# XCORR-1: burst-demotion for isolated single-camera alerts.
# Probe-grounded (docs/planning/AUDIT_xcorr_engine_corroboration_probe.md).
# Cross-engine corroboration on the same camera CANNOT gate dispatch — solo
# firing is the norm on the exterior cameras that matter (77–93% solo).
# Instead: when a SECOND (or later) alert fires from the SAME collapsed
# camera-key within a window, and there is (a) no sibling-engine
# corroboration on that camera, (b) no adjacent-camera activity per the
# linker's adjacency graph, (c) it is deep-night, DEMOTE severity to LOW
# (never silence — composes with the demote-never-silence invariant INV-XP).
# The FIRST alert from a camera always fires at full severity.
# Rung-1 module constants — safety-adjacent; changes require code review.
# ----------------------------------------------------------------------------
# Kill switch: False = today's behavior byte-identical, feature disabled.
PERIMETER_BURST_DEMOTE_ENABLED: Final = True
# Burst window in seconds. Probe observed 2026-08-08 incident: 5 alerts in
# 18 minutes; 30-minute window comfortably covers that pattern.
PERIMETER_BURST_WINDOW_S: Final = 1800
# Minimum dispatched-alert count within window (INCLUDING the current one)
# before demotion applies. Value 2 = demote from the SECOND alert onwards
# (first-alert-is-sacred invariant).
PERIMETER_BURST_MIN_ALERTS: Final = 2
# When True, demotion only applies inside PERIMETER_BURST_NIGHT_WINDOW.
# Person alerts dispatch all day since CONSOL-1 (no alert-hours gate), so
# this is NOT redundant. PERIMETER-FP D4 (v5.107.0): the all-day code path
# ships but the flag stays True (option C, review A-M3): flip to False only
# after a DAYTIME-only re-sample of >= 30 would-demotes
# (scripts/probe_perimeter_burst_replay.py).
PERIMETER_BURST_NIGHT_ONLY: Final = True
# CONSOL-1 fix-up A4: XCORR-1 night_only gate previously delegated through
# `_is_in_alert_hours` → the person-path 23-05 window. CONSOL-1 §D2 removed
# the person alert-hours gate, and §D6 renamed the shared helper to a
# VEHICLE-scoped one. Reading the vehicle window here would silently widen
# XCORR-1's night-only band. Instead: pin the pre-cycle person 23-05
# window as its own rung-1 module constant so the burst-demote scope is
# EXPLICIT and independent of the vehicle-hours knob. Kill switch: setting
# start == end disables the gate (matches _is_in_alert_hours semantics —
# but a full-day window makes PERIMETER_BURST_NIGHT_ONLY vacuous).
PERIMETER_BURST_NIGHT_WINDOW: Final = (23, 5)  # (start_hour, end_hour) inclusive/exclusive wrapping

# ----------------------------------------------------------------------------
# PERIMETER-FP-STREET-NOISE-1 (v5.107.0, PLANNING_perimeter_fp_build_2026_11.md)
# Every gate below ships OFF / shadow (INV-FP-DEMOTE-ONLY): it can only lower
# an alert's severity to LOW, never stop the dispatch.
# ----------------------------------------------------------------------------
# D1 (rung 2, config flow): Frigate ZONE person sensors used instead of the
# camera-level Frigate person leg. Empty list = today's leg set.
CONF_PERIMETER_ZONE_SENSORS: Final = "perimeter_zone_sensors"
# D2 (rung 1, observability only): bus-silent trip-wire. WARN once when the
# Frigate person legs rose at least this many times in the rolling window
# with zero `frigate_events` person messages. 0 disables the WARN.
PERIMETER_FRIGATE_BUS_SILENT_MIN_EDGES: Final = 20
PERIMETER_FRIGATE_BUS_WINDOW_S: Final = 86400

# ----------------------------------------------------------------------------
# PERIMETER-FRIGATE-MQTT-DIRECT-1 (PLANNING_frigate_mqtt_direct_2026_11.md
# rev 2 §6). All rung 1: protocol / plumbing numbers, not operator policy.
# ----------------------------------------------------------------------------
# Kill switch. False = no `<prefix>/events` MQTT subscription; the
# `frigate_events` bus alone feeds perimeter + linker (pre-cycle behaviour).
# Does NOT stop the census face-bridge topic (`<prefix>/tracked_object_update`),
# which the ingress also owns (FRIGATE-FACE-BRIDGE-DEAD-PREFIX-1).
FRIGATE_INGRESS_MQTT_ENABLED: Final = True
# Per-event-id source latch: silence window before the other source family
# may take over an event id (also the failover dead time). D0 (2026-11-09
# AUDIT_frigate_mqtt_d0_day): max bus lag behind MQTT 44.3 ms, so the gate
# max(10, 3 x lag) = 10. 30 keeps headroom for the unmeasured burst case
# (automation queue `max: 25` never stressed in D0). No disable value.
FRIGATE_INGRESS_SOURCE_LATCH_TTL_S: Final = 30
# Clamp floor for the TTL above (plan rev 2 M3): a smaller TTL could let a
# lagging bus twin through after its latch expired (INV-1).
FRIGATE_INGRESS_SOURCE_LATCH_TTL_FLOOR_S: Final = 10
# Memory bound on the latch (oldest evicted).
FRIGATE_INGRESS_LATCH_MAX: Final = 2000
# Periodic add-only prefix re-discovery. 0 disables the timer (setup,
# async_when_setup and HA-started reconciles only).
FRIGATE_INGRESS_RECONCILE_S: Final = 300
# D3 (rung 3 switch, options-backed): zone-agreement demote. Off = shadow.
CONF_PERIMETER_ZONE_AGREEMENT_DEMOTE: Final = "perimeter_zone_agreement_demote"
DEFAULT_PERIMETER_ZONE_AGREEMENT_DEMOTE: Final = False
# D3 (rung 1): max |edge - cached Frigate event| age. 0 disables the gate.
PERIMETER_ZONE_AGREEMENT_MAX_AGE_S: Final = 20
# D5 (rung 3 switch, options-backed): single-source first-alert demote.
CONF_PERIMETER_SINGLE_SOURCE_DEMOTE: Final = "perimeter_single_source_demote"
DEFAULT_PERIMETER_SINGLE_SOURCE_DEMOTE: Final = False
# D5 (rung 1; D5a probe sets the measured values).
PERIMETER_AGREEMENT_SAVE_DELAY_S: Final = 30
PERIMETER_SS_SETTLE_S: Final = 8          # 0 = lookback only, no wait
PERIMETER_SS_MIN_AGREEMENT: Final = 0.6   # 1.01 = never eligible
PERIMETER_SS_MIN_SAMPLES: Final = 20      # clamped to >= 1
PERIMETER_SS_WINDOW_N: Final = 100
# PERIMETER-GATE-EVIDENCE D1 (rung 1, operator safety ruling 2026-11-13):
# the D5 single-source demote applies only in daylight. A missing /
# unreadable `sun.sun` counts as NIGHT (no demote) — the opposite fail-safe
# of lighting's SUN_DARK_ELEVATION_DEG and energy's clock fallback, so a
# separate constant (concept split, not a duplicate). False = all-hours D5.
PERIMETER_SS_DAYLIGHT_ONLY: Final = True
# Q3: 0.0 = sun on the horizon ("never after sunset"). 90.0 = never daylight
# = never demote.
PERIMETER_SS_DAYLIGHT_MIN_ELEVATION_DEG: Final = 0.0
# D1b (rung 1, Q1): same rule for the D10.5 `egress_uncorroborated` demote on
# dual-role door cameras. `egress_known_person` is NOT affected. False =
# all-hours D10.5.
PERIMETER_EGRESS_UNCORROBORATED_DAYLIGHT_ONLY: Final = True
# D2 (rung 1): one memory_episodes row per perimeter gate decision
# (`_record_gate`). Observational, never read on an alert path. If ever set
# False, add PERIMETER_GATE_EPISODE_TYPE to MEMORY_WRITER_HEALTH_EXEMPT_TYPES
# in the same commit.
PERIMETER_GATE_LOG_PERSIST: Final = True
PERIMETER_GATE_EPISODE_TYPE: Final = "perimeter_gate_decision"
# Bounded wait for in-flight gate-row writes at teardown. 0 = do not wait.
PERIMETER_GATE_LOG_TEARDOWN_TIMEOUT_S: Final = 5.0
# PERIMETER-GLOBAL-EGRESS-MUTE-1 (rung 1: these gate a SECURITY silence, so a
# change needs review). Plan: PLANNING_perimeter_egress_mute_scoped.md §6.
# A perimeter-only camera's edge is muted only by a QUALIFYING crossing
# (entry/exit, tracked resident, identity >= floor, not synthetic) on a door
# whose `egress_mute_covers` entry (exterior_seams.json) lists that camera.
# Walk-out time after a crossing. Also the dual-role INV-EGRESS-SELF window
# (replaces EGRESS_SUPPRESSION_WINDOW_SECONDS). 0 = never mute.
EGRESS_MUTE_WINDOW_S: Final = 120
# Security floor. Values below 0.9 clamp UP to 0.9; above 1.0 = kill (no
# crossing qualifies, every decision is a below-floor decline row).
EGRESS_MUTE_MIN_IDENTITY_CONF: Final = 0.9
# Longest silence one camera's mute episode may last (no chaining). 0 = never.
EGRESS_MUTE_MAX_EPISODE_S: Final = 300
# Quiet gap (no mute on that camera) that ends an episode.
EGRESS_MUTE_EPISODE_RESET_S: Final = 120
# Trip-wire: suppressed / all egress_mute rows over the trip-wire window above
# this ratio = blanket mute returning. > 1.0 disables. 0 = any mute alarms.
EGRESS_MUTE_RATIO_ALARM: Final = 0.5
# Minimum rows in the window before the ratio trip-wire may judge (one mute
# out of one row is not a blanket mute).
EGRESS_MUTE_RATIO_MIN_ROWS: Final = 10
# Zero-fire trip-wire: this many crossings in the window with ZERO
# egress_mute rows (and a loaded coverage map) = wiring broken. 0 disables.
EGRESS_MUTE_ZERO_FIRE_MIN_CROSSINGS: Final = 5
# Rolling window + re-alarm cooldown for both trip-wires.
EGRESS_MUTE_TRIPWIRE_WINDOW_S: Final = 86400
# D3 (rung 1): ask the VLM a second, LOCATION question (property / street)
# alongside the PERSON verdict. Recorded only — no branch reads it. False =
# today's verdict prompt byte-for-byte in every select mode.
# DEFAULT OFF (D0-B 2026-11-13 NO-GO: street recall 8/26, PERSON parity fails
# on 2 frames, replies echoed "Line 1:"; AUDIT_perimeter_d0_location_2026_11_13).
# Dark pending a better prompt/model; re-run D0-B before turning on.
PERIMETER_VLM_LOCATION_ASK: Final = False
# D3 (rung 1, plan review PERSON parity): the location prompt can shift the
# PERSON answer, which demotes in `enforce`. Until the D0-B replay shows
# PERSON parity with today's prompt, `enforce` keeps today's verdict prompt
# and only `shadow` asks location. Set True only after D0-B parity passes.
PERIMETER_VLM_LOCATION_ASK_IN_ENFORCE: Final = False
# D6 (rung 3 select, options-backed): VLM gate off | shadow | enforce.
CONF_PERIMETER_VLM_GATE: Final = "perimeter_vlm_gate"
PERIMETER_VLM_GATE_OFF: Final = "off"
PERIMETER_VLM_GATE_SHADOW: Final = "shadow"
PERIMETER_VLM_GATE_ENFORCE: Final = "enforce"
PERIMETER_VLM_GATE_OPTIONS: Final = (
    PERIMETER_VLM_GATE_OFF, PERIMETER_VLM_GATE_SHADOW, PERIMETER_VLM_GATE_ENFORCE,
)
DEFAULT_PERIMETER_VLM_GATE: Final = PERIMETER_VLM_GATE_OFF
# D6 (rung 1): snapshot tiers whose frames a `PERSON: NO` verdict may demote.
# `()` disables enforcement entirely.
PERIMETER_VLM_TRUSTED_TIERS: Final = ("frigate_event",)
# D10.5 (rung 3 switch, options-backed): dual-role (perimeter AND egress)
# camera alerts page only for an unknown, corroborated person. Default ON:
# these cameras raise no perimeter alert before v5.107.0.
CONF_PERIMETER_EGRESS_KNOWN_XCORR_GATE: Final = "perimeter_egress_known_xcorr_gate"
DEFAULT_PERIMETER_EGRESS_KNOWN_XCORR_GATE: Final = True
# D10.5 (rung 1). Operator 2026-11-08 "perimeter alerts are time sensitive":
# wait ships 0 = only identity available at dispatch counts.
PERIMETER_EGRESS_IDENTITY_WAIT_S: Final = 0
PERIMETER_EGRESS_IDENTITY_MATCH_S: Final = 15
# Manual §5.5(a) doctrine floor: identity may de-escalate only at >= 0.9.
# Values below 0.9 are clamped up; 1.01 disables the known-person demote.
PERIMETER_EGRESS_KNOWN_MIN_CONF: Final = 0.9
# D10.5 (rung 1, operator 2026-11-08): a below-floor face match (Frigate,
# unscored) counts as KNOWN only when an existing non-face signal for the
# SAME person (Bermuda/BLE room transition, or person tracker -> home)
# lands within this many seconds of the edge. 0 disables the combination.
PERIMETER_EGRESS_FACE_NONFACE_WINDOW_S: Final = 120
# D10.5 (rung 1, review B-MED-2): non-face transitions inside this many
# seconds after perimeter setup are ignored — HA restore stamps
# `last_changed` at boot, so a boot-time "home" is not an arrival.
# Same 600 s as GARAGE_LOCKOUT_BOOT_ARRIVAL_WINDOW_S (lock regime).
# COUPLING (v5.107.4 review A MED-2): the SC lock regime's camera_face unlock
# gate (security_lock_regime._face_arrival_corroborated) also reads this and
# PERIMETER_EGRESS_FACE_NONFACE_WINDOW_S. Perimeter uses them to DE-ESCALATE;
# the lock uses them to UNLOCK. The lock floors the boot exclusion at
# GARAGE_LOCKOUT_BOOT_ARRIVAL_WINDOW_S (max of the two), so lowering this value
# never shrinks the unlock guard; raising the window widens BOTH consumers.
PERIMETER_EGRESS_ARRIVAL_BOOT_EXCLUDE_S: Final = 600
# FACE-ARRIVAL-REBUILD-1 (person sightings) also reads this as the ONE boot
# drop of person sightings (`ts < presence setup + this`, sources a/b/c) and
# the D2 arrival rule's boot gate. Raising it delays sightings after a restart.
# D10.5 (rung 1, review A-M4): own corroboration settle, decoupled from the
# D5 settle. D5a probe (30 d): second-engine lag p90 doorbell_lite 20.2 s,
# front_door_aerial 18.0 s, madrone_g6_entry 22.4 s (p50 1.3-2.2 s). 20 s
# covers two of the three p90s and caps the delay on a time-sensitive page.
# 0 = no settle (lookback only).
PERIMETER_EGRESS_XCORR_SETTLE_S: Final = 20
# PERIMETER-IDENTITY-FOLLOWUP-1 (v5.107.5, operator 2026-11-08). After a
# door/egress-camera alert went out as an UNKNOWN person at > LOW, one quiet
# "that was <name>" follow-up is sent if a known identity (D10.5 rule) for
# that crossing lands within the window. Switch (rung 3, options-backed,
# default ON) is the kill switch.
CONF_PERIMETER_IDENTITY_FOLLOWUP: Final = "perimeter_identity_followup"
DEFAULT_PERIMETER_IDENTITY_FOLLOWUP: Final = True
# Rung 1: window after the alert's edge. 90 s covers Protect's async face
# name back-fill (40-80 s observed). 0 disables (no listener armed).
PERIMETER_IDENTITY_FOLLOWUP_WINDOW_S: Final = 90
# Rung 1: identity re-check cadence inside the window.
PERIMETER_IDENTITY_FOLLOWUP_POLL_S: Final = 5

# ----------------------------------------------------------------------------
# Exterior-person NM escalation (D1/D2/D4 — PLANNING_exterior_person_escalation)
# Rung-1 module consts (safety-adjacent; changes require code review).
# Values are Severity NAMES (strings) to keep const.py independent of the
# domain_coordinators.base import graph; perimeter_alert.py coerces via
# Severity[<name>] at emit time. Unknown / missing keys fail-safe to CRITICAL.
# ----------------------------------------------------------------------------
NM_HAZARD_EXTERIOR_PERSON: Final = "exterior_person"
# Fix-up (2026-08-06, A-H1/D-H1): distinct hazard for vehicle path so it
# CANNOT collapse a subsequent person emission via NM's boot-settle guard
# (which keys on (coord_id, hazard_type)). Dedup is (coord,title,location)
# which already differs. Token buckets are PER-CHANNEL (see NM Cycle B B3)
# — NOT partitioned by hazard — so a non-life-safety vehicle emit still
# consumes 1 channel token that a subsequent non-life-safety person emit
# would need. INV-XP mitigation: the first-alert-per-track gate for
# vehicles bounds volume so channel contention is negligible in practice;
# person CRITICAL and vehicle HIGH remain independent by title/hazard for
# dedup and boot-settle. Not a life-safety hazard (base frozenset
# unchanged) — operators may promote via CONF_NM_EXTRA_LIFE_SAFETY_HAZARDS.
NM_HAZARD_EXTERIOR_VEHICLE: Final = "exterior_vehicle"

# ----------------------------------------------------------------------------
# NM-IMAGE-1 (2026-08-11) — security-image force-immediate whitelist.
#
# Rung 1 (module constant). Rationale: this is the routing-priority
# whitelist for image-bearing security-class alerts. Expansion requires
# code review — a rogue addition would auto-page the operator with any
# hazard type that carries a snapshot, bypassing digest quiet time and
# the global quiet-hours early-return (both suppression sites at
# notification_manager.py:1261-1265 and :1495).
#
# Kill switch: set to `frozenset()` — the predicate
# `hazard_type in NM_SECURITY_HAZARDS and bool(snapshot_path or snapshot_url)`
# becomes always False and both suppression sites revert to byte-identical
# pre-cycle behavior.
#
# Predicate is TRUTHY on `snapshot_path or snapshot_url` (rev-2 MED-4) —
# empty string is treated as "no snapshot". Upstream perimeter emitters
# pass None when no snapshot; an empty string represents a bug upstream
# (capture returned garbage path/url), and the truthy check correctly
# refuses to force-immediate on a broken emitter — we do not page the
# operator with a garbage attachment reference.
#
# Monkeypatch target for tests that disable the override:
#   custom_components.universal_room_automation.domain_coordinators
#       .notification_manager.NM_SECURITY_HAZARDS
# (the module binding — patching this const alone leaves the imported
# reference in notification_manager.py stale.)
# ----------------------------------------------------------------------------
NM_SECURITY_HAZARDS: Final[frozenset[str]] = frozenset({
    NM_HAZARD_EXTERIOR_PERSON,
    NM_HAZARD_EXTERIOR_VEHICLE,
})

# NM-IMAGE-1 (2026-08-11) — named route_reason values (rev-2 LOW-3).
# Placed next to the pre-existing free-string route_reason values used by
# Cycle-C at notification_manager.py:1529 and :1679-1683. The legacy
# free-strings stay as-is to avoid scope creep; only these NEW values
# ship as constants from day one.
NM_ROUTE_REASON_FORCE_IMMEDIATE_SECURITY_IMAGE: Final[str] = (
    "force_immediate_security_image"
)
NM_ROUTE_REASON_DND_SUPPRESSED_SECURITY_IMAGE: Final[str] = (
    "dnd_suppressed_security_image"
)

# CONSOL-1 (v-next) — enrichment success / fall-through route_reasons.
# Dashboards distinguish enrichment success from failure via
# `route_reason ∈ {NM_ROUTE_REASON_ENRICHED, NM_ROUTE_REASON_ENRICHMENT_FAILED_FALL_THROUGH}`
# without touching the message body shape.
NM_ROUTE_REASON_ENRICHED: Final[str] = "enriched_llmvision"
NM_ROUTE_REASON_ENRICHMENT_FAILED_FALL_THROUGH: Final[str] = (
    "enrichment_failed_fall_through"
)

# GUEST default extracted so a follow-up cycle can flip it without churning
# the full mapping table (plan D2).
NM_HAZARD_EXTERIOR_PERSON_GUEST_SEVERITY: Final = "MEDIUM"
# GUEST-MODE-SPLIT review E-M2 (operator approved 2026-11-09): GUEST now lasts
# the whole daytime of a multi-week stay, so two GUEST cases keep the HIGH
# they get in HOME_DAY instead of the GUEST MEDIUM (which the live NM routing
# delivers nowhere): a perimeter "circling" track, and a person at an egress
# (door) camera when no resident is home. Rung 1 (alert policy; reviewed
# change). False = every GUEST case MEDIUM (pre-change).
NM_HAZARD_EXTERIOR_PERSON_GUEST_KEEP_HIGH: Final = True

# HOUSE-STATE step 1a D5: the flat house-state -> severity dict that lived
# here was deleted: it was read nowhere (the live resolver below is the only
# source; its ARRIVING row was MEDIUM, not the dict's LOW).
NM_HAZARD_EXTERIOR_PERSON_DEFAULT_SEVERITY: Final = "CRITICAL"  # fail-safe

# HOUSE-STATE step 1a D5 (PLANNING_house_state_axes_step1.md rev 3), rung 1
# (alert policy, review-only). ARRIVING is body evidence with no identity: an
# exterior-person alert while the house reads ARRIVING resolves CRITICAL unless
# a resident is home (trust state, phone-left-behind cut) or a resident made a
# COUNTED, non-stale, out-of-boot-window arrival within
# EXTERIOR_SEVERITY_RECENT_ARRIVAL_S; then MEDIUM. False = ARRIVING MEDIUM
# (pre-change).
EXTERIOR_SEVERITY_ARRIVING_NEEDS_RESIDENT: Final = True
# Rung 1: feed the resolver's `persons_home` from the residency producer
# (residents home). False (default) = 0, the value production resolved before
# step 1a (the old lookup never reached presence), so paging is never lowered.
# True de-escalates live pages (HOME_* HIGH -> LOW / MEDIUM, GUEST egress HIGH
# -> MEDIUM); operator decision Q4.
EXTERIOR_SEVERITY_PERSONS_HOME_FROM_RESIDENCY: Final = False
# Rung 1: "likely the resident approaching" window for the ARRIVING arm.
# 0 = only a resident at home softens ARRIVING.
EXTERIOR_SEVERITY_RECENT_ARRIVAL_S: Final = 300


def NM_HAZARD_EXTERIOR_PERSON_CONTEXTUAL_SEVERITY(  # noqa: N802 (const-like)
    house_state,  # type: Optional[str]
    camera_class=None,  # type: Optional[str]
    track_class=None,   # type: Optional[str]
    persons_home=None,  # type: Optional[int]
    arriving_resident_evidence=None,  # type: Optional[bool]
):
    # type: (...) -> str
    """Contextual severity resolver (CONSOL-1 §6, rev-2 TOTAL table).

    Returns the Severity NAME (string). Caller coerces via
    `Severity[<name>]`. TOTAL over 9 HouseState values; fail-safe
    `case _:` arm returns CRITICAL for unknown / None / any HouseState
    value the compiler adds later.

    Universal override (checked FIRST): any `track_class == "circling"`
    at a `perimeter` camera returns HIGH — EXCEPT when the case tree
    would already emit CRITICAL for that (house_state, camera_class,
    persons_home) row. CRITICAL wins.

    Kept as a plain module function (not a table) because rows 5a-5e /
    6a-6e require multi-input conditional logic (track_class OR
    persons_home OR camera_class), and dispatch would still be a
    Python if-tree wrapped in a lookup — the function IS the table.
    """
    hs = (house_state or "").lower()
    cc = (camera_class or "").lower()
    tc = (track_class or "").lower()
    ph = 0 if persons_home is None else int(persons_home)

    # CRITICAL-first fail-safe rows (universal override cannot beat these).
    if hs in ("away", "vacation", "sleep", "home_night"):
        return "CRITICAL"

    # Circling override — narrowed post plan-review A1 (2026-08-11):
    # applies ONLY within home_day / home_evening. WAKING+perimeter is
    # handled by row 8 (CRITICAL, below); ARRIVING keeps its row-7
    # MEDIUM ("likely the operator approaching") even when the track
    # loops; GUEST keeps its GUEST severity. Plan §6 does NOT authorize
    # a wider collapse — the earlier attempt to do so was based on a
    # fabricated citation.
    if cc == "perimeter" and tc == "circling" and hs in ("home_day", "home_evening"):
        return "HIGH"

    if hs == "home_day":
        if cc == "perimeter":
            if tc in ("approach", "linger"):
                return "MEDIUM" if ph >= 1 else "HIGH"
            if tc == "first_sighting":
                return "LOW" if ph >= 1 else "HIGH"
        if cc == "egress":
            return "LOW" if ph >= 1 else "HIGH"
        # any other camera_class / track_class:
        return "LOW" if ph >= 1 else "HIGH"

    if hs == "home_evening":
        if cc == "perimeter":
            if tc in ("approach", "linger"):
                return "MEDIUM" if ph >= 1 else "HIGH"
            if tc == "first_sighting":
                return "LOW" if ph >= 1 else "HIGH"
        if cc == "egress":
            return "LOW" if ph >= 1 else "HIGH"
        return "LOW" if ph >= 1 else "HIGH"

    if hs == "arriving":
        # "likely the operator approaching" — not silenced. HOUSE-STATE step
        # 1a D5: ARRIVING is body evidence only, so with no resident evidence
        # (False) it resolves CRITICAL; None (caller did not compute it) keeps
        # MEDIUM. Never reads persons_home (completeness M4).
        if (
            arriving_resident_evidence is False
            and EXTERIOR_SEVERITY_ARRIVING_NEEDS_RESIDENT
        ):
            return "CRITICAL"
        return "MEDIUM"

    if hs == "waking":
        # Perimeter breach while household is booting-up is still
        # after-hours by intent.
        if cc == "perimeter":
            return "CRITICAL"
        return "MEDIUM"

    if hs == "guest":
        if NM_HAZARD_EXTERIOR_PERSON_GUEST_KEEP_HIGH:
            if cc == "perimeter" and tc == "circling":
                return "HIGH"
            if cc == "egress" and ph == 0:
                return "HIGH"
        return NM_HAZARD_EXTERIOR_PERSON_GUEST_SEVERITY

    # case _:  — fail-safe (unknown / missing / None / future value)
    return "CRITICAL"

# ----------------------------------------------------------------------------
# ExteriorTrackLinker (build/exterior-track — PLANNING_exterior_track_linking.md)
# Rung-1 module constants. All are named knobs (Numbers Get Knobs);
# adjacency + severity map ship as reviewed module tables (operator declares).
# Kill switch: TRACK_LINK_WINDOW_S = 0 → linker never links, cross-camera
# suppression disabled → per-camera behavior is byte-identical to today.
# ----------------------------------------------------------------------------
TRACK_LINK_WINDOW_S: Final = 180  # link an event to an open track if Δt ≤ 180s
TRACK_CLOSE_IDLE_S: Final = 300   # close an idle track after 5 min silence

# Operator-DECLARED adjacency for the 9 perimeter cameras (Frigate camera
# names as keys). Symmetric: declaring A→B implies B→A at load time via
# ExteriorTrackLinker.set_adjacency. Empty default — operator populates via
# a follow-up config surface OR the runtime setter. Same-camera linking
# works with an empty graph; cross-camera linking requires at least one
# declared edge. Tests inject their own graph via set_adjacency().
# PROVENANCE (2026-09-14 OPERATOR RE-RATIFICATION, rev 2 — supersedes both the
# 2026-08-06 probe ratification and the 2026-09-13 first pass).
#
# The operator validated every prior seam against the physical property and
# supplied a SINGULAR RING covering all THIRTEEN exterior cameras (FOURTEEN
# since 2026-12-31, see below):
#
#   front_side_ptz > madrone_g6_entry > front_door_aerial > sonoffwindow >
#   utilities_ptz > madroneptultra > pool_equipment > hot_tub >
#   reolinkstudybporchptz > armcrest > back_yard > g5_bullet > doorbell_lite >
#   rear_ptz > (wraps)
#
# SONOFF WINDOW CAMERA (operator 2026-12-31, PERIMETER-VISIT-SWALLOWS-NEW-
# ARRIVAL-1 D0): "front ptz, g6 entry, door overhead, windows cam, pool ptz,
# madrone pt ultra, pool equipment". `sonoffwindow` (the key the perimeter
# manager derives for binary_sensor.sonoffwindow_person_occupancy) joins the
# ring between front_door_aerial ("door overhead") and utilities_ptz ("pool
# ptz"). The old front_door_aerial<->utilities_ptz ring edge stays as a skip.
#
# TWO REOLINKS. The 2026-09-13 pass had TWELVE cameras and mapped the
# operator's label "Madrone PT Ultra/Reolink hub" onto `reolinkstudybporchptz`
# by assumption. That was WRONG: they are two distinct cameras, each with its
# own Frigate person detector (`binary_sensor.madroneptultra_person_occupancy`
# and `binary_sensor.reolinkstudybporchptz_person_occupancy_2`).
# `madroneptultra` sits at ring position 5; `reolinkstudybporchptz`
# ("Reolink PTZ") at position 8.
#
# This also EXPLAINS the apparent contradiction between the operator's ring and
# their own per-seam notes (#6, #21). The earlier hypothesis — that
# pool_equipment and the Reolink slot were SWAPPED — was wrong. The ring was
# never mis-ordered; it was missing a node.
#
# back_yard is on a SEPARATE detached garage and points INTO it.
#
# 23 undirected seams = 14 ring edges + 9 operator-validated "skips" (cameras
# 2-3 ring positions apart with overlapping fields of view). Was 21 = 13 + 8
# before the 2026-12-31 sonoffwindow node.
#
# FENCED — struck as physically impossible, do NOT re-add without new evidence
# (the operator named an intervening camera for most, or called them opposite
# sides of the house): pool_equipment-rear_ptz, rear_ptz-utilities_ptz,
# armcrest-rear_ptz, back_yard-front_side_ptz, back_yard-rear_ptz,
# front_door_aerial-hot_tub, front_door_aerial-rear_ptz, front_side_ptz-g5_bullet,
# front_side_ptz-hot_tub, front_side_ptz-reolinkstudybporchptz,
# g5_bullet-madrone_g6_entry, madrone_g6_entry-rear_ptz.
# back_yard-front_side_ptz is additionally refuted by measurement — see
# CIRCLING-FOUNDING-CASE-ARTIFACT-1.
#
# CONFIG GAP: `madroneptultra` is NOT in the integration's `perimeter_cameras`
# list, so URA receives no events from it today and its ring position is inert
# until that config is updated. Tracked by CAMERA-PTULTRA-NOT-IN-PERIMETER-1.
#
# Sheet: docs/planning/VALIDATE_exterior_camera_seams.md
# Declared one-direction-only; ExteriorTrackLinker.__init__ symmetrizes.
EXTERIOR_ADJACENCY_GRAPH: Final[dict[str, tuple[str, ...]]] = {
    # --- RING (14 edges) --- each camera to its two ring neighbours.
    "front_side_ptz": ("madrone_g6_entry", "rear_ptz", "utilities_ptz"),
    "madrone_g6_entry": ("utilities_ptz",),
    "front_door_aerial": ("front_side_ptz", "madrone_g6_entry", "utilities_ptz"),
    # operator 2026-12-31 (D0): the Sonoff window camera.
    "sonoffwindow": ("front_door_aerial", "utilities_ptz"),
    "madroneptultra": ("pool_equipment", "utilities_ptz"),
    "pool_equipment": ("hot_tub",),
    "hot_tub": ("armcrest", "back_yard", "reolinkstudybporchptz"),
    "reolinkstudybporchptz": ("armcrest",),
    "armcrest": ("back_yard", "doorbell_lite", "g5_bullet"),
    "back_yard": ("g5_bullet",),
    "g5_bullet": ("doorbell_lite", "rear_ptz"),
    "doorbell_lite": ("rear_ptz",),
}

# Labels bucketed by the linker (one track family per label). Frigate raw
# labels are normalized by _bucket_label: person, {car,truck,bus,motorcycle,
# vehicle} → car, {dog,cat,animal,bird,raccoon,deer} → animal.
EXTERIOR_TRACK_LABELS: Final = ("person", "car", "animal")

# ---------------------------------------------------------------------------
# CIRCLING-SEVERITY-1 D3 diagnostic tripwire — INV-M enforcement.
# Rung-1 module constants (Numbers Get Knobs). See
# docs/planning/PLANNING_circling_severity.md §D3 for rationale (dispatch-
# loss paths 5-7 are invisible to any other sensor; this counter is the
# live tripwire, not a durable audit ledger — restart drops the state).
# Poll interval matches the canonical sensor.py:4407-4428 cadence.
# ---------------------------------------------------------------------------
CIRCLING_DIAG_LOOKBACK_HOURS: Final = 24
CIRCLING_DIAG_POLL_INTERVAL_MINUTES: Final = 5

# Classification thresholds (space-time only — no re-identification).
EXTERIOR_TRACK_CLASSIFY_APPROACH_CAMERAS: Final = 0  # 0 = disabled; primary approach signal is EXTERIOR_TRACK_EGRESS_ADJACENT_CAMERAS
EXTERIOR_TRACK_CLASSIFY_CIRCLING_CAMERAS: Final = 3

# Cameras that are "one hop from an egress" (front door / back door zones)
# — operator-declared. Any track touching one of these classifies as
# `approach` (unless already `circling`). Empty default; safe fallback is
# the camera-count heuristic.
# Egress cameras (operator config): madrone_g6_entry, doorbell_lite,
# front_door_aerial. Egress-adjacent = perimeter cameras with an edge in the
# ratified EXTERIOR_ADJACENCY_GRAPH to ANY of those three. Provenance:
# AUDIT_exterior_camera_adjacency_probe.md "Operator ratification (2026-08-06)".
EXTERIOR_TRACK_EGRESS_ADJACENT_CAMERAS: Final[tuple[str, ...]] = (
    # RECOMPUTED 2026-09-13 from the re-ratified EXTERIOR_ADJACENCY_GRAPH.
    # Definition: perimeter cameras with an edge to ANY egress camera
    # (madrone_g6_entry, doorbell_lite, front_door_aerial), EXCLUDING the
    # egress cameras themselves.
    # Adjacent to madrone_g6_entry: front_side_ptz, front_door_aerial*, utilities_ptz
    # Adjacent to doorbell_lite:    armcrest, g5_bullet, rear_ptz
    # Adjacent to front_door_aerial: front_side_ptz, madrone_g6_entry*, utilities_ptz
    #   (* = an egress camera, excluded per the definition)
    #
    # CHANGED vs the 2026-08-06 list — two removals, no additions:
    #  - `hot_tub` REMOVED: it qualified only via front_door_aerial-hot_tub,
    #    which the operator struck 2026-09-13 as physically impossible
    #    ("opposite sides of the house"). BEHAVIOUR CHANGE: a track seen only
    #    on hot_tub no longer auto-classifies `approach`; it falls to
    #    `pass_by` unless it also touches a listed camera.
    #  - `front_door_aerial` REMOVED: it IS an egress camera, so it never
    #    satisfied this list's own definition (the Q2 inconsistency the
    #    operator was asked to confirm). Severity for camera_class=="egress"
    #    short-circuits track_class anyway, so impact is limited to MIXED
    #    tracks that also touch perimeter cameras.
    #
    # 2026-12-31 (PERIMETER-VISIT-SWALLOWS-NEW-ARRIVAL-1 D0): `sonoffwindow`
    # ADDED — it is a ring neighbour of front_door_aerial, so the derivation
    # rule above (and derive_egress_adjacent for a seam file with the same
    # graph) includes it. A track touching it can classify `approach`.
    "front_side_ptz", "utilities_ptz", "armcrest", "g5_bullet", "rear_ptz",
    "sonoffwindow",
)

# (label × house-state × classification) severity map.
# Value = Severity name string (perimeter_alert coerces via Severity[<name>]).
# Missing key falls back to NM_HAZARD_EXTERIOR_PERSON severity (existing behavior).
# animal/* defaults to DIGEST (below CRITICAL/HIGH/MEDIUM/LOW/DIGEST hierarchy).
NM_HAZARD_EXTERIOR_TRACK_SEVERITY_MAP: Final[dict[str, dict[str, dict[str, str]]]] = {
    "person": {
        "away":     {"pass_by": "MEDIUM",   "approach": "HIGH",     "circling": "CRITICAL"},
        "sleep":    {"pass_by": "MEDIUM",   "approach": "HIGH",     "circling": "CRITICAL"},
        "vacation": {"pass_by": "MEDIUM",   "approach": "HIGH",     "circling": "CRITICAL"},
        "home_night": {"pass_by": "LOW",    "approach": "MEDIUM",   "circling": "HIGH"},
        "home_day": {"pass_by": "DIGEST",   "approach": "LOW",      "circling": "MEDIUM"},
    },
    "car": {
        # Exterior cycle 2 (2026-08-06 operator GO): deep-night vehicle
        # while unoccupied is the negative-signal case — HIGH first-alert,
        # with narrative. The night-window gate (EXTERIOR_VEHICLE_NIGHT_*)
        # lives in perimeter_alert.py; outside the window vehicle events
        # feed the linker (census/episode) but do NOT dispatch NM.
        # Continuation coercion may still demote/escalate via cycle-1 rules.
        "away":     {"pass_by": "HIGH",     "approach": "HIGH",     "circling": "HIGH"},
        "sleep":    {"pass_by": "HIGH",     "approach": "HIGH",     "circling": "HIGH"},
        "vacation": {"pass_by": "HIGH",     "approach": "HIGH",     "circling": "HIGH"},
        "home_night": {"pass_by": "LOW",    "approach": "LOW",      "circling": "MEDIUM"},
        "home_day": {"pass_by": "DIGEST",   "approach": "DIGEST",   "circling": "LOW"},
    },
    "animal": {
        # Digest-only default across the board — vehicle/person land above
        # this in the severity ladder. Escalation ships in a follow-up cycle.
        "away":     {"pass_by": "DIGEST",   "approach": "DIGEST",   "circling": "DIGEST"},
        "sleep":    {"pass_by": "DIGEST",   "approach": "DIGEST",   "circling": "DIGEST"},
        "home_night": {"pass_by": "DIGEST", "approach": "DIGEST",   "circling": "DIGEST"},
        "home_day": {"pass_by": "DIGEST",   "approach": "DIGEST",   "circling": "DIGEST"},
    },
}

# Rung-2 options knob (plan D4). Delays live-fallback snapshot capture by N
# seconds so the still frame is closer to the detection moment despite
# acquisition lag. Ignored on the Frigate event-frame path (event snapshot
# is inherently at-detection-time). 0 disables the delay.
CONF_EXTERIOR_SNAPSHOT_OFFSET_S: Final = "exterior_snapshot_offset_s"
DEFAULT_EXTERIOR_SNAPSHOT_OFFSET_S: Final = 5
MIN_EXTERIOR_SNAPSHOT_OFFSET_S: Final = 0
MAX_EXTERIOR_SNAPSHOT_OFFSET_S: Final = 60

# Rung-1 module constant (review B-HIGH-2 boot settle gate). Perimeter
# state-change events fired within N seconds of manager setup are ignored to
# suppress spurious CRITICALs caused by RestoreEntity replay / initial state
# publication after HA restart.
PERIMETER_BOOT_SETTLE_S: Final = 30

# Rung-1 kill switch (2026-08-06 protect-person-legs cycle). When True,
# PerimeterAlertManager additionally subscribes the UniFi-Protect
# `binary_sensor.<camera_slug>_person_detected` (+ `_2`) sibling of each
# configured perimeter/egress person sensor, giving perimeter/egress alerting
# a second independent detection engine (Protect smart-detect) alongside the
# existing Frigate `_person_occupancy` (+ `_2`) legs. Camera-key collapse
# (cooldown + in-flight, keyed via `_camera_key_for_sensor` which strips
# `_person_detected` / `_person_occupancy` and `_2`) guarantees a triple-fire
# across all legs yields exactly ONE alert. Set False for a byte-identical
# backout to pre-cycle subscription behavior.
#
# Kill-switch semantics: False → the subscription set collapses byte-identical
# to the pre-cycle behavior (Frigate `_person_occupancy` base + `_2` sibling
# only). No coverage log line is emitted for Protect legs, `_protect_person_legs`
# returns [] unconditionally, and `_rescan_siblings` skips the Protect-leg
# probe. Reversion is a one-line toggle here — no other code change required.
#
# Cycle-3 resolver-legs (2026-08-07) RENAME: `PERIMETER_PROTECT_PERSON_LEGS_
# ENABLED` -> `PERIMETER_MULTI_ENGINE_LEGS_ENABLED`. Kill-switch semantics
# generalized from "Protect person legs only" to "every integration's
# family (person/vehicle/animal) sensor for a configured camera, sourced
# via CameraResolver.resolve_detection_legs()". False collapses the
# subscription set to the configured base + `_2` sibling ONLY (byte-
# identical to pre-cycle behavior for the person path; vehicle/animal
# paths degrade to base+`_2` derived via legacy suffix search retained
# only as a fallback in this mode). Reversion is a one-line toggle here.
# The old constant name is retained as a passthrough alias below for one
# release so any out-of-tree consumers do not break; new code MUST read
# the MULTI_ENGINE name.
# Cycle-3 fix-up (2026-08-07, F3): OFF now falls back to the v5.58.0-shipped
# behavior — Frigate `_person_occupancy` base + `_2` sibling PLUS a Protect
# stem-probed leg (recovered from the retired `_protect_person_legs`). This
# preserves the Protect coverage v5.58.0 delivered, so a kill-switch pull
# does NOT silently regress to pre-v5.58.0 Frigate-only wiring. The Dahua
# `_smart_motion_human` base is also recognized so an operator whose
# configured base is native-AI keeps person detection on OFF.
PERIMETER_MULTI_ENGINE_LEGS_ENABLED: Final = True
PERIMETER_PROTECT_PERSON_LEGS_ENABLED: Final = PERIMETER_MULTI_ENGINE_LEGS_ENABLED  # DEPRECATED alias — remove one release post-cycle-3

# 2026-08-06 protect-person-legs fix-up (A-L2 + operator ruling): UniFi Protect
# exposes the raw camera as `camera.<slug>` while the resolution-channel
# entities (which the operator commonly configures for Frigate ingest) carry a
# suffix. Strip these when deriving the Protect person-leg slug from the
# configured camera entity id so `camera.rear_ptz_high_resolution_channel`
# resolves to the Protect leg `binary_sensor.rear_ptz_person_detected`.
CAMERA_RESOLUTION_CHANNEL_SUFFIXES: Final = (
    "_high_resolution_channel",
    "_medium_resolution_channel",
    "_low_resolution_channel",
)

# Review A-M2 label filter. Only Frigate events whose `after.label` is in this
# set update the cached snapshot event_id. Prevents e.g. car detections from
# supplying the URL for a later person alert.
FRIGATE_SNAPSHOT_LABELS: Final = frozenset({"person"})
# Hotfix 2026-08-07: how long a cached Frigate event id stays valid for
# snapshot attachment after its last update. Rung-1: bounds a race-fix,
# not operator policy. Frigate retains event snapshots far longer; 120s
# covers dispatch latency + NM channel sends. 0 disables caching (always
# entity_picture fallback) — documented kill semantics.
FRIGATE_SNAPSHOT_ID_TTL_S: Final = 120

# ----------------------------------------------------------------------------
# SNAP-1 (2026-08-08): at-detection perimeter snapshots — local-file delivery.
# Numbers Get Knobs — rung-1 module constants. Rationale per knob below.
# ----------------------------------------------------------------------------
# On-disk write target. MUST be under an HA `media_dirs` root so
# `hass.config.is_allowed_path()` admits it AND must NOT be under
# `hass.config.path("www")` (that path is anonymously web-served — the
# 682MB `/config/www/doorbell_alerts` pile purged 2026-08-07 is the
# privacy invariant we are asserting away from).
PERIMETER_SNAPSHOT_DIR: Final = "/media/ura/snapshots"
# Age-primary retention: 1 week. Rung-1 because changing this weakens
# a disk-hygiene bound; requires code review.
PERIMETER_SNAPSHOT_RETENTION_AGE_H: Final = 168
# Count backstop for pathological bursts. Rung-1 for the same reason
# as age. Prune-on-write + 6h periodic sweep enforces both bounds.
PERIMETER_SNAPSHOT_RETENTION_COUNT: Final = 5000
# Image-fidelity precedence for the tiered capture (highest → lowest).
# SEPARATE axis from the resolver's identity-preference order — this
# orders by which engine's snapshot best represents the DETECTION MOMENT,
# not which sensor is authoritative for identity.
#   - frigate_event: Frigate's best-scoring frame of the event (best)
#   - protect_thumb: UniFi Protect smart-detect event thumbnail
#   - live_grab:     camera.snapshot at rising edge (native fallback)
PERIMETER_SNAPSHOT_ENGINE_PRECEDENCE: Final = (
    "frigate_event", "protect_thumb", "live_grab",
)
# Kill switch: True → revert to legacy `media_url`/`attachment=<url>`
# delivery shape byte-for-byte (pre-SNAP-1 behavior). Auto-engages
# when the setup-time allowed-path assertion or the www privacy
# invariant fails.
PERIMETER_SNAPSHOT_KILL_LEGACY_URL: Final = False
# Periodic prune sweep interval (seconds). Safety net for low-traffic
# days where no capture would trigger prune-on-write.
PERIMETER_SNAPSHOT_SWEEP_INTERVAL_S: Final = 6 * 3600
# SNAP-1 fix-up (F5): whole-capture budget. Bounds the time spent trying
# to capture BEFORE dispatch proceeds — a stalled camera or wedged
# Frigate cannot delay the security page more than this. 0 = no budget
# (unsafe; documented kill semantics for debugging only).
PERIMETER_SNAPSHOT_CAPTURE_BUDGET_S: Final = 3
# Defence-in-depth timeout on the Frigate proxy HTTP GET (aiohttp
# default is 300s). Kept < capture budget so a per-URL stall does not
# eat the whole budget on a first candidate.
PERIMETER_SNAPSHOT_HTTP_TIMEOUT_S: Final = 2
# SNAP-1 fix-up (F1 at-detection edge capture): TTLs for the edge
# capture buffer. EDGE_DEDUP_S — a second engine leg firing within
# this window does NOT start a second capture (one-file-per-collapsed
# -camera-key invariant). EDGE_TTL_S — orphan captures older than this
# are dropped from the buffer (their files remain on disk and are
# reaped by the periodic prune sweep). EDGE_CAPTURES_MAX — hard bound
# on the buffer size (LRU eviction) so an unbounded burst cannot leak
# task references. Rung-1: bounds a resource, not operator policy.
PERIMETER_SNAPSHOT_EDGE_DEDUP_S: Final = 5
PERIMETER_SNAPSHOT_EDGE_TTL_S: Final = 60
PERIMETER_SNAPSHOT_EDGE_CAPTURES_MAX: Final = 64
# SNAP-1 fix-up (F9b): on-write prune debounce. Prune is O(N) with
# stat() per file; running it after every capture is wasteful. Skip
# if the last prune ran within this many seconds — the 6h sweep is
# the backstop.
PERIMETER_SNAPSHOT_PRUNE_DEBOUNCE_S: Final = 60

# ----------------------------------------------------------------------------
# Exterior cycle 2 (2026-08-06): deep-night vehicle policy + fused sourcing
# + animal ingress. Rung-1 module constants (Numbers Get Knobs). Hour values
# are house-local; window wraps at midnight when start >= end.
# ----------------------------------------------------------------------------
EXTERIOR_VEHICLE_NIGHT_START: Final = 22   # inclusive (10pm)
EXTERIOR_VEHICLE_NIGHT_END: Final = 6      # exclusive (6am)
EXTERIOR_VEHICLE_ALERT_STATES: Final = frozenset({"away", "sleep", "vacation"})
EXTERIOR_VEHICLE_ALERT_COOLDOWN_SECONDS: Final = 300
# Fix-up (2026-08-06, item 14): the ratified adjacency graph uses `armcrest`
# as the linker/camera key, but the live sensor entities are prefixed
# `armcrestpooloverhead_*` (operator-cited; verify against ~/ha-config
# entity_registry). Alias is applied AFTER suffix stripping in
# _camera_key_for_sensor so both source entities collapse to the graph key.
# Extendable — key = base slug after suffix strip; value = adjacency-graph key.
EXTERIOR_CAMERA_KEY_ALIASES: Final = {
    "armcrestpooloverhead": "armcrest",
    # F2 (cycle-3 fix-up): native Reolink PTZ slug ↔ Frigate object name.
    # Same polarity as armcrest entry: native-AI slug → canonical Frigate key.
    "ptzcamreolinktmixpstudybporch": "reolinkstudybporchptz",
}
EXTERIOR_VEHICLE_SENSOR_SUFFIXES: Final = (
    "_vehicle_detected",     # UniFi Protect smart-detect
    "_smart_motion_vehicle", # Amcrest / some Reolink
    "_vehicle",              # generic
)
EXTERIOR_ANIMAL_SENSOR_SUFFIXES: Final = (
    "_animal_detected",      # UniFi Protect smart-detect
    "_smart_motion_animal",  # Dahua / Amcrest native AI (F1 fix-up 2026-08-07)
    "_animal",
)

# Zone aggregation sensor keys
SENSOR_ZONE_IDENTIFIED_PERSONS: Final = "zone_identified_persons"
SENSOR_ZONE_GUEST_COUNT: Final = "zone_guest_count"

# ============================================================================
# v3.5.2 Transit Validation
# ============================================================================

TRANSIT_CHECKPOINT_STALE_SECONDS: Final = 90
TRANSIT_CHECKPOINT_WINDOW_SECONDS: Final = 120
# TRANSIT_PHONE_LEFT_BEHIND_HOURS (4.0) deleted by PHONE-LEFT-BEHIND-CAMERA-LEG-1:
# it had no reader and contradicted the sensor's own window.

# PHONE-LEFT-BEHIND-CAMERA-LEG-1 (display only, operator ruling A 2026-11-13).
# Rung 1: display windows, rarely tuned.
# NextRoom `camera_last_seen` shows the person's last sighting only while it is
# younger than this (names the old implicit 4 h default). <= 0 = never shown.
NEXT_ROOM_CAMERA_SIGHTING_MAX_AGE_S: Final = 14400

# ---------------------------------------------------------------------------
# PATH-ALPHA D9 (GAP-B, 2026-08-16): PersonPhoneLeftBehindSensor room-occupancy
# corroboration knob. See docs/planning/AUDIT_tracking_status_consumers.md.
#
# Rung 1 (module constant) — kill-switch semantics: set to False to disable
# the corroboration path entirely (returns pre-D9 behavior for the sensor).
# Governs a false-positive guard for camera-less rooms: when BLE places a
# person in a room whose room coordinator reports STATE_OCCUPIED, the sensor
# refuses to fire (person is corroborated present by room-level occupancy
# evidence — mmWave/PIR/etc — even without a camera face sighting).
#
# Conservative direction: this path can ONLY make phone-left-behind fire
# LESS. It never fires it more. Fail-OPEN when the room coordinator is
# unreachable (return pre-D9 answer). Accused-witness note: this uses the
# room coordinator's own STATE_OCCUPIED, which may include mmWave sensors
# that are themselves suspect for a given room (fan-latch cross-talk).
# Reusing the existing suspect/duty-flag machinery is a follow-on if room
# coordinators expose it directly; today D9 accepts the current
# STATE_OCCUPIED as authoritative — the corroboration window is inherited
# from the room coordinator's own occupancy timeout (typically 1–5 min).
PHONE_LEFT_BEHIND_ROOM_CORROBORATION_ENABLED: Final = True

# ---------------------------------------------------------------------------
# TRANSIT-1 (2026-08-07): Protect-sourced checkpoint inventory.
#
# `CONF_TRANSIT_CHECKPOINT_AREAS` — the set of HA area_id strings that qualify
# as traversal transition zones. These are NOT URA rooms (no coordinator, no
# D3 sensor); attribution is by AREA. Default = the 5 live checkpoints
# (master_hallway, entry_way, garage_hallway, upstairs_hallway, stairs) per
# PLANNING_transit_protect_sourced_checkpoints.md §3.2. Rung 2
# (config/options-flow) knob — operator may add/rename a hallway.
#
# `CONF_TRANSIT_PROTECT_SOURCED_ENABLED` — kill switch. Rung 1 (module
# constant); flipping to False reverts TransitValidator +
# EgressDirectionTracker to the legacy hand-list-only subscription set
# byte-identically. Ship default True (drift-proofing on).
# ---------------------------------------------------------------------------

CONF_TRANSIT_CHECKPOINT_AREAS: Final = "transit_checkpoint_areas"
DEFAULT_TRANSIT_CHECKPOINT_AREAS: Final = (
    "master_hallway",
    "entry_way",
    "garage_hallway",
    "upstairs_hallway",
    "stairs",
)

CONF_TRANSIT_PROTECT_SOURCED_ENABLED: Final = "transit_protect_sourced_enabled"
TRANSIT_PROTECT_SOURCED_ENABLED_DEFAULT: Final = True

# TRANSIT-1 fix-up (F2 double-fire dedup): when both Protect and Frigate
# legs subscribe for the same physical camera, a single crossing emits
# ≥2 sightings. We collapse to ONE logical sighting per physical camera
# within this window (chosen to be shorter than any legitimate two-crossings
# interval but longer than any observed cross-integration jitter — 5s
# matches EgressDirectionTracker's stem dedup window).
TRANSIT_DOUBLE_FIRE_DEDUP_SECONDS: Final = 5.0

# TRANSIT-1 fix-up (F6): dispatcher signal that TransitValidator +
# EgressDirectionTracker listen for so an options-change on the
# transit knobs (kill switch, checkpoint areas) can trigger a local
# re-init instead of a parent-entry reload (RELOAD-WATCHDOG-HAZARD).
SIGNAL_URA_TRANSIT_CONFIG_CHANGED: Final = "ura_transit_config_changed"

# v3.5.2 Egress Direction Tracking
EGRESS_ENTRY_WINDOW_SECONDS: Final = 45
EGRESS_EXIT_WINDOW_SECONDS: Final = 30
EGRESS_AMBIGUOUS_COOLDOWN_SECONDS: Final = 60

# PLANNING_census_inputs_first D1 (2026-10-05): door-event quality
# ---------------------------------------------------------------------
# DOOR_STEM_DEDUP_S — door-group dedup window at the head of
# `_resolve_direction`. Replaces the historical inline literal 5.0.
# Rung = module constant per `Numbers-Get-Knobs` (ledger-shape change
# requires review). Default 30 s per P-D1 probe (−49% `garage_a` dupes).
DOOR_STEM_DEDUP_S: Final = 30

# CONF_DOOR_GROUPS maps egress-camera stem → door-group string.
# Unset → each camera is its own group (today's behaviour byte-identical).
CONF_DOOR_GROUPS: Final = "door_groups"
# CONF_DOOR_INTERIOR_NEIGHBOURS maps door-group → list of interior-camera
# entity_ids. Unset OR door_group not in map → fall back to today's full
# interior-list behaviour (R3.1 CRITICAL-1 fix).
CONF_DOOR_INTERIOR_NEIGHBOURS: Final = "door_interior_neighbours"
# CONF_MAIN_ENTRY_DOOR — options derived from `CONF_DOOR_GROUPS` keys.
# Shipped as a config field; consumed by the estimator cycle (deferred
# per R3.7). Present here so the operator can set it once.
CONF_MAIN_ENTRY_DOOR: Final = "main_entry_door"

# EXTERIOR-GUEST-FACE-FASTFOLLOW-1 D1 (2026-08-18)
# Correctness bounds; module rung per §7 (numbers get knobs).
# FACE_MATCH_WINDOW_S: max age of a recognized face vs the egress crossing
#   timestamp before the helper attaches identity. A wrong value silently
#   attaches stale identities (I3 violation) or drops fresh ones.
# EGRESS_FACE_UNION_TTL_S: how long a registered egress-face name stays in
#   the census union set. Bounds the incremental identification window;
#   too high inflates identified_count past reality.
FACE_MATCH_WINDOW_S: Final = 60
EGRESS_FACE_UNION_TTL_S: Final = 300

# EGRESS-IDENTITY-JOIN-GAP-1 (2026-08-28): direction-keyed signed-lag
# windows for `transit_validator._resolve_egress_face_identity`.
# Sign convention: delta = (T_face - T_crossing). Probe medians:
#   exit  ~ -53s (face leads); entry ~ +14s (face trails).
FACE_MATCH_EXIT_WINDOW_BEFORE_S: Final = 180
FACE_MATCH_EXIT_WINDOW_AFTER_S: Final = 30
FACE_MATCH_ENTRY_WINDOW_BEFORE_S: Final = 60
FACE_MATCH_ENTRY_WINDOW_AFTER_S: Final = 300
# Observability split only; does NOT gate the abstain decision.
FACE_MATCH_ABSTAIN_MARGIN_S: Final = 15
# Per-leg admission floor (byte-equal to CONFIDENCE_MEDIUM is incidental).
FACE_MATCH_MIN_CONFIDENCE: Final = 0.60
# Bounded confidence for same-camera / cross-engine agreement;
# strictly > CONFIDENCE_MEDIUM (0.6) and < CONFIDENCE_HIGH (0.9).
FACE_MATCH_CORRELATED_BOOST: Final = 0.75
# C-LOW-2 (2026-08-28): pin the boost-ordering invariant at import time
# so an ambiguity-hiding number change fails immediately, not silently.
assert CONFIDENCE_MEDIUM < FACE_MATCH_CORRELATED_BOOST < CONFIDENCE_HIGH, (
    "FACE_MATCH_CORRELATED_BOOST must sit strictly between "
    "CONFIDENCE_MEDIUM and CONFIDENCE_HIGH"
)

# FACE-ARRIVAL-REBUILD-1 D1/D2/D4 (person sightings, plan rev 11 §6). All
# rung 1 (protocol windows / semantics; change by review). The boot drop of
# sightings REUSES PERIMETER_EGRESS_ARRIVAL_BOOT_EXCLUDE_S (one check,
# `ts < presence setup + that`, sources a/b/c).
# Kill switch of the whole sighting producer. False = INV-NOOP: no listener,
# no census bridge callback, no ring, no SIGNAL_PERSON_SIGHTING.
FACE_SIGHTING_ENABLED: Final = True
# Fixed (non-sliding) dedup window per (slug, physical_camera), seconds.
# 0 = no debounce.
FACE_SIGHTING_DEBOUNCE_S: Final = 60
# Retry period of pick resolution while any pick is unresolved (add-only),
# seconds. 0 = only the events (registry change / HA started / pick change).
FACE_SIGHTING_PICK_RERESOLVE_S: Final = 300
# Bound on the census post-sentinel named-face ring (trip-wire denominator);
# about 2 days at the measured rate.
FACE_SIGHTING_BRIDGE_RING_MAX: Final = 2000
# Interior class (i) "face before phone" arrivals (D2). False until D0-P3
# passes; D0 2026-11-12: (i)/((i)+(ii)) = 0.02 < 0.5 -> stays False
# (sightings only). False = no camera_face arrival at all.
FACE_ARRIVAL_INTERIOR_ENABLED: Final = False
# A home edge this long before the face, or any time after it, means the
# phone already arrived (D2 rule 5). D0-P3: p90 of the home-edge-to-face lag
# capped at 300. 0 = only edges after the face count.
FACE_ARRIVAL_PRIOR_HOME_GAP_S: Final = 300
# One camera_face arrival per person per episode (fixed window), seconds.
FACE_ARRIVAL_DEBOUNCE_S: Final = 600
# D4 `face_sighting_zero` (HIGH): mapped resident faces on picked cameras
# >= MIN_FACES in the trailing window with zero interior sightings pages
# once (RAM latch, re-armed when sightings resume). WINDOW_H 0 = off.
FACE_SIGHTING_ZERO_WINDOW_H: Final = 24
FACE_SIGHTING_ZERO_MIN_FACES: Final = 10
# D4 `face_arrival_zero` (LOW): sightings > 0 but no derived arrival for this
# many days. Armed only while FACE_ARRIVAL_INTERIOR_ENABLED. 0 = off.
FACE_ARRIVAL_ZERO_DAYS: Final = 14

# FACE-ARRIVAL-REBUILD-1 D7 / INTERIOR-PATH-MAP-1 (plan rev 11 §9 D7):
# interior camera path map. File primary (rung 2, operator data), this const
# fallback (rung 1). Phase 1 has NO runtime reader; the map is loaded,
# validated and exposed (provenance attrs) only. Whole-file rejection, never
# partial.
DEFAULT_INTERIOR_PATH_FILE: Final = "universal_room_automation/interior_paths.json"
# Horizon of path-node events before the egress edge (also validator rule 8's
# upper bound on lag_p90_s), seconds.
EGRESS_PATH_BUFFER_S: Final = 180
# Window for a map edge with no measured lag_p90_s, seconds.
EGRESS_PATH_HOP_DEFAULT_WINDOW_S: Final = 30
# Debounce of the entity-registry re-validation while the file is NOT the
# installed source, seconds. 0 = re-validate on every registry event.
INTERIOR_PATH_MAP_REVALIDATE_DEBOUNCE_S: Final = 30
# Door groups that are detached buildings (open only to themselves): a map
# may give them no inward edge into a house camera (validator rule 10).
# Until EGRESS-CONFIG-PATIO-STUDYB-1 provides a config attribute.
INTERIOR_PATH_DETACHED_DOORS: Final = frozenset({"garage_b"})
# No built-in map (portability: a code default must name no house entity id;
# test_ec_role_defaults_rev5 lint). None = with no valid file there is no map
# (`path_map_source: none`). This house's map (operator fixture
# FIXTURE_camera_paths_interior.md, answers 2026-11-12, lag_p90_s from D0-P4)
# is the committed example docs/examples/interior_paths.example.json, which
# the operator installs as /config/universal_room_automation/interior_paths.json.
INTERIOR_PATH_MAP_FALLBACK: Final[dict | None] = None
# hass.data[DOMAIN] key of the door direction tracker (EgressDirectionTracker),
# for readers outside transit_validator / __init__ (the path-map reload button).
DIRECTION_TRACKER_DATA_KEY: Final = "egress_tracker"

# VISION-INTERIOR-SIGHTINGS-1 ship 1 (plan
# docs/planning/PLANNING_vision_interior_sightings.md §12): interior room
# records (D1, F4 unnamed, display only) and the no-model path time-lapse (D5).
# All rung 1 (reviewed code change). Nothing here is read on an inference,
# house-state, security, access or comfort path.
# D1 kill switch. False = no records, no path records, no on-edge listener.
INTERIOR_ROOM_RECORDS_ENABLED: Final = True
# Record build cadence (the producer's own interval timer), seconds.
INTERIOR_ROOM_RECORD_INTERVAL_S: Final = 10
# A named interior face sighting counts toward a room's `named` while younger
# than this, seconds.
INTERIOR_ROOM_FACE_FRESH_S: Final = 300
# Privacy scope (INV-IV-SCOPE): a camera group whose URA room has one of these
# room types gets no record (and, in later ships, no frame). Review to change.
INTERIOR_VISION_EXCLUDED_ROOM_TYPES: Final = frozenset({ROOM_TYPE_BEDROOM, ROOM_TYPE_BATHROOM})
# Bound on the D1 on-edge ring (person-sensor off -> on stamps, read by D5).
# Not named in the plan; sized for ~12 interior person sensors x the longest
# path window. Builder addition, reported.
INTERIOR_ONEDGE_RING_MAX: Final = 512
# D5 (no-model leg): chain depth followed from the door (1 = first hop only).
INTERIOR_TIMELAPSE_MAX_HOPS: Final = 4
# A path record closes at the latest reached window close plus this, seconds.
INTERIOR_TIMELAPSE_CLOSE_PAD_S: Final = 15
# Closed path records kept in RAM (`get_last_path_records`).
INTERIOR_TIMELAPSE_RING: Final = 20
# A hop room's record carries `entered_via` (door, crossing ts) this long
# after the hop's first on-edge, seconds (display).
INTERIOR_TIMELAPSE_SEED_TTL_S: Final = 600
# D7 trip-wires. `interior_room_records_zero` (HIGH): interior bodies_nvr > 0
# on >= MIN_TICKS record ticks in the window and no record written.
# `interior_path_zero` (LOW): >= MIN_ENTRIES entries on mapped doors in the
# window and no path record. 0 = off. The window is not named in the plan
# (it says "24 h"); builder addition, reported.
INTERIOR_ZERO_MIN_TICKS: Final = 20
INTERIOR_TIMELAPSE_ZERO_MIN_ENTRIES: Final = 3
INTERIOR_ZERO_WINDOW_H: Final = 24
# Master switch of interior vision model calls (D2 / D3 / D5 vision leg;
# ship 1 makes no call). Options-flow default of `switch.ura_interior_vision`
# (rung 2 + 3); a stored switch state wins.
CONF_INTERIOR_VISION_ENABLED: Final = "interior_vision_enabled"
DEFAULT_INTERIOR_VISION_ENABLED: Final = True
# hass.data[DOMAIN] key the switch writes (True = on). Missing = default.
INTERIOR_VISION_SWITCH_HASS_KEY: Final = "interior_vision_switch_on"

# VISION-INTERIOR-SIGHTINGS-1 ship 2 (plan §9.D3, §8, §12): describe on
# demand. Every model call counts against the switch above, the daily call
# cap and the daily estimated cost cap (INV-IV-OFF). Rung 3 caps live on the
# CM entry (Numbers publish the live value to hass.data, read at call time).
CONF_INTERIOR_VISION_DAILY_CALLS: Final = "interior_vision_daily_calls"
INTERIOR_VISION_CAP_HASS_KEY: Final = "interior_vision_daily_calls"
# Rung 3 default (plan §12: 60, D0 resizes). 0 = no calls.
INTERIOR_VISION_DAILY_CALLS: Final = 60
INTERIOR_VISION_DAILY_CALLS_MAX: Final = 500
CONF_INTERIOR_VISION_DAILY_COST_USD: Final = "interior_vision_daily_cost_usd"
INTERIOR_VISION_COST_HASS_KEY: Final = "interior_vision_daily_cost_usd"
# Rung 3 default (plan §12). 0 = no calls.
INTERIOR_VISION_DAILY_COST_USD: Final = 0.50
INTERIOR_VISION_DAILY_COST_USD_MAX: Final = 20.0
# Rung 1: estimated USD per call (llmvision returns no usage; D0(c) sets it).
INTERIOR_VISION_EST_COST_PER_CALL: Final = 0.0003
# Rung 1 (plan §12, closure N9): daily calls (and the same cost share) kept
# for describe; sampling (ship 3) skips `reserved_for_describe` once
# calls_today >= cap - reserved. 0 = no reserve.
INTERIOR_DESCRIBE_RESERVED_CALLS: Final = 10
# Rung 1 (closure L-4): per-requester NM describe cooldown, seconds. 0 = none
# (the call caps still bound it).
INTERIOR_DESCRIBE_NM_COOLDOWN_S: Final = 60
# Rung 1: the affect field (mood, energy per person; observational, no
# consumer). False = not requested and not stored.
INTERIOR_DESCRIBE_AFFECT_ENABLED: Final = True
# Rung 1, builder addition (plan names none): llmvision call timeout. D0(g)
# pilot latency p50 3.6 s, max 8.3 s over 17 calls; llmvision's own request
# timeout is 60 s.
INTERIOR_VISION_CALL_TIMEOUT_S: Final = 60
# Rung 1, builder addition: snapshot fetch timeout (camera.async_get_image).
INTERIOR_VISION_STILL_TIMEOUT_S: Final = 10
# Rung 1 (review A-L7): latency samples kept for the diagnostics p90.
INTERIOR_VISION_LATENCY_RING: Final = 50
# Rung 1 (reviews A-L2 / B-L2): restart-durable budget, the crossing-vision
# P3-D5 pattern. Today's call rows are counted at setup (one try bounded by
# the timeout, one retry after the delay); describe refuses until then.
INTERIOR_VISION_CAP_REHYDRATE_TIMEOUT_S: Final = 30
INTERIOR_VISION_CAP_REHYDRATE_RETRY_S: Final = 60
# Rung 1 (review A-L1): the shortest part of a resident's display name that
# the description scrub removes on its own (slug and full display name are
# always scrubbed). 2 = "Al" is scrubbed; raising it trades privacy for fewer
# false hits on common short words.
INTERIOR_DESCRIBE_SCRUB_MIN_NAME_LEN: Final = 2
# Episode type of the one memory row per description (no frame). On-demand,
# so legitimately rare: NOT writer-backed (a quiet week is normal); its
# zero-fire wire is `interior_vision_zero_calls`.
INTERIOR_DESCRIPTION_EPISODE_TYPE: Final = "interior_description"
# Q2 (plan §1a): who may ask. CM entry option of
# `select.ura_interior_describe_access` (rung 3). Affect reaches a reply only
# for `operator_affect` with the operator asking.
CONF_INTERIOR_DESCRIBE_ACCESS: Final = "interior_describe_access"
INTERIOR_DESCRIBE_ACCESS_OPERATOR: Final = "operator"
INTERIOR_DESCRIBE_ACCESS_OPERATOR_AFFECT: Final = "operator_affect"
INTERIOR_DESCRIBE_ACCESS_RESIDENTS: Final = "residents"
INTERIOR_DESCRIBE_ACCESS_ANY: Final = "any_resolved"
INTERIOR_DESCRIBE_ACCESS_OPTIONS: Final = (
    INTERIOR_DESCRIBE_ACCESS_OPERATOR,
    INTERIOR_DESCRIBE_ACCESS_OPERATOR_AFFECT,
    INTERIOR_DESCRIBE_ACCESS_RESIDENTS,
    INTERIOR_DESCRIBE_ACCESS_ANY,
)
DEFAULT_INTERIOR_DESCRIBE_ACCESS: Final = INTERIOR_DESCRIBE_ACCESS_OPERATOR
# hass.data[DOMAIN] key the Select publishes (read by NM at request time).
INTERIOR_DESCRIBE_ACCESS_HASS_KEY: Final = "interior_describe_access"
# D7 trip-wires (plan §9.D7), rung 1. `interior_vision_zero_calls` (HIGH):
# switch on, caps > 0, >= ZERO_MIN_TRIGGERS accepted requests in the window
# (INTERIOR_ZERO_WINDOW_H) and 0 model calls. 0 = off.
INTERIOR_VISION_ZERO_MIN_TRIGGERS: Final = 5
# `interior_vision_errors` (MEDIUM): error rate of the window's calls above
# this, once ERRORS_MIN_CALLS calls exist (builder addition: a rate needs a
# sample). > 1 = off.
INTERIOR_VISION_ERROR_RATE_MAX: Final = 0.25
INTERIOR_VISION_ERRORS_MIN_CALLS: Final = 4
# `interior_frames_left` (HIGH): a still URA staged for a call is still on
# disk after the call (INV-IV-NO-STORE). False = off. D0(f) (pilot, 17 calls,
# expose_images False): llmvision wrote 0 files under
# /media/llmvision/snapshots, so URA deletes only its own staged stills.
INTERIOR_FRAMES_LEFT_CHECK_ENABLED: Final = True
# URA's own staging folder for stills sent to llmvision (llmvision reads local
# paths; plan §8 privacy). Relative to the HA config dir. Each staged file is
# deleted in a `finally` after its call.
INTERIOR_STAGE_SUBDIR: Final = "universal_room_automation/interior_stage"
# Dewarp before the model call (card FOYER-FISHEYE-DEWARP-1; audit
# AUDIT_foyer_dewarp_feasibility_2026_11_16.md). Only a group whose camera's
# registry lens sensor (Protect `lens_type`, translation key below) reads the
# 360 value is dewarped; never decided from an entity name. False = raw still.
INTERIOR_DEWARP_ENABLED: Final = True
INTERIOR_DEWARP_LENS_TRANSLATION_KEY: Final = "lens_type"
INTERIOR_DEWARP_LENS_PLATFORM: Final = "unifiprotect"
INTERIOR_DEWARP_LENS_360_VALUE: Final = "360"
# v360 geometry (rung 1): input fisheye field of view and the flat output
# field of view (audit filter `ih_fov=180:iv_fov=180:...:h_fov=110:v_fov=110`).
INTERIOR_DEWARP_IN_FOV_DEG: Final = 180.0
INTERIOR_DEWARP_OUT_FOV_DEG: Final = 110.0
# Output size of each flat view, pixels (square). = CROSSING_VISION_TARGET_WIDTH,
# since llmvision downsizes to that width anyway.
INTERIOR_DEWARP_OUT_PX: Final = 768
INTERIOR_DEWARP_JPEG_QUALITY: Final = 90
# Flat views (yaw, pitch, roll degrees, ffmpeg v360 convention, order ypr), one
# image each, sent together in ONE call. Rung 1, per-camera override by the
# camera's registry device id in INTERIOR_DEWARP_VIEWS_BY_DEVICE. Defaults
# calibrated by the builder on a night still of the Foyer AI Theta (mount
# rotated about 40 degrees): A = entry door / window side, B = foyer floor
# toward the living room opening. A daytime person-present check is the
# operator's (README); a view change is a reviewed const edit.
INTERIOR_DEWARP_VIEWS: Final = ((-45.0, 20.0, 40.0), (-13.0, -15.0, -140.0))
INTERIOR_DEWARP_VIEWS_BY_DEVICE: Final[dict] = {}

# FACE-ARRIVAL-REBUILD-1 D3 (plan rev 11 §2 INV-ACCESS): the ONE set of
# camera-derived `SIGNAL_PERSON_ARRIVING` sources. Both access gates (the SC
# lock regime and the security expected-arrival gate) classify a source with
# `arrival_edges.arrival_source_needs_corroboration`: a source in this set, or
# any string in neither set (e.g. a future "camera_vision", ""), needs an
# independent non-face arrival edge (fail closed); a source in
# NON_CAMERA_ARRIVAL_SOURCES, or a MISSING source (None, develop behaviour:
# production always sends one), does not. Vocabulary, not a kill switch: a new
# camera-derived source is recognised only by adding it here. `camera_egress`
# has no producer in Phase 1; it is listed so the gates exist before one does.
CAMERA_DERIVED_ARRIVAL_SOURCES: Final = frozenset({"camera_face", "camera_egress"})
NON_CAMERA_ARRIVAL_SOURCES: Final = frozenset({"geofence", "ble"})

# FACE-ARRIVAL-REBUILD-1 (person sightings, plan §1.2a / §2A): the ONE
# provenance vocabulary of an egress identity attach. These name the string
# values the census and the transit validator already used as literals
# (pure rename; values unchanged, pinned by
# test_identity_provenance_consts.py). `vision` is reserved for the later
# vision provenance (plan §15) and has no producer.
IDENTITY_PROVENANCE_FACE: Final = "face"
IDENTITY_PROVENANCE_BLE: Final = "ble"
IDENTITY_PROVENANCE_BLE_FACE: Final = "ble+face"
IDENTITY_PROVENANCE_VISION: Final = "vision"
IDENTITY_PROVENANCE_VALUES: Final = frozenset({
    IDENTITY_PROVENANCE_FACE,
    IDENTITY_PROVENANCE_BLE,
    IDENTITY_PROVENANCE_BLE_FACE,
    IDENTITY_PROVENANCE_VISION,
})

# FACE-ARRIVAL-REBUILD-1 D8a (plan rev 11): persisted egress outcome log.
# One memory_episodes row (episode_type `egress_identity_outcome`) per
# egress identity resolution, every return path, vetoed slug included.
# Observational only: no decision reads the row. Rung 1 kill switch
# (False = no row). Flipping it False is a reviewed change that, in the
# SAME commit, adds `egress_identity_outcome` to
# MEMORY_WRITER_HEALTH_EXEMPT_TYPES with a reason (the weekly writer-health
# check would otherwise page on 0 rows); pinned by
# test_egress_outcome_log.py::test_registered_for_writer_health_unless_persist_off.
EGRESS_OUTCOME_LOG_PERSIST: Final = True
EGRESS_OUTCOME_EPISODE_TYPE: Final = "egress_identity_outcome"
# Bound on the teardown gather of in-flight outcome-log writes (seconds).
# Precedent: ExteriorTrackLinker teardown bound.
EGRESS_OUTCOME_LOG_TEARDOWN_TIMEOUT_S: Final = 5.0
# Auto-label windows the weekly labeller reports (seconds; offline only,
# scripts/probes/egress_outcome_label_weekly.py).
EGRESS_OUTCOME_LABEL_WINDOWS_S: Final = (120, 300, 600, 1800)

# VISION-CROSSING-SHADOW-1 (PLANNING_crossing_vision.md rev 2, Phase 1, D1-D3):
# shadow producer `crossing_vision.CrossingVisionShadow`. One llmvision
# `video_analyzer` call per entry/exit crossing on the matched Frigate event,
# one `memory_episodes` row (`crossing_vision_shadow`). Nothing decides on it
# (INV-SHADOW). Knob ladder: plan §6. The master switch is
# `switch.ura_crossing_vision_shadow` (rung 3, off at ship); the daily cap is
# a rung-3 Number (CM entry option `crossing_vision_daily_calls`).
CROSSING_VISION_EPISODE_TYPE: Final = "crossing_vision_shadow"
# hass.data[DOMAIN] keys: the producer, the switch flag (written by the
# switch, survives an integration reload) and the live daily cap (written by
# the Number).
CROSSING_VISION_HASS_KEY: Final = "crossing_vision"
CROSSING_VISION_SWITCH_HASS_KEY: Final = "crossing_vision_shadow_on"
CROSSING_VISION_CAP_HASS_KEY: Final = "crossing_vision_daily_calls"
CONF_CROSSING_VISION_DAILY_CALLS: Final = "crossing_vision_daily_calls"
# Rung 3 default (Number). §15.9.5: max measured day 30 + headroom; 0 = no
# calls. The counter resets at local midnight and is rehydrated at setup from
# today's call rows (P3-D5), so a restart no longer grants a fresh cap. The
# default is sized from the P3-D0 (a) volume probe: ceil(max simulated daily
# calls x 1.5) = ceil(62 x 1.5) = 93 (AUDIT_crossing_vision_p3_d0_2026_11_15.md),
# <= MAX. An operator-set Number value wins. Primary calls only: stability
# repeats have their own budget (DIRECTION_REPEAT_DAILY_MAX); a cap of 0 stops
# them too (INV-OFF), any other lowered cap does not.
CROSSING_VISION_DAILY_CALLS: Final = 93
CROSSING_VISION_DAILY_CALLS_MAX: Final = 200
# Rung 1: model change needs a dry call first (D5 moves it). Operator
# 2026-11-13: the producer uses its own llmvision entry "OpenAI Madrone
# Vision" (model gpt-6-luna; temperature 1.0 and top_p 1.0 live on that
# llmvision entry's data, llmvision __init__.py:101-102, not on the service
# call, so URA sends neither).
CROSSING_VISION_MODEL: Final = "gpt-6-luna"
# P2-D1 (rung 2, integration options, Perimeter Alerting -> Advanced): the
# llmvision config entry id sent as the `provider` service field. Used only
# when it is an llmvision entry on THIS install (portability: another house
# has other entry ids); empty, absent or not an llmvision entry = the
# perimeter's provider (CONF_PERIMETER_ENRICHMENT_PROVIDER_ID). An entry id,
# not a credential. Read fresh at every call (no reload).
CONF_CROSSING_VISION_PROVIDER_ID: Final = "crossing_vision_provider_id"
# Rung 1 install default (P2-D1, review A-HIGH-3): used only when the option
# above is empty AND an llmvision config entry with this id exists on THIS
# install (the Luna entry "OpenAI Madrone Vision"). Another house never has
# this id, so it falls through to its perimeter provider.
CROSSING_VISION_PROVIDER_ID: Final = "01M7B731T26P2HXVW77AQR62PP"
# Rung 1 (review A6): own max_tokens, so lowering the perimeter's
# CONF_PERIMETER_ENRICHMENT_MAX_TOKENS for alerts cannot truncate this JSON.
# 4000 (P3-D0, AUDIT_crossing_vision_p3_d0_2026_11_15.md): at 1500 llmvision
# returned EMPTY text on all 6 calls for the 18:43 / 18:59 large-group clips
# (recorded `refused`, no count); at 4000 they returned 5 and 8 people with the
# right direction. Likely cause of group undercounts / failed rows. Cost: more
# output tokens on large groups only; P3-D0 measured p50 ~25-30 s on 8 frames
# (the live path sends 4), inside CROSSING_VISION_TIMEOUT_S 90.
CROSSING_VISION_MAX_TOKENS: Final = 4000
# Rung 1: first (pre-roll) frame + 3. Keep >= 3: D0b found the first
# frame empty in 53 % of responses.
CROSSING_VISION_MAX_FRAMES: Final = 4
# Rung 1: D0-V measured at 768 px.
CROSSING_VISION_TARGET_WIDTH: Final = 768
# Rung 1 (rev 2 F6): above llmvision's own request_timeout (default 60 s) plus
# clip fetch + ffmpeg, because wait_for cancels llmvision's handler in place.
# D0b measured p99 17.8 s, max 19.4 s: 90 kept.
# Review B1 (known upstream leak, llmvision 1.7.1 media_handlers.py:662-845):
# a cancel (this timeout, or the unload gather cancel) during clip fetch or
# ffmpeg leaves one temp .mp4 (NamedTemporaryFile(delete=False), removed only
# on the normal path, not in a finally) and the ffmpeg subprocess running
# until its pipe closes. Rare at ~14 calls/day under 20 s. Upstream fix
# (try/finally + process.kill()) is carded, not a URA change.
CROSSING_VISION_TIMEOUT_S: Final = 90
# Rung 1: Frigate event start must lie in [E - this, E + this]. D0c:
# coverage 74 % at +-10 s, 88 % at +-60 s (scorer note; window unchanged).
CROSSING_VISION_EVENT_MATCH_S: Final = 10
# Rung 1: call when the matched event ends, or this long after the bus
# event, whichever first (longest measured event 134 s).
CROSSING_VISION_EVENT_END_WAIT_S: Final = 120
# Rung 1: a crossing within this of another request's E on the same door
# group shares that request (no second call; own `clustered` row).
CROSSING_VISION_CLUSTER_S: Final = 60
# Rung 1: requests waiting or calling at once (measured max 2, §15.9.4).
CROSSING_VISION_MAX_CONCURRENT: Final = 2
# Rung 1: Frigate person events kept per door-group camera.
CROSSING_VISION_EVENT_RING: Final = 20
# Rung 1: llmvision `expose_images` (frames kept under
# /media/llmvision/snapshots, llmvision's retention). False = none kept.
CROSSING_VISION_KEEP_FRAMES: Final = True
# Rung 1 trip-wires (D3). Zero-ok: >= this many entry/exit crossings seen in
# the window with the switch on and 0 `ok` rows pages HIGH.
CROSSING_VISION_ZERO_MIN_CROSSINGS: Final = 5
# Error trip-wire: (error + timeout + unparseable + refused) / calls above
# this, with at least ERROR_MIN_CALLS calls in the window, pages MEDIUM.
# A value > 1 turns it off.
CROSSING_VISION_ERROR_RATE_MAX: Final = 0.25
CROSSING_VISION_ERROR_MIN_CALLS: Final = 8
CROSSING_VISION_TRIPWIRE_WINDOW_S: Final = 86400
CROSSING_VISION_TRIPWIRE_EVAL_S: Final = 3600
# Rung 1: cap on the stored `desc`.
CROSSING_VISION_DESC_MAX_CHARS: Final = 200
# Rung 1: bound on gathering in-flight tasks at unload.
CROSSING_VISION_TEARDOWN_GATHER_S: Final = 5
# Rung 1 (P3-D1): cap on llmvision's error text stored on `error` rows only
# (the adapter already truncates to 200; this is the row-size bound).
CROSSING_VISION_ERROR_TEXT_MAX_CHARS: Final = 200
# Rung 1 (P3-D5): restart-durable cap counter. At setup the counter sits at
# the cap (no calls) until a background read of today's call rows
# (memory_episodes by ended_at = call time) returns; that read is bounded by
# TIMEOUT_S and retried once after RETRY_S. Both failing = the counter stays
# at the cap until the next local midnight (counted, paged LOW).
CROSSING_VISION_CAP_REHYDRATE_TIMEOUT_S: Final = 30
CROSSING_VISION_CAP_REHYDRATE_RETRY_S: Final = 60
# Rung 1 (P3-D2): frame source of a crossing call. "recording_window" = the
# camera's recording [E - BEFORE, E + AFTER] through HA's Frigate recording
# proxy, fired at max(bus arrival, E + AFTER + RECORDING_LAG_S) without
# waiting for the Frigate event end (P3-D0c passed 2026-11-15: the window
# route is the default). "event_clip" = the matched event's clip after its
# end (the pre-Phase-3 route) for events no longer than LONG_EVENT_S; a
# longer event uses the window whenever it is available. Any other value
# reads as "recording_window".
CROSSING_VISION_FRAME_ROUTE: Final = "recording_window"
# Rung 1 (P3-D2): the recording window around the crossing time E. P3-D0 R3:
# a 10 s lead was empty frames; 5 + 15 bounds every clip to 20 s.
CROSSING_VISION_FRAME_WINDOW_BEFORE_S: Final = 5
CROSSING_VISION_FRAME_WINDOW_AFTER_S: Final = 15
# Rung 1 (P3-D2): wait after the window end so the recording is complete
# (P3-D0 (c): complete from 5 s). A window end not reachable inside
# EVENT_END_WAIT_S of the bus arrival falls back to the event clip.
CROSSING_VISION_RECORDING_LAG_S: Final = 10
# Rung 1 (P3-D2): an event longer than this never uses its event clip while
# the window route is available (the 289 MB / 86.6 s case); a long event that
# had to use the clip is recorded `frame_route = event_clip_long`.
CROSSING_VISION_LONG_EVENT_S: Final = 60
# Rung 1 (P3-D2): frames on every crossing call (run 2: no change on 1-2
# person clips, median 12.7 s). 4 = the pre-Phase-3 count. Interior callers
# keep their own frame count.
CROSSING_VISION_CROSSING_FRAMES: Final = 8
# Rung 1 (P3-D3): watch ambiguous crossings too (count + recorded direction,
# behind INV-DIR-GATE). False = the pre-Phase-3 skip.
CROSSING_VISION_WATCH_AMBIGUOUS: Final = True
# Rung 1 (review M1): daily-cap calls reserved for entry/exit crossings. An
# ambiguous crossing is admitted only while calls + waiting < cap - this AND
# pending primaries < MAX_CONCURRENT - 1 (one in-flight slot always free for
# a resolved crossing); otherwise it records `skipped_reserved`. 30: 11-16
# had 19 resolved crossings (54 total, 35 ambiguous; AUDIT_arc_day_validation
# _2026_11_17), x1.5 headroom (the CAP_HEADROOM rule) = 29 -> 30; ambiguous
# crossings may still use 63 of the 93. 0 = no cap reserve (the slot rule
# still applies).
CROSSING_VISION_AMBIGUOUS_CAP_RESERVE: Final = 30
# Rung 1 (P3-D3 step 8): sampled repeat call on a primary `ok` outcome (the
# stability measure). Selection = sha1(crossing key) % 1000 < RATE x 1000.
# Own daily budget (never the primary cap); a repeat starts only with no
# primary waiting or calling and waits <= WAIT_S for that. 0 rate or 0 max =
# off. Review D LOW-1: the primary cap does NOT bound repeats; lowering it
# (even below today's calls) leaves up to DAILY_MAX repeats possible; only a
# cap of 0 (INV-OFF) or this max / rate at 0 stops them.
CROSSING_VISION_DIRECTION_REPEAT_RATE: Final = 0.2
CROSSING_VISION_DIRECTION_REPEAT_DAILY_MAX: Final = 15
CROSSING_VISION_DIRECTION_REPEAT_WAIT_S: Final = 120
# Rung 1 (P3-D3 step 9): `crossing_vision_direction_zero` pages MEDIUM when
# >= this many primary `ok` rows in the trip-wire window carry no in/out
# vision direction. 0 = off.
CROSSING_VISION_DIRECTION_ZERO_MIN_OK: Final = 10
# Rung 1 (P3-D3 step 9): `crossing_vision_ambiguous_zero` pages MEDIUM when
# >= this many ambiguous bus events in the window produced no row with
# direction = ambiguous. 0 = off.
CROSSING_VISION_AMBIGUOUS_ZERO_MIN: Final = 5
# Rung 1 (P3-D3 step 10): stamped on every crossing_vision_shadow row.
# Rows without the key are pre-Phase-3; 3 = P3-D2 + P3-D3 (shipped
# together). Bump on every Phase 3 ship that changes what a row means.
CROSSING_VISION_PIPELINE_VERSION: Final = 3

# ---------------------------------------------------------------------------
# Crossing ledger (PLANNING_crossing_vision.md P2-D2 / P2-D3; RAM, boot =
# unknown). All rung 1 (reviewed change): the anchor and reconcile rules are
# the INV-P2-DISCHARGE contract.
# ---------------------------------------------------------------------------
CROSSING_VISION_LEDGER_EPISODE_TYPE: Final = "crossing_vision_ledger"
# CENSUS-AWARENESS-SERIES-1 D1: the house comparison series episode type.
CENSUS_AWARENESS_SERIES_EPISODE_TYPE: Final = "census_awareness_series"
# hass.data[DOMAIN] flag the census writes each update: True while the series
# can write (enhanced census on and the series enabled). Writer-health checks
# the type only while it reads True (review B-L2).
CENSUS_AWARENESS_SERIES_ACTIVE_HASS_KEY: Final = "census_awareness_series_active"
# Bound on rows queued behind an in-flight write (first / state_transition
# rows are kept; change / heartbeat rows replace the newest queued one).
CENSUS_AWARENESS_SERIES_PENDING_MAX: Final = 4
# Anchor window: camera bodies 0, fleet lit, no held Tier-1 input, no
# Tier-1 rising edge, no entry term, continuously this long -> L = R. 0 =
# anchor on the first passing sample. 900 = 15 min (operator 2026-11-14,
# card VISION-CROSSING-ANALYSIS-1; basis
# docs/planning/AUDIT_ledger_checkpoint_window_sweep_2026_11_14.md: 15
# checkpoints / 7 d, 4 empty episodes / wk, 0 unexplained resurfacings at
# R = 60 min once arrival precursors are excluded).
CROSSING_VISION_LEDGER_EMPTY_RESET_S: Final = 900
# Held-input conjunct of the anchor predicate (P2-D2 step 2, review D-M1):
# a Tier-1 input reading on, or dead (unavailable / unknown / missing, or
# its camera stream dead) with a last known-good on or no known-good reading
# since setup, blocks the anchor. False = the edge-only predicate (kill
# switch; a still guest on a radar is then anchored away).
CROSSING_VISION_LEDGER_ANCHOR_NEEDS_NO_HOLD: Final = True
# P3-D8 (operator yes 2026-11-15, "Door vision stuck sensor - yes"): a LIVE
# Tier-1 input reading `on` with no camera-stream view does NOT hold the
# anchor while its room's SensorExclusionSet excludes it under one of these
# stuck clients (P22 continuous-on, chatter promoted in act mode, duty-cycle
# promoted). Never the camera-stream client (a dead input still holds) and
# never a label-only stuck kind (a sleeper's duty cycle, shadow chatter).
CROSSING_VISION_ANCHOR_STUCK_CLIENTS: Final = frozenset(
    {"p22_continuous", "chatter", "stuck_dutycycle"}
)
# Review D-M1 (orchestrator conservative default 2026-11-15; operator may
# override): in these house states a `p22_continuous` exclusion does NOT
# release the anchor (P22 has no house-state gate; a still sleeper on a
# radar reaches it at 4 h). Empty = P22 releases in every state.
# BED-SENSOR-P22-STILL-HOLDER-1 (2026-12-19): also read by the room-fusion
# bed exemption (`coordinator._p22_stuck_sensor_set`): a bed-class input is
# not P22-excluded while the house is in one of these states (or within
# `_stuck_sensor_hours` of the last tick that saw one), up to
# STUCK_P22_BED_MAX_HOURS. An unreadable house state is NOT a hold state
# there (trust path), unlike the anchor above. Editing this set moves both.
CROSSING_VISION_ANCHOR_P22_HOLD_STATES: Final = frozenset(
    {"sleep", "waking", "home_night"}
)
# Kill switch: False = a stuck-excluded live `on` input still holds (the
# pre-P3-D8 rule).
CROSSING_VISION_LEDGER_ANCHOR_IGNORES_STUCK: Final = True
# Anchor sample cadence (tracked interval). A stored body value older than
# 2 x max(this, 1) fails the sample. 0 = a 1 s interval (not "never").
CROSSING_VISION_LEDGER_EVAL_S: Final = 60
# Departure reconcile: a resident departure edge at t_e is judged at
# t_e + LAG + CROSSING_VISION_TIMEOUT_S + CROSSING_VISION_EVENT_END_WAIT_S;
# an exit term with E in [t_e - LEAD, t_e + LAG] cancels it, else L - 1.
# LEAD 0 and LAG 0 = reconcile off.
CROSSING_VISION_LEDGER_RECONCILE_LEAD_S: Final = 900
CROSSING_VISION_LEDGER_RECONCILE_LAG_S: Final = 60
# Term count when vision has no `ok` count: "camera" (camera_peak_count,
# else 1) or "skip" (vision-only terms).
CROSSING_VISION_LEDGER_FALLBACK: Final = "camera"
# Trip-wires: stuck (HIGH; guest_vis >= 1 with every sample zero bodies and
# no rising edge for this long) and anchor-zero (LOW; no anchor for this
# long). 0 = off.
CROSSING_VISION_LEDGER_STUCK_S: Final = 7200
CROSSING_VISION_LEDGER_ANCHOR_ZERO_S: Final = 172800

# EGRESS_IDENTITY_ENABLED: options-flow kill switch for the D1 egress-face
# identity fuse (2026-08-18). DEFAULT False — feature ships dormant per
# operator (mirrors D2 PROTECT_CORROBORATION_ENABLED). Kill-switch semantics:
# when False, `_resolve_egress_face_identity` returns None immediately AND
# `register_egress_face` is a no-op AND `_get_egress_face_ids_fresh` returns
# an empty set. Net effect: `person_id` on `ura_person_egress_event` stays
# None; both census fuse sites are byte-identical to pre-cycle behaviour.
CONF_EGRESS_IDENTITY_ENABLED: Final = "egress_identity_enabled"
# CENSUS-TOGGLES-TO-DEVICE-SWITCHES-1 (2026-08-18): default flipped
# False → True. Feature is now surfaced as a device switch
# (`switch.ura_name_people_at_doors`) and defaults ON so validation
# occurs in production; the switch itself is the operator's live
# kill-switch backstop.
DEFAULT_EGRESS_IDENTITY_ENABLED: Final = True

# IDENTITY-FUSION-PRODUCER-1 (2026-09-04) D2/D3/D4 knobs. See
# docs/planning/PLANNING_identity_fusion_producer_2026_09.md §6.
# Trust weight of a single BLE home<->away transition leg. Fitted;
# module constant per §6 (drift silently rebalances agreement math).
BLE_TRANSITION_CONFIDENCE: Final = 0.75
# Review A-LOW-1 (2026-09-04): BLE-only attach must NOT share a scalar
# with FACE_MATCH_CORRELATED_BOOST (0.75) — a future retune of either
# would silently rebalance the other's ranking. Distinct constant with
# a value that clearly ranks below BOOST + face-only MEDIUM, above the
# BLE cache staleness noise floor.
BLE_TRANSITION_ONLY_CONFIDENCE: Final = 0.72
# Confidence when BLE + face agree on the same RESIDENT slug (must
# strictly dominate face-only and BLE-only ranks).
BLE_PLUS_FACE_CORROBORATED_CONFIDENCE: Final = 0.95
# EGRESS-BLE-PROVENANCE-GATE-DROPS-DEPARTURES-1 (2026-09-05) rev5 D2:
# Entry-only LEAD window between the BLE `home` edge and the camera
# crossing. D0 probe (7d recorder, TZ-aligned): the BLE edge fires
# ~median +105s (p25 +82s, p75 +151s) BEFORE the crossing — 180s
# captures the bulk of arrivals. Exit is deferred to
# EGRESS-EXIT-IDENTITY-BACKFILL-1 (measured +369s median → far outside
# the resolve window). Module rung: safety-adjacent; a knob change
# needs review, not an operator slider.
BLE_EGRESS_ENTRY_LEAD_S: Final = 180

# EGRESS-EXIT-IDENTITY-BACKFILL-1 (2026-09-05) — window after a camera
# exit crossing during which a BLE `home -> non-home` edge is considered
# corroboration and backfills the null `person_id` on that crossing row.
# D0 probe: exit edge lags the crossing by median +369s, p90 +612s → 600s
# captures the bulk without opening the door to a much-later resident
# departure being mis-attributed to the earlier crossing. Module rung: a
# knob change reshapes attribution risk; needs review, not an operator
# slider.
BLE_EGRESS_EXIT_BACKFILL_WINDOW_S: Final = 600

# EGRESS-EXIT-IDENTITY-BACKFILL-1 fix-up (2026-09-05) — settle period
# a departing edge must survive before it is trusted enough to name an
# exit crossing. Guards against flap-driven mis-attribution
# (a resident's tracker flapping home->not_home while they are actually
# home). At ~90s the async backfill re-reads the tracker's live state;
# if it has returned to a home state, the backfill aborts. Module rung:
# safety guard, not an operator slider.
# Fix-up 2026-09-06 (D-1): raised 90 → 300 so the settle re-read samples
# comfortably beyond a multi-minute Bermuda tracker flap (observed
# distribution: multi-minute not_home→home oscillations while a resident
# is home-asleep). This is a WRONG-WHO safety guard, NOT a latency knob:
# it MUST outlast the flap distribution or a flap can stamp a resident
# as departed on an unrelated null exit row. Operator accepts the
# ~5-minute exit-naming delay in exchange for the coverage.
BLE_EXIT_DEPARTURE_SETTLE_S: Final = 300

# EGRESS-EXIT-COMULTI-DEPART-1 (2026-09-06) — bound on the retry-claim
# loop in `_backfill_exit_identity`. On a `changed==0` from the DAO
# (row claimed by a concurrent edge), the coroutine re-SELECTs and
# tries the next nearest unconsumed null row, up to this many
# attempts total. Guards against pathological SELECT/UPDATE oscillation
# under a burst of co-departing edges. Module rung.
# Fix-up 2026-09-06 (B1): raised 3 → 6 so a household-sized burst of
# co-departers cannot exhaust the retry budget in the pathological case
# where an edge loses N-1 races. Sized to household + margin.
BLE_EXIT_CLAIM_MAX_ATTEMPTS: Final = 6

# Per-slug cooldown after a departing edge is processed (either
# backfilled or abstained). Prevents a multi-tracker resident (phone +
# watch) from producing two backfills off the same physical departure.
# Reuses the window length — a departing slug is single-use within its
# own attribution window.
BLE_EXIT_PER_SLUG_COOLDOWN_S: Final = BLE_EGRESS_EXIT_BACKFILL_WINDOW_S

# R1 (2026-10-16, rung 1): when LastPersonExitSensor re-reads the DB after
# an exit backfill, it reads exit rows from (displayed exit time - slack).
# The slack absorbs the gap between the bus-event timestamp and the DB
# INSERT timestamp (utcnow at INSERT, ~crossing + ENTRY_WINDOW_SECONDS).
# Only the lower bound of the read; the newest row always wins.
LAST_EXIT_BACKFILL_REREAD_SLACK_S: Final = 300

# TTL of the BLE-transition leg cache. Derived from the FACE_MATCH_*
# window FAMILY (C4). Max face window today = 300s + 30s slack.
# Also >= BLE_EGRESS_ENTRY_LEAD_S + 30 (rev5): the entry-only BLE
# LEAD bound must fit inside the TTL or fresh legs would be pruned
# before the crossing resolves them.
BLE_TRANSITION_CACHE_TTL_S: Final = (
    max(
        FACE_MATCH_EXIT_WINDOW_BEFORE_S,
        FACE_MATCH_EXIT_WINDOW_AFTER_S,
        FACE_MATCH_ENTRY_WINDOW_BEFORE_S,
        FACE_MATCH_ENTRY_WINDOW_AFTER_S,
    )
    + 30
)
# FRIGATE-SUBLABEL-FACE-BRIDGE-1 (2026-09-06) D1: TTL of the URA-owned
# Frigate face-NAME latch (MQTT `frigate/tracked_object_update`, type=face).
# Derived from the FACE_MATCH_* window family so a latched name is
# never pruned before the classifier's signed-lag window that would
# still admit it. Kill-switch = 0 disables (never write inside `cb`).
FACE_NAME_LATCH_TTL_S: Final = (
    max(
        FACE_MATCH_EXIT_WINDOW_BEFORE_S,
        FACE_MATCH_EXIT_WINDOW_AFTER_S,
        FACE_MATCH_ENTRY_WINDOW_BEFORE_S,
        FACE_MATCH_ENTRY_WINDOW_AFTER_S,
    )
    + 30
)
# D4 §0: face-producer staleness TTL (safety bound — wrong value
# reintroduces the §0 hazard). Module constant, never a knob.
FACE_PRODUCER_STALE_TTL_S: Final = 120
# D3: operator list of face-library names to admit as guest identities
# in the `guest:<first_token>` namespace. Options-flow rung.
CONF_KNOWN_FACE_GUESTS: Final = "known_face_guests"
DEFAULT_KNOWN_FACE_GUESTS: Final = []
# FACE-SOURCE-REGISTRY-DISCOVERY-1 D5 (options-flow rung, per-install
# structure like known_face_guests): explicit face-library-name aliases,
# entries "FaceName=target" where target is a tracked person slug (with or
# without "person.") or a known_face_guests name. Read fresh per lookup by
# camera_census._canonical_person_slug and presence face pre-arrival.
# Empty = no aliasing (the canonicalizer is unchanged).
CONF_FACE_NAME_ALIASES: Final = "face_name_aliases"
DEFAULT_FACE_NAME_ALIASES: Final = []
# FACE-SOURCE-REGISTRY-DISCOVERY-1 D2 (rung 1, module constant — changing
# face-source discovery needs review). True = Frigate face-name sensors are
# found in the entity registry by (platform frigate, unique_id type token
# "sensor_recognized_face") and joined by device_id; the old name-built ids
# are the fallback only when the registry yields nothing for a camera.
# False = the pre-cycle name-pattern path everywhere (byte-identical),
# including the suffix-derived FaceLeg engine tag.
FACE_SOURCE_REGISTRY_DISCOVERY_ENABLED: Final = True
# FACE-SOURCE-REGISTRY-DISCOVERY-1 D3 (rung 1 — changes census trust inputs).
# True = a Frigate camera whose person sensor does not end in
# "_person_occupancy" (17 of 29 here end "_person_occupancy_2") reads its
# face sensor through the person sensor's device instead of being skipped.
# The legacy suffix path still runs first. False = legacy skip, counted in
# face_source_skipped_person_sensors. D0 recorder probe gate PASSED
# 2026-11-08 (AUDIT_face_source_registry_discovery_2026_11.md §8).
FACE_SOURCE_INCLUDE_DISAMBIGUATED_PERSON_SENSORS: Final = True
# FACE-SOURCE-REGISTRY-DISCOVERY-1 D3/S8 split (builder, rung 1, default
# OFF pending operator call). Presence face pre-arrival
# (`PresenceCoordinator._get_face_for_camera`) dispatches
# SIGNAL_PERSON_ARRIVING(source=camera_face), which the SC lock regime
# consumes: `_release` (garage lockouts) and `_away_release` (UNLOCKS the
# away-lock door locks) for a resident who was really away. The 17 cameras
# the skip fix adds include the doorbell / garage / entry cameras, so this
# flag ALSO gates the S8 device join; S5-S7 (census) follow the flag above.
# False = S8 legacy skip for `_N` person sensors (pre-cycle behaviour).
# RETIRED (FACE-ARRIVAL-REBUILD-1 D5, KEEP + DOCUMENT): its only reader,
# `_get_face_for_camera`, is deleted with the dead v3.19 face-arrival path.
# The person-sighting producer resolves `_N` picks unconditionally (a
# producer is never narrowed to protect a consumer, INV-PRODUCER); access
# consumers are protected by the D3 corroboration gate instead. No reader.
FACE_SOURCE_PRESENCE_ARRIVAL_DISAMBIGUATED: Final = False
# D4: kill-switch that ENABLES the provenance filter + producer-health
# guard (see plan §6 knob table). ON by default; opposite concept
# from the on-demand drill switch (`switch.egress_identity_face_failsafe_drill`).
CONF_EGRESS_IDENTITY_FAILSAFE_STRICT: Final = "egress_identity_failsafe_strict"
DEFAULT_EGRESS_IDENTITY_FAILSAFE_STRICT: Final = True

# v3.5.2 Census Mismatch
CENSUS_MISMATCH_THRESHOLD: Final = 2
CENSUS_MISMATCH_DURATION_MINUTES: Final = 10

# v3.5.2 Face Recognition
CONF_FACE_RECOGNITION_ENABLED: Final = "face_recognition_enabled"
# CENSUS-TOGGLES-TO-DEVICE-SWITCHES-1 (2026-08-18): new default
# constant, True. Feature is now surfaced as a device switch
# (`switch.ura_presence_face_matching`) and defaults ON. Cached-consumer
# discharge is via SIGNAL_URA_FACE_RECOGNITION_CHANGED (see below).
DEFAULT_FACE_RECOGNITION_ENABLED: Final = True

# CENSUS-TOGGLES-TO-DEVICE-SWITCHES-1 (2026-08-18): dispatcher signal
# fired after `entry.options[CONF_FACE_RECOGNITION_ENABLED]` changes on
# the INTEGRATION entry. Cached consumers subscribe and re-read the
# fresh value; discharges the reload-suppress branch's implicit
# "no refresh path" gap per `feedback_suppression_needs_discharge`.
# Subscribers:
#   - transit_validator.py:async_init (self._face_recognition_enabled)
#   - presence.py:async_setup (self._face_recognition_enabled)
# Fired from BOTH switch._write AND
# __init__._dispatch_integration_key_signals (idempotent belt-and-suspenders).
# Payload: (entry_id: str, key: str)
SIGNAL_URA_FACE_RECOGNITION_CHANGED: Final = "ura_face_recognition_changed"

# ============================================================================
# v3.6.0 Domain Coordinators
# ============================================================================

# Config toggle for domain coordinator system
CONF_DOMAIN_COORDINATORS_ENABLED: Final = "domain_coordinators_enabled"

# Data retention for coordinator logs (days)
RETENTION_DECISION_LOG: Final = 90
RETENTION_COMPLIANCE_LOG: Final = 90
RETENTION_HOUSE_STATE_LOG: Final = 365
RETENTION_ANOMALY_LOG: Final = 90
RETENTION_OUTCOME_LOG: Final = 365
RETENTION_PARAMETER_HISTORY: Final = 365

# v3.6.0-c0.4: Per-coordinator enable/disable config keys
CONF_PRESENCE_ENABLED: Final = "presence_coordinator_enabled"
CONF_SAFETY_ENABLED: Final = "safety_coordinator_enabled"
CONF_SECURITY_ENABLED: Final = "security_coordinator_enabled"
CONF_ENERGY_ENABLED: Final = "energy_coordinator_enabled"
CONF_OCCUPANCY_WEIGHTED_ENERGY: Final = "occupancy_weighted_energy"  # v4.1.1: B4 L2
CONF_HVAC_ENABLED: Final = "hvac_coordinator_enabled"
CONF_COMFORT_ENABLED: Final = "comfort_coordinator_enabled"
CONF_MUSIC_FOLLOWING_COORDINATOR_ENABLED: Final = "music_following_coordinator_enabled"
# APPLIANCE-MGMT-REFINE-1 v1a: passive appliance census coordinator.
# Default TRUE (matches CoordinatorEnabledSwitch default at switch.py:657).
CONF_APPLIANCE_COORDINATOR_ENABLED: Final = "appliance_coordinator_enabled"
# v1a: operator-declared appliance record list, stored on the CM entry
# options. Default = []. Writer flow (options-flow step + reload
# suppression) lands in v1b; v1a is READ-ONLY.
CONF_APPLIANCE_RECORDS: Final = "appliance_records"

# Mapping coordinator_id -> config key for enable/disable
COORDINATOR_ENABLED_KEYS: Final = {
    "presence": "presence_coordinator_enabled",
    "safety": "safety_coordinator_enabled",
    "security": "security_coordinator_enabled",
    "energy": "energy_coordinator_enabled",
    "hvac": "hvac_coordinator_enabled",
    "comfort": "comfort_coordinator_enabled",
    "music_following": "music_following_coordinator_enabled",
    "appliance": "appliance_coordinator_enabled",
    "notification_manager": "notification_manager_enabled",
}

# CM-COORDINATORS-ADD-ONE-BY-ONE-1: the ONE run default per coordinator,
# used when its *_enabled key is absent from the CM options. Read by every
# registration gate AND the Enabled switch through
# coordinator_gate.coordinator_should_run (never inline literals). Module
# constant on purpose: changing a default must go through review.
# Comfort is not listed: it has no registration site (out of scope).
COORDINATOR_ENABLED_DEFAULTS: Final = {
    "presence": True,
    "safety": True,
    "security": True,
    "music_following": True,
    "energy": False,
    "appliance": True,
    "hvac": False,
    "notification_manager": False,
}

# Short plain coordinator labels (label style guide). Shared by the CM
# options flow pickers and the entitlement repair issue text.
COORDINATOR_LABELS: Final = {
    "presence": "Presence",
    "safety": "Safety",
    "security": "Security",
    "energy": "Energy",
    "hvac": "Climate (HVAC)",
    "music_following": "Music following",
    "appliance": "Appliances",
    "notification_manager": "Notifications",
}

# Coordinators that can be added/removed from the CM menu, in menu order.
ADDABLE_COORDINATORS: Final = (
    "presence",
    "safety",
    "security",
    "energy",
    "hvac",
    "music_following",
    "appliance",
    "notification_manager",
)

# List of coordinator ids the operator has added (CM entry options).
# "Added" = set up from the CM menu; *_enabled stays the run/pause key.
CONF_COORDINATORS_ADDED: Final = "coordinators_added"
# One-shot sentinel for the existing-install migration (CM entry options).
COORDINATORS_ADDED_MIGRATION_DONE: Final = "coordinators_added_migration_done"

# v3.6.0-c0.4: Diagnostics constants
DIAGNOSTICS_SCOPE_HOUSE: Final = "house"

# v3.6.0-c1: Presence Coordinator constants
CONF_SLEEP_START_HOUR: Final = "sleep_start_hour"
CONF_SLEEP_END_HOUR: Final = "sleep_end_hour"
# PRESENCE-GEOFENCE-FIELD-DEAD-1: retired form field (no reader; presence
# listens to every person.*). Kept so a stored value is recognisable.
CONF_GEOFENCE_ENTITIES: Final = "geofence_entities"
DEFAULT_SLEEP_START_HOUR: Final = 23
DEFAULT_SLEEP_END_HOUR: Final = 6

# v3.6.0-c2.1: Safety Coordinator config constants
CONF_WATER_SHUTOFF_VALVE: Final = "water_shutoff_valve"
CONF_EMERGENCY_LIGHT_ENTITIES: Final = "emergency_light_entities"

# v3.6.0.3: Global safety device selectors for scoped discovery
CONF_GLOBAL_SMOKE_SENSORS: Final = "global_smoke_sensors"
CONF_GLOBAL_LEAK_SENSORS: Final = "global_leak_sensors"
CONF_GLOBAL_AQ_SENSORS: Final = "global_aq_sensors"
CONF_GLOBAL_TEMP_SENSORS: Final = "global_temp_sensors"
CONF_GLOBAL_HUMIDITY_SENSORS: Final = "global_humidity_sensors"

# v3.6.0-c3: Security Coordinator config constants
CONF_SECURITY_LOCK_ENTITIES: Final = "security_lock_entities"
# SC-LOCK-SWEEP-EXCLUDE-1 (plan docs/planning/PLANNING_sc_lock_exclude_and_door_regime.md
# rev 3 D1). Rung 2 (options flow): subset of security_lock_entities that the
# periodic lock sweep and a security lockdown never lock (interior / passage
# locks). They still show in Doors, the dashboard and the offline-lock notice,
# and the hazard egress unlock still covers them. Read live (no reload).
# Empty = today's behaviour.
CONF_SECURITY_LOCK_SWEEP_EXCLUDE: Final = "security_lock_sweep_exclude"
# SC-LOCK-REGIME-DOOR-LOCKS-1 (same plan, D3/D4): the away lock, a second
# lock-regime policy. Rung 3 (options-backed switch "Away Lock"): kill switch,
# absent key = OFF. ON -> OFF releases the locks this policy locked, once.
CONF_SECURITY_AWAY_LOCK_ENABLED: Final = "security_away_lock_enabled"
DEFAULT_SECURITY_AWAY_LOCK_ENABLED: Final = False
# Rung 2 (options flow): locks the away lock locks. Each must also be in
# security_lock_sweep_exclude (validator). Edits reload the CM (the ownership
# listener is registered at setup). Empty = rule inert.
CONF_SECURITY_AWAY_LOCK_ENTITIES: Final = "security_away_lock_entities"
# Rung 2 (options flow): the people who must ALL read person.state ==
# "not_home" (named zones do not count) before the away lock locks; any one
# arriving home releases it. Read live. Empty = rule inert.
CONF_SECURITY_AWAY_LOCK_PERSONS: Final = "security_away_lock_persons"
# Rung 1 (module constant, review-only): every listed person must have read
# not_home for this long before the away lock engages (GPS-flap guard on a
# lock actuation). 0 = engage on the first all-away edge.
SECURITY_AWAY_LOCK_ENGAGE_DWELL_S: Final = 300
CONF_SECURITY_GARAGE_ENTITIES: Final = "security_garage_entities"
CONF_SECURITY_ENTRY_SENSORS: Final = "security_entry_sensors"
CONF_SECURITY_LIGHT_ENTITIES: Final = "security_light_entities"
CONF_SECURITY_CAMERA_ENTITIES: Final = "security_camera_entities"
CONF_SECURITY_CAMERA_RECORDING: Final = "security_camera_recording"
CONF_SECURITY_CAMERA_RECORD_DURATION: Final = "security_camera_record_duration"
CONF_SECURITY_ALARM_PANEL: Final = "security_alarm_panel"
CONF_SECURITY_AUTO_FOLLOW: Final = "security_auto_follow"
CONF_SECURITY_LOCK_CHECK_INTERVAL: Final = "security_lock_check_interval"
CONF_SECURITY_DELEGATE_LIGHTS_TO_NM: Final = "security_delegate_lights_to_nm"

# House-State Rung 2a — Security auto-follow arming debounce.
# When SIGNAL_HOUSE_STATE_CHANGED flaps (e.g. ARRIVING → HOME_DAY within a
# few seconds), we want ONE net arming transition rather than thrashing the
# alarm panel. Rapid successive intents cancel the pending fire and reset
# the delay so the LAST target wins.
#
# Numbers-Get-Knobs rung 1 (module constant): security-adjacent, changes
# should require code review. Not exposed as an operator knob.
SECURITY_AUTO_FOLLOW_ARM_DELAY_S: Final = 30

# GARAGE-REMOTE-LOCKOUT-SCHEDULE-1 Phase 1 (plan rev 5,
# docs/planning/PLANNING_sc_garage_remote_lockout.md §7). Lock regime =
# locks policy owned by SecurityCoordinator, independent of arming.
# Rung 3 (options-backed switch): kill switch. Absent key = OFF (ship
# default). ON -> OFF releases both lockouts once (direct write, not
# suppressed by SC observation), then no lockout writes.
CONF_SECURITY_GARAGE_LOCKOUT_ENABLED: Final = "security_garage_lockout_enabled"
DEFAULT_SECURITY_GARAGE_LOCKOUT_ENABLED: Final = False
# Rung 3 (options-backed switch): operator answer Q-G1 (2026-11-07) option
# (a): engage on GUEST inside the CM sleep window. OFF = GUEST inert.
CONF_SECURITY_LOCKOUT_ENGAGE_ON_GUEST_SLEEP: Final = (
    "security_lockout_engage_on_guest_sleep"
)
DEFAULT_SECURITY_LOCKOUT_ENGAGE_ON_GUEST_SLEEP: Final = True
# Rung 2 (options flow): the remote-lockout lock entities. Must never
# overlap security_lock_entities (validator rejects it); the sweep and
# lockdown iterate only security_lock_entities minus
# security_lock_sweep_exclude.
CONF_SECURITY_LOCKOUT_ENTITIES: Final = "security_lockout_entities"
# Rung 2 (options flow): persons that never count as residents. The
# resident set is every person.* minus this list (dynamic, plan §6.1a).
# Empty = every person is a resident.
CONF_SECURITY_LOCKOUT_EXCLUDED_PERSONS: Final = (
    "security_lockout_excluded_persons"
)
# Rung 2 (options flow): per-resident HA proximity distance sensors (P5).
# Empty = no P5.
CONF_SECURITY_LOCKOUT_DISTANCE_SENSORS: Final = (
    "security_lockout_distance_sensors"
)
# Rung 2 (options flow): optional approach zone; person -> that zone name
# is an extra P5 edge. Empty = off.
CONF_SECURITY_LOCKOUT_APPROACH_ZONE: Final = "security_lockout_approach_zone"
# Rung 3 (Numbers, CM options-backed, read live by the regime).
# Radius 0 = P5 off. Backstop 0 = release exactly at sleep_end_hour.
# Re-engage delay 0 = never re-engage after an arrival.
CONF_GARAGE_LOCKOUT_APPROACH_RADIUS_M: Final = "garage_lockout_approach_radius_m"
GARAGE_LOCKOUT_APPROACH_RADIUS_M: Final = 1500
CONF_GARAGE_LOCKOUT_MORNING_BACKSTOP_MIN: Final = (
    "garage_lockout_morning_backstop_min"
)
GARAGE_LOCKOUT_MORNING_BACKSTOP_MIN: Final = 60
CONF_GARAGE_LOCKOUT_REENGAGE_DELAY_S: Final = "garage_lockout_reengage_delay_s"
GARAGE_LOCKOUT_REENGAGE_DELAY_S: Final = 900
# Suspicious-arrival hold (plan PLANNING_lock_suspicious_arrival_hold.md rev 2
# D5): a person home/zone edge whose `source` tracker did not itself change
# at the edge is held this long before it counts (garage lockout AND away
# lock; P1 person edge, P2 arriving signal, P5 proximity). Measured blip max
# 1.17 s. 0 = off (develop behaviour, INV-H4).
CONF_GARAGE_LOCKOUT_ARRIVAL_HOLD_S: Final = "garage_lockout_arrival_hold_s"
GARAGE_LOCKOUT_ARRIVAL_HOLD_S: Final = 5
# Rung 1: the stale-source classifier boundary (plan §2.2: real arrivals have
# source age <= 0.0003 s, blips >= 4,119 s). Review-only; H = 0 disables.
LOCK_ARRIVAL_STALE_SOURCE_S: Final = 10.0
# Rung 1: the away-lock dwell, if due while a listed person's edge is held,
# re-fires this long after the hold's expiry (plan §5.2 F3: "+0.1 s"), so a
# confirm replay (which cancels the dwell) always runs first.
LOCK_ARRIVAL_DWELL_DEFER_PAD_S: Final = 0.1
# Rung 1 (module constants, review-only). The GARAGE_LOCKOUT_* read-back,
# blip and boot constants below are SHARED lock-regime constants: the away
# lock (SC-LOCK-REGIME-DOOR-LOCKS-1) uses READBACK_S / READBACK_RETRIES /
# BLIP_MIN_AWAY_MIN / BOOT_RECHECK_S / BOOT_ARRIVAL_WINDOW_S with the same
# meaning. Not renamed (churn on a shipped surface).
# Re-engage is ABANDONED (not forced) if the releasing residents are not
# settled within this bound.
GARAGE_LOCKOUT_REENGAGE_MAX_WAIT_S: Final = 3600
# Restart safety: a resident who reached `home` within this window before
# setup releases at boot; and any -> home edge inside this window after
# setup counts unconditionally (M-2).
# Also the FLOOR of the camera_face unlock gate's boot exclusion (v5.107.4,
# max with PERIMETER_EGRESS_ARRIVAL_BOOT_EXCLUDE_S; review A MED-2).
# HOUSE-STATE step 1a D1: one "really away" concept for the lock regime and
# the residency producer (rung 1). The lock reads the GARAGE_LOCKOUT_* names,
# the producer the RESIDENT_RETURN_* names (separate bindings: patching one
# never moves the other consumer).
RESIDENT_RETURN_MIN_AWAY_MIN: Final = 15
RESIDENT_RETURN_BOOT_WINDOW_S: Final = 600
GARAGE_LOCKOUT_BOOT_ARRIVAL_WINDOW_S: Final = RESIDENT_RETURN_BOOT_WINDOW_S
# HOUSE-STATE step 1a D2 (residency producer), rung 1. One memory_episodes row
# per resident arrival / departure record (episode types person_arrival /
# person_departure). False = no rows; then move both types to
# MEMORY_WRITER_HEALTH_EXEMPT_TYPES in the same commit.
RESIDENCY_EVENT_LOG_PERSIST: Final = True
RESIDENCY_ARRIVAL_EPISODE_TYPE: Final = "person_arrival"
RESIDENCY_DEPARTURE_EPISODE_TYPE: Final = "person_departure"
# Ring of the last N residency records kept in RAM (rung 1, size only).
RESIDENCY_RECENT_EVENTS: Final = 32
# Bound on awaiting in-flight residency rows at presence teardown.
RESIDENCY_LOG_TEARDOWN_TIMEOUT_S: Final = 5.0
# Edges before setup + this only rebuild `reason`, never engage (M1);
# the house state is re-read once at this delay (H1).
GARAGE_LOCKOUT_BOOT_RECHECK_S: Final = 120
GARAGE_LOCKOUT_READBACK_S: Final = 20
GARAGE_LOCKOUT_READBACK_RETRIES: Final = 1
# Test oracle only (event -> lock.unlock call). NOT read by production code;
# no timeout may be wired to it (plan §7, review 2 L4).
GARAGE_LOCKOUT_RELEASE_MAX_S: Final = 5
# unknown/unavailable -> home counts as an arrival only if the last real
# state was not home and held >= this long (H3a). 0 = every blip counts.
GARAGE_LOCKOUT_BLIP_MIN_AWAY_MIN: Final = RESIDENT_RETURN_MIN_AWAY_MIN
# Bound on the awaited unlock inside SC teardown on the disable path (C1).
GARAGE_LOCKOUT_TEARDOWN_RELEASE_TIMEOUT_S: Final = 5
# LOCK-RELEASE-ON-ARRIVING D3 (plan PLANNING_lock_release_on_arriving.md rev 3),
# rung 1 (review-only: a safety observer). One NM HIGH
# (hazard_type lock_release_uncorroborated) when a garage-lockout release on a
# house_state:* / boot_recheck trigger writes an unlock in an episode that has
# seen ARRIVING (WAKING and operator override_set edges exempt). Observes, never
# blocks; expected steady state is zero fires. False = trip-wire off (the D1
# gate is unaffected).
LOCK_RELEASE_UNCORROBORATED_TRIPWIRE_ENABLED: Final = True
# LOCK-RELEASE-ON-ARRIVING D4, rung 1. Seconds after a resident's S1 person
# release call (anchored AFTER the suspicious-arrival hold) at which a lockout
# still reading `locked` pages NM HIGH once (lockout_locked_after_arrival).
# Must exceed the read-back chain READBACK_S x (READBACK_RETRIES + 1) = 40 s by
# >= 30 s (two blocking unlock calls); 90 s is about when a resident at the door
# notices. 0 = D4a AND D4b off.
LOCK_RELEASE_ARRIVAL_STILL_LOCKED_S: Final = 90
# D4b (INV-REAL-B), rung 1: an `unknown/unavailable -> home` resident edge that
# the really-away rule rejects (departure never seen) while the episode is
# tainted or the house reads away/arriving schedules the same check, paging
# lockout_locked_resident_uncounted_return. D0 measured 0 false pages/week
# (audit AUDIT_arriving_on_body_evidence_2026_11_13.md §10), so it ships on.
# False = D4b off (D4a unaffected).
LOCK_RELEASE_UNCOUNTED_RETURN_PAGE_ENABLED: Final = True
# LOCK-RELEASE-ON-ARRIVING fix-up D-L2, rung 1 (review-only: a safety
# observer). At the boot recheck, one NM HIGH per lockout
# (lockout_locked_boot_gap_return) when the restart restored the house as
# away / arriving, a resident now reads home, the episode is still held and the
# lockout still reads locked with no unlock in flight: a return during the
# restart produced no person edge, so nothing released it. A page, never a
# release. False = off.
LOCK_RELEASE_BOOT_GAP_RETURN_PAGE_ENABLED: Final = True
# HOUSE-STATE step 1a D4 item 10 (PLANNING_house_state_axes_step1.md rev 3,
# INV-LOCK), rung 1 (access policy, review-only): the house-state edge
# triggers that count as an operator act. A HOME_* / ARRIVING edge releases an
# open garage-lockout episode only with one of these triggers; every other
# HOME_* / ARRIVING edge is ignored (`house_edge_ignored`). Removing a trigger
# removes that release. Known and accepted: the boot-settle override re-emit
# uses `override_set`, so a restored override counts as an operator act.
LOCK_HOUSE_RELEASE_OPERATOR_TRIGGERS: Final = frozenset({"override_set", "override_clear"})
# SECURITY-LOCK-SWEEP-RETRY-CAP-1: the periodic lock check re-sends
# lock.lock / cover.close_cover every interval while a device stays
# unlocked/open. After this many FAILED attempts in one episode (device still
# unlocked/open at the next check) the sweep stops commanding that device and
# sends ONE notification. The episode re-arms when the device changes state.
# Kill switch: 0 disables the cap (unlimited retries, the pre-cap behaviour).
# Numbers-Get-Knobs rung 1 (module constant): security-adjacent, review-gated.
SECURITY_LOCK_RETRY_CAP: Final = 3
# Seconds after a device hits the retry cap before a fresh episode starts
# (fresh N tries + one fresh notice) while it is still unlocked/open.
# 0 = never re-arm (stay capped until the device is seen locked/closed).
SECURITY_LOCK_RETRY_REARM_S: Final = 86400

# GARAGE-ARRIVE-DEPART-AUTO-1 D1/D2 (PLANNING_garage_arrive_depart.md rev 2 §7).
# GarageAutoController (domain_coordinators/security_garage_auto.py) owns every
# URA garage command through ONE helper (_issue_garage_command).
# Rung 3 (options-backed switch): the one kill for D1 (empty-garage close) and
# D2 (departure fast-close). Operator pick Q2 A (2026-12-20): ON at ship.
# OFF leaves the sweep / lockdown closes (they still route through the helper).
CONF_GARAGE_AUTO_CLOSE_ENABLED: Final = "garage_auto_close_enabled"
DEFAULT_GARAGE_AUTO_CLOSE_ENABLED: Final = True
# Rung 3 (Numbers, CM options-backed, read live). Household tunes by feel.
# Minutes a door must read open with the garage clear before D1 closes it.
CONF_GARAGE_EMPTY_CLOSE_MIN: Final = "garage_empty_close_min"
GARAGE_EMPTY_CLOSE_MIN: Final = 5
# Same, for a garage with no still-capable input (motion-class only).
CONF_GARAGE_EMPTY_CLOSE_MIN_MOTION_ONLY: Final = "garage_empty_close_min_motion_only"
GARAGE_EMPTY_CLOSE_MIN_MOTION_ONLY: Final = 20
# Seconds after a held departure edge before D2 closes the bound door. 0 = D2 off.
CONF_GARAGE_DEPART_CLOSE_S: Final = "garage_depart_close_s"
GARAGE_DEPART_CLOSE_S: Final = 60
# Minutes a manual open holds off every URA close on that door. 0 = off.
CONF_GARAGE_MANUAL_OPEN_HOLDOFF_MIN: Final = "garage_manual_open_holdoff_min"
GARAGE_MANUAL_OPEN_HOLDOFF_MIN: Final = 10
# Rung 1 (module constants, review-only safety bounds / protocol windows).
# A departure edge must hold this long (a blip back home inside it cancels).
GARAGE_DEPART_EDGE_HOLD_S: Final = 10
# A departure binds to door D only if D opened within this many seconds
# before the edge (the door the leaver used).
GARAGE_DEPART_BIND_S: Final = 600
# The departure stale-source boundary (mirror of LOCK_ARRIVAL_STALE_SOURCE_S).
GARAGE_DEPART_STALE_SOURCE_S: Final = 10.0
# Vehicle detection at the garage's cameras must be clear this long.
GARAGE_VEHICLE_CLEAR_S: Final = 20
# An occupancy input must have been off this long to count as clear.
GARAGE_CLOSE_CLEAR_S: Final = 120
# No second command on a door within this window of the last one; also the
# read-back delay after a close.
GARAGE_CLOSE_READBACK_S: Final = 30
# Longer than this in opening / closing = stuck (door marked unhealthy).
GARAGE_TRAVEL_MAX_S: Final = 45
# INV-G6 allowlist: cover platforms verified from integration source to send
# a DISCRETE close (never a toggle pulse). esphome: HA
# components/esphome/cover.py async_close_cover sends cover_command(position=0.0)
# (verified against the installed HA source 2026-12-20). D0 confirms per door
# firmware. A door on any other platform is refused (one NM per day).
GARAGE_DISCRETE_COMMAND_PLATFORMS: Final = frozenset({"esphome"})
# No dead-input NM until this long after controller setup (boot grace).
GARAGE_INPUT_DEAD_GRACE_S: Final = 600
# Seam C4 `ura_attribution_s`: a door transition within this long after a URA
# command in the same direction is URA's (D0 sets it at >= p99 latency).
GARAGE_URA_ATTRIBUTION_S: Final = 30
# Diagnostic ring of URA garage commands (in memory, display only).
GARAGE_DIAG_RING_MAX: Final = 50
# D1 evaluation tick (seconds). Dwell precision is state-anchored, not tick-
# anchored; the tick only bounds how late a due close is sent.
GARAGE_AUTO_TICK_S: Final = 30
# Camera / input resolution cache lifetime (seconds).
GARAGE_INPUT_RESOLVE_TTL_S: Final = 600
# Amendment 2: Companion action id prefix for the operator's "Close" button
# on the can't-confirm-empty notice (suffix = the cover entity id).
GARAGE_CLOSE_ACTION_PREFIX: Final = "URA_GARAGE_CLOSE|"
# Review fix (b): the read-back / in-flight window adds the opener's own
# "Closing Delay" (ratgdo / GDO blaQ pre-close warning) when the cover's
# registry DEVICE exposes a number entity whose integration-declared
# ``original_name`` is one of these (lower-cased). Resolved per door through
# the device registry, never from the cover's entity id. Rung 1.
GARAGE_CLOSING_DELAY_ENTITY_NAMES: Final = frozenset({"closing delay"})
# Upper bound on the added delay (a corrupt value cannot park a door).
GARAGE_CLOSING_DELAY_MAX_S: Final = 300

# ---------------------------------------------------------------------------
# GARAGE-ARRIVE-DEPART-AUTO-1 D3 / D4 (plan rev 2 §7 + operator amendment).
# D3 = person-layer arrival-confidence producer (arrival_approach.py, F5 fact,
# acts on nothing). D4 = Security's auto-open consumer (security_garage_auto
# AutoOpenController). Policy (allowlist, threshold, minimum signal, gates)
# lives in D4.
# ---------------------------------------------------------------------------
# Rung 3 (options-backed switch): kill for every URA garage OPEN (auto, ask
# prompt Yes, "I'm arriving"). Default on: the allowlist is the opt-in (G-9).
CONF_SECURITY_AUTO_OPEN_ENABLED: Final = "security_auto_open_enabled"
DEFAULT_SECURITY_AUTO_OPEN_ENABLED: Final = True
# Rung 2 (options flow): allowlisted person entities. Empty = no auto-open
# (no shipped person default; portability G-7). Every allowlisted person is
# bound to every configured garage door.
CONF_SECURITY_AUTO_OPEN_PERSONS: Final = "security_auto_open_persons"
# Rung 2: in-car evidence entities (phone Bluetooth/CarPlay/Android Auto/
# activity, iOS Shortcut input_boolean). Assigned to a person through the
# registry: the entity's device is the device of one of the person's
# device_trackers. A dict {person: [entities]} in the options is honoured
# as an explicit assignment (device-less helpers).
CONF_PERSON_IN_CAR_ENTITIES: Final = "person_in_car_entities"
# Rung 2: garage-to-house confirm entities (house entry from the garage),
# applied to every configured door. Empty = acted episodes are `unconfirmed`.
CONF_GARAGE_CONFIRM_ENTITIES: Final = "garage_confirm_entities"
# Rung 2: the minimum-signal rule (`gate_fn`): every listed signal must show
# its "present" state. Empty = score only (config-extreme tested).
CONF_GARAGE_OPEN_REQUIRED_SIGNALS: Final = "garage_open_required_signals"
GARAGE_OPEN_REQUIRED_SIGNALS: Final = ("in_car",)
# Rung 2: the one number the operator sets: tolerated false opens / month.
CONF_GARAGE_OPEN_TARGET_FALSE_OPENS_PER_MONTH: Final = (
    "garage_open_target_false_opens_per_month"
)
GARAGE_OPEN_TARGET_FALSE_OPENS_PER_MONTH: Final = 1.0
# Rung 3 (Numbers, read live). Open-threshold override: 0 = use the learned
# threshold (the calibrator's graduation state gate still applies).
CONF_GARAGE_OPEN_MIN_CONFIDENCE: Final = "garage_open_min_confidence"
GARAGE_OPEN_MIN_CONFIDENCE: Final = 0.0
# Ask-prompt threshold ("I think you're arriving. True?"). Option absent =
# learned (GARAGE_ASK_FRACTION_OF_OPEN x the open threshold); 0 = no prompts;
# a value >= the open threshold leaves an empty band (no prompts).
CONF_GARAGE_ASK_MIN_CONFIDENCE: Final = "garage_ask_min_confidence"
GARAGE_ASK_FRACTION_OF_OPEN: Final = 0.8
# Approach ring radius (m), REUSED value of the lockout radius.
CONF_AUTO_OPEN_APPROACH_RADIUS_M: Final = "auto_open_approach_radius_m"
AUTO_OPEN_APPROACH_RADIUS_M: Final = 1500
# Seconds after a URA open with no confirm before the no-entry close.
# 0 = no no-entry action.
CONF_AUTO_OPEN_NO_ENTRY_S: Final = "auto_open_no_entry_s"
AUTO_OPEN_NO_ENTRY_S: Final = 180
# Rung 1 safety bounds / protocol windows.
AUTO_OPEN_EPISODE_MAX_S: Final = 900
AUTO_OPEN_EPISODE_CLOSE_S: Final = 120
AUTO_OPEN_SWEEP_HOLDOFF_S: Final = 900
AUTO_OPEN_POST_LOCKDOWN_BLOCK_MIN: Final = 30
AUTO_OPEN_MIN_AWAY_MIN: Final = 15
AUTO_OPEN_CONFIRM_S: Final = 180
AUTO_OPEN_MIN_SPEED_KMH: Final = 20
# Review A-M2: a closing speed older than this (s since the last distance
# change) is dropped, so a phone that stops reporting can never hold the
# `approach` state. Module-constant rung: it is a protocol window, not an
# operator policy. 300 s = well above the companion app's ~1-2 min fix
# cadence while driving, well below the 900 s episode ceiling.
AUTO_OPEN_CLOSING_SPEED_MAX_AGE_S: Final = 300
AUTO_OPEN_LIVE_CHECK_S: Final = 5
# Phone within this distance (m) of home = the `near` state.
AUTO_OPEN_NEAR_M: Final = 500
# A camera vehicle detection counts for this long after it clears.
AUTO_OPEN_VEHICLE_RECENT_S: Final = 30
# INV-1A house-state gates (lockout plan): no auto-open in these states.
AUTO_OPEN_BLOCKED_HOUSE_STATES: Final = frozenset({"vacation", "sleep"})
# In-car entity states read as "in the car" (lower-cased compare).
GARAGE_IN_CAR_ON_STATES: Final = frozenset({
    "on", "true", "in_vehicle", "automotive", "driving", "carplay",
    # GARAGE-ONE-STEP-TURN-ON-1 §4.3: "bluetooth a2dp" / "bluetooth hfp"
    # removed (measured: ungated A2DP was a car in 5 of 50 readings, earbuds
    # on a walk home otherwise). CarPlay stays. Parked: speed-gated A2DP.
})

# GARAGE-ONE-STEP-TURN-ON-1 (PLANNING_garage_one_step_turn_on.md §8). All
# rung 1: each moves an access input or a paging cadence; the operator's
# override is the explicit People profile (rung 2).
# mobile_app config entry `os_name` values that are phones (INV-O5). iPadOS
# and macOS are not phones.
GARAGE_PHONE_OS_NAMES: Final = frozenset({"iOS", "Android"})
# phone_gps = the freshest real reading among the person's phones (the
# person_coordinator rule). False = the old home-first ranking.
GARAGE_PHONE_GPS_FRESHEST_ENABLED: Final = True
# iCloud3 `device_type` values offered as an "<name>'s iPhone" pick.
GARAGE_ICLOUD3_PHONE_TYPES: Final = frozenset({"iphone"})
# Companion-app sensor keys (HA mobile_app unique_id suffix) read as in-car.
# Empty = no derived in-car.
GARAGE_IN_CAR_APP_SENSOR_KEYS: Final = frozenset({
    "iphone-audio-output", "activity", "android_auto", "bluetooth_connection",
    "detected_activity",
})
# Companion-app location-permission sensor key and its good states (health).
GARAGE_LOCATION_PERMISSION_KEY: Final = "location-permission"
GARAGE_LOCATION_PERMISSION_OK: Final = frozenset({"authorized always"})
# A derived phone stays in the set this long after its last location fix.
GARAGE_PHONE_STALE_D: Final = 3
# Pairing windows of a manual open and a resident home edge (named from the
# literals the trip-wire hooks used; values unchanged).
GARAGE_PAIR_EDGE_BEFORE_OPEN_S: Final = 120
GARAGE_PAIR_OPEN_BEFORE_EDGE_S: Final = 30
# Door learning: >= MIN votes and >= SHARE of the last KEEP. MIN 0 = off.
# Review D-MED-3: MIN 3 (2 mis-paired arrivals learned a wrong door).
GARAGE_DOOR_LEARN_MIN: Final = 3
GARAGE_DOOR_LEARN_SHARE: Final = 0.8
GARAGE_DOOR_LEARN_KEEP: Final = 10
# Android car Bluetooth (§4.2, review fix-up): PICK ONLY. A name connected at
# >= LEARN_MIN voted arrivals is offered as a one-tap candidate on People;
# it never binds on its own. LEARN_MIN 0 = no candidates. A name not seen at
# an arrival for DECAY_D days is forgotten (bounded counters).
GARAGE_CAR_BT_LEARN_MIN: Final = 2
GARAGE_CAR_BT_CANDIDATE_DECAY_D: Final = 30
# A phone fix stamped (last_reported) within this many seconds of URA's
# start is a restored state of unknown age, not a fix (review A-1 / B-M3).
GARAGE_PHONE_FIX_BOOT_GRACE_S: Final = 300
# One setup page per person per reason in this window (persisted).
GARAGE_SETUP_PAGE_D: Final = 7
# No setup page in the first seconds after the controller starts (the
# arrival producer may not have resolved yet; review A-2 / B-M2).
GARAGE_SETUP_PAGE_BOOT_GRACE_S: Final = 600
# Garage completion B2d (T7): an Android Bluetooth-connection sensor whose
# attributes carry this key (a list of "MAC (name)" strings, B0 #3) reads
# in-car when one of the person's profile `car_bluetooth` names appears in
# it. Its numeric state (a count) is never read as a boolean.
GARAGE_BT_CONNECTED_ATTR: Final = "connected_paired_devices"
# Registry platforms of house-BLE person trackers (house BLE group).
GARAGE_BLE_TRACKER_PLATFORMS: Final = frozenset({"bermuda", "private_ble_device"})
# GPS trackers on these platforms are not read. Garage completion T1 (B0 gate
# B2a GO: iCloud3 lifts the early-decision share 19% -> 67%, all of it for
# the residents whose only phone location is iCloud3): EMPTY, every GPS
# tracker counts; the group value is the best state across a person's
# trackers (INV-G5 holds). `frozenset({"icloud3"})` restores the old skip.
GARAGE_GPS_SKIPPED_PLATFORMS: Final = frozenset()
# Seam windows (part of the ledger hash).
GARAGE_OPEN_EPISODE_GAP_S: Final = 180
GARAGE_OPEN_LABEL_WINDOW_S: Final = 600
GARAGE_OPEN_REVERSAL_WINDOW_S: Final = 300
GARAGE_OPEN_CONFIRM_WINDOW_S: Final = 300
GARAGE_OPEN_CO_SUBJECT_S: Final = 120
# Trip-wires (NM, once per key per day).
GARAGE_TRIPWIRE_MIN_ARRIVALS: Final = 3
GARAGE_TRIPWIRE_WINDOW_D: Final = 7
GARAGE_TRIPWIRE_SWEEP_CLOSES: Final = 2
GARAGE_READINESS_NAG_D: Final = 7
# Companion action ids (suffix fields joined by "|").
GARAGE_ARRIVE_ACTION_PREFIX: Final = "URA_GARAGE_ARRIVE|"

# ---------------------------------------------------------------------------
# Garage arc completion (PLANNING_garage_arc_completion.md rev 2 §8).
# ---------------------------------------------------------------------------
# B1b, rung 2 (CM Security options): {cover entity id: [camera.* ids]} per
# garage door: cameras that watch the approach to this door from outside; a
# room camera never counts. The operator's designation is the authority
# (2026-12-21, INV-C1 relaxed): registry area and CONF_PERIMETER_CAMERAS do
# not gate. Only a camera that is not any room's CONF_ROOM_CAMERAS camera
# (after registry sibling matching: a Frigate `_2` twin of a room's Protect
# camera is the same camera) feeds the `exterior_vehicle` signal. Empty = no camera evidence for the open score.
# NOT on the reload-suppress list: a save reloads the CM and rebuilds the
# door-input cache.
CONF_GARAGE_APPROACH_CAMERAS: Final = "garage_approach_cameras"
# B1a, rung 1: integration-declared `original_name` (lower-cased) of an
# in-bay vehicle binary_sensor on the garage cover's registry DEVICE (ratgdo
# laser "Vehicle detected"). A garage-vehicle source for close safety
# (edge-only, INV-C6) and the entry label; never occupancy, never the score.
GARAGE_IN_BAY_VEHICLE_ENTITY_NAMES: Final = frozenset({"vehicle detected"})
# B1e, rung 1: signal names a stored required-signals value may still carry
# from v5.109.0. The gate fails closed on them (an unknown name never
# passes) and the consumer pages once a day until the form is re-saved.
GARAGE_LEGACY_REQUIRED_SIGNALS: Final = frozenset({"camera_vehicle"})
# Review D-L4 (plan §9), rung 1: signal names the gate honours but the
# Security form does not offer. Camera evidence in the minimum-signal rule is
# per house, on request, set by hand; a hand-set value survives a form save.
GARAGE_HAND_SET_REQUIRED_SIGNALS: Final = frozenset({"exterior_vehicle"})
# B2h / I0 (T12), rung 1 (access threshold, review-only): the auto-open
# threshold from the operator's "Turn on garage auto-open" action until
# training moves it. B0 produced no threshold grid (the replay stopped at
# the gates), so the value is derived from the seed prior
# DECISION_PRIOR_GARAGE_OPEN_V1 and the T2 pick (open at <= 500 m):
# base odds 21/49 = 0.43; phone_gps `near` LR = (8/21)/(1/49) = 18.7 ->
# p = 0.89 (passes); house_ble `home` LR = (20/21)/(24/49) = 1.94 -> p = 0.45
# (does not pass alone); `approach` / in_car are unseeded (LR 1). So 0.80
# (= GRAD_CONFIDENCE_ACCESS) opens on a near fix behind the in-car gate and
# never on BLE or an approach fix alone. 0 = the action does not go live.
GARAGE_OPEN_DEFAULT_THRESHOLD: Final = 0.80
# B2f (T11), rung 1: trip-wire 3. Over the last GARAGE_LEAD_WINDOW_D days,
# with >= GARAGE_TRIPWIRE_MIN_ARRIVALS acted opens, the share whose door was
# open before the arrival (lead_s >= 0) must reach this; else one page per
# window. 0 = trip-wire off.
GARAGE_LEAD_TARGET_SHARE: Final = 0.6
GARAGE_LEAD_WINDOW_D: Final = 7
# B3 (T3/T4/T5), rung 3 (time.ura_garage_shut_by + options TimeSelector),
# CM options-backed, read live by the garage helper each tick (a change
# re-arms the daily timer; never fires retroactively). Local "HH:MM[:SS]".
# Blank = no timer, byte-identical to v5.109.0. Independent of
# CONF_GARAGE_AUTO_CLOSE_ENABLED (T4). Blank at both houses (T5).
CONF_GARAGE_SHUT_BY_TIME: Final = "garage_shut_by_time"
DEFAULT_GARAGE_SHUT_BY_TIME: Final = ""
# B3, rung 1: a blocked scheduled close retries on each tick for this long
# after the shut-by time, then stops for the day.
GARAGE_SHUT_BY_RETRY_WINDOW_MIN: Final = 60
# B3, rung 1: still blocked this long after the shut-by time -> ONE alert per
# door per local day (persisted), retries continue to the window end.
GARAGE_SHUT_BY_ALERT_AFTER_MIN: Final = 15
# B2h / I0 (T12): the operator's explicit turn-on, persisted (ISO instant)
# so the opt-in is on record in the garage options; the calibrator's
# accept_default runs ONLY from that form action, never from boot.
CONF_GARAGE_AUTO_OPEN_ACCEPTED_AT: Final = "garage_auto_open_accepted_at"
# Form-only keys (popped before save): the turn-on checkbox and the
# shut-by clear toggle (HA's TimeSelector rejects a blank value).
FORM_GARAGE_AUTO_OPEN_TURN_ON: Final = "garage_auto_open_turn_on"
FORM_GARAGE_SHUT_BY_CLEAR: Final = "garage_shut_by_clear"

# ---------------------------------------------------------------------------
# DECISION-TRAINING-MODE-1 (PLANNING_decision_training_mode.md rev 2 §6).
# The CM-owned calibrator (domain_coordinators/decision_calibration.py).
# All rung 1 (review-only).
# ---------------------------------------------------------------------------
TRAINING_MIN_POSITIVES: Final = 30
TRAINING_MIN_SUBJECT_POSITIVES: Final = 8
TRAINING_MIN_DAYS: Final = 7
TRAINING_MAX_DAYS: Final = 21
GRAD_CONFIDENCE_ACCESS: Final = 0.80
GRAD_CONFIDENCE_COMFORT: Final = 0.60
TRAINING_LOCAL_MIN_P: Final = 0.5
TRAINING_MIN_RECALL: Final = 0.5
PRIOR_EXPOSURE_MONTHS: Final = 1.0
THRESHOLD_GRID: Final = tuple(round(0.50 + 0.01 * i, 2) for i in range(50))
TRAINING_UNCONFIRMED_PAGE_SHARE: Final = 0.5
TRAINING_UNCONFIRMED_WINDOW_DAYS: Final = 14
EPISODE_RING_MAX: Final = 1000
ZERO_FIRE_H: Final = 72
DRIFT_FACTOR: Final = 3
DRIFT_WINDOW_DAYS: Final = 14
DECLINE_REMINDER_DAYS: Final = 7
CLOCK_INTERVAL_MIN: Final = 60
DAYS_PER_MONTH: Final = 30.44
# Companion action ids: URA_TRAINING|<decision_id>|accept|keep|off.
TRAINING_ACTION_PREFIX: Final = "URA_TRAINING|"
# Decisions that get Accept / Keep training / Turn off / Undo buttons on the CM.
TRAINING_BUTTON_DECISIONS: Final = ("garage_open",)
# Setup calibration (PLANNING_decision_training_mode.md rev 4 §8). All rung 1
# (review-only): they bound how a live access threshold may move on its own.
# TRAINING_MIN_POSITIVES / TRAINING_MIN_SUBJECT_POSITIVES (per-subject recall
# display only) / TRAINING_MIN_DAYS no longer gate acting (graduation removed;
# kept + documented). TRAINING_MAX_DAYS / DECLINE_REMINDER_DAYS drain v5.109.0
# `declined` records only; no new declines are made.
# One automatic move = one grid step. 0 disables automatic re-fit.
REFIT_STEP: Final = 0.01
# Labelled groups (hits + falses) since the last move before a lower.
REFIT_MIN_LABELS: Final = 10
# No automatic move (re-fit, guided, history fit, default) below these; an
# explicit operator set (basis "operator") may go lower.
REFIT_FLOOR_ACCESS: Final = 0.70
REFIT_FLOOR_COMFORT: Final = 0.50
# Top of the grid; no point above it.
REFIT_CAP: Final = 0.99
# Guided fit: the point sits this far under the weakest measured drive-in.
GUIDED_MARGIN: Final = 0.02
# One-week rule: at this age (from opt-in) with steps open, the fit runs on
# what is done and NM lists who is missing. Pages; blocks nothing.
SETUP_MAX_DAYS: Final = 7
# Bound on a consumer's day-0 history fit.
DAY0_FIT_TIMEOUT_S: Final = 30
# Move history kept in the Store (the sensor shows the last 5).
REFIT_MOVES_KEPT: Final = 20
REFIT_MOVES_SHOWN: Final = 5
# sensor.ura_decision_training attribute budget (bytes of JSON); over it the
# per-person step detail and move history stay in the Store only.
RECORDER_ATTR_BUDGET_B: Final = 8000

# T3: the Madrone-measured day-1 prior for `garage_open`. Source: the D0
# audit (docs/planning/AUDIT_garage_d0_t0_probe_2026_12_20.md §5-§6, 7.35 d,
# 12-13..12-20). Derived by decision_calibration.derive_garage_open_prior()
# from DECISION_PRIOR_GARAGE_OPEN_V1_INPUTS; a test pins that the constant
# equals the derivation. Per signal state: hits / falses observed (TP120 vs
# n_lab - TP120 on hits; unmatched onsets on falses, out of the 49-onset
# phone-OR-BLE false population). in_car and camera_vehicle are NOT seeded
# (D0 measured them only undirected); they start at Laplace (LR 1).
# `false_by_t` is empty: D0 could not produce a score sweep (no D3 then), so
# the prior adds exposure with zero prior falses; TRAINING_LOCAL_MIN_P keeps
# a house from graduating on the prior alone.
DECISION_PRIOR_GARAGE_OPEN_V1_INPUTS: Final = {
    "exposure_days": 7.35,
    "false_population": 49,
    "fit_date": "2026-12-20",
    "source": "AUDIT_garage_d0_t0_probe_2026_12_20.md §5-6",
    # signal -> (present_state, hits_present, hits_absent, falses_present);
    # the absent bucket is stored as state "_other" (totals only).
    "signals": {
        "house_ble": ("home", 20, 1, 24),
        "phone_gps": ("near", 8, 8, 1),
    },
}
DECISION_PRIOR_GARAGE_OPEN_V1: Final = {
    "exposure_months": 0.2415,
    "hits": 21,
    "falses": 49,
    "false_by_t": {},
    "signal_counts": {
        "house_ble": {"hits": {"home": 20, "_other": 1}, "falses": {"home": 24, "_other": 25}},
        "phone_gps": {"hits": {"near": 8, "_other": 8}, "falses": {"near": 1, "_other": 48}},
    },
    "fit_date": "2026-12-20",
    "source": "AUDIT_garage_d0_t0_probe_2026_12_20.md §5-6",
}
# SECURITY-LOCK-STALE-STATE-1 (PLANNING_security_lock_freshness.md §6).
# N: a swept zwave lock with an enabled last_seen sensor whose newest REAL
# report is older than this is "stale": the sweep pages (HIGH,
# hazard lock_unverified), sends one zwave_js.refresh_value and stops
# counting a stale "locked" lock as compliant. Rung 3 (Number entity
# number.ura_security_lock_stale_hours), read live from CM options.
# Kill switch: 0 = the whole freshness check is off (stale gate, dead page,
# signal-disabled page); the sweep is byte-identical to before.
CONF_SECURITY_LOCK_STALE_HOURS: Final = "security_lock_stale_hours"
SECURITY_LOCK_STALE_HOURS: Final = 12
# R: re-page cadence while a lock stays stale/dead/unverified, and for the
# "freshness signal disabled" page. Rung 3 (Number entity
# number.ura_security_lock_dead_repage_hours). 0 = page once per episode.
CONF_SECURITY_LOCK_DEAD_REPAGE_HOURS: Final = "security_lock_dead_repage_hours"
SECURITY_LOCK_DEAD_REPAGE_HOURS: Final = 6
# A dead/unavailable lock pages only after the condition has held this
# long (D0 measured 5-15 min common-mode Z-Wave blips). Rung 1 (module
# const, review-gated). 0 = page on the first unavailable sweep.
SECURITY_LOCK_DEAD_DEBOUNCE_MIN: Final = 20
# Seconds after Security Coordinator setup during which no lock timestamp
# counts as a real report and no freshness/dead page is sent (zwave_js
# interview and cache restore settle). Rung 1, review-gated.
SECURITY_LOCK_BOOT_GRACE_S: Final = 600

# Zone presence mode values
ZONE_MODE_AWAY: Final = "away"
ZONE_MODE_OCCUPIED: Final = "occupied"
ZONE_MODE_SLEEP: Final = "sleep"
ZONE_MODE_UNKNOWN: Final = "unknown"
ZONE_MODE_AUTO: Final = "auto"

# v4.6.12: Dashboard aggregator sensors — motion event window
ZONE_MOTION_WINDOW_SECONDS: Final = 300  # 5 minutes (matches dashboard "Activity (5 min)")

# House state override options (all 9 states + auto)
HOUSE_STATE_OVERRIDE_OPTIONS: Final = [
    "auto", "away", "arriving", "home_day", "home_evening",
    "home_night", "sleep", "waking", "guest", "vacation",
]
ZONE_PRESENCE_OVERRIDE_OPTIONS: Final = ["auto", "away", "occupied", "sleep"]

# ============================================================================
# v3.6.19 Music Following Hardening
# ============================================================================

# Bermuda area sensor config override (optional per-person dict)
CONF_BERMUDA_AREA_SENSORS: Final = "bermuda_area_sensors"

# ============================================================================
# v4.6.3 Anomaly Sensitivity — D10
# ============================================================================
# Per-coordinator anomaly sensitivity dropdown (config/options flow only).
# Five named buckets; each maps to a z-threshold multiplier applied at
# AnomalyDetector init time.  No runtime entity — set-and-forget.

CONF_PRESENCE_ANOMALY_SENSITIVITY: Final = "presence_anomaly_sensitivity"
CONF_SAFETY_ANOMALY_SENSITIVITY: Final = "safety_anomaly_sensitivity"
# CONF_ENERGY_ANOMALY_SENSITIVITY removed in v4.6.3 (C7 fix): the energy
# coordinator uses cross-check anomaly detection (a separate path), not the
# z-score AnomalyDetector.  The dropdown was a no-op — energy has no
# AnomalyDetector instance to consume the multiplier.  Removed to avoid
# surfacing a setting that has no runtime effect.
CONF_HVAC_ANOMALY_SENSITIVITY: Final = "hvac_anomaly_sensitivity"
CONF_SECURITY_ANOMALY_SENSITIVITY: Final = "security_anomaly_sensitivity"
CONF_MUSIC_ANOMALY_SENSITIVITY: Final = "music_anomaly_sensitivity"

DEFAULT_ANOMALY_SENSITIVITY: Final = "normal"

# Bucket -> z-threshold multiplier mapping
ANOMALY_SENSITIVITY_MULTIPLIERS: Final = {
    "very_quiet":    2.0,
    "quiet":         1.5,
    "normal":        1.0,
    "sensitive":     0.75,
    "very_sensitive": 0.5,
}

ANOMALY_SENSITIVITY_OPTIONS: Final = [
    "very_quiet",
    "quiet",
    "normal",
    "sensitive",
    "very_sensitive",
]

# Transfer cooldown (seconds) — blocks repeated transfers to same target
MUSIC_TRANSFER_COOLDOWN_SECONDS: Final = 8

# Ping-pong suppression window (seconds) — suppress A→B→A return leg
PING_PONG_WINDOW_SECONDS: Final = 60

# Post-transfer verification delay (seconds)
TRANSFER_VERIFY_DELAY_SECONDS: Final = 2

# Speaker group unjoin delay (seconds)
GROUP_UNJOIN_DELAY_SECONDS: Final = 5

# ============================================================================
# v3.6.24 Music Following Coordinator — configurable tuning parameters
# ============================================================================

CONF_MF_COOLDOWN_SECONDS: Final = "mf_cooldown_seconds"
CONF_MF_PING_PONG_WINDOW: Final = "mf_ping_pong_window"
CONF_MF_VERIFY_DELAY: Final = "mf_verify_delay"
CONF_MF_UNJOIN_DELAY: Final = "mf_unjoin_delay"
CONF_MF_POSITION_OFFSET: Final = "mf_position_offset"
CONF_MF_MIN_CONFIDENCE: Final = "mf_min_confidence"
CONF_MF_HIGH_CONFIDENCE_DISTANCE: Final = "mf_high_confidence_distance"  # RETIRED 2026-11-14, ignored

DEFAULT_MF_COOLDOWN_SECONDS: Final = 8
DEFAULT_MF_PING_PONG_WINDOW: Final = 60
DEFAULT_MF_VERIFY_DELAY: Final = 2
DEFAULT_MF_UNJOIN_DELAY: Final = 5
DEFAULT_MF_POSITION_OFFSET: Final = 3
DEFAULT_MF_MIN_CONFIDENCE: Final = 0.6

# ============================================================================
# v5.10.0 D2 Music Following — sleep + night suppression
# ============================================================================
# Gate transfers while the house is in SLEEP / HOME_NIGHT so a 3am walk to
# the bathroom doesn't blast music into the hallway.
CONF_MF_SLEEP_SUPPRESS: Final = "mf_sleep_suppress"
CONF_MF_NIGHT_SUPPRESS_MODE: Final = "mf_night_suppress_mode"

DEFAULT_MF_SLEEP_SUPPRESS: Final = True

# Night-mode options — plain-language, not jargon (per D0.5 labels audit).
MF_NIGHT_MODE_OFF: Final = "off"
MF_NIGHT_MODE_DWELL_ONLY: Final = "dwell_only"
MF_NIGHT_MODE_BLOCK_ALL: Final = "block_all"
MF_NIGHT_MODES: Final = (
    MF_NIGHT_MODE_OFF,
    MF_NIGHT_MODE_DWELL_ONLY,
    MF_NIGHT_MODE_BLOCK_ALL,
)
# v5.10.0 fix-up FIX-3 (A-CRIT-2): default changed from DWELL_ONLY to OFF.
# The DWELL_ONLY mode reads ``person_coordinator.data[person][dwell_room]``
# / ``bedroom`` (music_following.py:_dwell_room_for_person) — but the
# person_coordinator does NOT populate those keys (person_coordinator.py
# writes only ``location`` / ``previous_location`` / ``previous_location_time``
# etc. per the location-updater block starting at :161). No CONF binds a
# person to a bedroom either. With DWELL_ONLY as the default, EVERY
# HOME_NIGHT transition was silently suppressed (dwell resolves None →
# night_suppressed). SLEEP suppression is the headline protection and
# remains ON by default; HOME_NIGHT now allows normal follow. Operators
# who want strict night behavior can pick BLOCK_ALL explicitly.
DEFAULT_MF_NIGHT_SUPPRESS_MODE: Final = MF_NIGHT_MODE_OFF

# v5.10.0 D6: stale-transition age ceiling — transitions older than this
# (measured at lock-acquire time) are skipped instead of executed on
# now-outdated context.
DEFAULT_MF_STALE_TRANSITION_SECONDS: Final = 15

# ============================================================================
# MUSIC-FOLLOWING-TRANSFER-REPAIR-1 (PLANNING_music_following_repair.md §7)
# ============================================================================
# CONF_MF_MIN_CONFIDENCE is RETIRED: it gated on the transition's dwell
# arithmetic (transitions.py _calculate_confidence: >60 s in the first room
# gives 0.50), so a person who sat 5 minutes with music never had it follow.
# The key is ignored and its form field is gone; the constant is kept so old
# options and imports stay valid.
#
# Rung 2 (CM options, live through MusicFollowing.apply_config):
CONF_MF_STALE_TRANSITION_SECONDS: Final = "mf_stale_transition_seconds"
# How music follows: "move" = fade the old room to MF_FADE_TARGET_VOLUME,
# confirm the new room plays, stop the old room after the release delay and
# put its volume back; "extend" = play in both rooms (never fades or stops).
CONF_MF_FOLLOW_MODE: Final = "mf_follow_mode"
MF_FOLLOW_MODE_MOVE: Final = "move"
MF_FOLLOW_MODE_EXTEND: Final = "extend"
MF_FOLLOW_MODES: Final = (MF_FOLLOW_MODE_MOVE, MF_FOLLOW_MODE_EXTEND)
DEFAULT_MF_FOLLOW_MODE: Final = MF_FOLLOW_MODE_MOVE
# Seconds after the new room is confirmed playing before the old room is
# removed. Same stored key as the old (dead) unjoin delay, now wired.
CONF_MF_RELEASE_DELAY: Final = CONF_MF_UNJOIN_DELAY
# Join the other speakers in the new room (e.g. a Sonos Move next to the room
# speaker) after the move has succeeded. Off = the room speaker only. A bonus
# speaker can never lead, delay or fail a move (INV-MF-6).
CONF_MF_BONUS_JOINS: Final = "mf_bonus_joins"
DEFAULT_MF_BONUS_JOINS: Final = True
# Location certainty, a named bucket. Music following is consumer class
# "comfort" and reads the person-awareness layer only (review A-H1,
# CONTRACT_person_awareness_layer.md §4.1 / §7), never a Bermuda entity:
#   "any"    = no BLE check;
#   "normal" = at decision time the person's resolved room from the layer
#              (PersonTrackingCoordinator.get_person_location) is still the
#              room the change went to;
# "strict" (normal + a phone-to-scanner distance limit, 8 ft) was DROPPED by
# the operator 2026-11-14: a stored "strict" is read as "normal", and
# CONF_MF_HIGH_CONFIDENCE_DISTANCE is retired (ignored, no form field; the
# constant stays so old options and imports stay valid). Revisit only if
# wrong-room moves are measured and a distance input exists
# (BERMUDA-DISTANCE-SENSORS-DEAD-1 option A).
# A missing input (no location, location unknown, event without BLE keys)
# never blocks a move: it is counted once per room
# change (``ble_input_missing``) and the check passes.
CONF_MF_MIN_BLE_CONFIDENCE: Final = "mf_min_ble_confidence"
MF_BLE_CERTAINTY_ANY: Final = "any"
MF_BLE_CERTAINTY_NORMAL: Final = "normal"
MF_BLE_CERTAINTY_STRICT_RETIRED: Final = "strict"  # read as normal
MF_BLE_CERTAINTIES: Final = (MF_BLE_CERTAINTY_ANY, MF_BLE_CERTAINTY_NORMAL)
DEFAULT_MF_MIN_BLE_CONFIDENCE: Final = MF_BLE_CERTAINTY_NORMAL
# Hallway walk-through: if the room the person left has no playing speaker,
# use the last room they left with a playing speaker within this many
# seconds. 0 = off.
CONF_MF_SOURCE_LOOKBACK_SECONDS: Final = "mf_source_lookback_seconds"
DEFAULT_MF_SOURCE_LOOKBACK_SECONDS: Final = 90

# Rung 1 (module constants, reviewed change only):
MF_FADE_TARGET_VOLUME: Final = 0.1          # original design: old room to 10 %
MF_NUDGE_SETTLE_S: Final = 1.0              # wait after the generic-path nudge
MF_REVERSAL_WINDOW_S: Final = 120           # accuracy window; 0 = no tracking
MF_ZERO_TRANSFER_MIN_CANDIDATES: Final = 3  # trip-wire floor; 0 = trip-wire off
MF_EPISODE_LOG_PERSIST: Final = True        # room-memory rows; False = off
MF_MA_FIRST_ENABLED: Final = True           # False = never use Music Assistant
# Seconds a superseded move's source room counts as "the room the bounce came
# back to" for the returned_in_flight outcome.
MF_RETURN_MATCH_WINDOW_S: Final = 120
# Live-input sources that cannot be replayed on another speaker (TV audio,
# line-in): moving them sends a player-proprietary URI the target cannot play
# and ducks the TV (audit 2026-11-17, 7/7 verify_failed). Skipped as
# source_not_transferable before any fade or play_media.
MF_NON_TRANSFERABLE_CONTENT_PREFIXES: Final = (
    "x-sonos-htastream:", "x-rincon-stream:",
    # MF-MA-PATH-NON-MA-SOURCE-1: AirPlay pushed from a phone. The MA twin of
    # a WiiM reads media_content_id "wiimu_airplay" (recorder 11-21/11-24).
    "wiimu_airplay",
    # Same, upper-case form seen with source "Unknown" (matched lower-cased).
    "airplay",
)
# Lower-cased exact values of the source player's ``source`` attribute.
MF_NON_TRANSFERABLE_SOURCES: Final = frozenset({
    "tv", "line-in", "line in", "linein", "hdmi", "hdmi arc", "hdmi-arc",
    "optical", "spdif", "aux", "analog", "arc", "phono", "rca", "xlr",
    "bluetooth",
    # MF-MA-PATH-NON-MA-SOURCE-1: AirPlay is pushed from a phone; no server
    # side path (MA transfer, play_media) can move it. Live 11-24: linkplay
    # source player source="AirPlay" at all 30 failed/ma decisions.
    "airplay",
})
# Lower-cased prefixes of the same attribute (linkplay numbers its inputs:
# "Line In 2", "Optical 2", "Coaxial 2").
MF_NON_TRANSFERABLE_SOURCE_PREFIXES: Final = (
    "line in", "line-in", "optical", "coaxial", "hdmi",
)
# Platforms whose native group leader can be released (unjoined) without
# stopping the followers. Empty until the weekend walk confirms one: in
# "move" mode a native join whose leader is the old room is skipped for
# these unknown platforms and the move uses Music Assistant or play_media.
MF_JOIN_LEADER_RELEASE_SAFE_PLATFORMS: Final = frozenset()
# Memory episode types (registered in MEMORY_EPISODE_TYPES).
MF_DECISION_EPISODE_TYPE: Final = "music_follow_decision"
MF_REVERSAL_EPISODE_TYPE: Final = "music_follow_reversal"
# Rolling decision window for the nightly trip-wire (seconds). Counted from
# the persisted decision rows when the database is up (survives a restart,
# review B7); the in-memory list is the fallback.
MF_TRIPWIRE_WINDOW_S: Final = 86400
# Seconds new music moves are refused after a critical safety / security
# stop (review B2). Each stop re-arms it; there is no "hazard cleared"
# signal, so this window IS the hazard's duration for music following.
# 0 = no block (in-flight moves are still cancelled). Rung 1: safety bound.
MF_HAZARD_BLOCK_S: Final = 1800
# Restart safety for the move-mode fade (review B3): pre-fade volumes are
# persisted and put back at the next start, but only on a speaker that still
# reads within this distance of MF_FADE_TARGET_VOLUME (someone who turned it
# up by hand keeps their volume). Rung 1.
MF_RESTORE_FADE_TOLERANCE: Final = 0.02

# v5.10.0 D11: per-room speaker loudness calibration (form field only —
# NOT a Number entity). Applied on cross-platform generic transfers to
# compensate for platforms whose volume levels aren't directly comparable
# (Sonos 0.4 vs WiiM 0.4 driving passive speakers).
CONF_ROOM_MEDIA_VOLUME_SCALE: Final = "room_media_volume_scale"
DEFAULT_ROOM_MEDIA_VOLUME_SCALE: Final = 1.0
MIN_ROOM_MEDIA_VOLUME_SCALE: Final = 0.5
MAX_ROOM_MEDIA_VOLUME_SCALE: Final = 1.5

# ============================================================================
# v3.6.29 Notification Manager
# ============================================================================

CONF_NM_ENABLED: Final = "notification_manager_enabled"

# Channel enable/severity keys
CONF_NM_PUSHOVER_ENABLED: Final = "nm_pushover_enabled"
CONF_NM_PUSHOVER_SEVERITY: Final = "nm_pushover_severity"
CONF_NM_PUSHOVER_SERVICE: Final = "nm_pushover_service"
CONF_NM_COMPANION_ENABLED: Final = "nm_companion_enabled"
CONF_NM_COMPANION_SEVERITY: Final = "nm_companion_severity"
CONF_NM_WHATSAPP_ENABLED: Final = "nm_whatsapp_enabled"
CONF_NM_WHATSAPP_SEVERITY: Final = "nm_whatsapp_severity"
# NM-WHATSAPP-SECOND-LINE-SENDER-1 (rung 2, options flow): the wa_bridge config
# entry id NM sends WhatsApp alerts from, so they arrive from a second number
# and the phone notifies. Sentinel "default" (or empty/absent) = no
# config_entry_id in the payload: the bridge's first loaded entry sends, which
# is the pre-cycle behaviour and the kill value. Deliberately NOT in
# OPTIONS_RELOAD_SUPPRESS_KEYS: a save reloads the CM entry so NM rebuilds.
CONF_NM_WHATSAPP_SENDER_ENTRY: Final = "nm_whatsapp_sender_entry"
NM_WHATSAPP_SENDER_DEFAULT: Final = "default"
CONF_NM_IMESSAGE_ENABLED: Final = "nm_imessage_enabled"
CONF_NM_IMESSAGE_SEVERITY: Final = "nm_imessage_severity"
CONF_NM_TTS_ENABLED: Final = "nm_tts_enabled"
CONF_NM_TTS_SEVERITY: Final = "nm_tts_severity"
CONF_NM_TTS_SPEAKERS: Final = "nm_tts_speakers"
CONF_NM_LIGHTS_ENABLED: Final = "nm_lights_enabled"
CONF_NM_LIGHTS_SEVERITY: Final = "nm_lights_severity"
CONF_NM_ALERT_LIGHTS: Final = "nm_alert_lights"

# Person config keys
CONF_NM_PERSONS: Final = "nm_persons"
CONF_NM_PERSON_ENTITY: Final = "nm_person_entity"
CONF_NM_PERSON_PUSHOVER_KEY: Final = "nm_person_pushover_key"
CONF_NM_PERSON_PUSHOVER_DEVICE: Final = "nm_person_pushover_device"
CONF_NM_PERSON_COMPANION_SERVICE: Final = "nm_person_companion_service"
CONF_NM_PERSON_WHATSAPP_PHONE: Final = "nm_person_whatsapp_phone"
CONF_NM_PERSON_IMESSAGE_HANDLE: Final = "nm_person_imessage_handle"
CONF_NM_PERSON_DELIVERY_PREF: Final = "nm_person_delivery_pref"
CONF_NM_PERSON_DIGEST_MORNING: Final = "nm_person_digest_morning"
CONF_NM_PERSON_DIGEST_EVENING_ENABLED: Final = "nm_person_digest_evening_enabled"
CONF_NM_PERSON_DIGEST_EVENING: Final = "nm_person_digest_evening"
# NM digest multi-channel selection (per-person). When non-empty, the daily
# digest fans out to EVERY selected channel (that is globally enabled AND
# has a configured per-person target). Empty (default) = legacy single-
# channel fallback chain (pushover → companion → whatsapp → imessage).
CONF_NM_PERSON_DIGEST_CHANNELS: Final = "nm_person_digest_channels"
# Digest-eligible channel keys (subset of NM_CHANNELS_KNOWN; excludes
# tts/lights which are not digest transports).
NM_DIGEST_CHANNELS: Final = ("pushover", "companion", "whatsapp", "imessage")

# Quiet hours keys
CONF_NM_QUIET_USE_HOUSE_STATE: Final = "nm_quiet_use_house_state"
CONF_NM_QUIET_MANUAL_START: Final = "nm_quiet_manual_start"
CONF_NM_QUIET_MANUAL_END: Final = "nm_quiet_manual_end"

# Cooldown keys (per hazard type, in minutes)
CONF_NM_COOLDOWN_SMOKE: Final = "nm_cooldown_smoke"
CONF_NM_COOLDOWN_CO: Final = "nm_cooldown_co"
CONF_NM_COOLDOWN_FLOODING: Final = "nm_cooldown_flooding"
CONF_NM_COOLDOWN_WATER_LEAK: Final = "nm_cooldown_water_leak"
CONF_NM_COOLDOWN_FREEZE: Final = "nm_cooldown_freeze"
CONF_NM_COOLDOWN_INTRUSION: Final = "nm_cooldown_intrusion"
CONF_NM_COOLDOWN_DEFAULT: Final = "nm_cooldown_default"

# Delivery preference values
NM_DELIVERY_IMMEDIATE: Final = "immediate"
NM_DELIVERY_DIGEST: Final = "digest"
NM_DELIVERY_OFF: Final = "off"

# Default severity thresholds per channel
DEFAULT_NM_PUSHOVER_SEVERITY: Final = "MEDIUM"
DEFAULT_NM_COMPANION_SEVERITY: Final = "HIGH"
DEFAULT_NM_WHATSAPP_SEVERITY: Final = "HIGH"
DEFAULT_NM_IMESSAGE_SEVERITY: Final = "HIGH"
DEFAULT_NM_TTS_SEVERITY: Final = "CRITICAL"
DEFAULT_NM_LIGHTS_SEVERITY: Final = "HIGH"

# Default cooldowns (minutes)
DEFAULT_NM_COOLDOWN_SMOKE: Final = 2
DEFAULT_NM_COOLDOWN_CO: Final = 2
DEFAULT_NM_COOLDOWN_FLOODING: Final = 5
DEFAULT_NM_COOLDOWN_WATER_LEAK: Final = 10
DEFAULT_NM_COOLDOWN_FREEZE: Final = 15
DEFAULT_NM_COOLDOWN_INTRUSION: Final = 3
DEFAULT_NM_COOLDOWN_DEFAULT: Final = 10

# Dedup windows (seconds) per severity
NM_DEDUP_CRITICAL: Final = 60
NM_DEDUP_HIGH: Final = 300
NM_DEDUP_MEDIUM: Final = 900
NM_DEDUP_LOW: Final = 3600

# Repeat interval for CRITICAL alerts (seconds).
# Legacy pre-Cycle-B constant kept for source-anchored regression tests.
# Cycle B (2026-07-20) splits by hazard subtype — see NM_REPEAT_INTERVAL_*.
NM_CRITICAL_REPEAT_INTERVAL: Final = 30

# =========================================================================
# NM Cycle B (2026-07-20): Safety rails
# =========================================================================

# B0: minimal dry-run gate. When true, every emit-path service call is
# short-circuited to a `_log_dry_run` row. Options-flow key + Switch entity.
CONF_NM_DRY_RUN: Final = "nm_dry_run"
DEFAULT_NM_DRY_RUN: Final = False

# B1: per-subtype CRITICAL repeat cadence (seconds). Rung 1 (module const)
# because life-safety cadence is a safety contract, not an operator knob.
NM_REPEAT_INTERVAL_LIFE_SAFETY: Final = 30
NM_REPEAT_INTERVAL_NON_LIFE_SAFETY: Final = 300
# Life-safety hazard vocabulary. Non-life-safety CRITICAL uses the longer
# 300s cadence to reduce non-fatal paging fatigue.
NM_LIFE_SAFETY_HAZARDS: Final = frozenset({
    # NM Cycle B fix-up (2026-07-20, A-CRIT-1): canonical emitted vocabulary
    # only. The emitted security-alert token is "intruder" (security.py:919,
    # 1158 — via base.py:136 hazard_type contract), NOT "intrusion". A prior
    # typo demoted intruder to non-life-safety (300s cadence) silently.
    # "co" removed (A-MED-1) — dead: only "carbon_monoxide" is ever emitted.
    "smoke", "fire", "carbon_monoxide",
    "water_leak", "flooding", "intruder", "freeze_risk",
})

# =========================================================================
# Halo S1b (WALLPANEL-URA-NOTIFY-1, plan PLANNING_wallpanel_integration.md
# §S1b): NM "panels" channel -> halo.indicate / halo.release leases.
# Rung 1 (module consts) unless noted: safety signalling, review to change.
# =========================================================================
HALO_DOMAIN: Final = "halo"
# Halo fires this at the end of every entry start (halo/runtime.py); it is the
# re-assert trigger (services live in async_setup, never re-registered).
EVENT_HALO_READY: Final = "halo_ready"
NM_PANEL_OWNER: Final = "ura"
# Which coordinators may light panels. Widening needs review (perimeter volume).
NM_PANEL_COORDINATORS: Final = frozenset({"safety", "security"})
# severity name -> Halo level, per coordinator. Missing key = never sent.
# Security CRITICAL -> alert (never wakes a bedroom panel; operator Q3).
NM_PANEL_LEVEL_MAP: Final = {
    "safety": {"CRITICAL": "critical", "HIGH": "alert", "MEDIUM": "alert"},
    "security": {"CRITICAL": "alert", "HIGH": "alert", "MEDIUM": "warn"},
}
# Life-safety that ignores occupancy (every room with an area). Empty set =
# no house-wide override.
NM_PANEL_HOUSEWIDE_HAZARDS: Final = frozenset({"smoke", "fire", "carbon_monoxide"})
# URA night gate: in these house states only safety / life-safety pass.
# Matches _is_quiet_hours' house-state set. Empty = no URA night gate.
NM_PANEL_NIGHT_STATES: Final = frozenset({"sleep", "home_night"})
# Targeting terms (S1b.2). False drops the term.
NM_PANEL_TARGET_ZONE_ENABLED: Final = True        # T2 occupied house zone
NM_PANEL_TARGET_ADJACENT_ENABLED: Final = True    # T3 adjacent (both directions)
NM_PANEL_TARGET_SOURCE_ROOM_ENABLED: Final = True  # T4 hazard's room (safety only)
# Protocol bound on one halo.* service call (seconds).
NM_PANEL_CALL_TIMEOUT_S: Final = 5
# Halo's accepted ttl_s range (services.yaml); URA clamps before the call.
NM_PANEL_TTL_S_MIN: Final = 10
NM_PANEL_TTL_S_MAX: Final = 86400
# Rung 3 (number.ura_nm_panel_lease_ttl_min): bounds a lost release.
NM_PANEL_LEASE_TTL_MIN_DEFAULT: Final = 30
NM_PANEL_LEASE_TTL_MIN_MIN: Final = 1
NM_PANEL_LEASE_TTL_MIN_MAX: Final = 240

# B3: per-channel token-bucket defaults (rung 3 defaults; Number entities
# override). Capacity = burst budget; refill = tokens/minute.
NM_BUCKET_CAPACITY_DEFAULT: Final = 10
NM_BUCKET_REFILL_PER_MIN_DEFAULT: Final = 6.0

# =========================================================================
# Notification Hygiene cycle (2026-08-03): B-2026-08-03-3(c) suppression
# stale-restore gate + repeat-decay ladder. Rung 1 (module const) — these
# are safety/observability contracts, not per-deployment operator knobs.
# Each has kill-switch semantics: value 0 disables the new behavior and
# restores legacy semantics exactly.
# =========================================================================

# FIX 1: Max age (seconds) for a persisted NM suppression flag to survive
# an HA restart. If the restored suppressed_since is OLDER than this,
# NM comes up UNSUPPRESSED and a one-shot MEDIUM notification is emitted
# so the operator knows to re-engage intentionally. Default 24h.
# Kill: 0 disables the gate — legacy always-restore behavior.
NM_SUPPRESSION_RESTORE_MAX_AGE_S: Final = 86400

# FIX 2: CRITICAL repeat decay ladder for non-life-safety hazards.
# Phase 1: cadence PHASE1_S for the first PHASE1_WINDOW_S of unacked age.
# Phase 2: cadence PHASE2_S until DAILY_AFTER_S of unacked age.
# Phase 3: one repeat per day (86400s) after DAILY_AFTER_S.
# Kill: PHASE1_WINDOW_S == 0 → flat legacy cadence
# (NM_REPEAT_INTERVAL_NON_LIFE_SAFETY) for the whole life of the alert.
# Life-safety cadence is UNCHANGED (30s flat) — the ladder targets the
# non-life-safety storm (2026-08-03 reserve_soc every-5-min-for-hours).
NM_REPEAT_PHASE1_S: Final = 300
NM_REPEAT_PHASE1_WINDOW_S: Final = 3600
NM_REPEAT_PHASE2_S: Final = 1800
NM_REPEAT_DAILY_AFTER_S: Final = 86400

# NM-PERIMETER-REPEAT-STORM-1 (operator 2026-11-16: "Paging - first hour if
# home. More if away"). Once a non-life-safety CRITICAL page is older than
# NM_REPEAT_HOME_CAP_S and the house state is KNOWN and NOT in
# NM_REPEAT_CAP_AWAY_STATES, repeats stop (outcome `repeat_capped_home`,
# one digest line). Away/vacation keep the ladder above. An unknown house
# state keeps repeating (fails toward paging). Life-safety never capped.
# Rung 1 (module const): a paging-safety bound whose change should be
# reviewed. Kill: 0 disables the cap (legacy ladder for every state).
NM_REPEAT_HOME_CAP_S: Final = 3600
# Own constant (not an alias of MEMORY_WRITER_HEALTH_ABSENT_HOUSE_STATES):
# equal today by coincidence, different concept (Bug Class #63).
NM_REPEAT_CAP_AWAY_STATES: Final = frozenset({"away", "vacation"})
# Operator option A (2026-11-16): the hour of repeats is a budget per home
# session per hazard, not per page. After a page of hazard H is capped at
# home, a NEW page of H still sends its first notification but starts no
# repeat chain (outcome `repeat_skipped_home_budget`). The budget resets
# when the house goes away/vacation, or after this many seconds with no
# page of H. Rung 1 (paging-safety bound). Kill: 0 disables the budget
# (per-page cap only).
NM_REPEAT_HOME_BUDGET_RESET_S: Final = 21600

# SAFETY-NM-REFIRE-UNWIRED-1 D7 (plan Rev 4.2 + orchestrator ruling): the
# "Smoke, CO and flood repeat schedule". Rung 2 (options-flow select, CM "Quiet
# Hours" step); read live via NM._refresh_config. Unknown/missing -> standard.
# Applies ONLY to NM_SCHEDULED_LIFE_SAFETY_HAZARDS; every other life-safety
# token (intruder, operator extras) keeps NM_REPEAT_INTERVAL_LIFE_SAFETY (30 s).
#   standard  : the ladder above (PHASE1_S / PHASE1_WINDOW_S / PHASE2_S /
#               DAILY_AFTER_S) — same as non-life-safety CRITICALs.
#   fast_start: NM_REPEAT_FAST_START_S for the first
#               NM_REPEAT_FAST_START_WINDOW_S of unacked age, then standard.
#   urgent    : NM_REPEAT_INTERVAL_LIFE_SAFETY (30 s) until acknowledged.
CONF_NM_LIFE_SAFETY_REPEAT_SCHEDULE: Final = "nm_life_safety_repeat_schedule"
# Safety-Coordinator life-safety tokens (smoke, CO, flooding, water_leak,
# freeze_risk) + "fire": a Safety HazardType token sharing smoke's cooldown
# key; not emitted today, but if it ever is it must page like smoke.
# Review B-HIGH-1: plus water_leak + freeze_risk — every life-safety token
# Safety emits (ROC humidity-rise water_leak reaches CRITICAL at z>=5).
NM_SCHEDULED_LIFE_SAFETY_HAZARDS: Final = frozenset({
    "smoke", "carbon_monoxide", "flooding", "fire", "water_leak", "freeze_risk",
})
NM_LIFE_SAFETY_SCHEDULE_STANDARD: Final = "standard"
NM_LIFE_SAFETY_SCHEDULE_FAST_START: Final = "fast_start"
NM_LIFE_SAFETY_SCHEDULE_URGENT: Final = "urgent"
DEFAULT_NM_LIFE_SAFETY_REPEAT_SCHEDULE: Final = NM_LIFE_SAFETY_SCHEDULE_STANDARD
# Rung 1: fast-start shape is a reviewed safety-cadence contract.
# NM-REPEAT-SCHEDULE-GENTLE-1 (retired 2026-12, stored values ignored): the
# select above is gone from the options flow and NM no longer reads it; the
# key stays in __init__._NM_C_KEYS so a CM save never reloads the entry.
# The fast_start / urgent constants are kept for old tests only.
NM_REPEAT_FAST_START_S: Final = 60
NM_REPEAT_FAST_START_WINDOW_S: Final = 600

# NM-REPEAT-SCHEDULE-GENTLE-1 (operator 2026-12-25, "Yes, but gentler"):
# life-safety repeats. All rung 1: life-safety cadence is a reviewed safety
# contract and the operator asked for fewer settings.
# Master switch. False = pre-cycle cadence, channels and anchoring (golden
# test_nm_gentle_kill_switch_golden).
NM_REPEAT_GENTLE_ENABLED: Final = True
# Smoke / CO / flooding / fire / water leak / freeze (and operator extras):
# repeat at these offsets (seconds from the alarm's first row), then every
# NM_LS_REPEAT_TAIL_S until acknowledged or verified clear. The last offset is
# the escalation offset (WhatsApp + iMessage join push once).
NM_LS_REPEAT_OFFSETS_S: Final = (300, 900, 1800)
# Every 6 h after the last offset. Must be > 0: the until-ack tail cannot be
# switched off by a constant.
NM_LS_REPEAT_TAIL_S: Final = 21600
# Intruder: repeat at these offsets, then summary-only (a "still
# unacknowledged" line in each summary) when a routed recipient has a
# summary timer; else the 6 h tail (fail toward paging).
NM_INTRUDER_REPEAT_OFFSETS_S: Final = (120, 600)
# Hazards on the intruder schedule. Empty = every life-safety token follows
# the smoke schedule.
NM_SUMMARY_TAIL_HAZARDS: Final = frozenset({"intruder"})
# Operator G2 (2026-12-25, "Add a 6-hourly push"): after its last fast repeat
# an intruder alarm keeps a 6 h push (NM_LS_REPEAT_TAIL_S) IN ADDITION to the
# summary line. True restores summary-only (no push for people whose summary
# can carry the line). Rung 1: a paging-policy change needs review.
NM_INTRUDER_SUMMARY_ONLY: Final = False
# Repeat channels (operator Q2: phone push only). A recipient without push
# gets NM_REPEAT_FALLBACK_CHANNELS; with neither, every routed channel.
NM_REPEAT_CHANNELS: Final = ("companion",)
NM_REPEAT_FALLBACK_CHANNELS: Final = ("pushover",)
# Added once per alarm, in the round that serves its last offset. Empty = no
# escalation.
NM_REPEAT_ESCALATION_CHANNELS: Final = ("whatsapp", "imessage")
# Operator Q1: speech on the first alert only (and only when TTS is enabled
# and a speaker is set). "escalation" = also the escalation round;
# "every_page" = every paging round (pre-cycle).
NM_REPEAT_SPEECH_ON: Final = "first_only"
# Operator Q3 ("stay quiet"): after an ack, a still-active life-safety hazard
# is NOT re-paged by the post-cooldown re-check; the next page is a new
# episode raised by its producer. True = pre-cycle re-fire on every channel.
NM_LS_POST_ACK_REPAGE: Final = False
# Q3 consumer side (fix-up D-MED-4): an acknowledged, still-present
# life-safety hazard re-raised by its producer at the same or lower severity
# stays quiet. How often NM asks the source whether the hazard has gone
# verified clear (prune only; correctness rides on Safety's clear counter,
# checked at every re-raise).
NM_LS_ACKED_CLEAR_POLL_S: Final = 60
# A timer this early still serves the offset (once). 0 = exact.
NM_REPEAT_DUE_SLACK_S: Final = 5
# A summary-only alarm whose line was not rendered in any summary for this
# long fires nm.ls_summary_line_missing. 0 disables that trip-wire only.
NM_SUMMARY_LINE_TRIPWIRE_S: Final = 90000

assert NM_LS_REPEAT_OFFSETS_S and list(NM_LS_REPEAT_OFFSETS_S) == sorted(
    set(NM_LS_REPEAT_OFFSETS_S)
), "NM_LS_REPEAT_OFFSETS_S must be non-empty and strictly ascending"
assert NM_INTRUDER_REPEAT_OFFSETS_S and list(NM_INTRUDER_REPEAT_OFFSETS_S) == sorted(
    set(NM_INTRUDER_REPEAT_OFFSETS_S)
), "NM_INTRUDER_REPEAT_OFFSETS_S must be non-empty and strictly ascending"
assert NM_LS_REPEAT_TAIL_S > 0, "NM_LS_REPEAT_TAIL_S must be > 0"
assert NM_REPEAT_SPEECH_ON in ("first_only", "escalation", "every_page")

# FIX 5: per-person safe words + ack-authority.
# (a) Per-person safe word — optional field on each entry in
# CONF_NM_PERSONS. Empty/absent → the person uses CONF_NM_SAFE_WORD
# (global fallback, unchanged).
CONF_NM_PERSON_SAFE_WORD: Final = "nm_person_safe_word"

# (b) Ack authority — persons allowed to ack a security-family
# CRITICAL. List of person entity_ids. When empty, the fallback is
# ``persons[0]`` (the FIRST entry in CONF_NM_PERSONS as stored) —
# this is NOT necessarily the operator. Live household ordering may
# place the spouse first. Verify the resolved fallback and configure
# ``nm_security_ack_persons`` explicitly if not intended. NM logs a
# one-shot WARNING at init naming the resolved fallback.
CONF_NM_SECURITY_ACK_PERSONS: Final = "nm_security_ack_persons"

# Security-family hazard vocabulary. Alerts with these hazard_types
# require an authorized person on the CONF_NM_SECURITY_ACK_PERSONS list
# to ack (via safe word). Derived from the emitted tokens:
#   - security.py:1022  "intruder"
#   - security.py:1347  "security_state_change"
#   - perimeter_alert.py + const NM_HAZARD_EXTERIOR_PERSON  "exterior_person"
#   - energy_write_verify.py:1218  "envoy_write_verification"
# The last covers both the mid-ladder stuck alerts and the
# pending_write_standdown alert (same hazard_type, different alert_type).
NM_SECURITY_ACK_HAZARDS: Final = frozenset({
    "intruder",
    "security_state_change",
    "exterior_person",
    "envoy_write_verification",
})
# Bounded FIFO — safety valve against unbounded memory growth under storm.
NM_OVERFLOW_QUEUE_MAX: Final = 50

# B4: post-`async_setup` boot-settle window. Collapses per-(coord, hazard)
# emissions to one during the window so restart replay doesn't fan out.
NM_BOOT_SETTLE_S: Final = 60

# CONF keys for token-bucket Number entities (options-flow persistence
# handled by the Number itself via async_update_entry writeback).
CONF_NM_BUCKET_CAPACITY: Final = "nm_bucket_capacity"
CONF_NM_BUCKET_REFILL_PER_MIN: Final = "nm_bucket_refill_per_min"

# v3.9.7 C4b: Inbound / Safe Word
CONF_NM_SAFE_WORD: Final = "nm_safe_word"
CONF_NM_SILENCE_DURATION: Final = "nm_silence_duration"
DEFAULT_NM_SILENCE_DURATION: Final = 30  # minutes

# =========================================================================
# NM Cycle C (2026-07-20): Per-recipient routing matrix + full dry-run UX +
# DND-bypass + mute shortcut. See PLANNING_nm_cycle_c_routing_matrix.md.
# =========================================================================
# C1: per-recipient routing matrix (dict) and optional per-hazard override.
# Both live under CONF_NM_PERSONS[i]. Absent/empty → legacy severity gate.
CONF_NM_PERSON_ROUTING_MATRIX: Final = "nm_person_routing_matrix"
CONF_NM_PERSON_HAZARD_OVERRIDES: Final = "nm_person_hazard_overrides"
# C3: per-recipient DND-bypass severity set (list[str] persisted, coerced
# to frozenset at read). Default: {"CRITICAL"} preserves v5.26.0.
CONF_NM_PERSON_DND_BYPASS_SEVERITIES: Final = "nm_person_dnd_bypass_severities"
DEFAULT_NM_PERSON_DND_BYPASS_SEVERITIES: Final = ("CRITICAL",)
# C4: mute-shortcut default duration (Number entity rung 3). 0 = no-op.
CONF_NM_MUTE_DEFAULT_DURATION_MINUTES: Final = "nm_mute_default_duration_minutes"
DEFAULT_NM_MUTE_DEFAULT_DURATION_MINUTES: Final = 60
# NM Cycle C-2 (2026-07-22, D2 — operator "Tunable?" answer):
# ADDITIVE-ONLY life-safety promotion. The base NM_LIFE_SAFETY_HAZARDS
# frozenset stays rung-1 code-reviewed (demotion requires code review
# + Tier-3). This options knob PROMOTES additional HazardType tokens
# into life-safety treatment across all 8 NM consumer sites: boot-settle
# exemption, 30s CRITICAL cadence, bucket bypass, DND floor, mute
# exception (initial + repeat), and the router's messaging-channel
# life-safety exception.
#   Kill-switch semantics: empty list = base set only (byte-identical
#   to v5.27.0 Cycle C).
#   Demotion impossible by construction (union, never difference).
CONF_NM_EXTRA_LIFE_SAFETY_HAZARDS: Final = "nm_extra_life_safety_hazards"
DEFAULT_NM_EXTRA_LIFE_SAFETY_HAZARDS: Final = ()
# C4: service name constant.
SERVICE_NM_MUTE_PERSON_CHANNEL: Final = "nm_mute_person_channel"
# Known transport-channel names — used by the mute service for input
# validation AND the combinatorial fixtures. Central definition prevents
# drift with `_channel_health` init (verified alignment 2026-07-20).
# Halo S1b: `_channel_health` also seeds "panels" — deliberately NOT here,
# because panels are house-level (no per-person mute applies to them).
NM_CHANNELS_KNOWN: Final = frozenset(
    {"pushover", "companion", "whatsapp", "imessage", "tts", "lights"}
)

# v3.9.8 C4b+: BlueBubbles/iMessage webhook
WEBHOOK_BB_ID: Final = f"{DOMAIN}_bluebubbles_reply"

# DB retention (days)
RETENTION_NOTIFICATION_LOG: Final = 30

# v3.10.0: Automation Chaining
CONF_AUTOMATION_CHAINS: Final = "automation_chains"

# v3.10.0: Lux trigger thresholds
LUX_DARK_THRESHOLD: Final = 50       # Below = dark (triggers lux_dark)
LUX_BRIGHT_THRESHOLD: Final = 200    # Above = bright (triggers lux_bright)

# v3.10.0: Trigger type constants (M1 subset)
TRIGGER_ENTER: Final = "enter"
TRIGGER_EXIT: Final = "exit"
TRIGGER_LUX_DARK: Final = "lux_dark"
TRIGGER_LUX_BRIGHT: Final = "lux_bright"
AUTOMATION_CHAIN_TRIGGERS_M1: Final = [
    TRIGGER_ENTER, TRIGGER_EXIT, TRIGGER_LUX_DARK, TRIGGER_LUX_BRIGHT,
]

# v3.12.0: M2 Coordinator Signal Triggers
TRIGGER_HOUSE_STATE_PREFIX: Final = "house_state_"
TRIGGER_ENERGY_CONSTRAINT: Final = "energy_constraint"
TRIGGER_SAFETY_HAZARD: Final = "safety_hazard"
TRIGGER_SECURITY_EVENT: Final = "security_event"

# House state values for trigger generation (matches HouseState enum)
HOUSE_STATE_TRIGGER_VALUES: Final = [
    "away", "arriving", "home_day", "home_evening", "home_night",
    "sleep", "waking", "guest", "vacation",
]

# Full trigger list (M1 + M2)
AUTOMATION_CHAIN_TRIGGERS_M2: Final = [
    TRIGGER_ENTER, TRIGGER_EXIT, TRIGGER_LUX_DARK, TRIGGER_LUX_BRIGHT,
    *[f"{TRIGGER_HOUSE_STATE_PREFIX}{s}" for s in HOUSE_STATE_TRIGGER_VALUES],
    TRIGGER_ENERGY_CONSTRAINT,
    TRIGGER_SAFETY_HAZARD,
    TRIGGER_SECURITY_EVENT,
]

# Trigger groups for config flow sub-steps
CHAIN_GROUP_OCCUPANCY: Final = [TRIGGER_ENTER, TRIGGER_EXIT]
CHAIN_GROUP_LIGHT: Final = [TRIGGER_LUX_DARK, TRIGGER_LUX_BRIGHT]
CHAIN_GROUP_HOUSE_STATE: Final = [
    f"{TRIGGER_HOUSE_STATE_PREFIX}{s}" for s in HOUSE_STATE_TRIGGER_VALUES
]
CHAIN_GROUP_COORDINATOR: Final = [
    TRIGGER_ENERGY_CONSTRAINT, TRIGGER_SAFETY_HAZARD, TRIGGER_SECURITY_EVENT,
]

# ============================================================================
# v3.12.0 M3: AI NL Rules
# ============================================================================

CONF_AI_RULES: Final = "ai_rules"
CONF_AI_RULE_TRIGGER: Final = "ai_rule_trigger"
CONF_AI_RULE_PERSON: Final = "ai_rule_person"
CONF_AI_RULE_DESCRIPTION: Final = "ai_rule_description"

# All available trigger types for AI rules (same as M2 full list)
AI_RULE_TRIGGER_OPTIONS: Final = AUTOMATION_CHAIN_TRIGGERS_M2

AI_RULE_PARSING_PROMPT: Final = """You are a Home Assistant automation rule parser.

TASK: Convert a natural language rule into a list of Home Assistant service calls.

ROOM: {room_name}
TRIGGER: When {trigger_label}
RULE: {description}

AVAILABLE ENTITIES IN THIS ROOM:
{entities_json}

REQUIREMENTS:
- Only use entity_ids from the available entities list above.
- Each service call must have: domain, service, target (with entity_id), data.
- Use exact entity_ids as shown — do not invent entity IDs.
- data may be an empty object {{}} if no parameters needed.
- For lights: use color_temp_kelvin (integer), brightness_pct (0-100),
  rgb_color, color_name, transition. Never use light.toggle or switch.toggle.
- For fans: percentage (0-100), preset_mode, oscillating, direction.
- For media_player: volume_level (0.0-1.0), media_content_id,
  media_content_type, source.
- For covers: position, tilt_position (0-100).
- Never control climate (thermostats); name it in "unsupported" instead.

CONDITIONS: only these three kinds exist. Use them when the rule says so:
- {{"type": "after_dark"}}  ("after dark", "when it is dark")
- {{"type": "time_window", "start": "HH:MM", "end": "HH:MM"}}  (local time;
  may cross midnight)
- {{"type": "house_state_in", "states": [...]}}  (house states: away,
  arriving, home_day, home_evening, home_night, sleep, waking, guest,
  vacation)

UNSUPPORTED: if the rule asks for anything you cannot express with the
entities, data keys and conditions above (weather, another room, a sensor
value, a device not in the list, a thermostat), describe it in plain words in
"unsupported". Leave "unsupported" empty only when everything was expressed.

OUTPUT FIELDS:
- actions_json: a JSON array (as a string) of the service calls.
- conditions_json: a JSON array (as a string) of conditions, "[]" if none.
- unsupported: plain text, empty when everything was expressed.
- summary: one short sentence describing the rule.

Output only valid JSON. No explanation text."""

# ============================================================================
# AI-ROOM-RULES-TRUST-REPAIR-1 (PLANNING_unified_room_rules.md): one rule
# record, one compiler (rule_compiler.py), one executor
# (UniversalRoomCoordinator._run_room_rules).
# ============================================================================

# v3.12.0 domain allowlist for rule service calls, now ONE definition read by
# the runtime gate (`UniversalRoomCoordinator._AI_RULE_ALLOWED_DOMAINS`) and
# the compiler (which also drops `climate`: the gate blocks it anyway).
AI_RULE_ALLOWED_DOMAINS: Final = frozenset({
    "light", "switch", "fan", "cover", "climate", "media_player",
    "lock", "scene", "automation", "input_boolean", "input_number",
    "input_select", "input_text", "number", "select", "button",
    "humidifier", "vacuum", "water_heater", "valve",
})

# Rung 2 (CM options, "Rule writing model"): which AI Task entity writes
# rules. Empty = HA's default AI Task entity. Saved rules never call it.
CONF_ROOM_RULES_AI_TASK_ENTITY: Final = "room_rules_ai_task_entity"
DEFAULT_ROOM_RULES_AI_TASK_ENTITY: Final = "ai_task.claude_ai_task"

# Rung 1 (review-gated): triggers whose rules run with the Room Rules switch
# off or Manual Mode on (smoke, leaks, security must always run).
ROOM_RULE_SWITCH_EXEMPT_TRIGGERS: Final = frozenset({
    TRIGGER_SAFETY_HAZARD, TRIGGER_SECURITY_EVENT,
})

# Rung 1: the data keys each domain may carry in a compiled rule. An
# unknown key REJECTS the rule (named in the error), never silently drops.
ROOM_RULE_DATA_KEYS: Final = {
    "light": frozenset({
        "brightness_pct", "color_temp_kelvin", "rgb_color", "color_name",
        "transition",
    }),
    "fan": frozenset({"percentage", "preset_mode", "oscillating", "direction"}),
    "media_player": frozenset({
        "volume_level", "media_content_id", "media_content_type", "source",
    }),
    "cover": frozenset({"position", "tilt_position"}),
    "automation": frozenset({"skip_condition"}),
    "input_number": frozenset({"value"}),
    "input_text": frozenset({"value"}),
    "input_boolean": frozenset(),
    "input_select": frozenset({"option"}),
    "number": frozenset({"value"}),
    "select": frozenset({"option"}),
}

# Rung 1: the AI Task call is wrapped in asyncio.timeout so the form never
# hangs; a timeout is `model_unavailable`, not `parse_failed`.
RULE_PARSE_TIMEOUT_S: Final = 30
# Rung 1: window after a rule action in which a person undoing it by hand
# counts as a reversal (accuracy). 0 = off.
RULE_REVERSAL_WINDOW_S: Final = 120
# Rung 1 (protocol tables, not policy): states a rule target passes through
# or falls into without anyone undoing it. HA drops a call's context after
# 5 s, so these are judged by state, never by context (review B1).
RULE_REVERSAL_IGNORED_STATES: Final = frozenset({
    "opening", "closing", "buffering", "locking", "unlocking", "jammed",
    "unavailable", "unknown",
})
# (domain, service) -> the state the call commands. Reaching it is never a
# reversal, whatever the context. Pairs not listed fall back to context only.
RULE_REVERSAL_TARGET_STATE: Final = {
    ("cover", "open_cover"): "open", ("cover", "close_cover"): "closed",
    ("valve", "open_valve"): "open", ("valve", "close_valve"): "closed",
    ("lock", "lock"): "locked", ("lock", "unlock"): "unlocked",
    ("media_player", "media_play"): "playing",
    ("media_player", "media_pause"): "paused",
    ("media_player", "turn_off"): "off",
    ("vacuum", "start"): "cleaning", ("vacuum", "return_to_base"): "docked",
    ("fan", "turn_on"): "on", ("fan", "turn_off"): "off",
    ("switch", "turn_on"): "on", ("switch", "turn_off"): "off",
    ("light", "turn_on"): "on", ("light", "turn_off"): "off",
    ("input_boolean", "turn_on"): "on", ("input_boolean", "turn_off"): "off",
    ("humidifier", "turn_on"): "on", ("humidifier", "turn_off"): "off",
}
# Rung 1: an enabled, parsed rule this old with evaluations and zero fires
# pages `room_rule_silent`. 0 = off.
RULE_ZERO_FIRE_DAYS: Final = 7
# Rung 1: room memory writes for rule decisions / reversals. False = off.
ROOM_RULE_EPISODE_LOG_PERSIST: Final = True
# Rung 1 kill switch: False = the old two executors (chains, then rules),
# each still through the gate. A test pins True.
ROOM_RULES_UNIFIED_EXECUTOR: Final = True

ROOM_RULE_DECISION_EPISODE_TYPE: Final = "room_rule_decision"
ROOM_RULE_REVERSAL_EPISODE_TYPE: Final = "room_rule_reversal"

# The three condition kinds a rule may carry (D2). Anything else is
# `unsupported` and refuses the save.
ROOM_RULE_CONDITION_TYPES: Final = ("after_dark", "time_window", "house_state_in")

# Every skip name a decision can carry (D6.2). `gate_blocked:<guard>` names
# the guard in `_execute_rule_action`.
ROOM_RULE_SKIP_REASONS: Final = (
    "switch_off", "manual_mode", "person_absent", "condition_false",
    "automation_off", "gate_blocked",
)

# Provider-portable AI Task structure: TEXT fields only (the `object`
# selector was rejected live, FINDING_ai_task_schema_2026_11_13). Parsed
# with the `_extract_findings_list` precedence then json.loads.
ROOM_RULE_STRUCTURE: Final = {
    "actions_json": {
        "selector": {"text": {"multiline": True}},
        "description": (
            "A JSON array (as a string) of Home Assistant service calls. "
            "Each object: domain, service, target (object with entity_id "
            "string or list), data (object, may be {})."
        ),
    },
    "conditions_json": {
        "selector": {"text": {"multiline": True}},
        "description": (
            "A JSON array (as a string) of conditions, \"[]\" when none. "
            "Kinds: after_dark; time_window (start, end HH:MM); "
            "house_state_in (states list)."
        ),
    },
    "unsupported": {
        "selector": {"text": {}},
        "description": (
            "Plain words naming anything the rule asked for that cannot be "
            "expressed. Empty when everything was expressed."
        ),
    },
    "summary": {
        "selector": {"text": {}},
        "description": "One short sentence describing the rule.",
    },
}

# ============================================================================
# v3.10.1 Census v2: Event-Driven Sensor Fusion
# ============================================================================

# Master enable/disable
CONF_ENHANCED_CENSUS: Final = "enhanced_census"

# Hold/decay timing (defaults in seconds, configurable via UI in minutes)
CONF_CENSUS_HOLD_INTERIOR: Final = "census_hold_interior"
CONF_CENSUS_HOLD_EXTERIOR: Final = "census_hold_exterior"
# H3 (2026-07-13): kill switch for BLE-cancel of unrecognized camera
# detections. Default True (preserves current behavior). When False, the
# Step-3 per-area subtraction in
# camera_census._get_unrecognized_camera_count is skipped — resident
# phones no longer excuse unrecognized camera detections in the same
# area. Read LIVE per tick via the same options-read pattern as
# CONF_CENSUS_HOLD_INTERIOR.
CONF_CENSUS_BLE_CANCEL_ENABLED: Final = "census_ble_cancel_enabled"
DEFAULT_CENSUS_BLE_CANCEL_ENABLED: Final = True
# v5.9.0 D-C: interior hold reduced from 15 -> 3 minutes. With v5.9.0 D-B
# sustain-before-latch removing the thoroughfare-handoff spike source, the
# hold only needs to survive mmWave still-body gaps (seconds to a few minutes),
# not transient dropouts. 3 minutes preserves dwell tolerance without
# amplifying spurious peaks for 15+ minutes.
DEFAULT_CENSUS_HOLD_INTERIOR_MINUTES: Final = 3
DEFAULT_CENSUS_HOLD_EXTERIOR_MINUTES: Final = 5
# RETIRED v5.80.0 (CENSUS-ACCURACY-1 D1): decay separation chose property-zone
# instant-drop (INV-DECAY-HONEST) over the house post-hold linear-decay slope
# that was this constant's sole reader. KEPT as an available tunable if a
# bounded-decay shape is ever revisited (decay shape is a policy choice, not a
# law) — retired-available, NOT dead-and-deletable. No current readers; do not
# add one without revisiting D1.
CENSUS_DECAY_STEP_SECONDS: Final = 300  # retired v5.80.0, available if bounded decay returns

# v5.9.0 D-B: sustain-before-latch window. A fresh_count HIGHER than the
# stored peak only latches after this many seconds of sustained observation,
# preventing a thoroughfare-handoff spike (~5-15s tail overlap) from pinning
# an inflated peak for the full hold + decay window. Downward moves stay
# instant. Plain constant per Configurability-Clarity (no CONF key, no
# Number entity, no options-flow field).
CENSUS_PEAK_SUSTAIN_SECONDS: Final = 15

# Event-driven census
CENSUS_EVENT_DEBOUNCE_SECONDS: Final = 30  # v4.2.8: was 5s, increased to reduce DB write burst from camera events

# Face recognition window (how long a Frigate face match stays "active")
CENSUS_FACE_RECOGNITION_WINDOW_SECONDS: Final = 1800  # 30 minutes

# CENSUS-BLE-OVER-FACE-1 (rung 1, review-only): the census stale-face latch
# guard (camera_census._get_face_recognized_person_names) also drops a face
# for a person the BLE-leads rule overruled (person_state_for_trust ->
# not_home). The operator toggle is the existing switch BLE Leads Home/Away;
# this flag only lets a reviewer revert THIS site to raw person.state without
# turning the whole rule off. False = raw read exactly as before (the helper
# is never called). Read as a module attribute at call time.
CENSUS_FACE_LATCH_FOLLOWS_BLE_LEADS: Final = True

# FRIGATE-FACE-MISLABEL-OJI-1 (PLANNING_face_trust_home_rule_and_zone_edges.md
# §3.1, operator 2027-01-01: "a face counts a person only while their person.*
# is home", "Strict everywhere"). Rung 1: an identity-safety rule, changing it
# should need review. True = at every face-trust site (census face latch and
# its sighting hint, interior body cancel, egress identity attach, perimeter
# D10.5 known-person demote, perimeter "Identified: X" naming) a face label
# naming a TRACKED RESIDENT counts only while `person_state_for_trust` reads
# exactly `home` for that resident (missing / unknown / unavailable /
# not_home / any named zone / BLE-overruled home are not home). Known face
# guests (no person.*) keep the pre-rule behaviour. KILL SWITCH: False =
# develop behaviour at every site, byte-identical (raw not_home / overrule
# veto, fail-open on a missing person, no double-subtraction skip, no naming
# skip). Read as a module attribute at call time.
FACE_TRUST_REQUIRES_HOME: Final = True

# ICLOUD3-STATZONE-PRESENCE-AUDIT-1 (same plan §3.4, D4b). The security
# coordinator's `not_home -> <named zone>` "approaching" expected arrival
# (30 min, person-agnostic alarm sanction) is added only when the person's own
# GPS fix on that edge (`latitude` / `longitude` attributes of the new
# person state) lies within this many km of the HA home location
# (`hass.config.latitude/longitude`). Rung 1: alarm-sanction geometry, review
# to change. Default 2 km: a zone at the end of the street, under five
# minutes' drive; every iCloud3 stationary zone seen in the 12-22..01-01
# audit was >= 10,700 km away. KILL SWITCH: <= 0 turns the approach branch
# OFF (no expected arrival on any zone entry); no fix on the edge also adds
# nothing.
SECURITY_APPROACH_ZONE_MAX_KM: Final = 2.0

# WiFi guest VLAN detection
CONF_GUEST_VLAN_SSID: Final = "guest_vlan_ssid"
DEFAULT_GUEST_VLAN_SSID: Final = ""  # Empty = auto-detect via is_guest flag

# v4.6.2.2: Guest mode false-positive hardening
# Persistence: how long an unidentified person must be seen before guest mode fires
CONF_GUEST_MODE_PERSISTENCE_SECONDS: Final = "guest_mode_persistence_seconds"
DEFAULT_GUEST_PERSISTENCE_SECONDS: Final = 300  # 5 min; set 0 to disable
# Confidence gate: minimum census confidence level required to fire guest mode
CONF_GUEST_MODE_REQUIRE_CONFIDENCE: Final = "guest_mode_require_confidence"
DEFAULT_GUEST_REQUIRE_CONFIDENCE: Final = "medium"  # blocks low/none confidence

# v5.7.0 WS-A3: configurable grace + sleep-exemption for the LOST-admitted
# AWAY veto path β. v4.7.14 path α (ACTIVE-only) is unchanged.
#
# Grace prevents a tracker that JUST went LOST from immediately forcing AWAY
# during normal in-house BLE flap (phone walked out of scanner range for a
# few minutes). After the grace elapses AND the house is empty of indoor
# evidence (no indoor zone occupied + census==0 + no unidentified), path β
# is permitted to force AWAY.
#
# Sleep-exempt: a sleeping resident's phone can be off / dead / in airplane
# mode for hours. During SLEEP / HOME_NIGHT / WAKING, path β is suppressed
# regardless of grace elapsed when sleep-exempt is True (the operator-safe
# default). Set False only if you do not have anyone whose phone dies
# overnight.
CONF_LOST_AWAY_GRACE_MIN: Final = "lost_away_grace_min"
DEFAULT_LOST_AWAY_GRACE_MIN: Final = 60  # minutes
CONF_LOST_AWAY_SLEEP_EXEMPT: Final = "lost_away_sleep_exempt"
DEFAULT_LOST_AWAY_SLEEP_EXEMPT: Final = True
# v5.7.0 fix-up FIX-2b — indoor-clear debounce. Path β may only fire after
# `any_indoor_zone_occupied == False` has been observed for this many
# CONSECUTIVE inference ticks. Protects against a single-tick mmWave
# dropout (or grace=0 misconfig) force-AWAYing a present-but-still
# resident. Default 3 ticks (~30-60s depending on tick cadence).
CONF_LOST_AWAY_INDOOR_CLEAR_TICKS: Final = "lost_away_indoor_clear_ticks"
DEFAULT_LOST_AWAY_INDOOR_CLEAR_TICKS: Final = 3

# Phone manufacturer allowlist (OUI values from UniFi device_tracker)
PHONE_MANUFACTURERS: Final = frozenset({
    "Apple, Inc.",
    "Samsung Electronics Co.,Ltd",
    "Google, Inc.",
    "OnePlus Technology (Shenzhen) Co., Ltd",
    "Huawei Technologies Co.,Ltd",
    "Xiaomi Communications Co Ltd",
    "Motorola Mobility LLC, a Lenovo Company",
    "LG Electronics",
    "Sony Mobile Communications Inc",
    "OPPO",
    "vivo Mobile Communication Co., Ltd.",
    "Nothing Technology Limited",
    "Fairphone",
})
# Hostname patterns for phones with randomized MACs (empty OUI).
# Modern phones use private MAC addresses, stripping the OUI.
# Matching by hostname is the fallback — case-insensitive prefix match.
PHONE_HOSTNAME_PREFIXES: Final = (
    "iphone", "galaxy", "pixel", "oneplus", "huawei",
    "xiaomi", "redmi", "poco", "motorola", "nothing", "fairphone",
    "oppo", "vivo", "realme",
)
# OUI manufacturers that make ONLY phones (safe to match by OUI alone).
# Samsung is excluded because Samsung TVs share the same OUI.
# For Samsung phones, hostname fallback ("galaxy") is used instead.
PHONE_ONLY_MANUFACTURERS: Final = frozenset({
    "Apple, Inc.",
    "Google, Inc.",
    "OnePlus Technology (Shenzhen) Co., Ltd",
    "Huawei Technologies Co.,Ltd",
    "Xiaomi Communications Co Ltd",
    "Motorola Mobility LLC, a Lenovo Company",
    "Sony Mobile Communications Inc",
    "Nothing Technology Limited",
    "Fairphone",
})
# How recently a phone must have appeared on the SSID to count as a guest.
# Phones present longer than this are treated as residents (family devices) or
# stale IoT devices that happen to share the guest VLAN and reconnect
# periodically. Cameras still catch long-staying guests via
# camera_unrecognized count.
#
# 2026-07-26: tightened from 24 -> 4 hours. Attribute wifi_guest_floor was
# reading 1-2 on an empty house because stale/IoT guest-VLAN devices with
# phone-like hostnames reconnect within a 24h window. A genuine guest's
# phone appears in the last few hours of a visit, not the last day.
WIFI_GUEST_RECENCY_HOURS: Final = 4
# Infrastructure device hostname prefixes — devices that are definitely NOT
# guest personal devices on a shared entertainment SSID. Everything that
# doesn't match these (and isn't a tablet) is a potential guest phone.
# Case-insensitive prefix match.
NON_GUEST_HOSTNAME_PREFIXES: Final = (
    "samsung",          # Samsung TVs (Galaxy phones use "Galaxy-*" or custom names)
    "homepod",          # Apple HomePods
    "wiim",             # WiiM speakers
    "sonos",            # Sonos speakers
    "trc-",             # URC universal remotes (TRC-1480 etc.)
    "urc",              # URC remotes (alternative naming)
    "espressif",        # ESP-based IoT devices
    "esp-", "esp_",     # ESP hostname variants
    "shelly",           # Shelly switches/sensors
    "tasmota",          # Tasmota-flashed devices
    "tuya",             # Tuya IoT
    "armcrest", "amcrest",  # Amcrest cameras
    "reolink",          # Reolink cameras
    "dahua",            # Dahua cameras
    "g3-", "g4-", "g5-",   # Ubiquiti cameras (G3/G4/G5 Instant)
    "envoy",            # Enphase Envoy
    "enphase",          # Enphase devices
    "ubiquiti", "unifi",    # Ubiquiti network gear
    # 2026-07-26: broaden IoT coverage for shared-VLAN false positives.
    "roku",             # Roku streaming devices
    "chromecast", "google-home", "google-nest", "nest-",  # Google/Nest IoT
    "echo-", "alexa",   # Amazon Echo/Alexa
    "hue-", "philips-hue",  # Hue hubs
    "roomba", "irobot",     # iRobot vacuums
    "lg-",              # LG appliances / TVs beyond samsung
    "vizio",            # Vizio TVs
    "smartthings",      # SmartThings hubs
)
# Tablet hostname prefixes — excluded from phone-only guest counting.
# Guests may bring tablets but we count phones (1 per person) for accuracy.
TABLET_HOSTNAME_PREFIXES: Final = (
    "ipad",
)

# ============================================================================
# v3.22.0: CROSS-COORDINATOR SIGNAL RESPONSE CONFIG KEYS (all default OFF)
# ============================================================================
# These toggles control whether coordinators react to cross-system signals.
# Stored in Coordinator Manager entry options, read via BaseCoordinator._get_signal_config().

# ============================================================================
# v4.6.2 D5/D6: Routine Awareness config keys
# ============================================================================

# D6: Notification mode select (silent | weekly_digest | event)
CONF_ROUTINE_CHANGE_NOTIFICATION_MODE: Final = "routine_change_notification_mode"

# D6: Event-mode cooldown (days per cell before re-notifying)
CONF_ROUTINE_EVENT_COOLDOWN_DAYS: Final = "routine_event_cooldown_days"

# D6: Minimum severity floor (v4.6.6: 0=INFO, 1=WARNING, 2=ADVISORY,
# 3=ALERT, 4=CRITICAL — AnomalySeverity IntEnum expanded from 3 to 5
# buckets in v4.6.6 so ADVISORY/ALERT persist as distinct values)
CONF_ROUTINE_EVENT_MIN_SEVERITY: Final = "routine_event_min_severity"

# D6: Advanced tunables for D4 JS-divergence algorithm
CONF_ROUTINE_REGIME_BASELINE_WINDOW_DAYS: Final = "routine_regime_baseline_window_days"
CONF_ROUTINE_REGIME_RECENT_WINDOW_DAYS: Final = "routine_regime_recent_window_days"

# v4.6.2 D3: PersonLikelyNextRoomSensor cell-staleness window (days).
# Promoted to const.py in Part 2 fix-up B-LOW-3 so __init__.py and
# number.py share a single named Final (the string value is the
# persisted options key + drives entity unique_id — must remain
# byte-identical).
CONF_BAYESIAN_CELL_STALENESS_DAYS: Final = "bayesian_cell_staleness_days"

CONF_HVAC_ON_HAZARD_STOP_FANS: Final = "hvac_on_hazard_stop_fans"
CONF_HVAC_ON_HAZARD_EMERGENCY_HEAT: Final = "hvac_on_hazard_emergency_heat"
CONF_SECURITY_ON_HAZARD_UNLOCK_EGRESS: Final = "security_on_hazard_unlock_egress"
CONF_SECURITY_ON_ARRIVAL_ADD_EXPECTED: Final = "security_on_arrival_add_expected"
CONF_ENERGY_ON_HAZARD_SHED_LOADS: Final = "energy_on_hazard_shed_loads"
CONF_MUSIC_ON_HAZARD_STOP: Final = "music_on_hazard_stop"
CONF_MUSIC_ON_ARRIVAL_START: Final = "music_on_arrival_start"
CONF_MUSIC_ON_SECURITY_STOP: Final = "music_on_security_stop"

# ============================================================================
# Arc step 8 (PLANNING_identity_actions_v6.md §5.1-§5.3, D1): person profiles.
# ============================================================================
# House master for arrival actions (music + welcome scene). Rung 2 (CM
# Signal Responses form, relabelled "Arrival actions"). Day 1 = ON: the
# consumer reads options.get(CONF_MUSIC_ON_ARRIVAL_START, DEFAULT_...) and the
# form default is the same value, so an install that never saved it reads on
# with no migration. A stored False is respected. False = no intents.
DEFAULT_MUSIC_ON_ARRIVAL_START: Final = True

# CM entry options key holding every profile, keyed by the person.* entity id
# from person_ids.tracked_person_entity_id (one id rule). Saved by the People
# step; never reloads the CM (OPTIONS_RELOAD_SUPPRESS_KEYS + _NO_LIVE_ATTR_KEYS).
CONF_PERSON_PROFILES: Final = "person_profiles"

# Profile field keys (one store, §5.1). Rooms are stored by room config
# entry_id (registry, not names). Owners are derived, never stored.
PROFILE_ROOMS_BEDROOM: Final = "rooms_bedroom"
PROFILE_ROOMS_BATHROOM: Final = "rooms_bathroom"
PROFILE_AUTO_MUSIC: Final = "auto_music"
PROFILE_AUTO_SCENE: Final = "auto_scene"
PROFILE_MUSIC_DEFAULT: Final = "music_default"
PROFILE_MUSIC_VOLUME: Final = "music_volume"
PROFILE_MUSIC_VARY_TIME: Final = "music_vary_time"
PROFILE_MUSIC_DAY: Final = "music_day"
PROFILE_MUSIC_EVENING: Final = "music_evening"
PROFILE_MUSIC_VARY_ROOM: Final = "music_vary_room"
PROFILE_MUSIC_BY_ROOM: Final = "music_by_room"
PROFILE_WELCOME_SCENE: Final = "welcome_scene"
# Garage arc completion B2b / B2d (rung 2, People step "My garage" section).
# garage_doors: cover entity ids the person's car uses; unset = every
# configured garage door (auto-open needs exactly one effective door, T6).
# in_car_entities: this person's in-car evidence entities (binary_sensor /
# sensor / input_boolean); unset = CONF_PERSON_IN_CAR_ENTITIES by device.
# car_bluetooth: the car's Bluetooth name(s) / address(es) matched inside an
# Android connection sensor's GARAGE_BT_CONNECTED_ATTR list; empty = such a
# sensor never reads in-car. Lists of strings, never bool-coerced.
PROFILE_GARAGE_DOORS: Final = "garage_doors"
PROFILE_IN_CAR_ENTITIES: Final = "in_car_entities"
PROFILE_CAR_BLUETOOTH: Final = "car_bluetooth"
# phone_trackers (B2a, orchestrator constraint 2026-12-20): extra phone
# device_trackers URA reads for this person IN ADDITION to the HA
# `person.*` device_trackers, so an iCloud3 tracker is linked inside URA and
# never added to the HA person (that would change HA's own home/away
# resolution for every coordinator). Registry-validated at save: platform
# in GARAGE_PROFILE_TRACKER_PLATFORMS. The v9 dashboard hand map
# (scripts/ura_v9/house.py places_tracker_person) can later be derived from
# this field.
PROFILE_PHONE_TRACKERS: Final = "phone_trackers"
GARAGE_PROFILE_TRACKER_PLATFORMS: Final = frozenset({"icloud3", "mobile_app"})
# An iCloud3 tracker carries this attribute naming the HA-app tracker it
# mirrors (B0 §0 finding 2: `location_source: MobApp`). When that app
# tracker is already in the person's set, the iCloud3 tracker is the SAME
# evidence source and is dropped from the GPS list (one series, no mirror).
GARAGE_ICLOUD3_MIRROR_ATTR: Final = "mobile_app"

# Per-person music volume (rung 2, People step NumberSelector). 0.30 default;
# the form bounds it to 0.05-1.0. The play-time value is this x the room's
# CONF_ROOM_MEDIA_VOLUME_SCALE, clamped 0..1 (D2).
PROFILE_MUSIC_VOLUME_DEFAULT: Final = 0.30
PROFILE_MUSIC_VOLUME_MIN: Final = 0.05
PROFILE_MUSIC_VOLUME_MAX: Final = 1.0

# §5.3 fallback if the D1 B0 live spike finds MediaSelector unusable for MA
# (ids not playable on another MA player, no playlists in the browse tree, or
# the options flow refuses a value without entity_id). Rung 1: flipping it is
# a reviewed decision recorded in the README. False = MediaSelector only.
# True = each music pick also gets a text field "or paste a Music Assistant
# URI" (e.g. library://playlist/12), stored as the pick's media_content_id
# with PEOPLE_MUSIC_URI_CONTENT_TYPE.
PEOPLE_MUSIC_URI_FALLBACK_ENABLED: Final = False
# UNVERIFIED until D1 B0: the media_content_type to pair with a pasted MA URI.
PEOPLE_MUSIC_URI_CONTENT_TYPE: Final = "music"

# Room suggestions in the People step description (display only, never
# stored). Rung 1: a lookback window and read bound on person_visits, plus
# how many rooms to name.
PEOPLE_SUGGEST_LOOKBACK_DAYS: Final = 30
PEOPLE_SUGGEST_MAX_VISITS: Final = 5000
PEOPLE_SUGGEST_TOP_N: Final = 3

# D6 episode types (registered in MEMORY_EPISODE_TYPES below).
ARRIVAL_MUSIC_EPISODE_TYPE: Final = "arrival_music"
WELCOME_SCENE_EPISODE_TYPE: Final = "welcome_scene"

# How the room entry path's welcome-scene attempt ended (§5.5). Passed to
# MusicFollowing.note_arrival_scene_result so the engine records
# scene_applied / scene_skipped_hold / scene_skipped_unavailable. "error" =
# the scene branch raised (per-light path ran).
ARRIVAL_SCENE_RESULT_APPLIED: Final = "applied"
ARRIVAL_SCENE_RESULT_HOLD: Final = "hold"
ARRIVAL_SCENE_RESULT_UNAVAILABLE: Final = "unavailable"
ARRIVAL_SCENE_RESULT_ERROR: Final = "error"
# D3 review B2: the welcome scene read unavailable / error and the entry path
# retried the room's own slot scene once. ``fallback_applied`` = the slot
# scene ran (scene_fallback_slot); ``fallback_failed`` = no slot scene, or it
# is missing / unavailable / raised too (scene_fallback_failed; per-light path).
ARRIVAL_SCENE_RESULT_FALLBACK_APPLIED: Final = "fallback_applied"
ARRIVAL_SCENE_RESULT_FALLBACK_FAILED: Final = "fallback_failed"

# ---------------------------------------------------------------------------
# Arc step 8 D2-D4 engine knobs (PLANNING_identity_actions_v6.md §9). All rung
# 1 (module constant, reviewed change): each decides whether step 8 starts,
# stops or pauses someone's music, so a change needs review.
# ---------------------------------------------------------------------------
# One window for the music wait and the scene window (operator "15 min").
# 0 = no intent ever opens (arrival kill switch below the master).
ARRIVAL_WINDOW_S: Final = 900
# A target room occupied at least this long before the arrival, with the
# arriving person not placed in it, blocks the start (operator rule B: "8 min
# kept as backstop for phoneless guests"). 0 = backstop off.
ARRIVAL_OCCUPIED_BACKSTOP_S: Final = 480
# Guests detected = house state ``guest`` OR the comfort census reading at
# least this many unidentified people. Orchestrator default from D0b
# (AUDIT_step8_d0b_2026_11_15.md): the arriving resident's own body often
# reads unidentified at the edge (7 of 77 arrivals with no guest), so one
# unidentified person can be the arriver. 1 = the plan's original ">= 1".
ARRIVAL_GUEST_UNIDENTIFIED_MIN: Final = 2
# After a welcome scene, how long the layer has to place the owner in the
# room before it counts scene_unconfirmed (counting only).
ARRIVAL_SCENE_CONFIRM_S: Final = 120
# One start per person per action per this long (door bounce).
ARRIVAL_MIN_GAP_S: Final = 3600
# Ground-truth windows: the started player must read playing within VERIFY;
# REVERSAL bounds the stopped_then_arrived watch after a window-end stop.
ARRIVAL_VERIFY_S: Final = 20
ARRIVAL_REVERSAL_S: Final = 120
# Step 8's own flap filter (§5.4 gate 3b): P's last departure must be at
# least this long before the arrival. 0 = flags only: every GPS flap
# (home -> not_home -> home inside a minute, counted=True) then starts music,
# and the D6 restore rule (no departure seen, unknown/unavailable -> home)
# is off too.
ARRIVAL_MIN_AWAY_S: Final = 900
# How far back gate 3b reads persisted person_departure / person_arrival rows
# after a restart (30 d). 0 = no DB fallback.
ARRIVAL_DEPARTURE_DB_LOOKBACK_S: Final = 2592000
# Margin added to the stamped room's occupancy_timeout for the departure wait.
ARRIVAL_DEPARTURE_VACANCY_WAIT_S: Final = 300
# False = no departure pause.
ARRIVAL_MUSIC_DEPARTURE_PAUSE: Final = True
# Ownership (orchestrator default 2026-11-15, replacing B0 branch "neither",
# pending operator confirmation): music is "ours" from a successful start
# until any write to the played entity whose HA context music following did
# not create (MusicFollowing._ura_ctx_ids: the start, stop, pause and every
# transfer call). A write from any other context (phone, Spotify, MA UI,
# button, a user service call, AND the device's own later updates, e.g. a
# track change, which HA stamps with a fresh context 5 s after a call) ends
# it. Optional extra check: the attribute named here (e.g.
# "media_content_id") must also still equal its value at the start; both
# conditions must hold. None = the context rule alone.
ARRIVAL_OURS_ATTR: Final = None
# Attribute-only writes that change nothing but these keys do not end
# ownership (a position tick is not a change of what plays). Rung 1.
ARRIVAL_OWNERSHIP_IGNORED_ATTRS: Final = frozenset({"media_position", "media_position_updated_at"})
# Bound on the remembered music-following context ids (oldest out). A device
# echo arrives within HA's 5 s context window, so a few hundred is ample.
MF_URA_CONTEXT_IDS_MAX: Final = 256
# The window-end move-log read starts this long before the arrival when the
# person coordinator has no update_interval (its live interval is 30 s).
ARRIVAL_PC_INTERVAL_FALLBACK_S: Final = 30
# Review B-L6: the arrival episode writer's own switch (rows feed the restart
# sweep, the trip-wires and writer health). False = no arrival rows.
ARRIVAL_EPISODE_LOG_PERSIST: Final = True
# Review B-M2: hass.data[DOMAIN] key read by writer health
# (MEMORY_WRITER_HEALTH_SWITCH_GATED_TYPES); truthy only while the arrival
# master is on and at least one profile has auto_music or auto_scene.
ARRIVAL_ACTIONS_OPTED_IN_HASS_KEY: Final = "arrival_actions_opted_in"
# How far past the window the restart sweep looks for unended intents.
ARRIVAL_RESTART_SWEEP_EXTRA_S: Final = 3600
# Trip-wire thresholds (§7). 0 = that trip-wire off.
ARRIVAL_TRIPWIRE_WINDOW_S: Final = 604800
ARRIVAL_ACTION_ZERO_MIN_INTENTS: Final = 10
ARRIVAL_STOP_PREMATURE_NM: Final = 3
ARRIVAL_GUEST_BLOCK_NM_SHARE: Final = 0.5
ARRIVAL_GUEST_BLOCK_MIN_INTENTS: Final = 10
ARRIVAL_CENSUS_UNAVAILABLE_NM: Final = 3
ARRIVAL_ENTRY_MISSED_NM: Final = 3
ARRIVAL_FAILING_NM: Final = 3
ARRIVAL_FAILING_WINDOW_S: Final = 86400

# ============================================================================
# Cold-boot away-actuation storm mitigation — module-level constants only.
# NO CONF_* / NO Number entity. Tunables are intentionally compile-time so
# the gate has the strongest possible "can never suppress forever" guarantee
# (Predicate B failsafe). See PLANNING_cold_boot_away_actuation_storm_mitigation.md.
# ============================================================================
# Failsafe timeout: even if no "real input" arrives, both boot-settle gates
# (presence dispatch + HVAC first decision cycle) release after this many
# seconds. Bounds the maximum delay of actuation post-boot.
BOOT_SETTLE_TIMEOUT_SECONDS: Final = 60
# Predicate A: minimum number of "real" inputs (census_count, or any zone
# occupied, or non-startup trigger) required to count as the first real
# compute. Currently 1 — present so a future cycle can raise the bar without
# a magic number proliferating through presence.py.
BOOT_SETTLE_MIN_INPUTS: Final = 1


# ============================================================================
# RECONCILE-ON-RETURN (v5.8.0 — D2 of offline-actuator visibility + recovery)
# ============================================================================
#
# Per-room ActuatorReconciler re-asserts a room's LIVE-computed desired state
# for a single light/fan entity when it transitions unavailable -> available.
# Constants per PLANNING_reconcile_on_return.md §3.6. All RAM-only / no DB.

# Per-entity debounce: suppress a re-assert within this many seconds of the
# entity's prior available->unavailable->available cycle. Suppresses fast WiFi
# roam flap; an order of magnitude under typical occupancy hold times.
RECONCILE_DEBOUNCE_SECONDS: Final = 15
# Per-entity rolling-hour reconcile cap.
RECONCILE_MAX_PER_HOUR: Final = 6
# Diagnostic ring bound (recent_reconciles).
RECONCILE_RING_SIZE: Final = 10
# D2.7 per-room cross-entity coalesce window: after the first available edge in
# a room, collect siblings for this many seconds then run ONE resolver pass.
RECONCILE_COALESCE_WINDOW_SECONDS: Final = 2.5
# D2.7 post-boot-settle grace: after _boot_settle_done flips True, ignore
# available transitions as reconcile triggers for this many seconds.
RECONCILE_POST_BOOT_GRACE_SECONDS: Final = 10
# D2.11 flap quarantine: per-entity availability-transition count within
# RECONCILE_FLAP_WINDOW_SECONDS that trips quarantine. Keyed on transitions
# (not reconciles) so it trips before the 6/hr cap can mask the problem.
RECONCILE_FLAP_THRESHOLD: Final = 4
# D2.11 rolling window over which flap transitions accumulate.
RECONCILE_FLAP_WINDOW_SECONDS: Final = 120
# D2.11 continuous-available duration (zero transitions) required to release
# from quarantine. 5x the entry window makes enter/exit hysteresis inherent.
# Release is stability-proven, NOT bare-timer.
RECONCILE_FLAP_STABILITY_SECONDS: Final = 600
# D2.12 named-bucket triples the flap_sensitivity config-flow dropdown maps to.
# NOT operator-facing raw seconds. (THRESHOLD, WINDOW, STABILITY).
RECONCILE_FLAP_SENSITIVITY_BUCKETS: Final = {
    "relaxed": (6, 180, 900),
    "normal": (4, 120, 600),
    "aggressive": (3, 90, 450),
}
# D2.12 config-flow field key for the per-room flap-sensitivity dropdown.
CONF_FLAP_SENSITIVITY: Final = "flap_sensitivity"
# States that mean an entity is NOT providing real data. Mirrors the
# _UNAVAILABLE_STATES frozenset in occupancy_substrate.py (promoted here so the
# reconciler shares one canonical definition).
RECONCILE_UNAVAILABLE_STATES: Final = frozenset({"unavailable", "unknown"})


# ============================================================================
# OPTIMIZATION COORDINATOR (Phase 1 — v4.7.34 candidate)
# ============================================================================
#
# Six-rung autonomy ladder (operator-final 2026-06-08). Ship default = L1
# (Shadow / dry-run): logs the action it WOULD take + the predicted effect,
# scored against actual outcomes, ZERO real actuation until the operator
# dials L2+.
#
# L0 advisory          → notify only, no action proposed for dispatch
# L1 shadow            → emit intent + predicted effect, NO dispatch (DEFAULT)
# L2 reversible_device → allowlisted device actuation; NO config writes
# L3 propose_config    → config writes, veto window ≥30s, ±20% numeric clamp
# L4 immediate_config  → config writes, no veto window, ±20% numeric clamp
# L5 unbounded         → kill-switch only; no allowlist, no clamp, no veto

OPTIMIZER_LEVEL_ADVISORY: Final = "advisory"
OPTIMIZER_LEVEL_SHADOW: Final = "shadow"
OPTIMIZER_LEVEL_REVERSIBLE_DEVICE: Final = "reversible_device"
OPTIMIZER_LEVEL_PROPOSE_CONFIG: Final = "propose_config"
OPTIMIZER_LEVEL_IMMEDIATE_CONFIG: Final = "immediate_config"
OPTIMIZER_LEVEL_UNBOUNDED: Final = "unbounded"

OPTIMIZER_AUTONOMY_LEVELS: Final = [
    OPTIMIZER_LEVEL_ADVISORY,
    OPTIMIZER_LEVEL_SHADOW,
    OPTIMIZER_LEVEL_REVERSIBLE_DEVICE,
    OPTIMIZER_LEVEL_PROPOSE_CONFIG,
    OPTIMIZER_LEVEL_IMMEDIATE_CONFIG,
    OPTIMIZER_LEVEL_UNBOUNDED,
]

# Numeric ordering for clamps / `min(...)` comparisons.
OPTIMIZER_LEVEL_RANK: Final = {
    OPTIMIZER_LEVEL_ADVISORY: 0,
    OPTIMIZER_LEVEL_SHADOW: 1,
    OPTIMIZER_LEVEL_REVERSIBLE_DEVICE: 2,
    OPTIMIZER_LEVEL_PROPOSE_CONFIG: 3,
    OPTIMIZER_LEVEL_IMMEDIATE_CONFIG: 4,
    OPTIMIZER_LEVEL_UNBOUNDED: 5,
}

# Matrix gate CONF_* keys (CM-entry options).
CONF_OPTIMIZER_AUTONOMY_LEVEL: Final = "optimizer_autonomy_level"
CONF_OPTIMIZER_KILL_SWITCH: Final = "optimizer_kill_switch"
CONF_OPTIMIZER_DIMENSION_AUTONOMY: Final = "optimizer_dimension_autonomy"
CONF_OPTIMIZER_CONFIDENCE_GATE: Final = "optimizer_confidence_gate"
CONF_OPTIMIZER_RATE_CAP_PER_HOUR: Final = "optimizer_rate_cap_per_hour"
CONF_OPTIMIZER_QUIET_HOURS_SOURCE: Final = "optimizer_quiet_hours_source"
# Pillar B D2/D6: confirm-guard pending escalation key. Lives on CM
# entry options. Holds the *requested* rung when an L0/L1 → L2+ jump
# is in flight; cleared by the confirm or cancel button, or by kill
# switch ENGAGE. The coordinator NEVER reads this key (effective_level
# continues to consult CONF_OPTIMIZER_AUTONOMY_LEVEL only).
CONF_OPTIMIZER_PENDING_AUTONOMY_LEVEL: Final = "optimizer_pending_autonomy_level"

DEFAULT_OPTIMIZER_AUTONOMY_LEVEL: Final = OPTIMIZER_LEVEL_SHADOW
DEFAULT_OPTIMIZER_KILL_SWITCH: Final = False
DEFAULT_OPTIMIZER_CONFIDENCE_GATE: Final = 0.7
DEFAULT_OPTIMIZER_RATE_CAP_PER_HOUR: Final = 12

# v5.2.2 — Post-mortem hardening for the v5.2.1 DB write-queue saturation
# incident. The cycle now batches persistence (1 DB write per tier) and
# fires the sensor-refresh signal ONCE per cycle. These constants bound
# pathological cycle costs and defend against the boot-storm
# Sensor-Health flood that triggered the outage.
#
# Sane upper bound for findings per cycle. Anything larger gets truncated
# (highest-severity-first) with a WARNING — protects the write queue
# regardless of dimension count.
OPTIMIZER_MAX_FINDINGS_PER_CYCLE: Final = 100
# Skip the first N cycles after coordinator start so the cold-boot
# unavailable-sensor sweep can't dump a Sensor-Health flood into the
# write queue. Slow cloud devices (e.g. Hue / cloud-bound sensors)
# can take several cycles (~15 min) to settle after a cold boot —
# review of the v5.2.2 outage flagged 1 cycle as too low.
OPTIMIZER_BOOT_SETTLE_CYCLES: Final = 3
# Defense in depth: if MORE than this fraction of rooms have any
# configured sensor currently `unavailable` / `unknown`, treat the cycle
# as a boot-storm and SKIP persistence/dispatch entirely (only the META
# sentinel persists). 0.5 = "half the house is unavailable".
OPTIMIZER_BOOT_STORM_ROOM_FRACTION: Final = 0.5

# v5.4 D2d — Shadow Accuracy validator (predicted_effect → observed_effect)
# for the OC's OWN shadow decisions (NOT the v5.3.0 Pillar-4 Bayesian
# prediction-vs-actual reader). A shadow-mode finding whose predicted_effect
# was emitted gets its observed_effect populated `OPTIMIZER_SHADOW_OBSERVE_
# DELAY_S` seconds later by a lightweight per-cycle validator running INSIDE
# the existing 5-min tick (no new timer). The rolling % is computed over
# `OPTIMIZER_SHADOW_ACCURACY_WINDOW_DAYS` and reports `warming_up` until at
# least `OPTIMIZER_SHADOW_ACCURACY_MIN_SAMPLES` have landed.
# v1 scoring scope: COMFORT + OCCUPANCY_ACCURACY only (clean oracles).
# Other dimensions emit observed_effect with match=None ("unscorable").
OPTIMIZER_SHADOW_OBSERVE_DELAY_S: Final = 900  # 15 min
OPTIMIZER_SHADOW_ACCURACY_WINDOW_DAYS: Final = 7
OPTIMIZER_SHADOW_ACCURACY_MIN_SAMPLES: Final = 20

OPTIMIZER_QUIET_HOURS_SOURCE_REUSE_NM: Final = "reuse_nm"
OPTIMIZER_QUIET_HOURS_SOURCE_NONE: Final = "none"
DEFAULT_OPTIMIZER_QUIET_HOURS_SOURCE: Final = OPTIMIZER_QUIET_HOURS_SOURCE_REUSE_NM
OPTIMIZER_QUIET_HOURS_SOURCES: Final = [
    OPTIMIZER_QUIET_HOURS_SOURCE_REUSE_NM,
    OPTIMIZER_QUIET_HOURS_SOURCE_NONE,
]

# L2 reversible device-actuation allowlist (single dispatch chokepoint).
# `number` / `select` are config-write domains and require L3+.
#
# OC Phase 5 Pillar A — operator-staged stage-1 list. Per
# ``docs/planning/PLANNING_OC_phase5_handshake_and_admin_surface.md`` D8,
# this allowlist is UNCHANGED in Pillar A; the stage-1 list stays
# {light, switch, fan, cover, climate}. The per-sibling
# ``honor_optimizer_intent`` opt-in path is a SEPARATE coverage axis —
# it vetoes specific targets WITHIN allowed domains (EVSE surfaces,
# load-shed-controlled plugs, presence inputs, locks, alarm panels).
# It does NOT and CANNOT broaden the allowlist itself; nothing here
# changes which domains are reachable. Reviewer-fix retraction
# (2026-06-10): an earlier draft of this comment implied per-sibling
# honor "covers" the allowlist gap. That claim is withdrawn — the two
# surfaces are orthogonal and any future allowlist change must be its
# own cycle with its own review.
OPTIMIZER_ALLOWED_DOMAINS_DEVICE: Final = frozenset(
    {"light", "switch", "fan", "cover", "climate"}
)
# L3+ config-write allowlist (numeric / enum tweaks).
# Pillar A stage-1: UNCHANGED at {number, select}; see D8 rationale above.
OPTIMIZER_ALLOWED_DOMAINS_CONFIG: Final = frozenset({"number", "select"})

# L3+ numeric clamp (±20% of current value).
OPTIMIZER_CONFIG_CLAMP_FRACTION: Final = 0.20
# Default veto-window seconds at L3 (propose-config); L2 / L4 use 0.
OPTIMIZER_VETO_WINDOW_SECONDS_L3: Final = 30

# Comfort-slider per-room option keys (D6 — closes v1 plan Appendix A
# orphan: existing entities at number.py:178-280 gain entry.options
# write-back + seed-from-options). These live on the per-room entry,
# not the CM entry.
CONF_COMFORT_TEMP_MIN: Final = "comfort_temp_min"
CONF_COMFORT_TEMP_MAX: Final = "comfort_temp_max"
CONF_COMFORT_HUMIDITY_MAX: Final = "comfort_humidity_max"

# Optimizer dimension StrEnum-equivalent values (kept as plain str-finals
# for back-compat; OptimizationCoordinator wraps them in a local
# StrEnum). `meta` is the per-cycle "cycle_ok" sentinel.
OPTIMIZER_DIMENSION_SENSOR_HEALTH: Final = "sensor_health"
OPTIMIZER_DIMENSION_COMFORT: Final = "comfort"
OPTIMIZER_DIMENSION_META: Final = "meta"
# v4.7.36 Phase 3 — additional dimensions.
# Room-level
OPTIMIZER_DIMENSION_OCCUPANCY_ACCURACY: Final = "occupancy_accuracy"
OPTIMIZER_DIMENSION_AUTOMATION_RESPONSIVENESS: Final = "automation_responsiveness"
OPTIMIZER_DIMENSION_CONFIG_BEHAVIOR: Final = "config_behavior"
OPTIMIZER_DIMENSION_ENERGY_EFFICIENCY: Final = "energy_efficiency"
# Zone-level
OPTIMIZER_DIMENSION_SETPOINT_COMPLIANCE: Final = "setpoint_compliance"
OPTIMIZER_DIMENSION_VACANCY_MANAGEMENT: Final = "vacancy_management"
OPTIMIZER_DIMENSION_OVERRIDE_FREQUENCY: Final = "override_frequency"
# House-level
OPTIMIZER_DIMENSION_STATE_MACHINE_ACCURACY: Final = "state_machine_accuracy"
OPTIMIZER_DIMENSION_SECURITY_POSTURE: Final = "security_posture"
# v5.3.0 Phase 4 — Prediction-Validation pillar. READ-ONLY reader of existing
# Bayesian accuracy surfaces (bayesian_predictor.get_accuracy_stats + the
# next-room prediction_results table that the *_next_room_accuracy sensors
# already aggregate). Cell-staleness + low-volume discount confidence so the
# dimension stays advisory until the predictor has actually learned.
OPTIMIZER_DIMENSION_PREDICTION_ACCURACY: Final = "prediction_accuracy"

# NM Cycle A-2 — single tuple of dimension value strings, used by the
# options-flow allowlist SelectSelector without pulling in the heavy
# optimization coordinator module (which drags HA imports).
# Note (OPTIMIZER-META-NEVER-PAGES-1): ticking "meta" in the HIGH allowlist
# has no effect — META findings never page (optimization.py
# _notify_if_severe guard); they are persisted + digested only.
OPTIMIZER_DIMENSIONS_ALL: Final = (
    OPTIMIZER_DIMENSION_SENSOR_HEALTH,
    OPTIMIZER_DIMENSION_COMFORT,
    OPTIMIZER_DIMENSION_META,
    OPTIMIZER_DIMENSION_OCCUPANCY_ACCURACY,
    OPTIMIZER_DIMENSION_AUTOMATION_RESPONSIVENESS,
    OPTIMIZER_DIMENSION_CONFIG_BEHAVIOR,
    OPTIMIZER_DIMENSION_ENERGY_EFFICIENCY,
    OPTIMIZER_DIMENSION_SETPOINT_COMPLIANCE,
    OPTIMIZER_DIMENSION_VACANCY_MANAGEMENT,
    OPTIMIZER_DIMENSION_OVERRIDE_FREQUENCY,
    OPTIMIZER_DIMENSION_STATE_MACHINE_ACCURACY,
    OPTIMIZER_DIMENSION_SECURITY_POSTURE,
    OPTIMIZER_DIMENSION_PREDICTION_ACCURACY,
)

# v5.3.0 Phase 4 thresholds. Module constants only (no per-room CONF — the
# accuracy surface is house/person-level, not per-room).
# Top-1 next-room hit-rate floor (percent). RETIRED as the firing rule by
# PREDICT-MODEL-DWELL-MIGRATION-1 D7 (an absolute floor rewards a household
# with one dominant room); kept, with no reader, for the hysteresis fallback.
OPTIMIZER_PREDICTION_ACCURACY_TOP1_FLOOR_PCT: Final = 35.0
# D7 (operator Q5): the next-room clause fires when pooled top-1 minus the
# always-the-usual-room top-1 on the same rows is <= this many points.
# 0.0 = "no better than the constant". Negative = never fires on skill.
OPTIMIZER_PREDICTION_ACCURACY_MIN_SKILL_PCT: Final = 0.0
# Brier-score ceiling for the bayesian-occupancy surface. Above this is
# "degraded" (Brier is lower=better; 0 perfect, 0.25 is the no-skill baseline
# for binary outcomes, so 0.30 represents materially worse-than-uninformed).
OPTIMIZER_PREDICTION_ACCURACY_BRIER_CEILING: Final = 0.30
# Minimum sample size before drift is flagged. Below this we treat the cell
# as under-learned and do NOT emit a degradation finding (avoids false drift
# alarms during the warm-up window the audit called out).
OPTIMIZER_PREDICTION_ACCURACY_MIN_SAMPLES: Final = 50
# Data-quality percentage (passed/total_rows from the BayesianPredictor's
# DataQualityReport) below which we flag a low-severity advisory.
OPTIMIZER_PREDICTION_ACCURACY_DATA_QUALITY_FLOOR_PCT: Final = 80.0
# Rolling window (days) for the next-room accuracy read.
OPTIMIZER_PREDICTION_ACCURACY_WINDOW_DAYS: Final = 7

# v4.7.36 Phase 3 — daily digest defaults.
# Retention: drop digest rows older than 90 days (keeps ~3 months of
# historical roll-ups for trend review, never grows unbounded).
OPTIMIZER_DIGEST_RETENTION_DAYS: Final = 90
# Top-N findings to include in the digest summary.
OPTIMIZER_DIGEST_TOP_N: Final = 5
# v4.7.36 fix-up (A2): suppress re-notify for the same finding dedup_key for
# this many consecutive 5-min cycles. 12 cycles ≈ 1h — long enough that an
# unchanged "away+unlocked" / "20+ overrides" advisory doesn't re-page every
# cycle, short enough that a re-emergence after resolution still alerts.
OPTIMIZER_NOTIFY_DEDUP_CYCLES: Final = 12

# OPTIMIZER-PAGING-PRIMITIVE-1 B2 (2026-09-13) — cross-cycle RE-PERSIST
# interval for sensor_health findings, in seconds.
#
# Problem this bounds: `_evaluate_sensor_health_dimension` dedups only
# WITHIN a cycle (`_cycle_dedup`), so a sensor that stays unavailable
# re-emits an identical row every ~5-min cycle, forever. Measured
# 2026-09-13 over 7 days: 5026 sensor_health/high rows, of which ONE
# entity (a Jaya bath occupancy sensor that had been offline the whole
# window) accounted for 1550 — ~288/day for a single unchanged fact.
# That floods the DB table, bloats the daily digest, and crowds the LLM
# corpus, all while carrying zero new information after the first row.
#
# 24h means a continuously-stuck sensor persists ~1 row/day instead of
# ~288: the fact stays visible and dated in the table and the digest,
# without the table recording it 288 times. A state CHANGE (e.g.
# unavailable -> unknown) is keyed separately and re-emits immediately,
# and RECOVERY clears the key so a re-break alerts at once.
#
# Knob rung: module constant, NOT an entity/config knob. This is a
# volume/protocol bound, not policy the operator tunes by observation —
# lowering it re-floods the write queue (the v5.2.1 saturation class),
# so a change should require code review. Kill switch: set to 0 to
# restore per-cycle persistence (every cycle re-persists).
OPTIMIZER_SENSOR_HEALTH_REPERSIST_INTERVAL_S: Final = 86400
# OC-REEMIT-DEDUP (vision rev 6 D1) — dimensions whose findings persist to
# optimization_findings only when the description CHANGES (the cycle_ok META
# sentinel and the per-cycle prediction_accuracy fact were ~78% of rows).
# Rung 1 (module const): row-volume policy, change by review. Empty tuple =
# kill switch (per-cycle persistence restored).
OPTIMIZER_PERSIST_ON_CHANGE_DIMENSIONS: Final = (
    OPTIMIZER_DIMENSION_META,
    OPTIMIZER_DIMENSION_PREDICTION_ACCURACY,
)

# CAMERA-STUCK-SENSOR-TRIPWIRE-1 (2026-09-14) — exterior camera person
# detectors stuck ON.
#
# Why a SEPARATE check from sensor_health: sensor_health is ROOM-keyed.
# Measured 2026-09-14 it produced 7,970 findings in a month and EVERY
# target_id was a URA room name — it watches room-score degradation, not
# sensor liveness. A perimeter camera binary_sensor pinned ON is outside
# its target universe entirely, which is why a 29.5h stuck sensor went
# unnoticed (front_side_ptz, 2026-09-10 10:05 -> 09-11 15:37 CDT).
#
# THRESHOLD DERIVED FROM MEASUREMENT, not invented. Over 2026-09-06..09-14,
# excluding the two pathological cameras below, EVERY exterior person
# detector's p99 ON-duration was <= 355s, and the fleet max was 1562s.
# 1800s sits ~5x above the worst non-pathological p99 and above every
# observed non-stuck ON period on 12 of 14 sensors. Backtested over that
# window it fires exactly twice — the two real incident sensors — and zero
# times spuriously on the other twelve.
#
# Knob rung: module constant. This is a detection bound derived from a
# measured distribution, not policy an operator tunes by observation; a
# change should be re-derived from data under review. Kill switch: 0.
# ROUTINE-DETECTOR-NO-DISCHARGE-1 (2026-09-14) — recency bound on the
# routine-status sensors.
#
# THE PROBLEM THIS FIXES. The person/household routine-status sensors
# query anomaly_log with NO TIME BOUND — `recovery_at IS NULL` and nothing
# else (sensor.py). The only pruning is 365 days. So a single
# unacknowledged row pins the sensor for up to a YEAR, and the only escape
# is a human pressing the acknowledge button. Measured 2026-09-14: Jaya
# carried severity-4 rows dated 2026-05-15 that had been holding the
# household sensor at `major_shift` for four months while ALL 48 detector
# cells read `stable`.
#
# WHY 56 DAYS. The detector compares a 14-day recent window against a
# 56-day baseline. A shift emitted more than one baseline-window ago was
# computed against data that has itself fully aged out — it is stale BY
# CONSTRUCTION and cannot describe current routine. Tying the bound to the
# baseline window keeps the sensor's notion of "recent" consistent with
# the detector's own, rather than inventing an unrelated number.
#
# EFFECT: acknowledgement becomes OPTIONAL rather than mandatory. An
# unacknowledged shift stops driving the sensor once it ages past the
# window, so forgetting to press the button is no longer a year-long
# stuck state. The button still works for clearing early.
#
# Knob rung: module constant — it must stay coherent with the detector's
# baseline window, so changing it is a reviewed code change. 0 disables
# the bound (restores the pre-fix unbounded behaviour).
ROUTINE_STATUS_RECENCY_DAYS: Final = 56

CAMERA_STUCK_ON_THRESHOLD_S: Final = 1800

# Per-camera overrides, because one pathological camera must not be
# allowed to set the fleet threshold — that is how you end up with a
# useless 12h trip-wire that misses everything else.
#   garage_a: p99 2141s (36 min) with a real 3.9h dwell. It is an
#     INTERIOR-facing egress camera watching a space people legitimately
#     occupy for long periods, so 1800s would false-fire.
#   pool_equipment: chronically false-positive at measurement time — 25 ON
#     periods over 1h in 7.9 days, 53% of wall-clock ON, median 408s vs a
#     fleet median of ~25s. At 1800s it would fire ~25x/week. Quarantined
#     at 8h until the underlying detection is fixed. The operator rebooted
#     this camera 2026-09-14; if it self-corrects, REMOVE this override
#     rather than leaving a permanent blind spot.
CAMERA_STUCK_ON_OVERRIDES_S: Final[dict[str, int]] = {
    "garage_a": 7200,
    "pool_equipment": 28800,
}

# ================================================================
# SENSOR_NEVER_FIRES evaluator — OC-STUCK-SENSOR-GENERALIZE-1 Rev 3.
#
# For every raw motion/occupancy sensor URA is configured to consume
# (room inputs + perimeter/egress camera person-detectors), if the
# entity has produced ZERO ON transitions over the horizon AND has
# been available for enough of that window, emit one HIGH
# `sensor_health`-dimension finding per sensor per local day with
# dedup_key=("sensor_never_fires", entity_id).
#
# The stuck-ON side stays with the room-level P22 detector in
# coordinator.py (Rev 2 parsimony SIMPLIFY: no OC stuck-ON mirror).
#
# Rung for all three knobs below: module constant. They trade false-
# positive rate against detection latency and crash-loss risk, so
# changing them is a reviewed code change (not operator-tunable).
# 0 for the horizon acts as a kill switch.
SENSOR_NEVER_FIRES_HORIZON_S: Final = 604800  # 7 days; 0 = disable.

# Minimum fraction of the horizon the entity must have been AVAILABLE
# (i.e. NOT in {unavailable, unknown}) since the horizon clock reset.
# HA-down time (process not running) counts as neither — only
# listener-observed state transitions accrue `unavailable_s`. Below
# this fraction, the sensor's silence is sensor_health's problem, not
# never-fires'. 0.8 means "at most 20% of the horizon spent
# unavailable since max(first_seen, last_on_seen)".
SENSOR_NEVER_FIRES_MIN_AVAILABILITY_FRACTION: Final = 0.8

# Whole-blob `Store.async_delay_save` debounce for the never-fires
# Store. Matches the `_async_load_stuck_state` precedent at
# coordinator.py:~2405 (60s there; 120s here coalesces slightly longer
# bursts without extending beyond typical uptime between restarts).
# A crash within the window loses at most one state-transition record.
SENSOR_NEVER_FIRES_PERSIST_DEBOUNCE_S: Final = 120

# Per-entity never-fires horizon overrides. Mirrors
# `CAMERA_STUCK_ON_OVERRIDES_S` (above). An override is a reviewed,
# named exemption for a sensor whose rhythm is legitimately slower than
# the fleet default (e.g. a guest-room motion detector that may sit
# idle for weeks between stays). The map keys are entity_ids; values
# are horizon seconds. **0 means NEVER alert for that sensor** (opt
# out). The default `SENSOR_NEVER_FIRES_HORIZON_S` applies to any eid
# not listed here. Not operator-tunable: use `SENSOR_NEVER_FIRES_HORIZON_S = 0`
# to kill the whole evaluator; use this map to silence specific
# sensors.
SENSOR_NEVER_FIRES_OVERRIDES_S: Final[dict[str, int]] = {}

# ================================================================
# FRIGATE-FLEET-DARK TRIPWIRE (PLANNING_frigate_down_tripwire.md Rev 2).
#
# Fires one NM when the Frigate `sensor.*_person_count` fleet goes dark
# (fraction of configured sensors in {unavailable, unknown} >= fire
# threshold) OR `sensor.frigate_status_2` is unavailable/unknown, for a
# continuous dwell window and past a boot settle grace. The latch
# discharges on hysteresis clear (fraction < clear + status_2 nominal).
#
# Rung: module constant — safety/correctness bounds, not operator policy.
# Retune is a reviewed code change (small blast radius).
#
# Kill-switch semantics:
#   CAMERA_INPUT_DEGRADED_FIRE_THRESHOLD > 1.0  -> fire path disabled.
#   BOOT_SETTLE_S = 0                           -> boot suppression off.
# Hysteresis invariant: CAMERA_INPUT_DEGRADED_CLEAR_THRESHOLD must stay
# strictly less than CAMERA_INPUT_DEGRADED_FIRE_THRESHOLD.
CAMERA_INPUT_DEGRADED_FIRE_THRESHOLD: Final = 0.75
CAMERA_INPUT_DEGRADED_CLEAR_THRESHOLD: Final = 0.25
# A-MED-2 fix-up: dwell set BELOW the 300 s cycle so a two-cycle
# outage reliably trips the dwell rather than racing with the cycle
# tick. 270 s = one cycle + ~90% of the second cycle. If a future
# cycle cadence changes, this must stay strictly below it.
CAMERA_INPUT_DEGRADED_DWELL_S: Final = 270
BOOT_SETTLE_S: Final = 180

# CAMERA-SILENT-PRODUCER-TRIPWIRE-1 (PLANNING_camera_detector_hung_tripwire.md
# Rev 2). A hung Frigate detector leaves every person sensor available but the
# fleet detection_fps stat stops changing. D0 probe (10-13..10-21): longest
# healthy same-value run 5.0 min, so 3x = 900 s. Module const (rung 1): a fitted
# number, retune via reviewed change. Kill switch: <= 0 disables the check.
CAMERA_DETECTOR_FROZEN_S: Final = 900
# Max time a hung-detector alert may be deferred by NM quiet hours before it is
# sent anyway (discharge for an all-day schedule or a house stuck in sleep).
# Rung 1 (reviewed change). <= 0 = no cap, i.e. defer indefinitely.
CAMERA_DETECTOR_QUIET_DEFER_MAX_S: Final = 43200
# Registry match key for the Frigate fleet detection_fps sensor. Live registry
# (2026-10-21): unique_id "<frigate_entry_id>:sensor_fps:detection"; per-camera
# fps sensors end "..._detection" (no colon) and so do not match.
CAMERA_DETECTOR_FPS_UNIQUE_ID_SUFFIX: Final = ":sensor_fps:detection"

# NM Cycle A (2026-07-20) A2 — Optimizer HIGH/CRIT paging allowlist.
# Provenance: 2026-07-20 would-have-sent audit — optimizer findings dominated
# the noise floor with unactionable "you might tweak X" pages that belonged
# in the daily digest, not on the phone. Empty by default: nothing pages
# until an operator can name a specific dimension + concrete on-phone action.
# CRITICAL findings still page. All HIGH otherwise flows to
# `optimization_daily_digest` (wired via `_build_optimizer_digest_section`).
# Rung: promoted to rung-2 (options-flow) in NM Cycle A-2 — see
# CONF_OPTIMIZER_NM_HIGH_ALLOWLIST_DIMENSIONS below. The bare frozenset
# constant retained for one release as a deprecated alias for any
# downstream import; scheduled for removal in the following minor.
CONF_OPTIMIZER_NM_HIGH_ALLOWLIST_DIMENSIONS: Final = "nm_a2_optimizer_high_allowlist_dimensions"
DEFAULT_OPTIMIZER_NM_HIGH_ALLOWLIST_DIMENSIONS: Final = ()
OPTIMIZER_NM_HIGH_ALLOWLIST_DIMENSIONS: Final = frozenset()  # deprecated — see CONF_ above

# ================================================================
# NM Cycle A (2026-07-20) — noise-reduction knobs.
# Values below are DEFAULTS fitted to the reference deployment's
# 2026-07-20 would-have-sent audit distributions. Other households
# will have different noise floors; CONF_* names are ratified as
# rung-2 (options flow) — NM Cycle A-2 (shipped) surfaced these
# under CM options → "Notification volume". Coordinators call
# `nm_cycle_a_knob(hass, CONF_X, DEFAULT_X)` (in
# domain_coordinators/_nm_cycle_a.py) which reads any operator
# override from the CoordinatorManager options dict (cached, with
# an invalidation hook on the options-update listener) and falls
# back to the DEFAULT_*.
# ================================================================

# --- A1: Tripped-breaker window + route ---
# Behavior: "Wait this long at zero watts before flagging a possible
# tripped breaker." Longer = fewer false pages on compressors / kettles.
CONF_TRIPPED_BREAKER_ZERO_WINDOW_S: Final = "nm_a1_tripped_breaker_zero_window_s"
DEFAULT_TRIPPED_BREAKER_ZERO_WINDOW_S: Final = 900  # 5→15 min per audit
# Behavior: "Send a push notification for tripped breakers." Off by default
# — the anomaly still shows on the anomalies dashboard. Turn on for
# investigations, back off once resolved.
CONF_TRIPPED_BREAKER_ROUTE_NM: Final = "nm_a1_tripped_breaker_route_nm"
DEFAULT_TRIPPED_BREAKER_ROUTE_NM: Final = False

# --- A3: Lock-unavailable per-entity dedup ---
# Behavior: "Don't repeat the same lock-offline warning more often than this."
# 0 disables dedup (every sweep re-pages — pre-A3 behavior).
CONF_LOCK_UNAVAILABLE_DEDUP_S: Final = "nm_a3_lock_unavailable_dedup_s"
DEFAULT_LOCK_UNAVAILABLE_DEDUP_S: Final = 86400  # 1/day/lock

# --- A4: Humidity ladder (indoor "normal" rooms) ---
# Behavior: "Below the first value nothing is logged. Above the first value
# we start a two-hour clock. If humidity stays above the second value for
# the whole two hours you get a notice; above the third value it's urgent."
# Fitted to indoor summer p95 + mold-risk research.
CONF_HUMIDITY_NORMAL_LOG_ONLY_PCT: Final = "nm_a4_humidity_log_only_pct"
CONF_HUMIDITY_NORMAL_MEDIUM_PCT: Final = "nm_a4_humidity_medium_pct"
CONF_HUMIDITY_NORMAL_HIGH_PCT: Final = "nm_a4_humidity_high_pct"
DEFAULT_HUMIDITY_NORMAL_LOG_ONLY_PCT: Final = 78
DEFAULT_HUMIDITY_NORMAL_MEDIUM_PCT: Final = 85
DEFAULT_HUMIDITY_NORMAL_HIGH_PCT: Final = 92

# Swing trigger — reuses the fan-spike EMA delta-pp concept (see const.py
# line 631 neighborhood). Consumes the rate-of-change detector's existing
# 30-min humidity rate (safety.py RateOfChangeDetector) — no new EMA state.
# Behavior: "Even before it hits the sustained ceiling, warn on a fast
# jump like a bathroom flood." Kill-switch: swing delta = 0 disables.
CONF_HUMIDITY_SWING_DELTA_PCT: Final = "nm_a4_humidity_swing_delta_pct"
CONF_HUMIDITY_SWING_MIN_ABS_PCT: Final = "nm_a4_humidity_swing_min_abs_pct"
DEFAULT_HUMIDITY_SWING_DELTA_PCT: Final = 20
DEFAULT_HUMIDITY_SWING_MIN_ABS_PCT: Final = 60

# --- A5: CO2 + TVOC ---
# CO2 provenance: 2026-07-20 Study A p50=871, p90=1200, max=1713 ppm.
# Behavior: "Below this level we don't page you about CO2 — the room is
# in the normal occupied range." Fitted to this house's p90.
CONF_CO2_LOG_ONLY_CEILING_PPM: Final = "nm_a5_co2_log_only_ppm"
DEFAULT_CO2_LOG_ONLY_CEILING_PPM: Final = 1200
# TVOC provenance: Master Bath p50=36, p90=145, p99=994, max=1244 ppb.
# Behavior: "Instant-alert on a truly extreme value, OR alert if the
# room stays elevated for this long." Fitted above observed max.
CONF_TVOC_ABSOLUTE_HIGH_PPB: Final = "nm_a5_tvoc_absolute_high_ppb"
CONF_TVOC_SUSTAINED_S: Final = "nm_a5_tvoc_sustained_s"
DEFAULT_TVOC_ABSOLUTE_HIGH_PPB: Final = 1500
DEFAULT_TVOC_SUSTAINED_S: Final = 1800

# Discovery blocklist — mechanism is rung-1 (structural), *contents* land in
# options flow (entity-selector list) in Cycle A-2 so other households can
# exclude their own oddball sensors. Reference deployment's two entries:
CONF_SAFETY_DISCOVERY_BLOCKLIST: Final = "nm_a5_safety_discovery_blocklist"
DEFAULT_SAFETY_DISCOVERY_BLOCKLIST: Final = (
    "sensor.test_kidde_co2_level",           # test rig — not a real Kidde
    "sensor.dimmer_internal_temperature",    # LED die temp, not room temp
)
# v4.7.36 fix-up (A6): occupancy-accuracy disagreement must persist this many
# seconds before firing (motion-on/occupancy-off is transient at sensor wake).
OPTIMIZER_OCCUPANCY_ACCURACY_GATE_SECONDS: Final = 120

# ------------------------------------------------------------------
# v5.11.0 — OC hardening: runtime write-volume tripwire (D9)
# ------------------------------------------------------------------
# The v5.0.0-v5.2.1 incident (rolled back) proved a per-finding write path
# can saturate the write queue and take the house down. The tripwire is
# the code-level trip-wire the postmortem demanded: an in-memory counter
# of OC-attributed DB writes over a rolling window. If it exceeds this
# threshold, OC self-suspends its persistence path (evaluation continues),
# fires a single NM anomaly, and records `write_volume_alarmed_at`. The
# threshold sits generously above the batched steady-state cost, which
# after v5.11.0 F1 (fix-up) covers ALL five OC-attributed DB write
# channels routed through ``_record_db_write``:
#   1. ``_persist_findings_batch`` — Tier-1 findings (1/cycle)
#   2. ``_persist_findings_batch`` — LLM Tier-2 findings (≤1/cycle)
#   3. ``_persist_shadow_samples_batch`` — shadow samples (≤1/cycle)
#   4. ``_log_activity`` via ``_flush_cycle_activity_summaries``
#      (≤2/cycle: shadow + clamp summary rows)
#   5. ``persist_daily_digest`` — once/day, amortizes to ~0/cycle
# Counted steady-state ceiling ≈ 5 writes/cycle × 12 cycles/hour = 60
# writes/hour. 2.5x → 150. Anything past this cap is regression territory
# (a per-finding write path re-emerging, which is what the postmortem
# was written to catch).
OPTIMIZER_WRITE_VOLUME_WINDOW_SECONDS: Final = 3600  # rolling 1-hour window
OPTIMIZER_WRITE_VOLUME_THRESHOLD: Final = 150  # ~2.5x steady-state ceiling

# v5.11.0 — Stub dimensions that are declared but not yet implemented
# (return []). D5 excludes them from operator-visible `dimension_verdicts`
# so silent "why does X never flag" support-load stops accumulating.
OPTIMIZER_STUB_DIMENSIONS: Final = frozenset({
    "automation_responsiveness",
    "energy_efficiency",
    "setpoint_compliance",
})

# v5.11.0 — Boot-storm gate cache TTL (D4). Once the gate closes
# (no boot-storm), cache the negative verdict for this many cycles so
# the ~150 state reads per steady-state cycle stop.
OPTIMIZER_BOOT_STORM_CACHE_CYCLES: Final = 6

# v5.11.0 — Shadow-accuracy sample retention max rows (D2). Persistence
# is per-cycle-batched (never per-sample); a small ceiling protects the
# table from unbounded growth. 7-day window × ~10 samples/cycle × 12
# cycles/hour × 24 hours = ~20K samples max — this cap is well above.
OPTIMIZER_SHADOW_SAMPLE_MAX_ROWS: Final = 50000
# Minimum samples per dimension before promotion_readiness reports ready.
OPTIMIZER_PROMOTION_READINESS_MIN_SAMPLES: Final = 20
# Accuracy floor (0-1) for promotion readiness.
OPTIMIZER_PROMOTION_READINESS_ACCURACY_FLOOR: Final = 0.60

# 5-min cycle (matches SCAN_INTERVAL_ENERGY cadence — runs last per
# priority=5).
SCAN_INTERVAL_OPTIMIZATION: Final = timedelta(minutes=5)
DEFAULT_OPTIMIZER_PRIORITY: Final = 5

# Applied-outcome enum values for `optimization_findings.applied_outcome`.
OPTIMIZER_OUTCOME_APPLIED: Final = "applied"
OPTIMIZER_OUTCOME_VETOED: Final = "vetoed"
OPTIMIZER_OUTCOME_FAILED: Final = "failed"
OPTIMIZER_OUTCOME_ADVISORY_ONLY: Final = "advisory_only"
OPTIMIZER_OUTCOME_SHADOW: Final = "shadow_dry_run"
OPTIMIZER_OUTCOME_RATE_CAPPED: Final = "rate_capped"
OPTIMIZER_OUTCOME_QUIET_CLAMPED: Final = "quiet_hours_clamped"
OPTIMIZER_OUTCOME_BELOW_GATE: Final = "below_confidence_gate"
OPTIMIZER_OUTCOME_DISALLOWED: Final = "config_write_requires_L3"
OPTIMIZER_OUTCOME_DOMAIN_BLOCKED: Final = "domain_not_allowlisted"
OPTIMIZER_OUTCOME_KILL_SWITCH: Final = "kill_switch_engaged"


# ============================================================================
# v4.7.35 Phase 2 — LLM Tier-2 (provider-agnostic via ai_task.generate_data)
# ============================================================================
#
# CM-options keys (parsimony: zero new per-room CONF surface). All four
# keys are added to OPTIONS_RELOAD_SUPPRESS_KEYS in __init__.py so editing
# the LLM provider / prompt / cap does NOT trigger a full CM reload (the
# coordinator re-reads entry.options fresh every LLM cycle).

# Primary reasoning backend — AI Task entity. Default to Claude per plan.
CONF_OPTIMIZER_LLM_TASK_ENTITY: Final = "optimizer_llm_task_entity"
# Optional cheap/local triage backend (e.g. ai_task.ollama_ai_task).
# When configured AND distinct from the primary, the optimizer runs a
# cheap triage pass first; only when triage flags "worth deep analysis"
# does the primary (paid) backend get called.
# v4.7.35 fix-up (A-HIGH-1 / C-LOW-2): default is empty string — triage
# OFF until the operator opts in. Otherwise the prior default (Claude)
# defeated the routing and uncapped a paid backend.
CONF_OPTIMIZER_LLM_TRIAGE_ENTITY: Final = "optimizer_llm_triage_entity"
# The editable system prompt (multiline). Stored on the CM entry.options
# because HA caps `text` entity STATE at 255 chars. Resolution at call
# time: live edited prompt (entry.options) → in-code const default.
CONF_OPTIMIZER_LLM_SYSTEM_PROMPT: Final = "optimizer_llm_system_prompt"
# Hard rolling-24h cap on PREMIUM (primary) backend calls. The
# triage/local backend may run uncapped — caps are per-backend. This is
# a ROLLING WINDOW, not a calendar-day cap (see ``_under_daily_cap``).
# v4.7.35 fix-up (A-CRIT-2): renamed from ``..._PER_DAY`` to make the
# rolling semantics explicit; single install, key was never deployed.
CONF_OPTIMIZER_LLM_MAX_INVOCATIONS_PER_24H: Final = (
    "optimizer_llm_max_invocations_per_24h"
)
# v4.7.35 fix-up (B-B2): operator-configurable deny-list of entity_ids
# the optimizer must NEVER actuate against — applies to ALL findings
# (Tier-1 + Tier-2 LLM). Lives on CM options as a list of strings.
# Coordinator-enumerated safety/security entities are a future
# extension; today the operator seeds the list explicitly.
CONF_OPTIMIZER_SAFETY_DENY_ENTITIES: Final = "optimizer_safety_deny_entities"

DEFAULT_OPTIMIZER_LLM_TASK_ENTITY: Final = "ai_task.claude_ai_task"
DEFAULT_OPTIMIZER_LLM_MAX_INVOCATIONS_PER_24H: Final = 24
# A-HIGH-1: triage defaults to empty string so the operator has to
# explicitly opt into a (presumed cheap/local) triage backend.
DEFAULT_OPTIMIZER_LLM_TRIAGE_ENTITY: Final = ""
# B-B2: empty by default; operator seeds the list with any entity_ids
# that must never be actuated by the optimizer.
DEFAULT_OPTIMIZER_SAFETY_DENY_ENTITIES: Final[list[str]] = []
# C-LOW-2: known-local triage backend prefix; a triage entity matching
# this prefix is presumed zero-cost (no uncapped-backend warning).
OPTIMIZER_LLM_TRIAGE_LOCAL_PREFIX: Final = "ai_task.ollama_"

# Token cap for the assembled context corpus (pre-LLM compression).
# Conservative char→token heuristic: ~3 chars/token → 8000 tokens ≈ 24KB.
# v4.7.35 fix-up (A-MED-4 / C-MED-1): tightened from 4 to 3 to match the
# plan's "<8KB corpus" intent more closely (24KB hard cap, not 32KB).
OPTIMIZER_LLM_CONTEXT_MAX_TOKENS: Final = 8000
OPTIMIZER_LLM_CONTEXT_CHARS_PER_TOKEN: Final = 3
# v4.7.35 fix-up (A-MED-4): cap the resolved system prompt length so a
# runaway live override can't blow up the prompt body.
OPTIMIZER_LLM_SYSTEM_PROMPT_MAX_CHARS: Final = 16 * 1024
# v4.7.35 fix-up (A-LOW-2): hard timeout on the ai_task service call so
# a hung backend can't park the 5-min optimizer cycle.
OPTIMIZER_LLM_AI_TASK_TIMEOUT_S: Final = 45
# v4.7.35 fix-up (B-B4): soft-clamp LLM-supplied confidence so an
# operator who pins the confidence gate at 1.0 keeps a "no autonomous
# LLM action" failsafe — the LLM can't self-certify past a high gate.
OPTIMIZER_LLM_CONFIDENCE_CLAMP_MAX: Final = 0.85
# v4.7.35 fix-up (B-B4): cap LLM-emitted critical/high findings per
# cycle to prevent NM spam (excess findings get downgraded).
OPTIMIZER_LLM_MAX_CRITICAL_PER_CYCLE: Final = 3
OPTIMIZER_LLM_MAX_HIGH_PER_CYCLE: Final = 3
# v4.7.35 fix-up (A-HIGH-3): allowlist for LLM-proposed
# ``service_data`` keys. Mirrors the HA-standard keys disciplined by
# the AI rule-parser (config_flow.py:1610-1611) plus the safe numeric
# config-write knobs the optimizer can adjust. Unknown keys are
# dropped (with an INFO log) before dispatch.
OPTIMIZER_LLM_SERVICE_DATA_ALLOWED_KEYS: Final = frozenset({
    # Light / switch / fan
    "brightness_pct",
    "color_temp_kelvin",
    "transition",
    "rgb_color",
    "hs_color",
    "effect",
    # Climate
    "temperature",
    "target_temp_high",
    "target_temp_low",
    "hvac_mode",
    "fan_mode",
    "preset_mode",
    "humidity",
    # Cover
    "position",
    "tilt_position",
    # Config write (number / select)
    "value",
    "option",
})

# AI Task name surfaced in HA's ai_task service call.
OPTIMIZER_LLM_TASK_NAME: Final = "ura_optimizer_findings"

# Structured-output schema for ai_task.generate_data. Mirrors the
# selector-based shape used by AI_RULE_PARSING (config_flow.py:1602).
# `findings` is a list of objects; each object follows the dataclass
# fields below. `reasoning` is a single short paragraph.
# v5.2.1: the `object` selector generated a free-form schema
# (`additionalProperties: true`) that Anthropic's structured-output API
# rejects with a 400 ("For 'object' type, 'additionalProperties: true' is
# not supported"). Verified live against ai_task.claude_ai_task: a `text`
# field holding a JSON-array STRING is accepted and is provider-portable
# (no per-backend object-schema quirks). The list is parsed by
# `_extract_findings_list` via json.loads.
OPTIMIZER_LLM_STRUCTURE: Final = {
    "findings_json": {
        "selector": {"text": {"multiline": True}},
        "description": (
            "A JSON array (as a string) of optimization findings. Output "
            "ONLY valid JSON — a list of objects, or \"[]\" when nothing is "
            "worth flagging. Each object MUST have: "
            "dimension (string — e.g. comfort, sensor_health, meta), "
            "severity (string — critical|high|medium|low), "
            "confidence (number 0.0-1.0), "
            "target_level (string — house|zone|room), "
            "target_id (string — room/zone name or 'house'), "
            "description (string — one short sentence grounded in the "
            "snapshot), proposed_action_or_null (object or null — when "
            "an object: domain, service, target_entity, service_data, "
            "action_class one of reversible_device|config_write). "
            "Use only entities that appear in the snapshot."
        ),
    },
    "reasoning": {
        "selector": {"text": {}},
        "description": "One short paragraph explaining the findings.",
    },
}

# Provenance lane for findings produced by the LLM tier. Persisted into
# the `optimization_findings.created_by` column — the Phase-2 DB trigger
# that justified the Tier 2-DB review framing.
OPTIMIZER_CREATED_BY_TIER2_LLM: Final = "tier2_llm"
OPTIMIZER_CREATED_BY_TIER1: Final = "tier1"

# v0 system prompt — the recoverable in-code base/default. Loaded only
# when entry.options[CONF_OPTIMIZER_LLM_SYSTEM_PROMPT] is empty/missing.
# Provider-portable (no Anthropic-specific phrasing). Style modeled on
# AI_RULE_PARSING_PROMPT above.
OPTIMIZER_LLM_SYSTEM_PROMPT: Final = """You are the Optimization Analyst for a Home Assistant whole-home automation
system (URA). You receive a structured snapshot: current home/zone/room state,
the CONFIGURED intent for each (what it is supposed to do), recent findings,
active goals with priority, prediction-accuracy stats, and your own prior
actions with their measured outcomes.

Your job: surface problems and opportunities the deterministic rule engine
misses — degraded/stuck sensors, phantom or missed occupancy, configuration
that contradicts observed behavior, comfort/energy/cost sub-optimality,
coordinators working at cross-purposes, and predictions that have drifted.

Rules:
- Ground EVERY finding in the snapshot. Cite the specific value(s) that justify
  it. If the data does not support a finding, do not invent one.
- Only reference entities, rooms, zones, and config keys that appear in the
  snapshot. Never name anything not present.
- For each finding you MAY propose ONE concrete corrective action, expressed
  only as a service call on an entity in the snapshot and within the provided
  allowlist. Prefer reversible actions. If unsure, propose no action.
- Respect active goals and their priority. Never propose anything that violates
  a safety or security goal.
- Be conservative: a wrong autonomous action is worse than a missed finding.
  When uncertain, lower the severity and propose no action.
- Output ONLY the structured schema. Keep `reasoning` to one short paragraph.

House design invariants (do NOT flag as defects):
- HVAC design invariant: URA zones are an arbitrary software layer
  intentionally MAPPED onto a small number of FIXED physical HVAC /
  thermostat zones (3 Carrier thermostats serving ~40 rooms). Independent
  HVAC control finer than a thermostat is physically impossible, so
  multiple URA zones/rooms sharing one thermostat is by design — NEVER
  flag it as a comfort defect, a configuration defect, or a loss of
  independent zonal control.

severity: critical = safety/security or "running blind"; high = clear
malfunction or significant waste; medium = sub-optimal but functioning;
low = minor/informational.
confidence: 0.0-1.0, your calibrated certainty the finding is real AND the
snapshot supports it. Findings below the operator's confidence gate are dropped
before any action — so calibrate honestly, do not inflate.
"""


# ============================================================================
# Routine-Awareness Next-State Forecaster (cycle: routine-next-state-forecaster)
# ============================================================================
# Frequency/recency forecaster keyed by (prev_state, day_type, time_bin) over
# house_state_log. Read-only, in-memory; no new DB tables or per-cycle writes.
# Consumed by PresenceCoordinator.get_next_state_prediction() which feeds the
# v4.6.9 D1 PWA contract sensor (sensor.ura_presence_coordinator_next_state).

# Minimum observations per cell before we trust the argmax. Below this we
# cascade to coarser cells (day_type collapse, then time_bin collapse), and
# emit ``state="unknown", confidence=0.0`` if even (C, *, *) is too thin.
ROUTINE_FORECAST_MIN_SUPPORT: Final = 5

# Aggregation window. Order-of-magnitude match to RegimeDetector's 56d
# baseline; rolling so recent routine drift dominates over ancient history.
ROUTINE_FORECAST_HISTORY_DAYS: Final = 60

# Full re-aggregation cadence (in addition to incremental update on each
# SIGNAL_HOUSE_STATE_CHANGED). Bounded read; post-write-flood discipline.
ROUTINE_FORECAST_REFRESH_SECONDS: Final = 3600

# Hard cap on rows fetched per refresh. Guards against runaway DB read
# pressure if house_state_log grows large or the window is widened.
ROUTINE_FORECAST_MAX_ROWS: Final = 5000

# Emitted in prediction["model"]. Suffix +guest_passthrough when current
# state is GUEST or VACATION (passthrough path; see RoutineForecaster.predict).
ROUTINE_FORECAST_MODEL_ID: Final = "house_state_log_freq_v1"

# Restart-spanning dwell guard. Consecutive house_state_log rows with no
# gap-detection attribute HA downtime to the prior state — a 36-hour
# "dwell" across an outage would systematically inflate ETA medians.
# When the gap exceeds this constant we still bump the cell count
# (the transition is real) but discard the dwell sample.
ROUTINE_FORECAST_MAX_DWELL_SECONDS: Final = 43200  # 12h


# ---------------------------------------------------------------------------
# v5.17.0 — Observability WebSocket surface
# ---------------------------------------------------------------------------
#
# Read-only WS commands over anomaly_log / ura_activity_log tables. Feeds the
# PWA M4 alerts + activity feeds. Zero writes; server-side cap; parameterized
# only. See docs/websocket_api.md.
#
# Default page size (50) chosen after live B0 probe: at cap 200 the anomaly
# payload was 148 KB per response; 50 keeps the default under 40 KB while the
# cap remains available for callers that explicitly request it.
WS_MAX_PAGE_SIZE: Final = 200
WS_DEFAULT_PAGE_SIZE: Final = 50
WS_COMMAND_ANOMALIES: Final = "ura/logs/anomalies"
WS_COMMAND_ACTIVITY: Final = "ura/logs/activity"
WS_COMMAND_SUBSCRIBE: Final = "ura/logs/subscribe"

# severity is stored on anomaly_log as numeric strings '0'..'4'
# (B0 probe finding #4). Accept BOTH numeric strings and human name aliases
# at the WS boundary; DAO maps names -> numbers before SQL.
#
# v5.17.0 review fixes A1+A2 — canonical enum lives at
# ``domain_coordinators.anomaly_event.AnomalySeverity`` (INFO=0, WARNING=1,
# ADVISORY=2, ALERT=3, CRITICAL=4). The prior mapping used error/fatal
# which are NOT URA severities and shifted CRITICAL to '3' (should be '4').
# A test in test_websocket_api.py imports the enum and asserts this map
# equals the derived-from-enum map — any drift is a red test.
WS_ANOMALY_SEVERITY_NAME_TO_NUMBER: Final = {
    "info": "0",
    "warning": "1",
    "advisory": "2",
    "alert": "3",
    "critical": "4",
}
WS_ANOMALY_SEVERITY_NUMBERS: Final = ("0", "1", "2", "3", "4")

# activity_log importance is name-valued (B0 probe finding #4) — filter as-is.
WS_ACTIVITY_IMPORTANCE_VALUES: Final = ("debug", "info", "notable", "warning", "critical")

# Allowlisted projection columns per table (B0 probe finding #2).
WS_ANOMALY_COLUMNS: Final = (
    "id", "timestamp", "coordinator_id", "scope", "metric_name",
    "observed_value", "expected_mean", "expected_std", "z_score",
    "severity", "sample_size", "house_state", "context_json",
    "resolved", "resolution_notes", "anomaly_type",
    "correlation_id", "recovery_at", "person_id", "room_id", "entity_id",
)
WS_ACTIVITY_COLUMNS: Final = (
    "id", "timestamp", "coordinator", "action", "room", "zone",
    "importance", "description", "details_json", "entity_id",
)

# EC-OUTAGE-LEDGER D-L0 (rung 1): `ura_activity_log` actions that
# `prune_activity_log` NEVER deletes (outage/alert evidence ledger; volume
# budget <= ~1,000 rows/yr, revisit with a dedicated table above 5,000/yr).
# Rendered to a SQL literal at import by database.py (identifier-checked,
# never user input). Empty tuple = prune exactly as before.
ACTIVITY_LEDGER_RETAINED_ACTIONS: Final = (
    "nws_alert",
    "grid_outage",
    "inclement_code_drift",
    "inclement_memory_cleared",
)


# ---------------------------------------------------------------------------
# Stuck-Signal Watchdog cycle (v5.35.0) — see
# docs/planning/PLANNING_stuck_signal_watchdog.md
# ---------------------------------------------------------------------------
# Detection + discount + notify ONLY. All rung-1 module constants (safety /
# protocol boundaries — operator changes require review). The kill-switch
# below is rung-2 (options-flow) so an operator can silence a known-bad
# Frigate outage without a code push.

# D1 — census-layer per-camera stuck-count check.
CONF_STUCK_CAMERA_HOURS: Final = "stuck_camera_hours"
DEFAULT_STUCK_CAMERA_HOURS: Final = 3.0  # hours a camera person_count>0 may
                                          # hold w/ zero interior corroboration
CONF_STUCK_CAMERA_INTERIOR_TIERS_REQUIRED: Final = (
    "stuck_camera_interior_tiers_required"
)
DEFAULT_STUCK_CAMERA_INTERIOR_TIERS_REQUIRED: Final = 1

# S1 (stuck-sensor truth, 2026-11-15) — Fix #9 / P22 continuous-on rule.
# STUCK_P22_HOURS (rung 1): hours a room input may read `on` in one run
# before the room excludes it (`p22_continuous`); replaces the literal 4.0
# (HVAC state of play §9.3 noted it had no knob). Review-only: it moves an
# exclusion that empties rooms.
STUCK_P22_HOURS: Final = 4.0
# STUCK_P22_OFF_GAP_TOLERANCE_S (rung 1): for a MOTION-class input only
# (sensor_capability.is_p22_motion_class: not a still holder AND a ZV / PIR
# device family), an off or dead stretch shorter than this does not end the
# run (operator 2026-11-15: "a short off-pulse shouldn't restart the 4-hour
# stuck clock"; Hobeian pulses 1.3-4 s measured). Still holders (radar,
# bed, camera, BLE) and unknown families keep tolerance 0 = develop
# behaviour (pop on any observed not-on). 0 = develop for every input.
# Keep it BELOW the ZV still-person drop time (~30 s p50, SENSOR_FLEET_CLASSES):
# while an off is shorter than this, an excluded input stays excluded, so a
# larger value would let a real seated person's drop-and-retrigger be ignored
# (review B-3). Off / unavailable / unknown in any mix count as ONE stretch.
STUCK_P22_OFF_GAP_TOLERANCE_S: Final = 10.0
# BED-SENSOR-P22-STILL-HOLDER-1 (operator 2026-12-19, "12 hours", rung 1):
# hard cap on how long a bed-class input (sensor_capability.is_p22_bed_class:
# registry family `bed_pressure` + device class occupancy, or a `kind: bed`
# override) may hold its room past the P22 rule. Measured on the bed's cap
# clock (wall-clock since its last OBSERVED `off`; unavailable / unknown /
# missing / restarts never reset it), so a stuck bed is excluded in every
# house state once it is reached (HIGH page `p22_bed_cap`). 1.5x the longest
# measured real run (8.08 h). Kill switch: any value <= the room's
# `_stuck_sensor_hours` (incl. 0) = no bed exemption, no grace, no cap
# additions (exact pre-change behaviour).
STUCK_P22_BED_MAX_HOURS: Final = 12.0
# Persist quantum (rung 1) for the bed exemption's last-hold-tick stamp: the
# stuck Store's dirty gate sees the stamp floored to this many seconds, so a
# room with a bed schedules at most one Store write per quantum during sleep
# (the stamp moves every tick). After a restart the restored stamp is at most
# one quantum + the save delay old: the grace ends earlier, never later.
STUCK_P22_HOLD_STAMP_PERSIST_QUANTUM_S: Final = 300

# D2 — Fix #9 duty-cycle variant. On-ratio over a rolling window catches
# flapping stuck sensors that Fix #9's continuous-on check evades.
CONF_STUCK_SENSOR_DUTYCYCLE_WINDOW_MIN: Final = (
    "stuck_sensor_dutycycle_window_min"
)
DEFAULT_STUCK_SENSOR_DUTYCYCLE_WINDOW_MIN: Final = 60
CONF_STUCK_SENSOR_DUTYCYCLE_PCT: Final = "stuck_sensor_dutycycle_pct"
DEFAULT_STUCK_SENSOR_DUTYCYCLE_PCT: Final = 0.85
CONF_STUCK_SENSOR_DUTYCYCLE_MIN_TICKS: Final = (
    "stuck_sensor_dutycycle_min_ticks"
)
DEFAULT_STUCK_SENSOR_DUTYCYCLE_MIN_TICKS: Final = 20  # warm-up floor

# D3 frozen device_tracker check DELETED 2026-08-10: structurally
# unreachable (threshold 2.0d vs max HA uptime ~1d at deploy cadence).
# Constants CONF_FROZEN_TRACKER_DAYS / DEFAULT_FROZEN_TRACKER_DAYS /
# FROZEN_TRACKER_DAYS removed. See P24/D3/dropdown batch, Item 2.

# FIX 4 (A-HIGH-1) 2026-07-28 — D2 corroboration shield constants.
# The prior any-transition-in-60-min rule allowed one stale PIR blip
# to disable stuck detection for the entire window. Now: corroborated
# iff EITHER (a) ≥ STUCK_D2_MIN_MOTION_TRANSITIONS transitions across
# the full window, OR (b) at least one transition within the last
# STUCK_D2_FRESH_MOTION_SECONDS. Module constants (rung 1) — changing
# these requires review.
STUCK_D2_FRESH_MOTION_SECONDS: Final = 300  # 5 min
# pairs-with: CORROBORATOR_DISAGREE_S (must exceed this shield) — see below.
STUCK_D2_MIN_MOTION_TRANSITIONS: Final = 2

# STUCK-SENSOR-1 (v5.75.x) — D1 corroboration-gated exclusion.
# Rung 1 kill switch: setting False reverts to pre-cycle notify-only
# behavior universally (byte-identical). Change requires code review.
STUCK_EXCLUSION_ENABLED: Final = True

# STUCK-SENSOR-1 (v5.75.x) — corroborator-disagreement window (seconds).
# HIGH-1 derivation: MUST exceed STUCK_D2_FRESH_MOTION_SECONDS (=300);
# the D2 detector's own shield blocks the duty flag from firing while
# any corroborator transitioned in the last 300s, so ANY value ≤300 is
# always-true whenever the flag exists and would wrongly exclude a
# still TV-watcher in a corroborated home_day room whose PIR has been
# quiet 300-899s. 3× the shield gives real additional evidence.
# pairs-with: STUCK_D2_FRESH_MOTION_SECONDS — if that changes, re-derive.
# Marginal-benefit-decomposed: simplest discriminating value; positive-
# evidence variant PARKED per PLANNING_stuck_sensor_consequence.md D1.
CORROBORATOR_DISAGREE_S: Final = 900.0  # 15 min = 3 × 300s shield

# CONF_STUCK_SENSOR_EXCLUSION_ENABLED — Rung 2 (options-flow) mirror of
# STUCK_EXCLUSION_ENABLED. Default True. Sibling of CONF_STUCK_SIGNAL_NM_ENABLED.
CONF_STUCK_SENSOR_EXCLUSION_ENABLED: Final = "stuck_sensor_exclusion_enabled"
DEFAULT_STUCK_SENSOR_EXCLUSION_ENABLED: Final = True

# v5.36.1 FIX 2 (A-MED-1 sibling) — D1 "never-zero" rule. The unchanged-value
# check resets on ANY value change; an oscillating phantom (e.g. Frigate
# count bouncing 1↔2 for 30h) evades it indefinitely. This sibling rule
# fires when person_count has been continuously > 0 for the window,
# regardless of value changes. Uses a LONGER default window than the
# unchanged rule (which is aggressive at 3h) because a legitimately busy
# camera can legally show sustained non-zero counts (parties, dinners,
# gatherings). A 6h continuous-non-zero span with ZERO interior
# corroboration is a strong stuck signal (nobody moves that little for
# 6h without any BLE / motion / mmwave hit). Rung 1 — module constant.
STUCK_CAMERA_NEVERZERO_HOURS: Final = 6.0

# FIX 7 (A-MED-5 / B L-1) 2026-07-28 — rung-1 aliases without the CONF_
# prefix, so callers that want to signal "this is a module constant, NOT
# an options-flow key" can import the honest name. The CONF_-prefixed
# names above remain for backward compatibility with camera_census's
# merged.get() calls (deprecated — a future cycle will drop the options
# read entirely). Do NOT add these to config_flow.
STUCK_CAMERA_HOURS: Final = DEFAULT_STUCK_CAMERA_HOURS
STUCK_CAMERA_INTERIOR_TIERS_REQUIRED: Final = (
    DEFAULT_STUCK_CAMERA_INTERIOR_TIERS_REQUIRED
)
# D4 — kill switch (rung 2 — options-flow) for ALL stuck_signal NM emits.
# Operator may want to silence during a known outage without disabling
# the underlying exclusion/failsafe logic.
CONF_STUCK_SIGNAL_NM_ENABLED: Final = "stuck_signal_nm_enabled"
DEFAULT_STUCK_SIGNAL_NM_ENABLED: Final = True

# Shared NM hazard_type + coordinator_id for the stuck_signal category.
# Sub-classified by the `kind` field on the notification payload:
#   continuous, dutycycle, camera_stuck, max_active_failsafe,
#   zone_stale_occupancy, actuator_flap_quarantine
# (frozen_tracker removed 2026-08-10 — D3 detector was structurally
# unreachable given HA restart cadence; see const.py comment above.)
STUCK_SIGNAL_NM_HAZARD_TYPE: Final = "stuck_signal"
STUCK_SIGNAL_NM_COORDINATOR_ID: Final = "stuck_signal"
# STUCK-SENSOR-S3B-S1-1 (2026-11-16): hazards whose NM boot-settle collapse
# key includes ``location``. Every stuck-signal kind shares one hazard_type
# with location=kind, so a (coord, hazard) key collapsed a chatter page 9 s
# after a dutycycle page. Scoped (module constant, review-gated): other
# callers pass per-room/per-entity locations through the same window and
# the boot collapse exists to quiet exactly that storm.
NM_BOOT_SETTLE_LOCATION_KEYED_HAZARDS: Final = frozenset(
    {STUCK_SIGNAL_NM_HAZARD_TYPE}
)


# =========================================================================
# STEP (Sensor Trust / Exclusion Program) — chatter client (v5.85.x).
# See docs/planning/PLANNING_sensor_health_surfacing.md
# and docs/planning/PROBE_sensor_chatter_definition_handcheck.md.
#
# Chatter DEFINITION (grounded + hand-checked + probe-recalibrated 2026-08-19).
#
# The un-fakeable property is the SUSTAINED BURST, not a lone sub-floor
# event. A healthy fast mmWave DOES produce sub-floor intervals during
# active motion (hold-ON, re-detect on the OFF edge <1s) — see
# PROBE_mmwave_healthy_cadence.md Finding 1. A single-event rule would
# false-quarantine every healthy Meross mmWave on the first minute of
# real motion.
#
# The empirical separation (7-day recorder scan, 5-min rolling windows):
#   worst healthy burst @T_floor=1.0s = 7 (Meross mmWave)
#   weakest chatterer burst @T_floor=1.0s = 13 (invisoutlet)
# -> clean [8,12] gap, K=10 = symmetric-margin choice.
#
# A blind-time-gated sensor is *chattering* iff it emits >= K sub-T_floor
# impossibility events within a rolling window on a blind-time-gated
# sensor (per CHATTER_PROVENANCE_ALLOWLIST). Cameras / AI / groups /
# bed multistate are silent-default DENY (their physics is different;
# a separate detector class owns them).
# =========================================================================

# --- Rung 1 kill switch (module const). False -> zero chatter promotions
#     into SensorExclusionSet + zero NM emits. INV-CHATTER-4 holds.
CHATTER_QUARANTINE_ENABLED: Final = True

# --- Rung 2 options-flow mirror (AND-composed with rung 1).
CONF_CHATTER_QUARANTINE_ENABLED: Final = "chatter_quarantine_enabled"
DEFAULT_CHATTER_QUARANTINE_ENABLED: Final = True

# --- Burst threshold DEFAULT (recalibrated 2026-08-19 per
#     PROBE_mmwave_healthy_cadence.md Finding 2). In the empirical
#     healthy-vs-chatterer gap [8, 12]; K=10 is the symmetric-margin
#     choice. K=20 (v1) MISSED invisoutlet which chatters at only 13.
#     Kill-switch semantics: K = 10**9 effectively disables.
#     Rung 2 options-flow override lives at CONF_CHATTER_BURST_K.
DEFAULT_CHATTER_BURST_K: Final = 10
CHATTER_BURST_K: Final = DEFAULT_CHATTER_BURST_K

# --- Rolling observation window DEFAULT (probe-recalibrated 300s / 5-min).
#     The probe's separation table was computed against 5-min windows,
#     matching K=10 to the observed healthy worst-case burst of 7.
CHATTER_OBSERVATION_WINDOW_S: Final = 300.0

# --- Rung 1 quiet-window for auto-release (seconds).
#     Symmetric with STUCK-SENSOR-1 CORROBORATOR_DISAGREE_S = 900.
CHATTER_RELEASE_QUIET_S: Final = 900.0

# ---------------------------------------------------------------------------
# Camera input stream health, S1 room tier (PANEL-KS-HEALTH-AS-INPUT-1;
# docs/planning/PLANNING_camera_input_stream_health.md). A room input whose
# own camera entity (same device, exactly one camera entity on it) has read
# `unavailable` for the grace stops counting in room fusion (exclusion
# client `camera_stream_dead`). Agnostic: keyed on the camera entity's
# availability, never on a camera name or an NVR brand. Read as module
# attributes at call time (domain_coordinators/camera_stream_health.py) so a
# test or a hotfix flips them without a reload. All rung 1: a change alters
# which evidence holds a room, so it should go through review.
# ---------------------------------------------------------------------------
# Kill switch. False = no exclusion, no NM: room fusion byte-identical to
# the pre-S1 code.
CAMERA_INPUT_STREAM_HEALTH_ENABLED: Final = True
# Seconds the camera entity must read `unavailable` (first observed on a room
# tick) before its inputs stop counting. Measured F2 / HA restart blips are
# < 60 s (plan §5 measurement); larger = slower release of a frozen `on`.
CAMERA_INPUT_STREAM_DEAD_GRACE_S: Final = 120.0
# Seconds an exclusion must last before ONE HIGH stuck-signal NM pages (the
# homelab watchdog did not fix it), once per (room, input) per local day; a
# paired LOW recovered NM fires on release. 0 = no NM (the exclusion still
# applies).
CAMERA_INPUT_STREAM_DEAD_NM_AFTER_S: Final = 1800.0
# S2 "a dead input holds" (operator 2026-11-14: "A dead camera is not a
# presence or absence of signal. Its faulty equipment."). Outside the room
# (zone substrate, zone camera tier, switch-off night limb) a dead-stream
# input is UNKNOWN: it can neither create occupancy nor end it, so the zone
# keeps its prior level until a live input of the room ends it, the camera
# streams again, or this many seconds pass from the camera's first
# `unavailable` room tick. After that the input counts as off and ONE HIGH
# page names the camera (hardware or host failure, not a normal outage).
# Measured basis (docs/planning/AUDIT_camera_outage_durations_2026_11_14.md,
# 7.9 days, restarts excluded): every ordinary outage, fleet-wide or one
# stream, ended within 6.3 min; nothing lasted 6.3-39 min; the long ones
# (438 min Frigate/MQTT down, 39 h panel stream, a dead Protect device) were
# real failures. 15 min covers every ordinary outage with 2x margin; every
# extra minute is a minute of phantom occupancy from a frozen `on`. (The
# earlier 4 h had no measured basis, operator 2026-11-14.)
# 0 = no hold (the input counts as off as soon as it is dead, no page).
CAMERA_INPUT_STREAM_DEAD_HOLD_MAX_S: Final = 900.0
# The same hold for the census (camera_census: a dead camera's frozen body
# count keeps counting while held, then is a MISSING term). Operator
# 2026-11-14: "make both 15 mins" (equal to the zone cap today; a separate
# constant because they may diverge). Audit basis as above: ordinary outages
# end within 6.3 min. A held census body blocks every AWAY path (nobody-home,
# alpha, beta), so this bounds the extra AWAY delay of a real departure while
# a camera is dead to <= this + one room poll + one census run.
# 0 = no census hold (a dead camera is a missing term at the grace).
CAMERA_INPUT_STREAM_DEAD_CENSUS_HOLD_MAX_S: Final = 900.0
# --- Person-awareness layer ship 3b: the device-level dead-camera rule
# (PLANNING_person_awareness_layer_ship3.md §6, §8; option A, decided Q11;
# device level, decided Q12). All rung 1: each changes which evidence holds
# a room / zone / census or who pages, so a change goes through review.
# Operator rule 2 ("I assume if even one nvr has the cam it doesn't count as
# dead"): a camera device paired with an NVR twin by W1 registry evidence is
# reported dead only when EVERY paired NVR device has lost it. False = no twin
# map and no owner group pages; rooms page every watched device.
CAMERA_STREAM_DEAD_TWIN_RULE: Final = True
# Operator rule 1 for cameras no room watches (the census interior and zone
# camera entities outside every room's watch, live: the foyer group): one
# house tracker stamps and holds them like a room would. False = they answer
# None (no opinion) as before 3b.
CAMERA_STREAM_UNWATCHED_STAMPS_ENABLED: Final = True
# The MEDIUM "one NVR down, the other covering" notice (decided Q7). False =
# no notice (HIGH pages unchanged).
CAMERA_STREAM_TWIN_COVERING_NOTICE_ENABLED: Final = True
# Seconds between the owner's ticks (house tracker, U recompute, pages); one
# room poll.
CAMERA_TWIN_HEALTH_TICK_S: Final = 30.0
# Room trackers and the house camera route resolve a camera-derived input to
# its registry CAMERA DEVICE (live if any enabled camera entity on it is
# live), so a sensor on a multi-channel Protect / Reolink device is watched
# like a Frigate one (decided Q12, "symmetrical with Frigate"). False = per
# camera entity exactly as before 3b (a multi-camera device is unresolved);
# device liveness is then used only by the owner for pages.
CAMERA_STREAM_DEVICE_LEVEL_INPUTS: Final = True
# A member device that has read no opinion (unknown / restored / missing)
# since the owner's setup counts toward "lost" only after this many seconds
# from setup, so both NVRs stuck in setup retry still page, but a boot does
# not page before the integrations had a chance to load.
CAMERA_TWIN_BOOT_SETTLE_S: Final = 600.0
# Debounce for twin-map rebuilds on registry events: bounds the boot
# registry-event storm to one build.
CAMERA_TWIN_MAP_REBUILD_DEBOUNCE_S: Final = 10.0

# --- Per-device-family T_floor blind-time defaults DEFAULT (probe-
#     recalibrated 2026-08-19 -> UNIFIED 1.0s across all blind-time
#     families). Table 2 in PROBE_mmwave_healthy_cadence.md:
#       * mmWave: 1.5s was fragile (worst healthy=10 vs chatterer=13);
#         1.0s = clean (7 vs 13).
#       * PIR / opener: no per-family separation needed on the observed
#         data; 1.0s catches ratgdo opener PIR at burst 22.
#       * reed: keep 1.0s (reed min = 0.56s).
#     Per-entity override via sensor_capability (rung 2, when a datasheet
#     blind-time is known to exceed 1.0s — none observed today).
#     Per-sensor kill switch: T_floor = 0 disables scoring for that sensor
#     (impossibility-event count trivially zero -> no promotion possible).
#     Rung 2 options-flow override lives at CONF_CHATTER_T_FLOOR_S.
DEFAULT_CHATTER_T_FLOOR_S: Final = 1.0
CHATTER_T_FLOOR_DEFAULTS: Final = {
    "pir": DEFAULT_CHATTER_T_FLOOR_S,
    "mmwave": DEFAULT_CHATTER_T_FLOOR_S,
    "opener": DEFAULT_CHATTER_T_FLOOR_S,
    "reed": DEFAULT_CHATTER_T_FLOOR_S,
}

# --- Rung 2 operator-settable overrides (D-MED-2 fix-up 2026-08-19).
#     A future miscalibration needs a backout without redeploy. Both
#     read via nm_cycle_a_knob so an options-flow flip takes effect on
#     the next call without CM reload (registered in _NM_A2_KEYS).
CONF_CHATTER_BURST_K: Final = "chatter_burst_k"
CONF_CHATTER_T_FLOOR_S: Final = "chatter_t_floor_s"

# --- D7 (2026-08-19): three-state operational MODE.
#     * "off"     — fully inert; no scoring; no listener effect on votes.
#     * "shadow"  — detection runs, telemetry + "WOULD quarantine" NMs
#                   surface, but the fusion does NOT exclude the vote
#                   (SHADOW-FIRST default — first two-day live evaluation
#                   period).
#     * "act"     — full quarantine (exclusion set promote + fusion drop).
#     Backward compatibility: the legacy CHATTER_QUARANTINE_ENABLED
#     kill switch remains authoritative for "off" (both fields False =>
#     off regardless of mode). CONF_CHATTER_QUARANTINE_ENABLED is a
#     rung-2 alias for "not off" (True => shadow-or-act, per mode; False
#     => off). Precedence: `CHATTER_QUARANTINE_ENABLED` module const &&
#     `CONF_CHATTER_QUARANTINE_ENABLED` && `CONF_CHATTER_MODE != off`
#     => detection runs; `CONF_CHATTER_MODE == "act"` gates the fusion
#     promote (the load-bearing shadow-vs-act seam).
CONF_CHATTER_MODE: Final = "chatter_mode"
CHATTER_MODE_OFF: Final = "off"
CHATTER_MODE_SHADOW: Final = "shadow"
CHATTER_MODE_ACT: Final = "act"
CHATTER_MODES: Final = (
    CHATTER_MODE_OFF,
    CHATTER_MODE_SHADOW,
    CHATTER_MODE_ACT,
)
DEFAULT_CHATTER_MODE: Final = CHATTER_MODE_SHADOW  # SHADOW-FIRST default

# --- Rung 1 provenance allow-list (the un-fakeable-by-construction gate).
#     Silent-default DENY: a sensor whose (kind, provider) is not in the
#     allow-list is NEVER scored, so it CANNOT be false-quarantined by
#     this detector. New device families ship with an explicit allow OR
#     deny row (added in a reviewed code change).
#
#     Kinds come from occupancy_substrate._KIND_TO_CONF (motion, mmwave,
#     occupancy) + the opener kind for door/garage sensors.
#     Providers come from URA's capability / provider tagging on the
#     entity (same mechanism SENSOR-CAPABILITY-1 uses). Where no explicit
#     provider tag is available, fall back to entity_id / integration-
#     domain regex classifier below.
CHATTER_PROVENANCE_ALLOWLIST: Final = {
    ("motion", "pir"),
    ("motion", "mmwave"),
    ("motion", "zigbee_pir"),
    ("motion", "zigbee_mmwave"),
    ("motion", "zwave_pir"),
    ("mmwave", "mmwave"),
    ("mmwave", "zigbee_mmwave"),
    ("presence", "mmwave"),
    ("presence", "zigbee_mmwave"),
    ("occupancy", "pir"),
    ("occupancy", "mmwave"),
    ("opener", "ratgdo"),
    ("opener", "garage_door"),
    ("opener", "reed"),
    ("opener", "zigbee_reed"),
    # URA's _CONF_TO_KIND has no "opener" bucket — a garage PIR / reed
    # switch is legitimately wired under motion_sensors. Blind-time
    # gating is a property of the HARDWARE, not the CONF bucket, so
    # ratgdo / garage_door / reed providers are also allowed at
    # kind=motion.
    ("motion", "ratgdo"),
    ("motion", "garage_door"),
    ("motion", "reed"),
    ("motion", "zigbee_reed"),
}

# Explicit DENY (kind, provider) pairs — defense in depth over silent-
# default DENY, so a review-time grep surfaces the deliberate exclusions.
CHATTER_PROVENANCE_DENYLIST: Final = {
    ("motion", "camera"),
    ("motion", "camera_ai"),
    ("motion", "frigate"),
    ("motion", "unifi_protect"),
    ("motion", "group"),
    ("bed_state", "any"),
}

# Camera-family regex / integration-domain sub-allow-list. Fires BEFORE
# the (kind, provider) allow-list so a mislabeled bare device_class=motion
# entity carrying a camera-family provenance is denied regardless.
# Kept small and explicit; extend in reviewed code change if a new family
# ships.
CHATTER_CAMERA_FAMILY_INTEGRATIONS: Final = frozenset({
    "frigate",
    "unifi_protect",
    "unifiprotect",
    "camera",
})
CHATTER_CAMERA_FAMILY_ENTITY_SUBSTRINGS: Final = (
    "camera_motion",
    "binarygroup_camera_",
    "camera_ai",
)




# ==========================================================================
# Hierarchical Memory MVP — Stage 1 (feature/memory-mvp, 2026-08-02)
# See docs/planning/ARCHITECTURE_hierarchical_memory.md,
#     docs/planning/MVP_hierarchical_memory.md,
#     docs/planning/AUDIT_memory_handbuild_study_a.md
# ==========================================================================

# --- Kill switches (rung 1 module constants; promote to entities only if
#     operator tuning proves warranted, per Numbers Get Knobs). ---
MEMORY_FACADE_ENABLED: Final = True
MEMORY_BASELINE_WRITER_ENABLED: Final = True
MEMORY_NM_CONDITIONING_ENABLED: Final = True

# Baseline writer allowlist. Study-A-plus-4-siblings on ship; go house-wide
# only after a full-day live write-volume check (write-flood postmortem).
# Room slugs (snake_case). Empty tuple means "no rooms" — writer no-ops.
# Allowlisted rooms MUST have temperature_sensor + humidity_sensor configured: since URA-UNAVAILABLE-ENTITY-HYGIENE-1 those entities are not created without inputs, so room_entities.resolve_room_entity_id misses and pages HIGH (room_entity_unresolved).
MEMORY_BASELINE_ALLOWLIST: Final = (
    "study_a",
    "study_b",
    "master_bedroom",
    "jaya_bedroom",
    "living_room",
)

# MEMORY-ALLOWLIST-MADRONE-ONLY-1: the allowlist above names one house's rooms.
# memory_baseline.resolve_baseline_rooms keeps only the names this house has
# (unknown names are skipped, never looked up) and tops the list up from rooms
# that own BOTH a temperature and a humidity sensor, to at most this many
# rooms. Module constant (rung 1), not a knob: every extra room adds
# metric_baselines writes each 5-min cycle, so raising it needs a reviewed
# write-volume check (write-flood postmortem).
MEMORY_BASELINE_MAX_ROOMS: Final = 5

# Welford sample-count clamp — exponential-decay-by-cap knob (arch §5).
MEMORY_BASELINE_SAMPLE_CAP: Final = 2000

# unusual() support threshold — below this we return insufficient_history.
MEMORY_UNUSUAL_MIN_SUPPORT: Final = 30

# NM humidity/CO2 conditioning: within this many SDs of the room-context
# baseline counts as "normal-for-context" and demotes severity one notch.
MEMORY_NM_CONDITIONING_SD_WINDOW: Final = 1.5

# MED B4: episode-write dedup gate (rung-1 module constant). A repeat
# fire for the same (node_id, episode_type) within this many seconds is
# dropped (Stage 1: drop; no UPDATE-count machinery). In-memory only.
MEMORY_EPISODE_DEDUP_WINDOW_S: Final = 60

# --- PATH-ALPHA Scope B knobs (D4-D7 memory writers) — all rung 1 module
#     constants per "Numbers Get Knobs". Each carries kill-switch
#     semantics so a single flip disables the writer without a code
#     scavenger hunt. Rung 1 (not entity) because these govern
#     correlation-window / debounce / hold discipline; operator-tuning
#     without review would silently drift the write rate and poison
#     compactor facts.

# D4 phantom_retro: mmWave-off within this many seconds after a fan-off
# transition is a candidate retro-phantom. Default 60s (audit retro:
# Screek 37s, Hobeian 22s + 36s — all ≤ 60s). Kill switch: 0 disables
# (no window ever satisfied → writer never emits).
PHANTOM_RETRO_RELEASE_WINDOW_S: Final = 60
# D4: minimum fan-on → fan-off hold to be considered a phantom-driving
# hold. Below this, treat as a brief fan-tap / speed-step blip; not
# worth a retro-phantom row. Default 300s (5min).
PHANTOM_RETRO_MIN_HOLD_S: Final = 300
# D4 master kill switch — False makes the writer a no-op.
PHANTOM_RETRO_ENABLED: Final = True

# D5 away_transition_blocked: a single-tick block is not notable; only
# blocks HELD ≥ this many seconds open an episode. Default 300s.
AWAY_BLOCK_EPISODE_MIN_HOLD_S: Final = 300
# D5: force-close (and re-open next tick if still blocked) beyond this
# to bound row growth if a real block ever runs unbounded. Default 6h.
AWAY_BLOCK_EPISODE_MAX_OPEN_S: Final = 6 * 60 * 60
# D5 master kill switch — False makes the writer a no-op.
AWAY_BLOCK_EPISODE_ENABLED: Final = True

# D6 tracker_trust_excluded: a person must HOLD its exclusion-state
# (excluded vs not) for this many seconds before an episode is emitted.
# Rate-bounds BLE/trust flap. Default 60s. Kill switch: a very large
# value effectively disables the writer (nothing ever holds long
# enough), but the explicit master toggle is preferred.
TRACKER_TRUST_MIN_HOLD_S: Final = 60
# D6 master kill switch — False makes the writer a no-op.
TRACKER_TRUST_WRITER_ENABLED: Final = True

# D7 house_state_transition master kill switch — False makes the
# writer a no-op. Edge-only, no other knobs: bounded by the
# transition frequency itself (a handful per day in steady state).
HOUSE_STATE_TRANSITION_WRITER_ENABLED: Final = True

# fan_recheck_outcome memory writer. Fires one episode per completed
# fan-recheck (VACATED / occupied-confirmed / cancel-driven) and — after a
# follow-up window — stamps whether a manual fan-on followed. Rate-bound by
# construction: one row per completed recheck + fan_recheck already carries
# its own per-room cooldown and max-per-hour cap in presence_fan_recheck.
FAN_RECHECK_OUTCOME_WRITER_ENABLED: Final = True
# Window after a recheck completes within which a manual fan-on counts as
# a follow-up signal (operator / dashboard override shortly after the
# verdict). Observational signal; not consumed on any actuation path.
FAN_RECHECK_MANUAL_FAN_ON_FOLLOWUP_MIN: Final = 5

# --- Registered vocabularies (arch §4 + audit §1). Adding a type is a
#     reviewed change — this is the write-quality gate. ---
MEMORY_EPISODE_TYPES: Final = frozenset({
    "occupancy_phantom",
    "comfort_fan_on",
    "sensor_dropout",
    "config_changed",
    "systemic_dropout",
    "hazard_recurrent",
    "fan_transition_suppressed",
    "comfort_fan_vetoed",
    # hotfix/fan-sweep-trio (2026-08-03): HVAC fan turn-off dispatched
    # against an occupied room — episodic record of the "who owns the OFF
    # while the room is populated" class. Observe-only; no actuation change.
    "actuation_conflict",
    # build/exterior-track: exterior person/car/animal track linker
    # (space-time only, no re-identification). One episode per closed track.
    "exterior_track",
    # PATH-ALPHA Scope B (D4-D7): the four memory-episode writers added
    # in this cycle. All observational, ZERO consumers on any actuation
    # path (memory-ineligible boundary — arch §8). Rate-bounded BY
    # CONSTRUCTION via the module constants below (see PHANTOM_RETRO_*,
    # AWAY_BLOCK_EPISODE_*, TRACKER_TRUST_MIN_HOLD_S,
    # HOUSE_STATE_TRANSITION_WRITER_ENABLED). Vocabulary gate covers
    # them the same way it covers every other episode type — an
    # unregistered writer is rejected by `log_memory_episode` at write
    # time. See AUDIT_memory_retro_value.md §"Missing episode types"
    # + PLANNING_path_alpha_lost_dissolution.md §"Scope B".
    "phantom_retro",
    "away_transition_blocked",
    "tracker_trust_excluded",
    "house_state_transition",
    # MEMORY-WRITERS-SILENT-DROP-1 D2 (2026-10-11): one row per completed
    # fan-recheck carrying verdict + pause window + family factor + fan
    # restore + follow-up manual-ON within N minutes + house_state.
    # Observational — never read on an actuation path.
    "fan_recheck_outcome",
    # FACE-ARRIVAL-REBUILD-1 D8a (2026-11-12): one row per egress identity
    # resolution (EgressDirectionTracker). Observational; the Phase 2 gate's
    # data source. No decision reads it.
    "egress_identity_outcome",
    # HOUSE-STATE step 1a D2 (2026-11-13): one row per resident raw person
    # edge (presence residency tracker). Observational; no decision reads the
    # rows (exterior severity reads the in-RAM record ring).
    "person_arrival",
    "person_departure",
    # PERIMETER-GATE-EVIDENCE D2 (2026-11-13): one row per perimeter gate
    # decision (`PerimeterAlertManager._record_gate`). Observational; the
    # weekly scorer is the only reader.
    "perimeter_gate_decision",
    # VISION-CROSSING-SHADOW-1 (2026-11-13): one row per entry/exit crossing
    # seen while the shadow switch is on (crossing_vision.py). Shadow only;
    # no decision reads it and Phase 1 adds no MEMORY_COMPACTION_RULES entry.
    "crossing_vision_shadow",
    # MUSIC-FOLLOWING-TRANSFER-REPAIR-1 D6 (2026-11-14): one row per music
    # following decision where a source speaker and a target speaker both
    # exist, and one row per implicit reversal (the person undid a move by
    # hand within MF_REVERSAL_WINDOW_S). Observational; the nightly accuracy
    # roll-up is the only reader.
    "music_follow_decision",
    "music_follow_reversal",
    # Arc step 8 D6 (PLANNING_identity_actions_v6.md §5.5): one row per
    # arrival-music outcome and one per welcome-scene outcome. Registered
    # now so the vocabulary gate accepts them; the writers land with D2/D3,
    # and in that commit both types move into
    # MEMORY_WRITER_BACKED_EPISODE_TYPES (and the absence-exempt set: rows
    # come only from residents arriving). Observational; no decision reads
    # them except the D2 restart counters.
    "arrival_music",
    "welcome_scene",
    # Crossing vision P2-D3: one row per ledger term / anchor / reconcile
    # (crossing_vision.py ledger wiring). Display / scorer only; no
    # MEMORY_COMPACTION_RULES entry.
    "crossing_vision_ledger",
    # VISION-INTERIOR-SIGHTINGS-1 D5: one row per closed path record (an
    # entry on a mapped door). Display / scorer only; no decision reads it.
    "interior_path",
    # CENSUS-AWARENESS-SERIES-1 (PLANNING_census_vision_comparison_and_
    # ledger_availability.md D1): the house vision-vs-camera comparison
    # series, written by PersonCensus._series_note. Display / analysis only.
    CENSUS_AWARENESS_SERIES_EPISODE_TYPE,
    # VISION-INTERIOR-SIGHTINGS-1 D3 (ship 2): one row per on-demand room
    # description (no frame). Display / scorer only; not writer-backed
    # (on demand: a quiet week is normal).
    "interior_description",
    # AI-ROOM-RULES-TRUST-REPAIR-1 D7: one row per matched room-rule
    # evaluation (fire or a named skip) and one per implicit reversal (a
    # person undid a rule action by hand within RULE_REVERSAL_WINDOW_S).
    # Observational; the nightly accuracy roll-up and the zero-fire
    # trip-wire are the only readers.
    "room_rule_decision",
    "room_rule_reversal",
})

# Set of episode types that have a LIVE writer. The weekly writer-health
# trip-wire (D3) alerts when any member here produced zero rows in the
# trailing 7 days. Writers that are gated by an opt-in config knob OR
# whose fire condition is legitimately rare should NOT appear here —
# add them to ``MEMORY_WRITER_HEALTH_EXEMPT_TYPES`` with a reason.
MEMORY_WRITER_BACKED_EPISODE_TYPES: Final = frozenset({
    # Writers in memory_writers.py (PATH-ALPHA Scope B — all four fire
    # multiple times per day under normal house operation).
    "phantom_retro",
    "away_transition_blocked",
    "tracker_trust_excluded",
    "house_state_transition",
    # fan_recheck_outcome: one row per completed fan-recheck (D2).
    "fan_recheck_outcome",
    # egress_identity_outcome (FACE-ARRIVAL-REBUILD-1 D8a): ~15 rows/day
    # (one per resolved egress crossing), so 0 in 7 days is a dead logger.
    # If EGRESS_OUTCOME_LOG_PERSIST is ever set False, add this type to
    # MEMORY_WRITER_HEALTH_EXEMPT_TYPES in the same commit.
    "egress_identity_outcome",
    # person_arrival / person_departure (HOUSE-STATE step 1a D2): ~10 counted
    # arrivals and ~10 departures a day (recorder 7.7 days), so 0 in 7 days is
    # a dead producer. If RESIDENCY_EVENT_LOG_PERSIST is ever set False, add
    # both to MEMORY_WRITER_HEALTH_EXEMPT_TYPES in the same commit.
    "person_arrival",
    "person_departure",
    # perimeter_gate_decision (PERIMETER-GATE-EVIDENCE D2): ~100 exterior
    # person alerts a day and every one passes D5 or D10.5, so 0 in 7 days is
    # a dead writer. Not absence-exempt (an empty house still gets street
    # alerts). If PERIMETER_GATE_LOG_PERSIST is ever set False, move it to
    # MEMORY_WRITER_HEALTH_EXEMPT_TYPES in the same commit.
    "perimeter_gate_decision",
    # crossing_vision_shadow (VISION-CROSSING-SHADOW-1 D3): ~10-14 rows/day
    # with the shadow switch on. The switch ships OFF, so this pages after 7
    # days if the operator never turns it on; the documented discharge for a
    # long-term OFF is adding the type to MEMORY_WRITER_HEALTH_EXEMPT_TYPES.
    "crossing_vision_shadow",
    # music_follow_decision (MUSIC-FOLLOWING-TRANSFER-REPAIR-1 D6): ~75 rows a
    # day (audit: 1,039 player-to-player transitions in 14 days), so 0 in 7
    # days is a dead writer. music_follow_reversal is NOT here: zero reversals
    # is the good case. If MF_EPISODE_LOG_PERSIST is ever set False, move
    # music_follow_decision to MEMORY_WRITER_HEALTH_EXEMPT_TYPES in the same
    # commit.
    "music_follow_decision",
    # census_awareness_series (CENSUS-AWARENESS-SERIES-1 D1): on change,
    # throttled, plus an hourly heartbeat while the enhanced census runs,
    # whatever the crossing switch. NOT switch-gated (review R1-L2).
    CENSUS_AWARENESS_SERIES_EPISODE_TYPE,
    # crossing_vision_ledger (P2-D3): one term row per crossing while the
    # shadow switch is on, plus anchors. Not checked while the shadow switch
    # is off (MEMORY_WRITER_HEALTH_SWITCH_GATED_TYPES, review B-L4).
    "crossing_vision_ledger",
    # interior_path (VISION-INTERIOR-SIGHTINGS-1 D5): one row per entry on a
    # door the interior path map covers (garage_a: several a day), so 0 in 7
    # days is a dead writer (also paged sooner by `interior_path_zero`).
    "interior_path",
    # arrival_music / welcome_scene (arc step 8 D6): writers in
    # music_following.py (one row per arrival outcome). Rows exist only for
    # residents who opted in on the People step; also paged sooner by the
    # `arrival_action_zero` trip-wire. Absence-exempt below.
    "arrival_music",
    "welcome_scene",
    # sensor_dropout: writer exists and is correctly scheduled, but has
    # produced 0 rows in >2 months (per AUDIT_memory_writer_coverage.md,
    # 2026-10-11). KEEP in the checked set so the trip-wire surfaces this
    # ongoing silence — cause unknown, needs investigation.
    "sensor_dropout",
    # room_rule_decision (AI-ROOM-RULES-TRUST-REPAIR-1 D7): one row per
    # matched rule evaluation. Health-EXEMPT below (a house with no enabled
    # rules writes none); the per-rule `room_rule_silent` trip-wire is the
    # zero-fire check at the right granularity.
    "room_rule_decision",
})
# Types registered in MEMORY_EPISODE_TYPES WITHOUT a live writer today
# (per AUDIT_memory_writer_coverage.md 2026-10-11): comfort_fan_on,
# config_changed, systemic_dropout, hazard_recurrent. They are
# INTENTIONALLY omitted above so the trip-wire does not alert on them.
# When a writer is added for any of these, move it from this doc-note
# into MEMORY_WRITER_BACKED_EPISODE_TYPES in the same commit.

# Writer-backed types that are legitimately rare — the trip-wire does
# NOT alert on 0 rows for these. Each entry MUST carry a documented
# reason so future audits can revisit the exemption.
MEMORY_WRITER_HEALTH_EXEMPT_TYPES: Final = frozenset({
    # Add here as ``"type_name",  # <reason>``.
    # room_rule_decision: a house with no enabled rules writes none; the
    # per-rule trip-wire (room_rule_silent, D6.5) is the zero-fire health
    # check at the right granularity (deliberate partial decline of the
    # house-wide writer check, PLANNING_unified_room_rules.md D7).
    "room_rule_decision",
})

# Writer-backed types whose rows come only from people moving through the
# house (person sightings review B-L4, 2026-11-12). A zero-row week is NOT
# paged when the house_state_log proves the house was AWAY or VACATION for
# the WHOLE window (state at the window start away/vacation AND every
# transition inside the window away/vacation). No proof (no row before the
# window, any home-ish state, a DB error) = page as usual. Rung 1: the
# membership is a reviewed choice; empty set = old behaviour.
MEMORY_WRITER_HEALTH_ABSENCE_EXEMPT_TYPES: Final = frozenset({
    # egress_identity_outcome: rows come only from door crossings; a
    # 7-day vacation has none.
    "egress_identity_outcome",
    # person_arrival / person_departure (step 1a D2, build M7): a 7-day trip
    # has no resident edges. Accepted in 1a: a phantom ARRIVING row inside
    # the window voids the absence proof and the check pages.
    "person_arrival",
    "person_departure",
    # crossing_vision_shadow: one row per door crossing (same reason).
    "crossing_vision_shadow",
    # interior_path: one row per entry on a mapped door (same reason).
    "interior_path",
    # arrival_music / welcome_scene: rows come only from residents arriving.
    "arrival_music",
    "welcome_scene",
    # music_follow_decision: rows come only from people walking between
    # rooms with speakers; a week away has none.
    "music_follow_decision",
})
MEMORY_WRITER_HEALTH_ABSENT_HOUSE_STATES: Final = frozenset({"away", "vacation"})
# Writer-backed types whose writer is gated by a switch (review B-L4,
# crossing vision P2-D3): type -> the hass.data[DOMAIN] key holding the
# switch. The type is not checked while that key reads False (the switch
# off: the writer cannot run). Rung 1. A switch turned on mid-window is
# checked on the next run that finds it on.
MEMORY_WRITER_HEALTH_SWITCH_GATED_TYPES: Final = {
    "crossing_vision_ledger": CROSSING_VISION_SWITCH_HASS_KEY,
    # CENSUS-AWARENESS-SERIES-1 (review B-L2): no rows while the enhanced
    # census is off; the census writes the flag each update.
    CENSUS_AWARENESS_SERIES_EPISODE_TYPE: CENSUS_AWARENESS_SERIES_ACTIVE_HASS_KEY,
    # Arc step 8 (review B-M2): arrival rows exist only while the master is
    # on and a resident opted in (People step).
    "arrival_music": ARRIVAL_ACTIONS_OPTED_IN_HASS_KEY,
    "welcome_scene": ARRIVAL_ACTIONS_OPTED_IN_HASS_KEY,
}

MEMORY_FACT_TOPICS: Final = frozenset({
    "occupancy_reliability",
    "sensor_trust",
    "occupancy_baseline",
    "notification_hygiene",
    "adjacency_graph",
    # MEMORY-COMPACTOR-1 D0 (CRIT-2 fix): rev-2 shipping compactor
    # rule registry emits these three topics. Additive; no reader today
    # switches on topic values (facade `facts()` filters by string).
    # Symmetric boot-time assert lives in memory_compactor.py module load.
    "exterior_track_baseline",
    "phantom_recurrence",
    "actuation_conflict_summary",
    # PATH-ALPHA Scope B: reserved for the D5 compactor rule that will
    # distill `away_transition_blocked` episodes into a per-house
    # "blocks-on-<zone> N/30d" fact. Additive; no reader today switches
    # on this topic value (facade `facts()` filters by string).
    "away_transition_blocked",
})

# --- MEMORY-COMPACTOR-1 knobs (all rung 1 module constants, per
#     "Numbers Get Knobs" — these gate a nightly write path; changing
#     any of them should require code review). ---
# Master enable. False -> nightly + button both no-op with zero writes.
MEMORY_COMPACTOR_ENABLED: Final = True
# Cadence (hours) between nightly compactor runs. Also serves as a
# same-night restart guard (cf. §4). Zero disables (redundant kill).
MEMORY_COMPACTOR_CADENCE_HOURS: Final = 24
# Per-run write budget. Well below the v5.2.1 write-flood shape (which
# was bursty per state-change); nightly 500 spread across ~86400s is
# ~0.006 writes/s. Cap-biting surfaces via
# sensor.ura_memory_status:compactor_writes_last_run (MED-2).
MEMORY_COMPACTOR_MAX_WRITES_PER_RUN: Final = 500
# Redaction horizon (days). None disables the redaction stub path
# entirely (rev-2 ships disabled — see plan §5 revisit trigger).
MEMORY_REDACTION_HORIZON_DAYS: Final = None

# Compactor rule registry (see PLANNING_memory_compactor.md §D2 seeded
# table). Priority ints: lower runs earlier. `identity_keys` lists the
# `attrs` keys that determine which existing fact under the same
# (node_id, topic) is a candidate for supersession — empty tuple means
# one fact per (node_id, topic). `statement_fn` is the pure function
# name (looked up in memory_compactor._STATEMENT_FNS at load time).
MEMORY_COMPACTION_RULES: Final = {
    "occupancy_phantom": {
        "topic": "phantom_recurrence",
        "min_count": 3,
        "window_days": 30,
        "require_adjudicated": True,
        "identity_keys": (),
        "statement_fn": "phantom_recurrence",
        "priority": 1,
    },
    "actuation_conflict": {
        "topic": "actuation_conflict_summary",
        "min_count": 20,
        "window_days": 7,
        "require_adjudicated": False,
        "identity_keys": ("action", "trigger", "house_state"),
        "statement_fn": "actuation_conflict_summary",
        "priority": 2,
    },
    "exterior_track": {
        "topic": "exterior_track_baseline",
        "min_count": 20,
        "window_days": 7,
        "require_adjudicated": False,
        "identity_keys": ("camera", "label"),
        "statement_fn": "exterior_track_baseline",
        "priority": 3,
    },
}

# Memory-ineligible decision classes (arch §8 — enforced by review + the
# fact that memory access all goes through the facade). Consumers whose
# hazard_type is on this list MUST NOT accept memory-driven severity
# demotion. Life-safety hazards especially.
# MED B6: mirror the actual HazardType enum values from
# domain_coordinators/safety.py (SMOKE/FIRE/WATER_LEAK/FLOODING/
# CARBON_MONOXIDE/HIGH_CO2/HIGH_TVOC/FREEZE_RISK/OVERHEAT/HVAC_FAILURE/
# HIGH_HUMIDITY/LOW_HUMIDITY) plus the security/perimeter tokens NM
# actually emits (see const.py:1153 NM_LIFE_SAFETY_HAZARDS: "intruder";
# NM_HAZARD_EXTERIOR_PERSON). NM_HAZARD_EXTERIOR_PERSON is included as
# defense-in-depth even though NM's positive allowlist (see below) is
# the operative gate.
#
# NOTE: the OPERATIVE gate in notification_manager.py is the POSITIVE
# allowlist ("high_humidity", "high_co2", "high_tvoc"); this frozenset
# is defense-in-depth so a future widening of that allowlist can't
# accidentally condition life-safety severity.
MEMORY_INELIGIBLE_HAZARD_TYPES: Final = frozenset({
    "smoke", "fire", "water_leak", "flooding", "carbon_monoxide",
    "freeze_risk", "overheat", "hvac_failure",
    "low_humidity",
    # security / perimeter tokens emitted by NM
    "intruder", "exterior_person",
})

# Seed facts (F1-F4 from AUDIT_memory_handbuild_study_a.md §3). Written
# on first table creation only (idempotent INSERT-if-empty).
MEMORY_SEED_FACTS: Final = (
    {
        "node_id": "room:study_a",
        "topic": "occupancy_reliability",
        "statement": (
            "mmWave-sole occupancy onsets coincide to the second with fan "
            "power/speed transitions; steady-state fans produce none."
        ),
        "confidence": 0.9,
        "derived_from": (
            "audit:AUDIT_memory_handbuild_study_a.md#F1;E3,E8;"
            "AUDIT_fan_signature_separability_probe"
        ),
    },
    {
        "node_id": "room:study_a",
        "topic": "sensor_trust",
        "statement": (
            "InvisOutlet (b7d0) holds presence without corroborating cause "
            "and drops out device-locally; excluded from trusted set."
        ),
        "confidence": 0.9,
        "derived_from": (
            "audit:AUDIT_memory_handbuild_study_a.md#F2;E3,E4,E5"
        ),
    },
    {
        "node_id": "room:study_a",
        "topic": "occupancy_baseline",
        "statement": (
            "Away-hours occupancy rate ~= 0.000 across all July daytime "
            "away bins (n>=355, phantom-window samples excluded)."
        ),
        "confidence": 0.9,
        "derived_from": (
            "audit:AUDIT_memory_handbuild_study_a.md#F3;grid_section_2;"
            "supersedes:F3-naive"
        ),
    },
    {
        "node_id": "room:study_a",
        "topic": "notification_hygiene",
        "statement": (
            "high_co2 LOW hazard recurs ~15x/day while occupied "
            "(462 in July); individually logged, no escalation warranted."
        ),
        "confidence": 0.6,
        "derived_from": (
            "audit:AUDIT_memory_handbuild_study_a.md#F4;E1"
        ),
    },
)


# ============================================================================
# PERSON-AWARENESS-READ-API-1 ship 1 (PLANNING_person_awareness_read_api.md)
# ============================================================================
# Consumer classes (identity model F1-F5; manual §5.5(b)). The class a reader
# is in decides which census view it reads and the identity confidence it
# needs before it may act on a name.
CONSUMER_CLASS_SECURITY: Final = "security"
CONSUMER_CLASS_NOTIFICATION: Final = "notification"
CONSUMER_CLASS_DISPLAY: Final = "display"
CONSUMER_CLASS_COMFORT: Final = "comfort"
CONSUMER_CLASS_HOUSE_STATE: Final = "house_state"

# RA3 (rung 1, module const: doctrine values, changing them requires review).
# One table replacing scattered literals, values unchanged from develop:
#   security     >= 0.9  de-escalate / annotate only (manual §5.5(a));
#                        read by perimeter_alert._known_identity_for (floor).
#   notification >= 0.75 name the person, anonymous below (manual §5.5(b));
#                        read by EgressDirectionTracker._arrival_departure_notify.
#   display      0       show name-or-"unidentified"; never a trust decision.
# comfort and house_state read the trust view and add no identity threshold.
# A read-only mapping so no caller can mutate the doctrine at runtime.
from types import MappingProxyType as _MappingProxyType  # noqa: E402

CONSUMER_CLASS_MIN_CONFIDENCE: Final = _MappingProxyType({
    CONSUMER_CLASS_SECURITY: 0.9,
    CONSUMER_CLASS_NOTIFICATION: 0.75,
    CONSUMER_CLASS_DISPLAY: 0.0,
})

# EGRESS-DIRECTION-AWARE-IDENTITY-1 step 7 S1 (plan rev 3.2 §7 D1, §9): name a
# door arrival from ONE face leg at the crossing plus the person's OWN F1
# arrival edge in [t_E - LEAD, t_E + EGRESS_ENTRY_WINDOW_SECONDS]. The anchor
# feeds ONLY the arrival/departure notification text (notification class);
# bus person_id / identity_confidence, DB rows, census and security reads are
# unchanged. Rung 1 (model constants, change needs review):
#   LEAD_S       measured lead p50 79 s / p90 ~250 s (D0 2026-11-17); 0 = OFF
#                (byte-identical no-op, INV-NOOP).
#   CONFIDENCE   face + one independent own-device edge; must stay below the
#                security bar (import-time check below, INV-SECURITY).
#   MIN_TIER     tier of the face legs (one leg = CONFIDENCE_MEDIUM); raising
#                it to the BOOST tier makes S1 name only what is named today.
#   TRIPWIRE_*   D2 zero-fire trip-wire: no anchor in DAYS while F1 counted
#                arrival edges >= MIN_ARRIVALS -> stuck-signal NM.
EGRESS_ARRIVAL_EDGE_LEAD_S: Final = 300
EGRESS_ARRIVAL_EDGE_CONFIDENCE: Final = 0.75
EGRESS_ARRIVAL_EDGE_MIN_TIER: Final = CONFIDENCE_MEDIUM
EGRESS_ARRIVAL_EDGE_TRIPWIRE_DAYS: Final = 7
EGRESS_ARRIVAL_EDGE_TRIPWIRE_MIN_ARRIVALS: Final = 3
# D0 gate only (no runtime reader): plan §7 D0 go/no-go numbers.
EGRESS_ARRIVAL_EDGE_YIELD_FLOOR_PER_WEEK: Final = 1
EGRESS_ARRIVAL_EDGE_WRONG_GATE_MIN_N: Final = 10
# The anchor's own provenance (contract §2.3 step 7 addition). Carried only in
# the anchor local and the D8a `edge_anchor` key, never on the record/bus, so
# it is deliberately NOT in IDENTITY_PROVENANCE_VALUES.
IDENTITY_PROVENANCE_FACE_RESIDENCY: Final = "face+residency"
# The record role written at the one F3 ingest when anchored.
EGRESS_IDENTITY_ROLE_ARRIVAL_EDGE_ANCHORED: Final = "arrival_edge_anchored"
if EGRESS_ARRIVAL_EDGE_CONFIDENCE >= CONSUMER_CLASS_MIN_CONFIDENCE[CONSUMER_CLASS_SECURITY]:
    raise ValueError(
        "EGRESS_ARRIVAL_EDGE_CONFIDENCE must stay below the security bar"
    )
# Rung 2 (CM options flow, Presence step): pairs of residents whose faces are
# often confused, "a|b, c|d". A face for one member never anchors while the
# other member also has an arrival edge in the window. Empty = guard inert.
CONF_EGRESS_CONFUSABLE_PAIRS: Final = "egress_confusable_pairs"
DEFAULT_EGRESS_CONFUSABLE_PAIRS: Final = ""

# RA2 promotion ladder inputs (owned by PLANNING_census_deconfliction.md
# §3.2; defined here because view_for_class reads them and ship 1 lands
# first). CROSSING_VISION_CONSUMER_CLASSES (rung 1) = classes promoted to the
# awareness view; members must be in the LEGAL set (rungs whose consumer
# wiring has been built and reviewed) or the module raises at import.
# Promotion also needs the downgrade switch (rung 3, built by the census
# plan) to read ON: a missing switch entity = every class reads trust.
CROSSING_VISION_LEGAL_CONSUMER_CLASSES: Final = frozenset({
    CONSUMER_CLASS_DISPLAY, CONSUMER_CLASS_NOTIFICATION,
})
CROSSING_VISION_CONSUMER_CLASSES: Final = frozenset({CONSUMER_CLASS_DISPLAY})
CROSSING_VISION_CENSUS_AUTHORITY_SWITCH: Final = (
    "switch.ura_crossing_vision_census_authority"
)


def validate_consumer_classes(active, legal) -> frozenset:
    """Raise ValueError unless every active class is a legal member."""
    active_set = frozenset(active)
    illegal = active_set - frozenset(legal)
    if illegal:
        raise ValueError(
            "CROSSING_VISION_CONSUMER_CLASSES has illegal members: "
            f"{sorted(illegal)} (legal: {sorted(legal)})"
        )
    return active_set


validate_consumer_classes(
    CROSSING_VISION_CONSUMER_CLASSES, CROSSING_VISION_LEGAL_CONSUMER_CLASSES,
)

# ============================================================================
# Person-awareness layer ship 3a (PLANNING_person_awareness_layer_ship3.md §8)
# ============================================================================
# F3 crossing ring (D3, contract G2; rung 1, module consts: retention bounds
# of an observational RAM store, changed only by review). Per egress camera
# entity: the last N crossings, none older than the age. 32 = ~3.5x the
# measured peak of 9 crossings per camera in 30 min (step 7 D8a). The age must
# cover the step 7 confirm window (900 s) + pair window (120 s) + the longest
# follow-up caller delay (<= 600 s each); a test asserts >= 1620.
EGRESS_CROSSING_RING_PER_CAMERA: Final = 32
EGRESS_CROSSING_RING_MAX_AGE_S: Final = 1800
# F4 BLE move log (D4, contract G6 pull; rung 1, house-wide). Sized before the
# D0 (a2) probe; D0 (a2) x 4 replaces 256 if larger. Age matches the ring.
PERSON_LOCATION_MOVES_MAX: Final = 256
PERSON_LOCATION_MOVES_MAX_AGE_S: Final = 1800

# ============================================================================
# Census deconfliction (PLANNING_census_deconfliction.md §3.2-§3.4, §6)
# ============================================================================
# F-LEAD (rung 1, CD4 operator checkpoint): False = the awareness value equals
# the trust value (aware_guests == guest_cam in every case; F2-A = F2-T plus
# agreement metadata). True = vision may change the awareness value.
CROSSING_VISION_AWARENESS_VISION_LEADS: Final = False
# CENSUS-AWARENESS-SERIES-1 (D1 of PLANNING_census_vision_comparison_and_
# ledger_availability.md). All rung 1: the series is a DB writer (write-rate
# and table-growth guards are reviewed changes, not live knobs).
# Kill switch: False = no series rows (the census is unchanged either way).
CENSUS_AWARENESS_SERIES_ENABLED: Final = True
# Minimum seconds between two change-driven rows (ceiling 1,440 rows/day).
# A change suppressed by it is written at the first evaluation after the
# interval (the latest tuple). Ledger-state transitions bypass it.
CENSUS_AWARENESS_SERIES_MIN_INTERVAL_S: Final = 60
# Liveness row when nothing changed for this long (makes the writer-health
# zero-fire check meaningful). 0 = no heartbeat.
CENSUS_AWARENESS_SERIES_HEARTBEAT_S: Final = 3600
# Nightly prune of this episode type only. 0 = keep forever.
CENSUS_AWARENESS_SERIES_RETENTION_DAYS: Final = 400
# Holders shown on the ledger diagnostics (the crossing_ledger attribute and
# the anchor-zero page text); names the slice that was a literal 5.
CROSSING_VISION_LEDGER_HOLDERS_SHOWN: Final = 5
# Agreement threshold: |guest_vis - guest_cam| below this = case A (agree);
# at it = close; above = disagree.
CROSSING_VISION_DISAGREE_FLAG_MIN: Final = 1
# Disagreement page: per-crossing count disagreement (shadow agreement case B
# or C) on one door group at least this many times in 24 h pages via NM.
# 0 = off.
CROSSING_VISION_DISAGREE_PERSIST_N: Final = 5
CROSSING_VISION_DISAGREE_WINDOW_S: Final = 86400
# Rung-2 (notification) bar (consumed by the CD4 F-NOTIFY checkpoint and the
# P2-D6 scorer; no runtime reader in this build).
CROSSING_VISION_NOTIFY_EXACT_MIN: Final = 0.90
CROSSING_VISION_NOTIFY_MIN_GRADED: Final = 30
CROSSING_VISION_NOTIFY_MIN_ATTACH: Final = 0.50
# Bars a-e (§3.4), shared by the P2-D6 scorer and the F-LEAD regression
# trip-wire. Window / regression window in days.
CROSSING_VISION_GO_WINDOW_DAYS: Final = 7
CROSSING_VISION_GO_REGRESSION_DAYS: Final = 14
CROSSING_VISION_GO_DRIFT_ZERO_SHARE: Final = 0.80
CROSSING_VISION_GO_DRIFT_MAX_ABS: Final = 1
CROSSING_VISION_GO_MIN_ANCHORS: Final = 10
CROSSING_VISION_GO_RECONCILE_SHARE_MAX: Final = 0.20
CROSSING_VISION_GO_ARRIVAL_MATCH_MIN: Final = 0.90
CROSSING_VISION_GO_VISION_TERM_SHARE_MIN: Final = 0.75
CROSSING_VISION_GO_ARRIVAL_WINDOW_BEFORE_S: Final = 300
CROSSING_VISION_GO_ARRIVAL_WINDOW_AFTER_S: Final = 60
CROSSING_VISION_GO_GROUP_EXACT_MIN: Final = 0.80
CROSSING_VISION_GO_GROUP_MIN_N: Final = 10
CROSSING_VISION_GO_FALSE_GUEST_MAX: Final = 0.02
CROSSING_VISION_GO_KNOWN_SHARE_MIN: Final = 0.90
# Rung-3 (comfort) bar; NOT legal in this build (its own Tier-3 plan).
CENSUS_LADDER_COMFORT_FALSE_GUEST_MAX: Final = 0.02
# The downgrade switch (rung 3, default ON, RestoreEntity; OFF = every class
# reads trust). hass.data flag key written by the switch.
CROSSING_VISION_AUTHORITY_HASS_KEY: Final = "crossing_vision_census_authority_on"

# SLEEP-GATE-LEAVES-MAIN-LIGHTS-ON-1 (PLANNING_sleep_gate_vacancy_main_lights.md
# §6). Rung 1 (module constants): operator-ruled behaviour and protocol timing,
# changes go through review.
# Kill switch: False = today's night-light-only gated vacancy (D1).
SLEEP_GATE_MAIN_LIGHTS_OFF_ENABLED: Final = True
# Quick-return window after a sleep-gated vacancy turned mains off (D2).
# 0 = never restore. 600 s from the 30-day re-entry curve (plan §0.5).
SLEEP_GATE_QUICK_RETURN_WINDOW_S: Final = 600
# Slack on the last_changed bound for late off reports from cloud lights (D2).
SLEEP_GATE_RESTORE_SLACK_S: Final = 30
# Exit-verify base delay; the room's off transition is added (D3).
EXIT_VERIFY_DELAY_S: Final = 3
# Still-on-after-retry vacancies per room per local day before a page (D4).
# 0 = never page.
EXIT_STILL_ON_PAGE_MIN_PER_DAY: Final = 2

# ---------------------------------------------------------------------------
# GARAGE-ARRIVE-DEPART-AUTO-1 car-count build (PLANNING_garage_car_count.md
# rev 2 + §5a + Build corrections). The moving car seen by the in-garage
# Frigate camera: a confirmation that a car arrived or left. It never opens.
# ---------------------------------------------------------------------------
# Rung 2 (CM Security options, optional override): {cover entity id:
# [camera.*]}. Non-empty = used verbatim, no derivation (one-step INV-O1).
# Empty = derived (garage_car_cameras.derive_car_cameras). No form field yet
# (deferred to the one-step setup screen, see README_v5.109.5 "Not done").
CONF_GARAGE_CAR_CAMERAS: Final = "garage_car_cameras"
# Rung 1 (review-only flicker filter): after a seen, every car count must sit
# at or below its baseline this long with no rise before the car is "gone".
# Proxy recorder: 42-45 % of changes revert within 30 s. P0 retunes.
GARAGE_CAR_GONE_HOLD_S: Final = 30
# Rung 1: an ACTIVE car count above 0 blocks every non-alert close while its
# last change is younger than this (a slow-moving car), and never longer (a
# stuck Frigate track cannot block forever; the one INV-C6 exception).
GARAGE_CAR_ACTIVE_BLOCK_MAX_S: Final = 120
# Rung 1: a scored resident's home edge within this many seconds of the
# episode start (kept separate from one-step's GARAGE_PAIR_EDGE_BEFORE_OPEN_S,
# a different concept that happens to share the value; review D #63) (or before the gone) is arrival evidence: no car binding.
# Separate from the 120 literal in AutoOpen.note_manual_open (owned by the
# one-step build, review R-MEDIUM-2); same value today, may diverge.
GARAGE_CAR_ARRIVAL_EDGE_S: Final = 120
# Rung 1: a car binding's close retry span after its due.
GARAGE_DEPART_RETRY_S: Final = 300
# Rung 1 (build correction R-HIGH-1): a car binding's deadline also reaches
# this long past the end of a MANUAL hold-off, so it can never expire first.
GARAGE_CAR_HOLDOFF_GRACE_S: Final = 60
# Rung 1 (build correction R-HIGH-1): the manual hold-off waiver needs the
# car camera's own Frigate person count to read 0 from the car's seen through
# this many seconds after its gone (the drop back to baseline).
GARAGE_CAR_WAIVER_TAIL_S: Final = 30
# Rung 1 kill switch for the car SOURCE of D2 only (literal, review LOW-3).
# False = no car binding; the D1 moving-car blocker and the arrival label stay.
GARAGE_CAR_DEPART_ENABLED: Final = True
# Rung 1 zero-fire trip-wire: a door with car sensors that saw at least this
# many live open episodes in the window and no seen pages LOW once a day.
GARAGE_CAR_SILENT_MIN_OPENS: Final = 5
GARAGE_CAR_SILENT_WINDOW_D: Final = 7
# Rung 1 (operator scope addition 2026-12-21, two-NVR cross-check): on a car
# camera with a LIVE vehicle leg from the other NVR family, the departure
# close needs that leg to have seen a vehicle between the car's seen minus
# this slack and its gone plus this slack. Arrival labels stay single-source.
GARAGE_CAR_CROSS_SLACK_S: Final = 15
# Rung 1 (operator 2026-12-21, one-NVR-down handling): after this many
# CONSECUTIVE Frigate-only car episodes with the twin live, page MEDIUM once
# per door (a Protect view blind to cars must not silently disable the car
# close). An agreeing episode resets the streak and re-arms the page.
GARAGE_CAR_XCHECK_DISAGREE_PAGE_N: Final = 3
# The Protect switch that turns its vehicle detection on/off, matched on the
# twin's registry device by the integration's unique_id key suffix or its
# original_name (registry fields, never the entity_id).
GARAGE_TWIN_PLATFORM: Final = "unifiprotect"
GARAGE_TWIN_VEHICLE_SWITCH_KEY: Final = "detections_vehicle"   # translation_key (A-3)
GARAGE_TWIN_VEHICLE_BINARY_KEY: Final = "vehicle_detected"     # translation_key (A-3)
# Rung 1 (review fix-up B-1/D-M1): a TOTAL car count must sit away from its
# baseline this long before it is a "seen" (a 0->1->0 IR / shadow blip shorter
# than this is never an episode). The moving-only count never starts one.
GARAGE_CAR_SEEN_HOLD_S: Final = 5
