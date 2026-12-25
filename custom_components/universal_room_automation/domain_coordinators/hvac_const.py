"""Constants for HVAC Coordinator.

v3.8.0-H1: Initial implementation.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Final

# HVAC decision cycle quantum; rung-1 module const, cloud API call-rate
# bound — change requires review.
HVAC_DECISION_TICK: Final = timedelta(minutes=5)

# ============================================================================
# Coordinator identity
# ============================================================================

HVAC_COORDINATOR_ID: Final = "hvac"
HVAC_COORDINATOR_NAME: Final = "HVAC Coordinator"
HVAC_COORDINATOR_PRIORITY: Final = 30

# ============================================================================
# Config keys
# ============================================================================

# Per-zone setpoints (dynamic: hvac_zone_{n}_cool_setpoint, etc.)
CONF_HVAC_COVER_ENTITIES: Final = "hvac_cover_entities"
CONF_HVAC_MAX_SLEEP_OFFSET: Final = "hvac_max_sleep_offset"
CONF_HVAC_COMPROMISE_MINUTES: Final = "hvac_compromise_minutes"
CONF_HVAC_AC_RESET_TIMEOUT: Final = "hvac_ac_reset_timeout"
CONF_HVAC_FAN_ACTIVATION_DELTA: Final = "hvac_fan_activation_delta"
CONF_HVAC_FAN_HYSTERESIS: Final = "hvac_fan_hysteresis"
CONF_HVAC_FAN_MIN_RUNTIME: Final = "hvac_fan_min_runtime"
# v4.5.9.2: occupancy-aware solar-gain cover close threshold.
# When a room is occupied, HVAC only closes its covers if room temp
# is at least this many °F above the zone's cooling setpoint. Default
# 2.0°F, configurable per-house from the coordinator_hvac config step.
# Read by CoverController._should_close_for_occupied_room.
CONF_HVAC_OCCUPIED_COVER_CLOSE_DELTA: Final = "hvac_occupied_cover_close_delta"
DEFAULT_HVAC_OCCUPIED_COVER_CLOSE_DELTA: Final = 2.0  # °F

# v4.5.10 — Solar-gain cover management tunables (CM-level / HVAC step)
# Master toggle for the entire CoverController feature (parallels
# CONF_HVAC_FAN_CONTROL_ENABLED for fans). When False, CoverController
# .update() early-returns and no close/open commands fire — regardless
# of per-room CONF_COVER_HVAC_MANAGED settings.
CONF_HVAC_SOLAR_GAIN_COVER_ENABLED: Final = "hvac_solar_gain_cover_enabled"
DEFAULT_HVAC_SOLAR_GAIN_COVER_ENABLED: Final = True

# Solar-gain temperature thresholds (was hardcoded as
# COVER_CLOSE_TEMP / COVER_OPEN_TEMP module constants).
CONF_HVAC_COVER_CLOSE_TEMP: Final = "hvac_cover_close_temp"
DEFAULT_HVAC_COVER_CLOSE_TEMP: Final = 85.0  # °F (matches v3.8.4 COVER_CLOSE_TEMP)
CONF_HVAC_COVER_OPEN_TEMP: Final = "hvac_cover_open_temp"
DEFAULT_HVAC_COVER_OPEN_TEMP: Final = 80.0  # °F (matches v3.8.4 COVER_OPEN_TEMP)

# Manual-override duration after a user touches a managed cover
# (was hardcoded as COVER_MANUAL_OVERRIDE_HOURS = 2).
CONF_HVAC_COVER_OVERRIDE_HOURS: Final = "hvac_cover_override_hours"
DEFAULT_HVAC_COVER_OVERRIDE_HOURS: Final = 2.0  # hours

# Solar banking floor: the coolest setpoint solar banking will drive
# zones to (was hardcoded as SOLAR_BANK_FLOOR = 72.0).
CONF_HVAC_SOLAR_BANK_FLOOR: Final = "hvac_solar_bank_floor"
DEFAULT_HVAC_SOLAR_BANK_FLOOR: Final = 72.0  # °F (matches v3.8.4 SOLAR_BANK_FLOOR)

# Solar window hours — when HVAC watches for solar-gain conditions
# (was hardcoded as COVER_SOLAR_HOUR_START / END = 13 / 18).
CONF_HVAC_COVER_SOLAR_START_HOUR: Final = "hvac_cover_solar_start_hour"
DEFAULT_HVAC_COVER_SOLAR_START_HOUR: Final = 13
CONF_HVAC_COVER_SOLAR_END_HOUR: Final = "hvac_cover_solar_end_hour"
DEFAULT_HVAC_COVER_SOLAR_END_HOUR: Final = 18

# Solar banking battery threshold — minimum SOC for banking to fire
# (was hardcoded as SOLAR_BANK_SOC_MIN = 95).
CONF_HVAC_SOLAR_BANK_SOC_MIN: Final = "hvac_solar_bank_soc_min"
DEFAULT_HVAC_SOLAR_BANK_SOC_MIN: Final = 95  # %

# v5.7.1 — Solar HVAC Banking master enable is RETIRED.
# Folded into the unified Energy Saver Pre-Cool feature below
# (CONF_ENERGY_PRECOOL_ENABLED). The legacy CONF key is kept as a
# back-compat string literal in __init__.async_migrate_entry so we can
# detect+migrate pre-v5.7.1 options. Do NOT re-introduce the constant.
# See PLANNING_v5.7.x_energy_pre_cool_unification.md (D3, D5).

# ---------- Energy Saver Pre-Cool (v5.7.1 unification) ----------
# Working name (user-facing). The constant NAME stays ENERGY_PRECOOL_NAME
# and is the single source for the display string used by the switch /
# Number / Select on the EC device. Rename later is a one-line value swap
# + a strings.json / translations/en.json edit.
ENERGY_PRECOOL_NAME: Final = "Energy Saver Pre-Cool"

# Operator master gate (EC device sub-switch). Replaces
# CONF_HVAC_SOLAR_BANK_ENABLED. Default ON so the new install gets the
# unified PV-aware pre-cool out of the box (matches the prior banking
# default). Migration of the old key's value lives in
# __init__.async_migrate_entry.
CONF_ENERGY_PRECOOL_ENABLED: Final = "energy_precool_enabled"
DEFAULT_ENERGY_PRECOOL_ENABLED: Final = True

# Operator-configurable pre-cool offset (°F from target_temp_high).
# Default -2.0 (per operator 2026-06-28: "make the space not too cold
# suddenly"). Sign convention: negative = cooler. The 72°F floor
# (SOLAR_BANK_FLOOR) still clamps the resulting setpoint (I3) — an
# absurd configured value cannot breach the floor.
CONF_ENERGY_PRECOOL_OFFSET: Final = "energy_precool_offset"
DEFAULT_ENERGY_PRECOOL_OFFSET: Final = -2.0
ENERGY_PRECOOL_OFFSET_MIN: Final = -5.0
ENERGY_PRECOOL_OFFSET_MAX: Final = 0.0
ENERGY_PRECOOL_OFFSET_STEP: Final = 0.5

# Operator-configurable pre-cool scope. Three values:
#   occupied_only — comfort-first; never bank empty zones.
#   whole_house   — operator explicitly opts in to unconditional whole-house
#                   banking when the trigger fires (still respects floor + PV).
#   auto_pv_tiered — default. Occupied-zones-only normally; expand to
#                    unoccupied zones ONLY when there is real export surplus
#                    at per-zone dispatch time (re-check, not cached).
CONF_ENERGY_PRECOOL_SCOPE: Final = "energy_precool_scope"
ENERGY_PRECOOL_SCOPE_OCCUPIED_ONLY: Final = "occupied_only"
ENERGY_PRECOOL_SCOPE_WHOLE_HOUSE: Final = "whole_house"
ENERGY_PRECOOL_SCOPE_AUTO_PV_TIERED: Final = "auto_pv_tiered"
ENERGY_PRECOOL_SCOPE_VALUES: Final = (
    ENERGY_PRECOOL_SCOPE_OCCUPIED_ONLY,
    ENERGY_PRECOOL_SCOPE_WHOLE_HOUSE,
    ENERGY_PRECOOL_SCOPE_AUTO_PV_TIERED,
)
DEFAULT_ENERGY_PRECOOL_SCOPE: Final = ENERGY_PRECOOL_SCOPE_AUTO_PV_TIERED

# Net-power threshold: must be exporting more than this (W) to qualify
# as "real solar surplus". Sign convention: negative = exporting.
# Inherited from the deleted hardcoded SOLAR_BANK threshold (was `< -500`
# at hvac_predict.py:707). Also used by the auto_pv_tiered scope's
# per-zone dispatch-time re-check (I6).
ENERGY_PRECOOL_EXPORT_THRESHOLD_W: Final = 500.0

# Hour window. Union of the two deleted windows:
#   banking: [10, 14)
#   weather: [12, 14)
# Unified window: [10, 14). End is PEAK_HOUR_START (=14) — kept as a
# Python constant in hvac_predict.py for symmetry with PEAK_HOUR_END.
ENERGY_PRECOOL_HOUR_START: Final = 10

# HC Pre-Conditioning master enable (HVAC sub-switch on HC device).
# When OFF, ALL pre-conditioning branches in
# HVACPredictor._check_pre_conditioning (weather pre-cool, solar banking,
# pre-arrival, pre-heat) short-circuit. Default ON preserves status-quo
# behavior. Mirrors the Solar HVAC Banking sibling toggle (CONF_HVAC_SOLAR_
# BANK_ENABLED) — but lives on the HC device (HVACPreConditioningSwitch),
# not the EC device, because pre-conditioning is owned end-to-end by HC.
# See PLANNING_hc_precool_toggle_oc_observability.md (D1).
CONF_HVAC_PRE_CONDITIONING_ENABLED: Final = "hvac_pre_conditioning_enabled"
DEFAULT_HVAC_PRE_CONDITIONING_ENABLED: Final = True

# Pre-cool / pre-heat forecast triggers
# (was hardcoded in hvac_predict.py as PRECOOL_FORECAST_HIGH = 90.0,
#  PREHEAT_FORECAST_LOW = 35.0).
CONF_HVAC_PRECOOL_FORECAST_HIGH: Final = "hvac_precool_forecast_high"
DEFAULT_HVAC_PRECOOL_FORECAST_HIGH: Final = 90.0  # °F
CONF_HVAC_PREHEAT_FORECAST_LOW: Final = "hvac_preheat_forecast_low"
DEFAULT_HVAC_PREHEAT_FORECAST_LOW: Final = 35.0  # °F

# v4.5.10: Hysteresis safety floor — Cover Open Temp must be at least
# this many °F below Cover Close Temp to prevent solar-gain flapping.
COVER_HYSTERESIS_MIN_GAP: Final = 3.0  # °F
CONF_HVAC_ARRESTER_ENABLED: Final = "hvac_arrester_enabled"
CONF_HVAC_AC_RESET_ENABLED: Final = "hvac_ac_reset_enabled"

# =============================================================================
# Arrester Operator-Immunity Cycle (2026-08-06)
# =============================================================================
# Livability gap: the OverrideArrester (compromise/severe/revert paths in
# hvac_override.py) and the AC-ramp (soft-nudge in the same file) can shave
# the operator's OWN manual quick-cool during peak. The arrester was designed
# to catch guest/child manual holds; shaving the operator is undocumented
# behavior. This cycle adds:
#   1. Person-scoped hold immunity — an operator-listed person's manual holds
#      are stamped immune=True and every shave path SKIPS with a ledger row.
#   2. Comfort Override — a house-wide switch that suppresses ALL corrective
#      writes for the operator when they explicitly want no interference.
#   3. Sunset — immune status and Comfort Override auto-expire on the first
#      of: durable-state transition / next_activity boundary / max-age
#      backstop; then governance resumes without force-clearing anything.

# Config-flow list (person entity_ids) of users whose manual holds are
# arrester-immune. Empty default = resolved at runtime to the first tracked
# person (the operator) — mirrors CONF_NM_SECURITY_ACK_PERSONS semantics.
CONF_HVAC_ARRESTER_IMMUNE_PERSONS: Final = "hvac_arrester_immune_persons"

# ARRESTER_IMMUNE_HOLD_MAX_S — RUNG 1 (module constant, review-required).
# Safety backstop capping how long an operator's manual hold can bypass
# arrester governance. Not a routinely-tuned knob: changing it changes the
# SAFETY envelope of the immunity feature (an accidentally-left manual
# would sit uncontrolled indefinitely otherwise). 4h ≈ typical peak-window
# comfort push duration; longer holds are more likely a "forgot to reset"
# than an active intent worth respecting.
ARRESTER_IMMUNE_HOLD_MAX_S: Final = 4 * 3600  # seconds; 4 hours

# COMFORT_OVERRIDE_MAX_S — RUNG 1 (module constant, review-required).
# House-wide "please leave me alone" sunset. 6h ≈ one evening / peak window.
# Same rationale as ARRESTER_IMMUNE_HOLD_MAX_S: safety envelope, not a
# live-tunable comfort dial. Kill-switch semantics: setting to 0 disables
# the max-age sunset (durable-state sunset still fires).
COMFORT_OVERRIDE_MAX_S: Final = 6 * 3600  # seconds; 6 hours

# DURABLE_HOUSE_STATES — LEGACY. No longer the arrester policy source.
# Kept ONLY so old imports don't crash. All arrester-family sunset sites
# now consult ``house_state_invalidates_arrester_hold`` (defined below),
# which uses ARRESTER_HOLD_PRESERVING_STATES as the single denylist source
# of truth (ARREST-SUNSET-1, 2026-08-07). Do NOT add new readers of this
# constant — they'll silently drift from the real policy.
DURABLE_HOUSE_STATES: Final = frozenset({"sleep", "away", "vacation"})

# ARRESTER_HOLD_PRESERVING_STATES — the DENYLIST source of truth for
# whether a house-state transition sunsets an arrester-family hold (Temp
# Arrester Override + operator immune-holds). Operator-directed rule
# 2026-08-07: only ``arriving`` and ``guest`` preserve the hold; every
# other transition invalidates it.
#
# Chosen as a denylist (not an allowlist) so that an UNCLASSIFIED future
# house state defaults to INVALIDATING — the fail-safe direction: the
# arrester regains governance rather than a stale suppression persisting
# forever. Full house-state vocabulary lives in
# const.py:HOUSE_STATE_TRIGGER_VALUES (imported by the tests to keep the
# denylist honest — adding a 10th state breaks the parametrized coverage
# test until it is classified).
ARRESTER_HOLD_PRESERVING_STATES: Final = frozenset(
    {"arriving", "guest", "waking"}
)
# ``waking`` is the morning-twin of ``arriving`` (see house_state.py): a
# transient shim reachable ONLY from SLEEP (SLEEP: {WAKING, AWAY}) that
# exits to HOME_DAY/AWAY within ~60s of hysteresis. Same non-durable
# tier as ARRIVING (60s) — contrast with HOME_* (120s) / GUEST (300s) /
# SLEEP (600s) / VACATION (7200s). The state machine itself classifies
# it as transient, so it belongs in the preserve set.

# ARRESTER_OVERRIDE_MIN_LIFE_S — RUNG 1 (module constant, review-required).
# Minimum life grace for arrester-family holds: a state-transition sunset
# cannot fire while (now - started_ts) < ARRESTER_OVERRIDE_MIN_LIFE_S.
# Rationale: without this grace, preserving the transient states
# (arriving/waking/guest) is decorative — an override engaged during
# ``waking`` is nullified ~60s later when the house settles into
# HOME_DAY, which invalidates. The grace makes the contract predictable
# in one sentence: "flipping it on always buys at least 15 minutes;
# after that, any real context change ends it."
#
# INVARIANT: min-life MUST NOT outrank max-age (COMFORT_OVERRIDE_MAX_S,
# ARRESTER_IMMUNE_HOLD_MAX_S). 900 < 21600 today, but code defensively
# so a future retune of either knob cannot let a hold outlive its cap.
#
# Kill-switch semantics: set to 0 to disable the grace entirely (a
# state-transition sunset fires immediately regardless of age).
ARRESTER_OVERRIDE_MIN_LIFE_S: Final = 15 * 60  # seconds; 15 minutes

# ARRESTER_OVERRIDE_EXPIRY_WARN_S — RUNG 1 (module constant, review-required).
# OVERRIDE-NOTIFY-1 (operator-approved 2026-08-08): pre-warn lead time.
# Schedules a one-shot LOW NM note at
# (COMFORT_OVERRIDE_MAX_S - ARRESTER_OVERRIDE_EXPIRY_WARN_S) after
# engagement so the operator has time to re-engage before the auto-
# release. Operator: "the only real optimization is getting a text that
# says your override is about to expire 5 mins before a boundary."
# Kill-switch: set to 0 to disable pre-warn scheduling entirely.
ARRESTER_OVERRIDE_EXPIRY_WARN_S: Final = 5 * 60  # seconds; 5 minutes


def house_state_invalidates_arrester_hold(state: str | None) -> bool:
    """Return True iff transitioning INTO ``state`` should sunset an
    arrester-family hold. Empty / None state → False (transient, no
    decision yet). This is the SINGLE source of truth consulted by both
    ``sunset_temp_arrester_override`` and ``sunset_immune_holds``; keeping
    two independent expressions of the policy is exactly the fork that
    was the original ARREST-SUNSET-1 bug.
    """
    return bool(state) and state not in ARRESTER_HOLD_PRESERVING_STATES

# Marker option (persisted in entry.options) recording whether Temp Arrester
# Override was ACTIVE when HA shut down / reloaded. Read at setup:
# * If True → Temp Arrester Override was ON pre-restart. Because the switch
#   is deliberately NOT a RestoreEntity (default-OFF is the safe state), the
#   post-restart value is OFF. Fire a one-time LOW NM note at setup so the
#   operator knows their engagement was dropped, and clear the marker.
# * If absent/False → nothing to do.
# Written by set_comfort_override() (via the switch) on every toggle.
CONF_HVAC_TEMP_ARRESTER_OVERRIDE_MARKER: Final = (
    "hvac_temp_arrester_override_was_active"
)

# ARRESTER_IMMUNITY_VOICE_CONTEXTS — RUNG 1 (module constant, review-required).
# Operator-ruled 2026-08-06 (default False): voice/Assist-originated calls
# that happen to carry an immune user's user_id MUST NOT inherit immunity.
# The arrester's manual-hold detection SHOULD only respect immunity for
# direct operator actions (frontend touch of the thermostat card, physical
# thermostat dial that the operator's account authored — the "I meant it"
# moment). Voice pipelines running under the operator's HA user are NOT
# a reliable expression of the operator's intent to override arrester
# governance for hours.
#
# ==== HONEST DISCRIMINATOR INVESTIGATION (2026-08-06) ====
# HA's ``homeassistant.core.Context`` exposes: ``id``, ``user_id``,
# ``parent_id`` (+ deprecated ``origin_event``). There is NO explicit
# "originated from voice pipeline" flag. The only usable signals are:
#   1. ``user_id``: identifies the HA user; useless for voice-vs-app
#      when both share the operator account.
#   2. ``parent_id``: the id of the context that STARTED this chain
#      (e.g. an automation trigger event, or the conversation intent
#      event from the assist pipeline).
#
# Direct frontend UI calls (Lovelace card tap, thermostat entity card,
# Developer Tools -> Services) generally arrive via the WebSocket API
# with ``parent_id == None`` — they are USER-initiated with no chained
# origin. Voice/Assist calls, automation-triggered calls, script calls,
# scene activations, and any recovered-from-event chain generally have
# a non-None ``parent_id`` (the pipeline / automation / script id).
#
# LANDING TIER: **Tier 3 — documented best-effort.** With False, we
# additionally require ``context.parent_id is None`` before stamping
# immunity. This EXCLUDES voice pipelines (parent_id references the
# conversation intent context), automation-driven writes, and any
# chained call. It DOES NOT exclude a voice agent that happens to
# issue a direct service call with no parent — no such pattern is
# known in current HA, but it is not architecturally forbidden. The
# strict guarantee therefore requires an operational discipline: keep
# voice/Assist authenticated as a DEDICATED HA user (not the operator).
# See ``hvac_override._is_immunity_context_eligible`` and the setup
# WARNING emitted from ``__init__.async_setup_entry`` when this
# constant is False.
#
# True = permissive — any context whose user resolves to an immune
#        person stamps immunity (voice pipelines included). The
#        documented escape hatch, retained for the operator's option.
# False = restrictive (SHIPPED DEFAULT) — additionally require
#        ``context.parent_id is None`` as described above.
ARRESTER_IMMUNITY_VOICE_CONTEXTS: Final = False

# v4.7.7 A1: AC Nudge decouple — standalone soft-nudge feature toggle, paired
# with (not gated by) AC Reset. Default ON. See hvac_override.py Gate 0a/0b.
CONF_HVAC_AC_NUDGE_ENABLED: Final = "hvac_ac_nudge_enabled"
CONF_HVAC_FAN_CONTROL_ENABLED: Final = "hvac_fan_control_enabled"

# v3.17.0: Zone Intelligence config keys
CONF_HVAC_VACANCY_GRACE_MINUTES: Final = "hvac_vacancy_grace_minutes"
CONF_HVAC_VACANCY_GRACE_CONSTRAINED: Final = "hvac_vacancy_grace_constrained"
CONF_HVAC_MAX_OCCUPANCY_HOURS: Final = "hvac_max_occupancy_hours"
CONF_ZONE_VACANCY_SWEEP_ENABLED: Final = "zone_vacancy_sweep_enabled"
CONF_PERSON_PREFERRED_ZONES: Final = "person_preferred_zones"
CONF_ZONE_PERSONS: Final = "zone_persons"
CONF_ZONE_CAMERAS: Final = "zone_cameras"
CONF_PRE_ARRIVAL_SOURCES: Final = "pre_arrival_sources"
DEFAULT_PRE_ARRIVAL_SOURCES: Final = ["geofence", "ble", "camera_face"]
# HVAC W1/W2 finish D5 (HVAC-PRE-ARRIVAL-BORROW-LIFETIME-1): knob 35
# "Pre-Arrival Window (min)". RUNG 3 (Number entity + settings-form field,
# knob-52 precedent) — the operator asked for it and tunes it by
# observation. How long a pre-arrival stays active with no arrival, AND the
# longest a pre-arrival pre-cool borrow may live (counted from the borrow's
# own start). Range 5-110: max 110 plus one 5-min pass stays under the 7200 s
# EXCURSION_LEASE_MAX_S backstop, so a pre-arrival borrow never reaches
# `lease_expiry`. 0 is not allowed; switching pre-arrival off is the job of
# the `35 · Pre-Arrival Conditioning` switch. Default = PRE_ARRIVAL_TIMEOUT_MINUTES.
CONF_HVAC_PRE_ARRIVAL_WINDOW_MINUTES: Final = "hvac_pre_arrival_window_minutes"
HVAC_PRE_ARRIVAL_WINDOW_MINUTES_MIN: Final = 5
HVAC_PRE_ARRIVAL_WINDOW_MINUTES_MAX: Final = 110
HVAC_PRE_ARRIVAL_WINDOW_MINUTES_STEP: Final = 5

# v3.19.0: Face-confirmed arrivals
FACE_FRESHNESS_SECONDS: Final = 30
FACE_ARRIVAL_COOLDOWN_SECONDS: Final = 60

# ============================================================================
# Defaults
# ============================================================================

DEFAULT_MAX_SLEEP_OFFSET: Final = 1.5  # F
# HVAC W1-B D4a (ruling 14, 2026-09-27): compromise default 30 -> 15 min and a
# named UI/read ceiling. RUNG 1 (module constant, review-required) — the cap
# bounds how long a compromise borrow (gate (e) row, S3) can hold a zone
# before S4 reverts; longer than the cap is a footgun, not a preference.
DEFAULT_COMPROMISE_MINUTES: Final = 15
HVAC_COMPROMISE_MINUTES_MAX: Final = 15
# A-L4: floor mirrors the config-flow slider minimum (config_flow.py ~6110).
HVAC_COMPROMISE_MINUTES_MIN: Final = 5


def clamp_hvac_compromise_minutes(value: Any) -> int:
    """W1-B D4a (+A-L4 floor, C-2): clamp a compromise-minutes value into
    [HVAC_COMPROMISE_MINUTES_MIN, HVAC_COMPROMISE_MINUTES_MAX]. Malformed ->
    default. Applied by `HVACCoordinator.__init__` (every constructor caller,
    the load-bearing site) and by the options read / form default."""
    try:
        raw = int(value)
    except (TypeError, ValueError):
        raw = DEFAULT_COMPROMISE_MINUTES
    return max(HVAC_COMPROMISE_MINUTES_MIN, min(HVAC_COMPROMISE_MINUTES_MAX, raw))


def _read_hvac_compromise_minutes(options: dict) -> int:
    """W1-B D4a: CLAMP-ON-READ for the compromise minutes option.

    Single install (no migration): a stored value outside [5, 15] is
    clamped on read. Reversible, idempotent. Malformed -> default.
    """
    return clamp_hvac_compromise_minutes(
        options.get(CONF_HVAC_COMPROMISE_MINUTES, DEFAULT_COMPROMISE_MINUTES)
    )


# HVAC W1-B §5.P5 — S1 reclaim-rate anomaly trip-wire. RUNG 1 (module
# constant, review-required): more than N S1 manual write-throughs on ONE
# zone inside the window means something keeps re-creating a manual hold
# faster than S1 reclaims it (a fight), which is a defect to surface, not a
# knob to tune. Kill-switch: N <= 0 disables the trip-wire.
S1_RECLAIM_RATE_LIMIT_N: Final = 3
S1_RECLAIM_RATE_WINDOW_S: Final = 30 * 60  # seconds; 30 minutes
DEFAULT_AC_RESET_TIMEOUT: Final = 10  # minutes
DEFAULT_FAN_ACTIVATION_DELTA: Final = 2.0  # F
DEFAULT_FAN_HYSTERESIS: Final = 1.5  # F
DEFAULT_FAN_MIN_RUNTIME: Final = 10  # minutes
DEFAULT_ARRESTER_ENABLED: Final = True
DEFAULT_AC_RESET_ENABLED: Final = True
# v4.7.7 A1: AC Nudge default — ON. Mirror DEFAULT_AC_RESET_ENABLED so a fresh
# install gets soft-nudge detection out of the box.
DEFAULT_HVAC_AC_NUDGE_ENABLED: Final = True
DEFAULT_FAN_CONTROL_ENABLED: Final = True

# v3.17.0: Zone Intelligence defaults
DEFAULT_VACANCY_GRACE_MINUTES: Final = 15  # Normal grace period
DEFAULT_VACANCY_GRACE_CONSTRAINED: Final = 5  # Grace during energy coast/shed
DEFAULT_MAX_OCCUPANCY_HOURS: Final = 8  # Stale sensor failsafe threshold
# Knob 47 "Entry Wait" — HVAC fast occupancy response D5 (v5.103.20, plan
# §5b, ruling R3 "1 minute"). SEMANTICS MOVED: the value is no longer a
# LIGHTING-session dwell (that skip, hvac.py v4.2.2, is RETIRED — it read the
# clock HVAC occupancy was built to be independent of, state of play §3.2).
# It is now the ENTRY TRANSIT FILTER: in home_day / home_evening, a room in a
# zone whose last APPLIED S1 write was `away` only arms HVAC occupancy after
# this many minutes of persisted evidence (episodes join across gaps of at
# most min(hold, W)). Re-arms within the Return Window (knob 52,
# CONF_HVAC_RETURN_WINDOW_MINUTES) of a real release stay immediate; a room
# with CONF_HVAC_SKIP_ENTRY_WAIT set never waits. 0 = filter off (REV 3 behaviour). Unit stays
# minutes; entity/unique_id unchanged. Rung 3 (Number entity), default 1;
# the live value stays 0 until the operator sets it (checkpoint item 4).
DEFAULT_ZONE_ENTRY_DWELL_MINUTES: Final = 1
CONF_HVAC_ZONE_ENTRY_DWELL: Final = "hvac_zone_entry_dwell"  # Config key
# D5 room-only RETURN WINDOW (fix-up round 1, operator ruling 2): "Return
# Window (min)" — a rung-3 Number entity (`number.ura_hvac_coordinator_52_
# return_window_min`), default 10, range 0-60, is the LIVE source; this default
# seeds the coordinator until the entity/options write. Counted from the
# ROOM's evidence release after an arm whose evidence spanned >= W (never
# renewed by a short arm, so a ghosting sensor cannot chain it).
# Deliberately separate from HVAC_QUICK_RETURN_WINDOW_S (the alarm window
# from the ZONE's away) — Bug Class #63. 0 = exemption off.
CONF_HVAC_RETURN_WINDOW_MINUTES: Final = "hvac_return_window_minutes"
DEFAULT_HVAC_RETURN_WINDOW_MINUTES: Final = 10  # operator 2026-09-28: "say 5 or 10" -> 10 (must exceed the 5-min vacancy grace)
HVAC_RETURN_WINDOW_MINUTES_MAX: Final = 60
# D5 pending-hold CAP (fix-up round 1, operator ruling 1): if a zone has
# been held ONLY by never-persisted episodes for longer than this, stop
# holding and let the vacancy away through (one `pending_hold_capped`
# ledger row per spell). Rung 1 — bounds the unbounded re-pending case the
# plan §7.1 recorded.
HVAC_PENDING_HOLD_CAP_S: Final = 600
# Added to `episode_start + W` for the D5 arm re-check timer so it fires
# after the room coordinator's refresh that makes the episode persist.
HVAC_ARM_RECHECK_SLACK_S: Final = 1

# v3.17.0 → v5.7.1: Solar banking constants.
# SOLAR_BANK_SOC_MIN + SOLAR_BANK_FLOOR retained — both still referenced
# by the unified Energy Saver Pre-Cool path (the SOC floor for cool-day
# banking; the absolute 72°F floor clamp invariant I3).
# SOLAR_BANK_TEMP_MIN + SOLAR_BANK_OFFSET deleted in v5.7.1 — the offset
# is now operator-configurable (CONF_ENERGY_PRECOOL_OFFSET) and the
# forecast-hot threshold is unified with the weather-pre-cool threshold
# self._precool_forecast_high.
SOLAR_BANK_SOC_MIN: Final = 95  # % — battery must be effectively full
SOLAR_BANK_FLOOR: Final = 72.0  # °F — absolute minimum cooling setpoint
MIN_DEADBAND: Final = 2.0  # °F — Ecobee auto mode minimum

# v3.17.0: Pre-arrival
PRE_ARRIVAL_FAN_TIMEOUT: Final = 15  # Minutes before auto-off
PRE_ARRIVAL_TIMEOUT_MINUTES: Final = 30  # Minutes before stale pre-arrival cleared
# Knob 35 default (see CONF_HVAC_PRE_ARRIVAL_WINDOW_MINUTES above).
DEFAULT_HVAC_PRE_ARRIVAL_WINDOW_MINUTES: Final = PRE_ARRIVAL_TIMEOUT_MINUTES


def clamp_hvac_pre_arrival_window_minutes(value: Any) -> int:
    """Clamp knob 35 into [MIN, MAX]; malformed -> default. Every reader
    (setup, options apply, Number entity) goes through this so a stored value
    above 110 can never push a pre-arrival borrow past the lease cap."""
    try:
        raw = int(value)
    except (TypeError, ValueError):
        raw = DEFAULT_HVAC_PRE_ARRIVAL_WINDOW_MINUTES
    return max(
        HVAC_PRE_ARRIVAL_WINDOW_MINUTES_MIN,
        min(HVAC_PRE_ARRIVAL_WINDOW_MINUTES_MAX, raw),
    )


# HVAC W1/W2 finish D4: the pre-arrival pre-cool offset from the BASELINE
# cool setpoint (one write, no ratchet). RUNG 1 (module constant) — a comfort
# magnitude with no evidence yet for a live knob.
PRE_ARRIVAL_PRECOOL_OFFSET_F: Final = -2.0
# The excursion `caller_site` a pre-arrival pre-cool borrow begins with (its
# `climate_write` site stays `S12_pre_cool`). Read by the D3 reconciliation,
# the Q7 reference-preset rule and the interrupt pull in
# `_expire_pre_arrival_zones`.
S12_PRE_ARRIVAL_SITE: Final = "S12_pre_arrival"
# HVAC-PRECOOL-STANDDOWN-WHEN-COOL-1 D2 (plan PLANNING_hvac_precool_standdown_
# and_seasons.md rev 4): the arrival PRE-HEAT leg. Same lifecycle as the
# pre-arrival pre-cool (BANKING kind, ended by the pre-arrival end path); its
# own `caller_site` (the `climate_write` site is `S13_pre_heat`, reason
# `pre_arrival` — the energy pre-heat shares that site with reason
# `pre_heat`). RUNG 1: identifiers, not behaviour numbers.
S13_PRE_ARRIVAL_SITE: Final = "S13_pre_arrival"
# Every reader that keys on "is this a pre-arrival borrow" tests membership in
# this set, never `== S12_PRE_ARRIVAL_SITE` (lint
# `test_no_raw_s12_prearrival_site_comparisons`).
PRE_ARRIVAL_CALLER_SITES: Final = frozenset({S12_PRE_ARRIVAL_SITE, S13_PRE_ARRIVAL_SITE})
# Heat-leg offset from the arrival preset's configured HEAT setpoint (mirror of
# PRE_ARRIVAL_PRECOOL_OFFSET_F). RUNG 1 — a comfort magnitude with no evidence
# yet for a live knob. 0 = pre-heat to the Home heat; not a kill.
PRE_ARRIVAL_PREHEAT_OFFSET_F: Final = 2.0
# Stand-down margin shared by both legs (cool: T <= effective_high + margin
# stands down; heat: T >= effective_low - margin stands down). RUNG 1 (operator
# ruling O3, no ask for a live knob); Carrier reads whole degrees, so only
# integers change behaviour. 0.0 still stands down inside the band — not a kill.
PRE_ARRIVAL_STANDDOWN_MARGIN_F: Final = 0.0
# Back-outs (RUNG 1: turning either off should take review). False = today's
# behaviour exactly: no cool stand-down / no heat leg. Switch 35 "Pre-Arrival
# Conditioning" already turns the whole feature off live.
PRE_ARRIVAL_PRECOOL_STANDDOWN_ENABLED: Final = True
PRE_ARRIVAL_PREHEAT_ENABLED: Final = True
# D3: the thermostat `hvac_mode` values in which each leg runs. HA mode
# vocabulary, not a tunable (RUNG 1). The heat leg runs ONLY in `heat_cool`
# (review M3: a low/high pair in single `heat` is unverified per brand and a
# deferred begin re-tries every pass; single `heat` and `auto` are parked).
# A readable mode outside the set skips that leg; an unreadable mode
# (PRE_ARRIVAL_UNREADABLE_MODES) fails OPEN on the cool leg (legacy write) and
# CLOSED on the heat leg.
PRE_ARRIVAL_LEG_MODES: Final = {
    "cool": frozenset({"heat_cool", "cool"}),
    "heat": frozenset({"heat_cool"}),
}
PRE_ARRIVAL_UNREADABLE_MODES: Final = frozenset({"", "unknown", "unavailable"})
# HVAC Batch D (HVAC-WRITES-WHILE-THERMOSTAT-UNAVAILABLE-1): climate entity
# states in which the heat_cool enforcer (B1) and S1 do NOT write — the
# integration cannot act on them and every tick re-sent the same write (09-28
# 14:24-17:21: 37 B1 writes on zone_1 with values_before.hvac_mode =
# unavailable, plus an S1 away write every tick). RUNG 1 (module constant): HA
# state vocabulary, not a tunable. A missing entity (state None) is NOT in the
# set — that is a config gap, not an outage.
HVAC_CLIMATE_UNREADABLE_STATES: Final = frozenset({"unavailable", "unknown"})
# Q7 (operator ruling, fix-up 1: "Home for pre-arrivals"): house states whose
# ARRIVAL target is `sleep`; every other house state arrives to `home`.
PRE_ARRIVAL_SLEEP_ARRIVAL_STATES: Final = ("sleep", "waking")


def pre_arrival_reference_preset(house_state: Any) -> str:
    """The S1 preset a person arriving would get — the reference preset for
    an interrupted PRE-ARRIVAL pre-cool. Never `away` / `vacation`: a
    pre-arrival means someone is expected (an empty-house `away` state
    still arrives to `home`)."""
    return "sleep" if house_state in PRE_ARRIVAL_SLEEP_ARRIVAL_STATES else "home"
# HVAC W1/W2 finish D1: how many of URA's own recent `set_temperature` writes
# per entity the arrester compares a within-manual change against. RUNG 1
# (module constant) — it DEFINES what counts as a human, so changing it must
# require review. Measured (P1, 09-26 -> 09-28, N = 53): every URA echo
# matched within the last 4 writes.
ARRESTER_URA_WRITE_RING_DEPTH: Final = 4

# v3.17.0: Duty cycle
# HVAC-D5-REFRAME-AND-OCCUPANCY-GATE-1 (D-b3): the three duty-cycle
# numbers below are the DEFAULTS for the Rung-3 entity knobs (Number
# entities on the HVAC Coordinator device). LIVE values are read via
# HVACCoordinator.duty_cycle_window_seconds /
# duty_cycle_coast_pct / duty_cycle_shed_pct — the accumulator +
# enforcement site consult those properties, NOT the module constants.
# Kill semantics: `0` on either cap = D5 disabled for that mode.
# `d5_enabled=False` = D5 disabled entirely (accumulator still runs;
# enforcement gated off).
# Framing: D5 is NOT compressor protection (the Bryant Infinity board
# is natively protected); D5 is EC coast/shed energy-shed policy —
# occupancy-blind. Occupancy-gate applied at the force-away site.
DUTY_CYCLE_WINDOW_SECONDS: Final = 20 * 60  # 20-minute rolling window
DUTY_CYCLE_SHED: Final = 0.50  # 50% max runtime during shed
DUTY_CYCLE_COAST: Final = 0.75  # 75% max runtime during coast

# D-b3 entity-knob defaults + ranges (persisted via entry.options).
CONF_HVAC_DUTY_CYCLE_WINDOW_MIN: Final = "hvac_duty_cycle_window_minutes"
DEFAULT_HVAC_DUTY_CYCLE_WINDOW_MIN: Final = 20
MIN_HVAC_DUTY_CYCLE_WINDOW_MIN: Final = 5
MAX_HVAC_DUTY_CYCLE_WINDOW_MIN: Final = 60

CONF_HVAC_DUTY_CYCLE_COAST_PCT: Final = "hvac_duty_cycle_coast_pct"
DEFAULT_HVAC_DUTY_CYCLE_COAST_PCT: Final = 75  # matches DUTY_CYCLE_COAST
MIN_HVAC_DUTY_CYCLE_COAST_PCT: Final = 0  # 0 = coast D5 disabled
MAX_HVAC_DUTY_CYCLE_COAST_PCT: Final = 100

CONF_HVAC_DUTY_CYCLE_SHED_PCT: Final = "hvac_duty_cycle_shed_pct"
DEFAULT_HVAC_DUTY_CYCLE_SHED_PCT: Final = 50  # matches DUTY_CYCLE_SHED
MIN_HVAC_DUTY_CYCLE_SHED_PCT: Final = 0  # 0 = shed D5 disabled
MAX_HVAC_DUTY_CYCLE_SHED_PCT: Final = 100

CONF_HVAC_D5_ENABLED: Final = "hvac_d5_enabled"
DEFAULT_HVAC_D5_ENABLED: Final = True

# ============================================================================
# ARREST-COMFORT-1 Cycle A — Comfort-Delay grace (2026-08-10)
# ----------------------------------------------------------------------------
# When an occupant makes a "toward-comfort" manual thermostat change in an
# occupied zone with SOC ≥ floor and no active shed, the arrester DELAYS its
# corrective write for COMFORT_GRACE_MIN. See docs/planning/PLANNING_arrester
# _comfort_delay.md rev-2. Grants are keyed by zone_id alone (probe measured
# zero multi-thermostat zones — AUDIT §metric 4 simplification). All knobs
# kill-switched per §4.6.
# ============================================================================

# COMFORT_GRACE_MIN — RUNG 3 default (entity-knob, persisted Number).
# Length of the delay in minutes. `0` = feature disabled: every request falls
# through to standard arrest (verified by unit test). Fix-up A-HIGH-1: this
# module constant is now the DEFAULT seeded into the ComfortGraceMinutesNumber
# entity; the LIVE value is read via HVACCoordinator.comfort_grace_min.
COMFORT_GRACE_MIN: Final = 30  # minutes
CONF_COMFORT_GRACE_MIN: Final = "hvac_comfort_grace_min"
DEFAULT_COMFORT_GRACE_MIN: Final = COMFORT_GRACE_MIN
MIN_COMFORT_GRACE_MIN: Final = 0
MAX_COMFORT_GRACE_MIN: Final = 240

# COMFORT_SOC_FLOOR_PCT — RUNG 3 default (entity-knob, persisted Number).
# Battery SOC (percent) at grant instant, at or above which the delay is
# granted. `0` = SOC gate disabled — grants regardless of battery
# (deliberate blackout-risk acceptance). Boot WARN when 0 < v < 20.
# Fix-up A-HIGH-1: LIVE value read via HVACCoordinator.comfort_soc_floor_pct.
COMFORT_SOC_FLOOR_PCT: Final = 80  # percent
CONF_COMFORT_SOC_FLOOR_PCT: Final = "hvac_comfort_soc_floor_pct"
DEFAULT_COMFORT_SOC_FLOOR_PCT: Final = COMFORT_SOC_FLOOR_PCT
MIN_COMFORT_SOC_FLOOR_PCT: Final = 0
MAX_COMFORT_SOC_FLOOR_PCT: Final = 100

# COMFORT_DELTA_MIN_F — RUNG 1 (module constant, review-required).
# Minimum |setpoint delta| on the comfort-relevant leg for the predicate to
# fire. Guards against phantom-taps and drive-by nudges being latched as
# comfort requests. Effectively-∞ (large number) = predicate never fires.
COMFORT_DELTA_MIN_F: Final = 2.0  # °F

# ============================================================================
# HVAC-PRESET-FLAP-1: Duty off-phase honesty (2026-08-11)
# ----------------------------------------------------------------------------
# When the D5 duty limiter forces the off-phase in an OCCUPIED zone, route
# the write through emit_set_temperature at (home_target_high + OFFSET)
# instead of `set_preset_mode("away")`. Attribute + distinct ledger reason
# expose the mechanism honestly. See docs/planning/PLANNING_preset_flap_
# offphase_honesty.md. Kill-switch: hvac_offphase_honesty_enabled.
# ============================================================================

# COMFORT_OFFPHASE_OFFSET_F — RUNG 3 default (entity-knob, persisted Number).
# Degrees F above the home cool baseline to hold during the duty off-phase.
# `0` = admitted DIAGNOSTIC config: the off-phase ceiling collapses to the
# raw home cool baseline, which may still permit compressor demand. INV #1
# is documented INERT at 0 (§1 inertness clause (f)); boot INFO log emitted.
COMFORT_OFFPHASE_OFFSET_F: Final = 2.0  # °F
# S14 REMOVED 2026-09-16 — TOMBSTONED, NOT DELETED.
# The off-phase ceiling hold is gone (see hvac.py), so nothing reads these.
# They are kept ONLY because the option KEYS may still exist in a stored
# config entry: deleting the names would make a stale key unreadable rather
# than merely inert. Per dead-does-not-mean-delete, this is the
# KEEP+DOCUMENT bucket — no consumer, no control, no observability.
# Safe to delete once no config entry carries the keys.
CONF_COMFORT_OFFPHASE_OFFSET_F: Final = "hvac_comfort_offphase_offset_f"
DEFAULT_COMFORT_OFFPHASE_OFFSET_F: Final = COMFORT_OFFPHASE_OFFSET_F
MIN_COMFORT_OFFPHASE_OFFSET_F: Final = 0.0
MAX_COMFORT_OFFPHASE_OFFSET_F: Final = 6.0

# HVAC_OFFPHASE_HONESTY_ENABLED — RUNG 3 kill-switch (persisted Switch).
# False = pre-cycle behavior: D5 else-limb falls through to
# `effective_preset = "away"` (S1 forced-away preset write). Boot WARN when
# False so a persisted kill-switch state is visible in logs.
CONF_HVAC_OFFPHASE_HONESTY_ENABLED: Final = "hvac_offphase_honesty_enabled"
DEFAULT_HVAC_OFFPHASE_HONESTY_ENABLED: Final = True

# HVAC-GOVERNED-EXCURSION-1 D2 §4.7 Excursion Primitive kill switch
# (`excursion_primitive_enabled`) — RETIRED 2026-09-27 by HVAC W1-B decision
# 51: borrow records are always written; a stored option value is ignored.

# COMFORT_TEMP_MAX_AGE_S — RUNG 1 (module constant).
# Maximum age (seconds) of the `current_temperature` attribute for the
# predicate to trust the direction check. Stale reads fail closed.
# `0` = every read treated as stale → predicate always fails closed.
COMFORT_TEMP_MAX_AGE_S: Final = 900  # seconds; 15 minutes

# COMFORT_TOTAL_MAX_MIN — RUNG 1 (module constant).
# Absolute backstop for concession-ladder duration (Cycle B; inert in
# Cycle A). Present now so both cycles reference one source of truth.
# `0` = no concession possible in Cycle B.
COMFORT_TOTAL_MAX_MIN: Final = 60  # minutes

# Override Arrester thresholds
OVERRIDE_SEVERE_DELTA: Final = 3.0  # F — severe override threshold
OVERRIDE_NORMAL_DELTA: Final = 1.0  # F — normal override threshold
OVERRIDE_SEVERE_GRACE_MINUTES: Final = 2  # grace before reverting severe
OVERRIDE_NORMAL_GRACE_MINUTES: Final = 5  # grace before compromise on normal
OVERRIDE_COAST_TOLERANCE_BONUS: Final = 1.0  # F — widen tolerance during energy coast

# ARRESTER-CLOUDFLAP-FALSEPOS-1 (2026-09-12): after a Carrier cloud fault the
# thermostat entity returns from `unavailable` and the ha_carrier integration
# may re-post preset/setpoint attributes a tick or two after `available`, which
# the override-detector would otherwise book as a phantom manual override.
# Primary signal is `old_state.state == "unavailable"` on the triggering event
# (verified: all 3 zones drop+recover in the SAME tick, 0.000s spread, 11/11);
# this grace absorbs the follow-up ticks where old_state is now a normal
# state but attributes are still settling. Kept short so a GENUINE
# single-zone human override (siblings untouched, no recent recovery stamp)
# is UNTOUCHED. Numbers-Get-Knobs rung 1 (module const): a change here is a
# safety-shaped decision (mis-suppresses a real override) so must ride code
# review, not an operator entity.
OVERRIDE_RECONNECT_GRACE_S: Final = 30

# AC Reset (legacy v3.8.3 — preserved for hard-reset escalation path)
AC_RESET_MAX_PER_DAY: Final = 2  # max resets per zone per day
AC_RESET_STUCK_MINUTES: Final = 10  # minutes past setpoint before reset
AC_RESET_OFF_DURATION_SECONDS: Final = 60  # seconds to hold off during reset

# ============================================================================
# v4.5.11 — AC Energy-Aware Ramp-Down
# ----------------------------------------------------------------------------
# Detects "AC reached setpoint, kept cooling, kept burning kWh" — the dominant
# Texas-summer waste pattern that v3.8.3 AC Reset doesn't catch (it only fires
# when current > target). Soft nudge (target + Δ°F for N min) tries to coax a
# variable-speed compressor to ramp down before falling back to the existing
# hard reset. kWh-rate is the primary gate; sustained-time is secondary
# debounce. Master switch defaults OFF (opt-in).
# ============================================================================

# Master toggle for the entire AC ramp-down feature. House-wide kill-switch.
# Default OFF on first install (feature is invasive — user opts in after
# they've seen the controls and configured per-zone ac_load_sensor).
CONF_HVAC_AC_RAMP_MASTER_ENABLED: Final = "hvac_ac_ramp_master_enabled"
DEFAULT_HVAC_AC_RAMP_MASTER_ENABLED: Final = False

# House-wide tunables (Number sliders on URA: HVAC Coordinator device)
CONF_HVAC_AC_NUDGE_SIZE: Final = "hvac_ac_nudge_size"
DEFAULT_HVAC_AC_NUDGE_SIZE: Final = 1.5  # °F — added to target_temp_high

CONF_HVAC_AC_NUDGE_DURATION: Final = "hvac_ac_nudge_duration"
DEFAULT_HVAC_AC_NUDGE_DURATION: Final = 5  # minutes nudge held before restore

# v4.7.17.1: Runtime-tunable post-restore evaluation window. Was the const
# AC_NUDGE_EVALUATION_DELAY_S below (still kept as a fallback default + as
# a backward-compatible import target). Range 60-1200s lets the operator
# tune empirically without re-deploying. Mid-flight change of this value
# does NOT reschedule the currently-active eval timer (one-shot
# async_call_later); the next nudge picks up the new value.
CONF_HVAC_AC_NUDGE_EVAL_DELAY: Final = "hvac_ac_nudge_eval_delay"
DEFAULT_HVAC_AC_NUDGE_EVAL_DELAY: Final = 600  # seconds — preserves legacy default

CONF_HVAC_AC_SUSTAINED_SAMPLES: Final = "hvac_ac_sustained_samples"
DEFAULT_HVAC_AC_SUSTAINED_SAMPLES: Final = 3  # consecutive samples > threshold

CONF_HVAC_AC_DETECTION_TIME_GATE: Final = "hvac_ac_detection_time_gate"
DEFAULT_HVAC_AC_DETECTION_TIME_GATE: Final = 10  # minutes overshoot before action

CONF_HVAC_AC_HARD_RESET_DAILY_LIMIT: Final = "hvac_ac_hard_reset_daily_limit"
DEFAULT_HVAC_AC_HARD_RESET_DAILY_LIMIT: Final = 2  # compressor protection cap

CONF_HVAC_AC_HARD_RESET_MIN_INTERVAL: Final = "hvac_ac_hard_reset_min_interval"
DEFAULT_HVAC_AC_HARD_RESET_MIN_INTERVAL: Final = 120  # minutes between hard resets

# Per-zone tunable (one Number slider per AC zone — kwh threshold scales
# with AC tonnage, the only variable that does, so house-wide would force
# a 4-ton unit to use the 3-ton threshold or vice versa). Stored on
# ZoneState.kwh_rate_threshold.
CONF_HVAC_AC_KWH_RATE_THRESHOLD: Final = "hvac_ac_kwh_rate_threshold"
DEFAULT_HVAC_AC_KWH_RATE_THRESHOLD: Final = 0.8  # kW (3-ton heuristic; 4-ton ≈ 1.0)

# Per-zone form field — entity_id of the kW/kWh sensor for this zone's AC
# (Span panel circuit, Emporia Vue, etc.). Optional. When unset, the ramp-
# down feature is OFF for that zone (graceful degrade — no false triggers).
CONF_HVAC_AC_LOAD_SENSOR: Final = "hvac_ac_load_sensor"

# Per-zone form field — opt-out at zone level even when master is ON.
CONF_HVAC_AC_RAMP_ZONE_ENABLED: Final = "hvac_ac_ramp_zone_enabled"
DEFAULT_HVAC_AC_RAMP_ZONE_ENABLED: Final = True

# HVAC W1-C P2 (operator on-site check 2026-10-05) — the thermostat's own
# minimum gap between its heat and cool setpoints ("Heat/Cool Min Delta",
# an installer setting; 5 °F on the Wigton ecobees). RUNG 2: per-thermostat
# Zone → Thermostat field (Advanced), mirrored to zones sharing the
# thermostat. A range URA would send narrower than this is widened by the
# thermostat adapter BEFORE it is sent (heat kept, cool raised) — never
# learned per unit. Only range-holding adapters (ecobee) read it; Carrier
# holds named presets and never consumes it.
CONF_HVAC_THERMOSTAT_MIN_DELTA_F: Final = "hvac_thermostat_min_delta_f"
DEFAULT_HVAC_THERMOSTAT_MIN_DELTA_F: Final = 5.0
# Operator ruling 2026-10-05: a STORED min gap is clamped to this range when
# read (the field enforces it on save). RUNG 1. WIGTON-NARROW-RANGES-1
# (2026-12-22): floor lowered 5 -> 3 so a unit whose own Heat/Cool Min Delta
# is set to 3 can hold narrower ranges; the default stays 5. The gap must be
# at least the device's own setting (else the unit rewrites URA's range and
# the hold reads `manual`), and must not go below BASELINE_MIN_DEADBAND (3).
HVAC_THERMOSTAT_MIN_DELTA_MIN_F: Final = 3.0
HVAC_THERMOSTAT_MIN_DELTA_MAX_F: Final = 10.0

# HVAC W1-C P2 §4.11 — FULL S1 decision ticks (zone-scoped fast runs do not
# count — fix A-L1) an ecobee may sit in cool/heat after the
# heat_cool enforcer (B1) tried, before S1 escalates the deferral to
# FAILED("heat_cool_not_reached") + a Repair. RUNG 1 (protocol window:
# 3 × the 5-min tick gives B1 two chances). 0 is NOT a kill switch (the
# "no heat_cool mode" Repair is unconditional).
ECOBEE_HEAT_COOL_STUCK_TICKS: Final = 3

# DPM-PER-ZONE-HEAT-1 Build 1 (plan `PLANNING_ecobee_hold_and_per_zone_heat.md`
# §3.1 / D1, operator ruling O1 2026-12-21): how URA holds a preset on a
# range-holding thermostat (ecobee). RUNG 2: per-thermostat Zone ->
# Thermostat field (Advanced), mirrored to zones sharing the thermostat.
# `range` (default) = URA writes its own heat/cool numbers (Branch R, option B);
# `select` = URA selects the thermostat's comfort setting (option C) and the
# unit holds its OWN comfort numbers. Carrier / Generic never read it.
# Kill / back-out: `select` = option C exactly.
CONF_HVAC_THERMOSTAT_HOLD_STYLE: Final = "hvac_thermostat_hold_style"
HOLD_STYLE_RANGE: Final = "range"
HOLD_STYLE_SELECT: Final = "select"
HVAC_THERMOSTAT_HOLD_STYLES: Final = (HOLD_STYLE_RANGE, HOLD_STYLE_SELECT)
DEFAULT_HVAC_THERMOSTAT_HOLD_STYLE: Final = HOLD_STYLE_RANGE

# DPM-PER-ZONE-HEAT-1 D3 (invariant trip-wire): consecutive FULL S1 ticks an
# ecobee may read something other than its S1 target preset, with no §9e
# gate / freeze / egress / observation / unreadable state excusing it,
# before the Repair `thermostat_not_holding` is raised (+ one HIGH NM per
# thermostat per local day). RUNG 1 (detection threshold, review-gated).
# 0 = trip-wire off.
ECOBEE_HOLD_MISMATCH_TICKS: Final = 3
ECOBEE_HOLD_MISMATCH_REPAIR: Final = "thermostat_not_holding"

# DPM-PER-ZONE-HEAT-1 Build 2 (plan §3.4 / D2 / §8): per-zone comfort ranges.
# RUNG 2: Zone -> Thermostat, own collapsed section `zone_comfort_ranges`,
# mirrored to zones sharing the thermostat. Not seasonal (O3): a preset whose
# two fields are blank inherits the house Seasonal Baseline (byte-identical).
# A set pair REPLACES the house baseline for this thermostat for every
# baseline reader (`HVACCoordinator.zone_baseline`); DPM adds on top.
# Whole degrees; both legs or neither; cool - heat >=
# max(BASELINE_MIN_DEADBAND, the thermostat's min gap); bounds as the house
# editor (cool 65-95, heat 55-80). Kill / back-out: clear the fields.
HVAC_ZONE_RANGE_PRESETS: Final = ("home", "sleep", "away", "vacation")
CONF_HVAC_ZONE_RANGE_HOME_HEAT: Final = "hvac_zone_range_home_heat"
CONF_HVAC_ZONE_RANGE_HOME_COOL: Final = "hvac_zone_range_home_cool"
CONF_HVAC_ZONE_RANGE_SLEEP_HEAT: Final = "hvac_zone_range_sleep_heat"
CONF_HVAC_ZONE_RANGE_SLEEP_COOL: Final = "hvac_zone_range_sleep_cool"
CONF_HVAC_ZONE_RANGE_AWAY_HEAT: Final = "hvac_zone_range_away_heat"
CONF_HVAC_ZONE_RANGE_AWAY_COOL: Final = "hvac_zone_range_away_cool"
CONF_HVAC_ZONE_RANGE_VACATION_HEAT: Final = "hvac_zone_range_vacation_heat"
CONF_HVAC_ZONE_RANGE_VACATION_COOL: Final = "hvac_zone_range_vacation_cool"
# preset -> (heat key, cool key)
HVAC_ZONE_RANGE_KEYS: Final = {
    "home": (CONF_HVAC_ZONE_RANGE_HOME_HEAT, CONF_HVAC_ZONE_RANGE_HOME_COOL),
    "sleep": (CONF_HVAC_ZONE_RANGE_SLEEP_HEAT, CONF_HVAC_ZONE_RANGE_SLEEP_COOL),
    "away": (CONF_HVAC_ZONE_RANGE_AWAY_HEAT, CONF_HVAC_ZONE_RANGE_AWAY_COOL),
    "vacation": (CONF_HVAC_ZONE_RANGE_VACATION_HEAT, CONF_HVAC_ZONE_RANGE_VACATION_COOL),
}
HVAC_ZONE_RANGE_ALL_KEYS: Final = tuple(
    k for _p in HVAC_ZONE_RANGE_PRESETS for k in HVAC_ZONE_RANGE_KEYS[_p]
)
ZONE_COMFORT_RANGES_SECTION: Final = "zone_comfort_ranges"
# Bounds = the house Seasonal Baseline editor's (`async_step_hvac_baseline_presets`).
HVAC_ZONE_RANGE_COOL_MIN_F: Final = 65
HVAC_ZONE_RANGE_COOL_MAX_F: Final = 95
HVAC_ZONE_RANGE_HEAT_MIN_F: Final = 55
HVAC_ZONE_RANGE_HEAT_MAX_F: Final = 80
# Repairs (plan D2): siblings on one thermostat disagree for a preset (that
# preset uses the house value), and a preset-profile thermostat (Carrier)
# with per-zone values outside the Custom Preset Ranges rollout (O4: the
# device holds its own profile while the arrester measures the zone pair).
ZONE_COMFORT_RANGE_CONFLICT_REPAIR: Final = "zone_comfort_range_conflict"
ZONE_COMFORT_RANGE_OUTSIDE_ROLLOUT_REPAIR: Final = (
    "zone_comfort_range_carrier_outside_rollout"
)

# WIGTON-ECOBEE-ZONE-PRESET-MATCH-1 (plan `PLANNING_ecobee_zone_preset_match.md`
# §3.3 / §8): a thermostat whose adapter cannot write a preset's own numbers
# (`can_write_preset_numbers()` False), hold style `select`, with a per-zone
# pair for the preset: URA selects the comfort only while the unit's settled
# comfort numbers match the zone pair; a mismatch holds the zone pair as a
# range and raises this Repair. Brand-neutral names (the shared rule reads them).
# RECHECK: a mismatch verdict expires after this long and the next S1 tick
# re-selects once to look again. RUNG 1 (sets write volume on a wrong unit:
# one select + one range per (thermostat, preset) per period; review-gated).
# 0 = never recheck by time (a mismatch then holds until restart, a pair
# change or another writer's select).
THERMOSTAT_COMFORT_RECHECK_S: Final = 86400
# VERIFY DEADLINE: a select issued by this process that has not settled this
# long after it was issued reads `unverifiable` (range held, no Repair).
# 180 s settle window + up to two 5-min ticks. RUNG 1.
THERMOSTAT_COMFORT_VERIFY_DEADLINE_S: Final = 900
THERMOSTAT_COMFORT_MISMATCH_REPAIR: Final = "thermostat_comfort_mismatch"

# HVAC W1-C P2 option C (plan REV 4.1-G + operator ruling 6, 2026-10-05):
# after URA selects an ecobee comfort setting (Current Mode select), the
# thermostat's projected preset is the selected label for this long; the
# first read at/after it snapshots the live legs as the comfort URA holds
# (lazy settle, no timer, no listener). RUNG 1 (protocol window; a change
# needs review). Operator chose 180 s (measured settle <= 5 s, D0c). Not a
# kill switch.
ECOBEE_SELECT_ECHO_TTL_S: Final = 180
# WIGTON-ECOBEE-ZONE-PRESET-MATCH-1 fix-up B-M2: the landing grace after a
# select. HomeKit reports the comfort legs within 0-2 s, one unit passing a
# transient pair first (plan §2 F1); the last state at/before issue + this
# is the unit's comfort. A different pair later in the echo window is a
# person's (or the unit's) change -> the comfort check is `unverifiable`.
# RUNG 1 (protocol window, measured). Not a kill switch.
ECOBEE_SELECT_LAND_S: Final = 10
# REV 4.1-C.7: schedule re-captures (an R4 re-select of the same comfort) on
# one thermostat within ECOBEE_SCHEDULE_RECAPTURE_WINDOW_S that raise the
# `thermostat_hold_action_not_set` Repair. Its fix (operator ruling
# 2026-10-06 a): Hold Action "Until I change it" AND the thermostat's own
# schedule turned off — URA runs the schedule from the house states. With
# "Until next activity" each schedule step reads as a person's change
# (phantom override, a re-select, and it ends pre-cool / pre-heat / banking
# borrows); with "Until I change it" a unit whose HA is down keeps the last
# comfort. Once raised, R4 stops re-selecting on that thermostat until
# restart (noise bound). RUNG 1.
ECOBEE_SCHEDULE_RECAPTURE_REPAIR_THRESHOLD: Final = 2
ECOBEE_SCHEDULE_RECAPTURE_WINDOW_S: Final = 86400
# REV 4.1-C.13: version of the per-entity `__w1c_adapter` slice. 1 (or
# absent) = option B 3-list `held`; 2 = the `Held` dict form.
W1C_ADAPTER_SCHEMA_VERSION: Final = 2

# Internal constants (not user-facing)
AC_NUDGE_OVERSHOOT_GAP: Final = 0.0            # °F — current <= target - this. v4.7.16.2 hotfix: variable-speed Bryant modulates AT setpoint and rarely undershoots 0.5°F; previous 0.5°F gap suppressed auto-nudge for the exact waste pattern it was designed to catch. Downstream gates 7 (kwh_rate > threshold), 7b (sustained samples), and 8 (time-sustained) already provide three independent false-positive guards.
AC_NUDGE_EVALUATION_DELAY_S: Final = 600       # seconds after restore = evaluate (LEGACY — runtime value lives on OverrideArrester._nudge_eval_delay_s, seeded from CONF_HVAC_AC_NUDGE_EVAL_DELAY. This const remains as the runtime-default + back-compat import target.)

# HVAC-GOVERNED-EXCURSION-1 D1: delay after the restore sequence completes
# before re-reading thermostat state to record the SETTLED restore verdict
# into `ac_ramp_events.restore_ok`. The IMMEDIATE verdict
# (`restore_ok_immediate`) is written synchronously with the log row; the
# SETTLED verdict is written by a scheduled callback this many seconds
# later. The pair `(immediate=1, settled=0)` is the load-bearing signature
# for the late-cloud-poll clobber this cycle exists to measure — reading
# only at t=0 would systematically record success in the failure case.
#
# 12s is chosen because:
#   - Observed clobber latency was ~509 ms; 12s is >20x margin.
#   - Bryant/Carrier + Ecobee cloud-polled climate integrations settle
#     attribute updates within a few seconds of a write; 12s comfortably
#     exceeds that envelope.
#   - Well below the nudge evaluation delay (600s default) so the settled
#     write always lands before evaluation reads the row.
# Rung: module constant (numbers-get-knobs ladder rung 1). This is a
# measurement window, not an operator-tunable policy — changing it should
# require code review.
# AC_NUDGE_RESTORE_SETTLE_DELAY_S — settled preset-restore verdict delay.
#
# 2026-08-23 fix-up (F8 REVERSED after operator measurement):
# The 2026-08-22 option-(c) ruling that disabled this sample was built
# on an unmeasured number. I took `DEFAULT_UPDATE_INTERVAL_MINUTES = 30`
# from ha_carrier/const.py:46 and treated it as the real refresh
# cadence. The recorder shows the climate entities actually update
# every 42-79 s median (p90 167-323 s) — not every 30 min. There is
# no unsatisfiable window; option (c) was wrong.
#
# Worse, disabling the verdict would have blinded us to a REAL,
# PRE-EXISTING defect. Measured cross-tab of 47 paired nudges
# (2026-08-22, T+1/2/5/10/20/30 min after restore):
#   intent == "manual" (restore is a no-op):
#     97% match at T+1m — trivially true.
#   intent is a REAL preset (away / home / sleep):
#     0/10 at T+1m and T+2m; 1/10 (10%) from T+5m onward.
# When there is a real preset to restore, the restore does NOT take,
# at any delay out to 30 min. More time does not help — time was
# never the variable. This is a genuine defect the sample must
# measure, not an instrument artifact, and it likely explains the
# per-zone dwell in `manual` (62/46/26%). Owned by card
# HVAC-MANUAL-PRESET-CONTRACT-1.
#
# Chosen delay: **180 s (3 min)** — comfortably past the 42-79 s
# entity-refresh envelope, far inside the 25-min inter-nudge cadence,
# and orders of magnitude below the actuation-lag risk that would
# have justified anything longer.
#
# **VERDICTS RECORDED BEFORE THIS RELEASE ARE INADMISSIBLE** — they
# were taken at 12 s under the pre-fix-up delay. That statement is
# still true; only the reasoning behind it has changed.
AC_NUDGE_RESTORE_SETTLE_DELAY_S: Final = 180
# Structured reason strings written into `settled_reason` when the
# settled verdict is deliberately NOT a True/False. Genuinely
# unreadable-at-settle cases only — the pre-fix
# "poll_interval_30min_exceeds_nudge_cadence_25min" claim was based
# on the unmeasured 30-min figure and is retired.
AC_NUDGE_SETTLED_REASON_ENTITY_MISSING: Final = "entity_missing_at_settle"
AC_NUDGE_SETTLED_REASON_CANCELLED_BY_RENUDGE: Final = "cancelled_by_renudge"
# HVAC W1-B round 3 (MEDIUM-1): the boot excursion audit already pinned the
# NUDGE snapshot preset and dropped the row before the ramp audit ran.
AC_NUDGE_SETTLED_REASON_RESTORED_BY_BOOT_AUDIT: Final = "restored_by_boot_excursion_audit"

# v4.7.17.1: Post-restore minimum drop fraction for the new eval rule.
# If trailing-window min kW during [restore, restore + eval_delay] is
# >= this fraction of kwh_rate_before, classify as ineffective and
# escalate to hard reset.
#
# Calibrated against the v4.7.17.x dataset (6 attributable nudges
# 2026-06-01 — 15:56/16:01/16:36/16:41/16:51/17:36 UTC):
#  - 5 effective in-hold compressor releases at 71-89% kW reduction
#    during the 5-min hold. All 5 had post_min <= 0.05 of before
#    (compressor fully released during the post-restore window before
#    rebounding).
#  - 1 true ineffective (17:36) with 5% in-hold reduction and
#    post_min/before = 0.92 (compressor never released).
# Threshold 0.50 sits safely in the gap between 0.05 and 0.92 and
# tolerates broader future cases. Promote to a runtime Number entity
# if a second install or future evidence demands.
AC_NUDGE_EVAL_MIN_DROP_FRAC: Final = 0.50

# v4.7.17.1: Below this kwh_rate_before floor (kW), the eval rule's
# signal-to-noise is too low to trust. Classify as "inconclusive" and
# EXCLUDE from FP statistics rather than treating as ineffective.
# Mirrors Gate 7's kwh threshold semantic (DEFAULT_HVAC_AC_KWH_RATE_THRESHOLD
# = 0.8 kW). The 0.3 kW floor is lower than the gate because there's a
# transient sampling window between Gate 7's check and the nudge-start
# kwh_rate_before capture where load can briefly dip.
AC_NUDGE_KWH_RATE_BEFORE_FLOOR: Final = 0.3
AC_KWH_SENSOR_STALENESS_S: Final = 600         # 10 min stale = treat as None
AC_KWH_STALE_WARN_INTERVAL_S: Final = 21600    # 6 hr — rate-limit stale warnings
AC_KWH_AVOIDED_PROJECTION_CAP_MIN: Final = 30  # max minutes to project savings

# Ramp state-machine state strings (D7 sensor enumeration)
AC_RAMP_STATE_IDLE: Final = "idle"
AC_RAMP_STATE_DETECTING: Final = "detecting"
AC_RAMP_STATE_NUDGING: Final = "nudging"
AC_RAMP_STATE_AWAITING_EVAL: Final = "awaiting_evaluation"
AC_RAMP_STATE_ESCALATING: Final = "escalating"
AC_RAMP_STATE_LOCKED_OUT: Final = "locked_out"
AC_RAMP_STATE_DISABLED: Final = "disabled"

AC_RAMP_STATES: Final = (
    AC_RAMP_STATE_IDLE,
    AC_RAMP_STATE_DETECTING,
    AC_RAMP_STATE_NUDGING,
    AC_RAMP_STATE_AWAITING_EVAL,
    AC_RAMP_STATE_ESCALATING,
    AC_RAMP_STATE_LOCKED_OUT,
    AC_RAMP_STATE_DISABLED,
)

# Event-log event_type strings
AC_RAMP_EVENT_DETECTION_FIRED: Final = "detection_fired"
AC_RAMP_EVENT_NUDGE_STARTED: Final = "nudge_started"
AC_RAMP_EVENT_NUDGE_RESTORED: Final = "nudge_restored"
AC_RAMP_EVENT_NUDGE_EVALUATED: Final = "nudge_evaluated"
AC_RAMP_EVENT_HARD_RESET_STARTED: Final = "hard_reset_started"
AC_RAMP_EVENT_HARD_RESET_COMPLETED: Final = "hard_reset_completed"
AC_RAMP_EVENT_LOCKOUT_ENGAGED: Final = "lockout_engaged"
AC_RAMP_EVENT_MANUAL_OVERRIDE: Final = "manual_override"
AC_RAMP_EVENT_CANCEL_INVOKED: Final = "cancel_invoked"
AC_RAMP_EVENT_STARTUP_RESTORE: Final = "startup_restore"

# AC-RAMP-PIPELINE-HARDENING-1 (this cycle)
# Additional ac_ramp_events event_type strings for the observability
# ledger. All are edge-triggered (see D8) — never per-tick.
AC_RAMP_EVENT_GATE4_DIVERGENCE_SHADOW: Final = "gate4_divergence_shadow"
AC_RAMP_EVENT_HARD_RESET_DECLINED: Final = "hard_reset_declined"

# D-GATE4 — draw-based Gate 4 predicate primitives (module const rung 1).
# Changing either should require code review; both are safety-adjacent
# (a wrong low value permits spurious cooling nudges during heating
# cycles; a wrong high value silently disables the predicate).
AC_ACTIVELY_COOLING_KW_MIN: Final = 0.5
AC_ACTIVELY_COOLING_BLOWER_RPM_MIN: Final = 100
# HVAC-A1-HIGHDRAW-PER-TICK-SCAN-1 (2026-10-13): the A1 "high draw time 7d"
# diagnostic (consumed only by sensor.py:18555 as a display attribute) was
# re-scanning ~90k raw recorder rows per zone per 5-min decision tick and
# causing ~2 s event-loop stalls on 11/12 ticks. A 7-day aggregate cannot
# move meaningfully in 5 min, so cap the refresh at hourly per zone (rung 1,
# diagnostic cost bound, not a policy knob — changing it requires review).
HVAC_A1_HIGH_DRAW_REFRESH_S: Final = 3600
# Invariant P bound (display-only fraction, 0.0-1.0).
GATE4_MAX_BLIND_FRACTION: Final = 0.01

# D-GATE4 predicate mode Select values + default.
HVAC_AC_GATE4_MODE_LEGACY: Final = "legacy"
HVAC_AC_GATE4_MODE_SHADOW: Final = "shadow"
HVAC_AC_GATE4_MODE_LIVE: Final = "live"
HVAC_AC_GATE4_MODES: Final = (
    HVAC_AC_GATE4_MODE_LEGACY,
    HVAC_AC_GATE4_MODE_SHADOW,
    HVAC_AC_GATE4_MODE_LIVE,
)
CONF_HVAC_AC_GATE4_PREDICATE_MODE: Final = "hvac_ac_gate4_predicate_mode"
# 2026-08-23 fix-up: default flipped SHADOW -> LIVE. Operator: "I don't
# have time for shadows. It works or not and we can fix or rip."
# Rollback path is flipping the Select to `legacy` — which restores
# the pre-cycle cloud-reported hvac_action predicate verbatim; that
# path is tested to work on a cold boot with no persisted state.
DEFAULT_HVAC_AC_GATE4_PREDICATE_MODE: Final = HVAC_AC_GATE4_MODE_LIVE

# D-SCORE — durability window (options rung 2). The delayed classifier
# passively re-reads kW at nudge-eval-time + this window and writes
# durable/durable_minutes onto the nudge_evaluated row.
CONF_HVAC_AC_DURABILITY_WINDOW: Final = "hvac_ac_durability_window"
DEFAULT_HVAC_AC_DURABILITY_WINDOW: Final = 30  # minutes

# D3 — soft-nudge daily runaway BACKSTOP (Number rung 3). Manual
# force_nudge bypasses this cap by design.
# 2026-08-23 fix-up: default 50 -> 40. Rationale: max daily nudges
# ever observed is 36 (zone_1). 40 sits above the observed envelope
# so it never touches a normal night, but low enough to actually
# trip a genuine runaway. At 50 it was unreachable in all recorded
# history — a guard that could never fire. This is a safety BACKSTOP
# and NOT a policy cap: each nudge is measured to buy ~19 min of
# compressor-off, so suppressing them costs savings; the value
# should stay above the operating envelope.
CONF_HVAC_AC_SOFT_NUDGE_DAILY_LIMIT: Final = "hvac_ac_soft_nudge_daily_limit"
DEFAULT_HVAC_AC_SOFT_NUDGE_DAILY_LIMIT: Final = 40

# D2 — partitioned day/night reset budgets (Numbers rung 3, operator ruled
# 2/2 2026-08-22). Wall-clock window (options rung 2).
CONF_HVAC_AC_RESET_DAY_BUDGET: Final = "hvac_ac_reset_day_budget"
DEFAULT_HVAC_AC_RESET_DAY_BUDGET: Final = 2
CONF_HVAC_AC_RESET_NIGHT_BUDGET: Final = "hvac_ac_reset_night_budget"
DEFAULT_HVAC_AC_RESET_NIGHT_BUDGET: Final = 2
CONF_HVAC_AC_NIGHT_START_HHMM: Final = "hvac_ac_night_start_hhmm"
DEFAULT_HVAC_AC_NIGHT_START_HHMM: Final = "22:00"
CONF_HVAC_AC_NIGHT_END_HHMM: Final = "hvac_ac_night_end_hhmm"
DEFAULT_HVAC_AC_NIGHT_END_HHMM: Final = "06:00"

# D7 — promote AC_RESET_OFF_DURATION_SECONDS to a live Number (rung 3).
# The module const above stays as the first-boot seed value.
CONF_HVAC_AC_RESET_OFF_DURATION: Final = "hvac_ac_reset_off_duration"
DEFAULT_HVAC_AC_RESET_OFF_DURATION: Final = AC_RESET_OFF_DURATION_SECONDS

# D6 — reset-outcome settle window (module const rung 1, sibling of
# AC_NUDGE_RESTORE_SETTLE_DELAY_S). Passive re-read only.
AC_RESET_OUTCOME_SETTLE_S: Final = 60

# F6 fix-up (2026-08-22): the temp LEVEL classification is defensible at
# 60s (see AC_RESET_OUTCOME_SETTLE_S), but the measured
# command-to-physical-response lag for zone kW is p50 72-101s across the
# three zones — a 60s kW read samples INSIDE the actuation lag and
# systematically returns ~0.0, which reads as evidence the reset worked
# even when it didn't. The kW capture uses its own longer settle so the
# reading lands AFTER the compressor has had a chance to respond.
# Reserved: verdicts taken before this change may be inadmissible for
# real durability analysis — see fix-up note on
# AC_NUDGE_RESTORE_SETTLE_DELAY_S below (F8).
AC_RESET_OUTCOME_KWH_SETTLE_S: Final = 150

# D6 outcome classification strings.
AC_RESET_OUTCOME_JUSTIFIED_RAMP: Final = "justified_ramp"
AC_RESET_OUTCOME_FLOOR_SURVIVED: Final = "floor_survived"
AC_RESET_OUTCOME_INCONCLUSIVE: Final = "inconclusive"

# D8 — declined-reason codes (edge-triggered writes; see coordinator
# `_maybe_write_declined`).
AC_RESET_DECLINED_DAY_BUDGET: Final = "day_budget_exhausted"
AC_RESET_DECLINED_NIGHT_BUDGET: Final = "night_budget_exhausted"
AC_RESET_DECLINED_GLOBAL_MIN_INTERVAL: Final = "global_min_interval"
AC_RESET_DECLINED_FEATURE_DISABLED: Final = "feature_disabled"
AC_RESET_DECLINED_MASTER_OFF: Final = "master_off"
AC_RESET_DECLINED_COMFORT_DEFERRED: Final = "comfort_deferred"
# F4 fix-up: distinct reason for true total-cap exhaustion via the
# decline path (`engage_lockout_on_cap=False`). Distinct from the
# per-partition reasons so operators can tell "one bucket full" (rare,
# expected) from "both buckets full but caller chose no-lockout" (rare,
# non-auto).
AC_RESET_DECLINED_TRUE_CAP_EXHAUSTED: Final = "true_cap_exhausted"

# Edge-triggered declined-row floor (seconds; same reason cannot re-log
# within this window per zone).
AC_RESET_DECLINED_MIN_INTERVAL_S: Final = 900  # 15 min

# Fan speed scaling (above cooling setpoint)
FAN_SPEED_LOW_PCT: Final = 33
FAN_SPEED_MED_PCT: Final = 66
FAN_SPEED_HIGH_PCT: Final = 100
FAN_SPEED_LOW_DELTA: Final = 2.0  # +2-3F -> low
FAN_SPEED_MED_DELTA: Final = 3.0  # +3-5F -> med
FAN_SPEED_HIGH_DELTA: Final = 5.0  # >+5F -> high
DEFAULT_FAN_VACANCY_HOLD: Final = 300  # 5 min hold after vacancy
# hotfix/fan-sweep-trio (2026-08-03): externally-adopted fans get a longer
# vacancy hold before HVAC turns them off. Rationale: an adopted fan was
# lit by something the operator (or another automation) chose — don't yank
# it as aggressively as one URA itself put on. Multiplier applied ONLY to
# room_fan.trigger == "external". Kill-switch: set to 1.0 to disable
# (behaves identically to a URA-lit fan). Rung-1 module const per
# "Numbers Get Knobs" — changing this affects sweep timing and should
# require review.
FAN_ADOPTED_VACANCY_HOLD_MULT: Final = 2.0
# v4.6.2.1: Humidity-fan on/off thresholds moved to ..const as
# DEFAULT_HUMIDITY_THRESHOLD and DEFAULT_HUMIDITY_FAN_HYSTERESIS.

# Night-window occupant fan-trust states.
# Extends the v4.7.13 sleep-only trust to the two states that flank
# sleep — HOME_NIGHT (winding down, often in bed before official sleep)
# and WAKING (groggy, still in bed). In all three states mmWave equally
# degrades on still bodies; bedroom occupants don't want fans cycled by
# presence blips. Bare-string tuple intentional — values match the
# HouseState StrEnum tokens at house_state.py:29-31 ("home_night",
# "sleep", "waking"); using bare strings here avoids an import cycle
# (hvac_const.py is leaf-level).
# Consumed at hvac_fans.py (speed cap, sleep_occupied_hold, vacancy-hold
# person-trust) and hvac.py (zone-preset person-trust). Mode-2 BLE
# recheck (presence_fan_recheck.py) deliberately stays sleep-only.
FAN_TRUST_STATES: Final = ("home_night", "sleep", "waking")

# HVAC-NIGHT-TAIL-STARTS-TOO-EARLY-1 (2026-09-27): house states in which the
# HVAC per-room vacancy tail-hold uses the NIGHT table
# (ROOM_TYPE_HVAC_HOLD_NIGHT / per-room hvac_vacancy_hold_night) instead of
# the day table. Deliberately NARROWER than FAN_TRUST_STATES: HOME_NIGHT
# starts at a hardcoded 21:00, an hour before house Sleep, and a 30-min
# night tail from 21:00 held zones at comfort for common/media rooms people
# had simply left. Night holds now follow house Sleep (clock-entered at
# sleep_start_hour) through WAKING (wake is occupancy-vetoed, so late
# sleepers keep protection). FAN_TRUST_STATES stays as-is for fans and D7.
# Consumed only by hvac_zones.ZoneManager._effective_hvac_hold_seconds.
# Rung — MODULE CONSTANT: which states count as "night" for HVAC holds is a
# design choice that should require review. No kill switch; revert = one
# constant. Plan: docs/planning/PLANNING_hvac_night_tail_follows_sleep.md (B).
HVAC_NIGHT_HOLD_STATES: Final = ("sleep", "waking")

# ============================================================================
# HVAC fast occupancy response (v5.103.20) —
# docs/planning/PLANNING_hvac_fast_occupancy_response.md REV 3 §14.1.
# All rung-1 module constants: each changes a safety / call-rate trade and
# must go through review. The runtime rollback lever is the switch
# `31 · Fast Room Response` (rung 3), not these numbers.
# ============================================================================
# House states in which a room's HVAC occupancy follows the EVIDENCE rule
# (`active OR now < last_evidence + ROOM_TYPE_HVAC_HOLD`). Only the two states
# the raw-evidence audit measured (AUDIT_hvac_raw_evidence_gaps_2026_09_26,
# 82.4 h). `home_night` stays on the legacy shadow until D0c Gate B measures
# it alone (plan §4.3); `guest` / `arriving` / `away` / None are legacy.
# Adding a state = a probe + a reviewed change.
HVAC_EVIDENCE_RULE_STATES: Final = ("home_day", "home_evening")
# Evidence states only: when a room coordinator's refresh is FAILING
# (`last_update_success is False`) and the room's previous evidence-rule
# output was True, hold True for at most this long after the last evidence.
# 600 = longest evidence hold (240) + ~10 polls, so a dead room coordinator
# can never hold a zone indefinitely. 0 disables the hold (stale data decides).
HVAC_EVIDENCE_REFRESH_FAIL_HOLD_S: Final = 600

# ============================================================================
# HVAC-GUEST-EVIDENCE-RULE-1 phase 1 — evidence-rule SHADOW RECORDING
# (docs/planning/PLANNING_hvac_evidence_shadow_recording_2026_11.md rev 2).
# Display/diagnostic only: in every house state the producer also computes
# what the evidence rule (or, in evidence states, the legacy shadow) WOULD
# decide, and records zone-level divergences + legacy-occupied exposure in
# the `hvac_evidence_shadow` table. No actuation reads any of it.
# All rung 1: a diagnostic recorder turned at most once; a live switch would
# add entity / restore / READY surface for nothing (plan §6).
# ============================================================================
# Kill switch. False = no shadow helper call, no shadow dict writes, no rows
# (the producer is then byte-identical to the pre-build golden).
HVAC_EVIDENCE_SHADOW_ENABLED: Final = True
# Episodes shorter than this write no row (pass jitter). Below the 300 s
# vacancy grace, so every decision-relevant episode is kept. 0 = record all.
HVAC_EVIDENCE_SHADOW_MIN_EPISODE_S: Final = 60
# Write-flood guard (2026-06-09 incident): after this many episode rows for a
# zone in one local day, one `capped` row is written and that zone's episode
# rows stop until the daily reset. ~10x the expected rate. Exposure rows are
# not capped.
HVAC_EVIDENCE_SHADOW_MAX_ROWS_PER_ZONE_DAY: Final = 96
# Nightly prune window. Must outlast the wait for the next guest stay; it is
# also the purge for rows of a removed thermostat. Values < 1 are clamped to 1.
HVAC_EVIDENCE_SHADOW_RETENTION_DAYS: Final = 180
# After the ZoneManager's first pass, no episode opens and no exposure
# accrues for this long (evidence stamps are None until first evidence after
# a restart; the shadow re-arms). 2 ticks. 0 = no exclusion.
HVAC_EVIDENCE_SHADOW_BOOT_EXCLUDE_S: Final = 600
# Exposure is written INCREMENTALLY (review A-M1): once a (zone, state)
# bucket holds this many unwritten legacy-occupied seconds it is queued as
# an `exposure` row and zeroed; the local-midnight reset writes the rest.
# Bounds the exposure a restart / crash can lose to < this per bucket
# (closed episode rows are already persisted, so an unbounded loss would
# shrink the denominator only). <= 0 = midnight-only (pre-fix-up).
HVAC_EVIDENCE_SHADOW_EXPOSURE_FLUSH_S: Final = 1800
# Room lists in a row's details_json are capped at this many names.
HVAC_EVIDENCE_SHADOW_MAX_ROOMS_PER_LIST: Final = 20
# Per-zone floor between fast ENTRY runs (Carrier cloud call-rate protection).
# D0 (AUDIT_hvac_fast_path_rate_2026_09_26): 0/114 zone-cold edges denied at
# L=60. Exempt when the zone's last S1 write was `away` (a re-arm is due —
# INV-1 must never be rate-limited); `fast_exit` runs are never limited.
HVAC_FAST_PATH_MIN_INTERVAL_S: Final = 60
# Observability target: evidence edge -> fast run START. Proxy p95 cycle
# duration 27.6 s + headroom (D0). Consumer: `last_fast_edge_to_write_s`
# on `sensor.ura_hvac_coordinator_mode` + live check L1.
HVAC_FAST_PATH_SLA_S: Final = 45
# Added to the exit-timer due time so the strict `> grace` test at S1
# (hvac.py `zone_vacant_past_grace`) is cleared when the timer fires.
HVAC_FAST_PATH_EXIT_SLACK_S: Final = 2
# Write ceiling: fast-run S1 writes per zone per rolling hour above this ->
# one NM + tick-only fallback for that zone until LOCAL midnight. The minimum
# legitimate flap period is hold + grace >= 6 min, so 6/h is already a fight.
HVAC_FAST_PATH_MAX_WRITES_PER_ZONE_PER_HOUR: Final = 6
# Runaway guard: fast RUNS (write or not) per zone per rolling hour above
# this -> same fallback + NM. Lazy exit-timer reschedules do not count.
HVAC_FAST_PATH_MAX_RUNS_PER_ZONE_PER_HOUR: Final = 30
# Quick-return trip-wire — the LIVE measure of the operator's hold rulings.
# A `fast_entry` run on a zone whose last S1 write was a `vacant_past_grace`
# away less than WINDOW seconds ago counts as a quick return; at NM_PER_DAY
# per zone per local day, one LOW NM. 12 (REV 3, was 8) ≈ 2x the audit's
# expected zone_3 rate at the ruled holds, so an alert means worse than the
# audit predicted. Checkpoint item (plan §14.1).
HVAC_QUICK_RETURN_WINDOW_S: Final = 900
HVAC_QUICK_RETURN_NM_PER_DAY: Final = 12

# HVAC-DEGRADED-ROOM-TRIPWIRE-1 (2026-09-26): grace window during which a
# transiently non-LOADED room config entry (NOT_LOADED / SETUP_IN_PROGRESS /
# UNLOAD_IN_PROGRESS / FAILED_UNLOAD / unknown future member) still BLOCKS
# HVAC-zone establishment. After this many continuous seconds non-LOADED the
# room is reclassified EXCLUDED (leaves the denominator; one WARN + one NM).
# Immediately-excluded states (disabled_by, SETUP_ERROR, MIGRATION_ERROR,
# SETUP_RETRY) do NOT consult this timer.
#
# Rung — MODULE CONSTANT: changing it should require code review because
# too-small values regress the reload cold-retreat safety window (F-INV-A)
# and too-large values leave the trip-wire INERT for a stuck room. In-memory
# per-HA-start by construction (ZoneManager is built once per HVACCoordinator);
# a restart resets the timer — but SETUP_RETRY is immediate-exclude, so a
# genuinely failed room cannot re-arm a fresh grace across a restart storm.
# Kill-switch: set to a very large value (e.g. 10**9) to restore the round-5
# conservative behaviour for transient rooms only (permanent disabled_by /
# SETUP_ERROR remain excluded — those paths do not consult this timer).
HVAC_LIVE_ROOM_TRANSIENT_GRACE_S: Final = 300

# Cover Controller
COVER_SOLAR_MONTHS: Final = frozenset({4, 5, 6, 7, 8, 9, 10})
COVER_SOLAR_HOUR_START: Final = 13
COVER_SOLAR_HOUR_END: Final = 18
COVER_CLOSE_TEMP: Final = 85.0  # F
COVER_OPEN_TEMP: Final = 80.0  # F (5F hysteresis)
COVER_MANUAL_OVERRIDE_HOURS: Final = 2
COVER_COMMAND_WINDOW_SECONDS: Final = 120  # ignore state changes within this window (covers take 45-90s to move)

# ============================================================================
# Seasonal preset ranges (cool_setpoint, heat_setpoint)
# ============================================================================

SEASON_SUMMER: Final = "summer"
SEASON_SHOULDER: Final = "shoulder"
SEASON_WINTER: Final = "winter"

# Month ranges
SUMMER_MONTHS: Final = {6, 7, 8, 9}
WINTER_MONTHS: Final = {12, 1, 2}
# Shoulder = everything else (3, 4, 5, 10, 11)

# Default seasonal ranges: {season: {preset: (cool, heat)}}
# ============================================================================
# Freeze-protection heat_low FLOOR (feature/freeze-floor).
#
# HC-owned safety net: when the best-available outdoor temp drops to freezing,
# ensure each zone's heat_cool LOW bound (resolved.cool_low / target_temp_low)
# is at least a pipe-safe floor. Normal winter presets already hold ≥58°F, so
# this only catches a custom/edge preset set dangerously low. NOT exposed as
# config in v1 (parsimony — operator confirmed). Defaults tuned for Central TX.
# ============================================================================
FREEZE_FLOOR: Final = 50           # °F — minimum heat_low when freeze active
FREEZE_TRIGGER_TEMP: Final = 35    # °F — outdoor temp at/below which freeze arms
FREEZE_TRIGGER_HYSTERESIS: Final = 3  # °F — clears when outdoor > 35+3 = 38

SEASONAL_DEFAULTS: Final = {
    SEASON_SUMMER: {
        "home": (77, 70),
        "sleep": (76, 70),
        "away": (82, 60),
        "vacation": (85, 58),
    },
    SEASON_SHOULDER: {
        "home": (74, 70),
        "sleep": (73, 68),
        "away": (80, 62),
        "vacation": (82, 58),
    },
    SEASON_WINTER: {
        "home": (72, 70),
        "sleep": (70, 68),
        "away": (78, 60),
        "vacation": (80, 58),
    },
}

# ============================================================================
# v4.7.3 D3: Editable baseline preset CONF keys + DEFAULT integers
#
# Naming: CONF_HVAC_BASELINE_<SEASON>_<PRESET>_<DIM>
#   <SEASON>: SUMMER | SHOULDER | WINTER
#   <PRESET>: HOME | SLEEP | AWAY | VACATION
#   <DIM>:    COOL (cool_high) | HEAT (heat_low)
#
# DEFAULT_* values mirror SEASONAL_DEFAULTS above so existing users see no
# behaviour change when CONFs are absent from entry.options.
# ============================================================================

# --- Summer ---
CONF_HVAC_BASELINE_SUMMER_HOME_COOL: Final = "hvac_baseline_summer_home_cool"
CONF_HVAC_BASELINE_SUMMER_HOME_HEAT: Final = "hvac_baseline_summer_home_heat"
CONF_HVAC_BASELINE_SUMMER_SLEEP_COOL: Final = "hvac_baseline_summer_sleep_cool"
CONF_HVAC_BASELINE_SUMMER_SLEEP_HEAT: Final = "hvac_baseline_summer_sleep_heat"
CONF_HVAC_BASELINE_SUMMER_AWAY_COOL: Final = "hvac_baseline_summer_away_cool"
CONF_HVAC_BASELINE_SUMMER_AWAY_HEAT: Final = "hvac_baseline_summer_away_heat"
CONF_HVAC_BASELINE_SUMMER_VACATION_COOL: Final = "hvac_baseline_summer_vacation_cool"
CONF_HVAC_BASELINE_SUMMER_VACATION_HEAT: Final = "hvac_baseline_summer_vacation_heat"

DEFAULT_HVAC_BASELINE_SUMMER_HOME_COOL: Final = 77
DEFAULT_HVAC_BASELINE_SUMMER_HOME_HEAT: Final = 70
DEFAULT_HVAC_BASELINE_SUMMER_SLEEP_COOL: Final = 76
DEFAULT_HVAC_BASELINE_SUMMER_SLEEP_HEAT: Final = 70
DEFAULT_HVAC_BASELINE_SUMMER_AWAY_COOL: Final = 82
DEFAULT_HVAC_BASELINE_SUMMER_AWAY_HEAT: Final = 60
DEFAULT_HVAC_BASELINE_SUMMER_VACATION_COOL: Final = 85
DEFAULT_HVAC_BASELINE_SUMMER_VACATION_HEAT: Final = 58

# --- Shoulder ---
CONF_HVAC_BASELINE_SHOULDER_HOME_COOL: Final = "hvac_baseline_shoulder_home_cool"
CONF_HVAC_BASELINE_SHOULDER_HOME_HEAT: Final = "hvac_baseline_shoulder_home_heat"
CONF_HVAC_BASELINE_SHOULDER_SLEEP_COOL: Final = "hvac_baseline_shoulder_sleep_cool"
CONF_HVAC_BASELINE_SHOULDER_SLEEP_HEAT: Final = "hvac_baseline_shoulder_sleep_heat"
CONF_HVAC_BASELINE_SHOULDER_AWAY_COOL: Final = "hvac_baseline_shoulder_away_cool"
CONF_HVAC_BASELINE_SHOULDER_AWAY_HEAT: Final = "hvac_baseline_shoulder_away_heat"
CONF_HVAC_BASELINE_SHOULDER_VACATION_COOL: Final = "hvac_baseline_shoulder_vacation_cool"
CONF_HVAC_BASELINE_SHOULDER_VACATION_HEAT: Final = "hvac_baseline_shoulder_vacation_heat"

DEFAULT_HVAC_BASELINE_SHOULDER_HOME_COOL: Final = 74
DEFAULT_HVAC_BASELINE_SHOULDER_HOME_HEAT: Final = 70
DEFAULT_HVAC_BASELINE_SHOULDER_SLEEP_COOL: Final = 73
DEFAULT_HVAC_BASELINE_SHOULDER_SLEEP_HEAT: Final = 68
DEFAULT_HVAC_BASELINE_SHOULDER_AWAY_COOL: Final = 80
DEFAULT_HVAC_BASELINE_SHOULDER_AWAY_HEAT: Final = 62
DEFAULT_HVAC_BASELINE_SHOULDER_VACATION_COOL: Final = 82
DEFAULT_HVAC_BASELINE_SHOULDER_VACATION_HEAT: Final = 58

# --- Winter ---
CONF_HVAC_BASELINE_WINTER_HOME_COOL: Final = "hvac_baseline_winter_home_cool"
CONF_HVAC_BASELINE_WINTER_HOME_HEAT: Final = "hvac_baseline_winter_home_heat"
CONF_HVAC_BASELINE_WINTER_SLEEP_COOL: Final = "hvac_baseline_winter_sleep_cool"
CONF_HVAC_BASELINE_WINTER_SLEEP_HEAT: Final = "hvac_baseline_winter_sleep_heat"
CONF_HVAC_BASELINE_WINTER_AWAY_COOL: Final = "hvac_baseline_winter_away_cool"
CONF_HVAC_BASELINE_WINTER_AWAY_HEAT: Final = "hvac_baseline_winter_away_heat"
CONF_HVAC_BASELINE_WINTER_VACATION_COOL: Final = "hvac_baseline_winter_vacation_cool"
CONF_HVAC_BASELINE_WINTER_VACATION_HEAT: Final = "hvac_baseline_winter_vacation_heat"

DEFAULT_HVAC_BASELINE_WINTER_HOME_COOL: Final = 72
DEFAULT_HVAC_BASELINE_WINTER_HOME_HEAT: Final = 70
DEFAULT_HVAC_BASELINE_WINTER_SLEEP_COOL: Final = 70
DEFAULT_HVAC_BASELINE_WINTER_SLEEP_HEAT: Final = 68
DEFAULT_HVAC_BASELINE_WINTER_AWAY_COOL: Final = 78
DEFAULT_HVAC_BASELINE_WINTER_AWAY_HEAT: Final = 60
DEFAULT_HVAC_BASELINE_WINTER_VACATION_COOL: Final = 80
DEFAULT_HVAC_BASELINE_WINTER_VACATION_HEAT: Final = 58

# Minimum deadband between cool_high and heat_low for baseline presets
BASELINE_MIN_DEADBAND: Final = 3

# ============================================================================
# House state -> preset mapping
# ============================================================================

HOUSE_STATE_PRESET_MAP: Final = {
    "home_day": "home",
    "home_evening": "home",
    "home_night": "home",
    "sleep": "sleep",
    "waking": "home",
    "away": "away",
    "vacation": "vacation",
    "arriving": "home",
    "guest": "home",
}

# ============================================================================
# URA-V9-DASHBOARD-1 D1.1 — zone `decision_summary` wording (display only).
# One plain sentence per case, composed by
# HVACCoordinator.zone_decision_summary. `{since}` / `{until}` are local
# HH:MM (absolute times only); `{rooms}` is a comma-joined room list. A
# `_since` variant is used only when the time is known; nothing is invented.
# ============================================================================
DECISION_SUMMARY_TIME_FORMAT: Final = "%H:%M"
DECISION_SUMMARY_TEXT: Final = {
    "unreadable": "Thermostat is not reporting; URA is holding its changes.",
    "preset_unreadable": "Thermostat preset can't be read right now.",
    "egress": "Paused while a door is open.",
    "egress_since": "Paused since {since} while a door is open.",
    "pre_arrival": "Getting ready for an arrival.",
    "pre_arrival_since": "Getting ready for an arrival since {since}.",
    "nudge": "Easing the AC for a moment to save energy.",
    "nudge_since": "Easing the AC since {since} to save energy.",
    "banking": "Pre-cooling on cheap energy.",
    "banking_since": "Pre-cooling on cheap energy since {since}.",
    "preheat": "Pre-heating before the rate rises.",
    "preheat_since": "Pre-heating since {since} before the rate rises.",
    "compromise": "Meeting a manual change halfway.",
    "compromise_since": "Meeting a manual change halfway since {since}.",
    "manual_hold": "Manual hold on the thermostat; URA is not changing it.",
    "runtime_limited": "Run time is capped to save energy.",
    "energy_precool": "Pre-cooling on cheap energy.",
    "pending_arm": "Holding the setting while {rooms} confirms someone is staying.",
    "pending_arm_since": "Holding the setting since {since} while {rooms} confirms someone is staying.",
    "sleep": "Sleep settings for the night.",
    "away": "Away; no one in this zone.",
    "away_since": "Away since {since}; no one in this zone.",
    "home_in_use": "Home; in use: {rooms}.",
    "home_empty": "Home; no room in use.",
    "home_empty_until": "Home; no room in use, Away at {until} if it stays empty.",
    "vacation": "Vacation settings.",
}

# ============================================================================
# Anomaly detection metrics
# ============================================================================

HVAC_METRICS: Final = [
    # HVAC-HEALTH-ANOMALY D2 (2026-12-10, operator): the ALWAYS-declared set.
    # `zone_call_frequency` DROPPED: degenerate shape (0..N zones calling,
    # mean 0.69 std 0.93), suppressed from persistence since v4.6.5, no
    # consumer. `comfort_deviation_hours` DROPPED: it never had a producer
    # and a near-always-0 daily value scores CRITICAL on its first bad day
    # (0.1 std floor); the zone-cannot-hold-temperature check is H7
    # (hvac_health.py) with a fixed fault signature instead. The orphan
    # prune in AnomalyDetector.load_baselines drops both metric_baselines
    # rows at the next boot. `cooling_wh_per_cdh` (D3) is declared at the
    # detector ctor ONLY when a zone can feed it (HVAC_CDH_METRIC below).
    # egress_pause_frequency was undeclared earlier (ANOMALY-METRIC-
    # DISPOSITION-1, 2026-11-06): no producer, too sparse for a z-score.
    "short_cycle_rate",
    "override_frequency",
]

# HVAC-HEALTH-ANOMALY D3: weather-normalised daily cooling energy per zone
# (plan name `cooling_kwh_per_cdh`).
# Declared at the AnomalyDetector ctor only when at least one zone has a
# supported AC load sensor AND a resolved system outdoor temperature
# (re-evaluated at every setup), so an install that can never feed it never
# reads `partial` for it.
#
# UNIT (builder deviation, 2026-12-10): the value is Wh per CDH, not kWh.
# MetricBaseline floors the std at 0.1 (variance floor 0.01). In kWh/CDH the
# measured std is 0.015-0.016 (§2.5), so the floored z-score would need a day
# at ~4x the mean to reach ADVISORY: the metric could never fire. In Wh/CDH
# (mean 35-69, std ~15) the floor is irrelevant and z matches §2.5.
HVAC_CDH_METRIC: Final = "cooling_wh_per_cdh"

# Every metric in the declared set must be EITHER wired (a record_observation
# call site in hvac.py) OR listed in this set with a reason
# (test_v465_observability_gap.py::test_every_metric_is_wired_or_suppressed).
# HVAC-HEALTH-ANOMALY D2: empty. zone_call_frequency and
# comfort_deviation_hours, its last two members, are no longer declared
# (security precedent: SECURITY_SUPPRESSED_FROM_PERSISTENCE is empty too).
# short_cycle_rate was removed in HVAC-ANOMALY-BLIND-1 D2 (persisted, well
# shaped: worst case 3 rows/day, one per zone).
HVAC_SUPPRESSED_FROM_PERSISTENCE: Final = frozenset()

# Metrics DECLARED on purpose without a producer (AnomalyDetector
# unwired_metric_names). HVAC-HEALTH-ANOMALY D2: empty —
# comfort_deviation_hours was its last member and is no longer declared.
HVAC_UNWIRED_METRICS: Final = frozenset()

# Minimum samples before anomaly detection activates (14 days * 24/day)
HVAC_ANOMALY_MIN_SAMPLES: Final = 336

# HVAC-ANOMALY-BLIND-1 D2: per-metric override for short_cycle_rate.
# Sampling cadence is 1 observation / day / zone (fired at local-day
# rollover). With HVAC_ANOMALY_MIN_SAMPLES=336 the maturation gate would
# be 336 DAYS, so we override to 14 days — matching the probe window that
# established the fixture (per-zone std 0.78-1.71). See planning doc
# §Design Decision. Knob ladder rung: module constant (safety-adjacent
# tuning; changing the maturation window should require code review).
HVAC_SHORT_CYCLE_MIN_SAMPLES: Final = 14

# HVAC-ANOMALY-BLIND-1 D2: sub-cycle threshold — an on-cycle whose
# duration (idle→active→idle) is under this many seconds counts as a
# "short cycle". Rung: module constant (compressor-short-cycling
# protection semantics; retuning should require review). Picked at 10 min
# against measured medians ~20-22m and sub-5min share 2.7-4.8%; 10-min
# threshold captures the 5-min band a shorter knob would miss.
SHORT_CYCLE_THRESHOLD_S: Final = 600

# HVAC-HEALTH-ANOMALY D1 (2026-12-10): heating runs use their own, shorter
# threshold. The 600 s value above was fit to COOLING runs (medians 20-22
# min); the furnaces' normal low-stage run is 9.4-10.2 min (7-day recorder
# probe, PLANNING_hvac_health_indicators_and_anomaly_metrics.md §2.1), so
# 600 s counted nearly every heating run and read critical daily. A run is
# judged by the hvac_action it STARTED with (a heat run that switches to
# cooling without an idle stays a heating run). Under 300 s a heating day
# produces 0-3 counts, the cooling baseline's range, so the metric stays
# one daily count per zone. Rung: module constant (same governance as
# SHORT_CYCLE_THRESHOLD_S; retuning should require review).
SHORT_CYCLE_THRESHOLD_HEAT_S: Final = 300

# ============================================================================
# HVAC-HEALTH-ANOMALY D3 / D5-D8 — numbers (all rung 1: module constants;
# changing a limit should require review). Plan
# PLANNING_hvac_health_indicators_and_anomaly_metrics.md §2 (measurements)
# and the D8 knob table.
# ============================================================================

# D3 cooling energy per CDH (§2.5 fit on 96 summer days per zone).
HVAC_CDH_BASE_F: Final = 65.0          # degree-hour base temperature, °F
HVAC_CDH_MIN_DAY: Final = 40.0         # record a day only when CDH >= this
HVAC_DAILY_STATS_MIN_HOURS: Final = 22  # both hourly series need >= this
HVAC_CDH_SEED_DAYS: Final = 180        # seed window (days) when n == 0
HVAC_CDH_MIN_SAMPLES: Final = 14       # detector maturation gate (days)
# Review A-L2: record a day only this long after local midnight (the 23:00
# hourly statistic is compiled after the hour ends).
HVAC_CDH_RECORD_DELAY_S: Final = 3600
# Review A-L2: a `partial_day` younger than this many days is retried, not
# skipped for good (the recorder may still be compiling).
HVAC_CDH_PARTIAL_RETRY_DAYS: Final = 2

# D5 health checks.
HVAC_HEALTH_OFFLINE_S: Final = 3600        # H1: above the 12-04 blips (<= 32 min)
HVAC_HEALTH_SYSTEM_FRESH_S: Final = 300    # §2.6: websocket age (p95 0.15 min)
HVAC_HEALTH_HEAT_NO_FIRE_S: Final = 600    # H3: 0.0 min observed
HVAC_HEALTH_BLOWER_MIN_RPM: Final = 100    # H4: running p5 >= 459 rpm
HVAC_HEALTH_BLOWER_STOP_S: Final = 300     # H4
HVAC_HEALTH_STATIC_MARGIN: Final = 1.25    # H5: x frozen reference
HVAC_HEALTH_STATIC_WINDOW_S: Final = 1200  # H5: median window
HVAC_HEALTH_STATIC_MIN_READINGS: Final = 3  # H5 + D6: distinct readings
HVAC_HEALTH_STATIC_REF_RUNS: Final = 5     # D6: qualifying runs per stage
HVAC_HEALTH_STATIC_REF_MIN_RUN_S: Final = 600  # D6: a qualifying run is >= 10 min
HVAC_HEALTH_FILTER_LOW_PCT: Final = 10     # H6 (operator); 0 = off
HVAC_HEALTH_COMFORT_MARGIN_F: Final = 4.0  # H7 (§2.4b)
HVAC_HEALTH_COMFORT_S: Final = 3600        # H7
HVAC_HEALTH_COMFORT_MAX_PROGRESS_F_PER_H: Final = 0.1  # H7: flat or worse
HVAC_HEALTH_VOLTAGE_MIN_V: Final = 220.0   # H8: ANSI C84.1 Range B (240 V)
HVAC_HEALTH_VOLTAGE_MAX_V: Final = 254.0   # H8
HVAC_HEALTH_VOLTAGE_RANGE_A_MIN_V: Final = 228.0  # H8 attribute only
HVAC_HEALTH_VOLTAGE_RANGE_A_MAX_V: Final = 252.0  # H8 attribute only
HVAC_HEALTH_VOLTAGE_S: Final = 600         # H8
HVAC_HEALTH_RAPID_CYCLES: Final = 4        # H9: base rate 0-3 per DAY
HVAC_HEALTH_RAPID_WINDOW_S: Final = 3600   # H9
HVAC_HEALTH_LONG_HEAT_RUN_S: Final = 5400  # H10, display only (R-H2)
HVAC_HEALTH_CLEAR_S: Final = 1800          # condition false this long -> clear
HVAC_HEALTH_MAX_NM_PER_DAY: Final = 6      # per local day; rows still written
HVAC_HEALTH_BOOT_GRACE_S: Final = 900      # no raise this long after setup
HVAC_HEALTH_RING_MAX: Final = 64           # distinct readings kept per entity
HVAC_HEALTH_STORE_KEY_SUFFIX: Final = "hvac_health"  # HA Store <DOMAIN>.<suffix>

# ============================================================================
# Dispatcher signal for HVAC entity updates
# ============================================================================

SIGNAL_HVAC_ENTITIES_UPDATE: Final = "ura_hvac_entities_update"

# Arrester Operator-Immunity (2026-08-06): dedicated dispatcher signal
# fired by every Temp Arrester Override engage/release/sunset path so the
# HVACTempArresterOverrideSwitch entity refreshes its UI state without
# relying on the coarse SIGNAL_HVAC_ENTITIES_UPDATE tick (which fires once
# per decision cycle — ~5 min lag between an operator toggle and the
# switch card visibly reflecting reality; noticeable on sunset).
SIGNAL_HVAC_TEMP_ARRESTER_OVERRIDE_UPDATE: Final = (
    "ura_hvac_temp_arrester_override_update"
)


# ============================================================================
# v4.7.8 — Egress Window HVAC Pause
# ----------------------------------------------------------------------------
# When a room's window opens AND is_egress=True (per-room flag), URA pauses
# the canonical HVAC zone serving that room (climate.set_hvac_mode: off).
# Snapshot prior mode + preset and restore on resume. Master enabled here
# (one switch on URA: HVAC Coordinator) + two house-wide tunables (threshold
# minutes, resume-delay minutes). Manual user override during pause engages
# a 1-hour cooldown to avoid fighting the user.
# ============================================================================

# Master toggle (default ON — kid-forgetfulness coverage matters).
CONF_HVAC_EGRESS_PAUSE_ENABLED: Final = "hvac_egress_pause_enabled"
DEFAULT_HVAC_EGRESS_PAUSE_ENABLED: Final = True

# Minutes the egress window must be open before pause fires.
CONF_HVAC_EGRESS_THRESHOLD_MIN: Final = "hvac_egress_threshold_min"
DEFAULT_HVAC_EGRESS_THRESHOLD_MIN: Final = 3  # minutes
HVAC_EGRESS_THRESHOLD_MIN_MIN: Final = 1
HVAC_EGRESS_THRESHOLD_MIN_MAX: Final = 15

# Minutes all egress windows must be closed before resume fires.
CONF_HVAC_EGRESS_RESUME_DELAY_MIN: Final = "hvac_egress_resume_delay_min"
DEFAULT_HVAC_EGRESS_RESUME_DELAY_MIN: Final = 1  # minutes
HVAC_EGRESS_RESUME_DELAY_MIN_MIN: Final = 1
HVAC_EGRESS_RESUME_DELAY_MIN_MAX: Final = 10

# Manual-override grace + cooldown (mirror AC Nudge / Drain conventions).
HVAC_EGRESS_MANUAL_OVERRIDE_GRACE_S: Final = 30
HVAC_EGRESS_MANUAL_COOLDOWN_S: Final = 3600  # 1 hour

# State-machine labels (exposed via HVACZoneEgressStateSensor).
EGRESS_STATE_IDLE: Final = "idle"
EGRESS_STATE_COUNTING: Final = "counting"
EGRESS_STATE_PAUSED: Final = "paused"
EGRESS_STATE_RESUME_COUNTDOWN: Final = "resume_countdown"
EGRESS_STATE_COOLDOWN: Final = "cooldown"

EGRESS_STATES: Final = (
    EGRESS_STATE_IDLE,
    EGRESS_STATE_COUNTING,
    EGRESS_STATE_PAUSED,
    EGRESS_STATE_RESUME_COUNTDOWN,
    EGRESS_STATE_COOLDOWN,
)

# NM event-type strings (LOW severity; once-per-day per zone per event).
EGRESS_NM_EVENT_PAUSED: Final = "egress_paused"
EGRESS_NM_EVENT_RESUMED: Final = "egress_resumed"


# --------------------------------------------------------------------------
# CARRIER-STALE-POLL-REFRESH-1 (2026-09-09)
# --------------------------------------------------------------------------
# Bounded, cooldown-guarded reload of the `ha_carrier` config entry when
# its climate entity reports `hvac_action=idle` while SPAN blind-corroborates
# the compressor is drawing kW (or age-only when no SPAN sensor is mapped).
#
# Modeled shape-only after energy.py:_track_envoy_availability and
# energy_write_verify.is_reserve_verifiable (freshness bound with kill-switch).
# NEVER used to reload the URA parent entry (feedback: parent_reload_watchdog).

# Rung-1 (module const). Age (seconds) since climate entity `last_reported`
# beyond which the Carrier state is considered stale. `last_reported` (NOT
# last_changed) per HVAC-STALE-ACTUATOR-FRESHNESS-1 durable lesson: an
# integration that keeps re-writing the SAME value updates last_reported
# but leaves last_changed frozen. 900s = 15 min; Carrier's measured refresh
# is 42-79 s p50 / 167-323 s p90 (hvac_const AC_NUDGE_RESTORE_SETTLE_DELAY_S
# note), so 15 min is comfortably outside the healthy envelope.
CONF_HVAC_CARRIER_STALE_MAX_AGE_S: Final = "hvac_carrier_stale_max_age_s"
DEFAULT_HVAC_CARRIER_STALE_MAX_AGE_S: Final = 900

# Rung-2 (options bool). When True, an age-stale zone additionally requires
# blind-corroboration (climate hvac_action==idle while SPAN circuit kW is
# above a small threshold) before reload is considered. Prevents reloading
# a legitimately quiet-idle zone whose thermostat simply has not changed
# state in 15 min. False = age alone triggers reload consideration.
CONF_HVAC_CARRIER_STALE_REQUIRE_BLIND_CORROBORATION: Final = (
    "hvac_carrier_stale_require_blind_corroboration"
)
DEFAULT_HVAC_CARRIER_STALE_REQUIRE_BLIND_CORROBORATION: Final = True

# Rung-1 (module const, kill switch). Minimum seconds between two Carrier
# entry reloads. 0 = FEATURE DISABLED (kill switch). Mirrors the
# CONF_RESERVE_VERIFIABLE_MAX_AGE_S=0 kill-switch convention in
# energy_const.py.
CONF_HVAC_CARRIER_RELOAD_COOLDOWN_S: Final = "hvac_carrier_reload_cooldown_s"
DEFAULT_HVAC_CARRIER_RELOAD_COOLDOWN_S: Final = 1800  # 30 min

# Rung-1 (module const, safety cap). Max reloads per local day. 4 is a
# healthy=0, degraded=1-3, self-repair-not-holding=4 shape. Hitting the cap
# fires D3 (NM high + suppress-for-day); does NOT auto-issue a 5th reload.
CONF_HVAC_CARRIER_RELOAD_MAX_PER_DAY: Final = "hvac_carrier_reload_max_per_day"
DEFAULT_HVAC_CARRIER_RELOAD_MAX_PER_DAY: Final = 4

# Rung-1 (module const). After a reload, a stale-freshness check runs on
# each of the next N decision ticks (~5 min each). N consecutive stale
# ticks after a reload → reload was ineffective → D3 (NM high + suppress
# for the rest of the day).
#
# Fix-up round 2026-09-09 (C-MED-1 / B-HIGH-1..3): the grace threshold is
# now TIME-based (see POST_RELOAD_SETTLE_S). The tick counter is retained
# for observability only and is scoped to the post-reload settle window
# AND to qualifying staleness (never counts quiet-idle zones).
CONF_HVAC_CARRIER_POST_RELOAD_GRACE_TICKS: Final = (
    "hvac_carrier_post_reload_grace_ticks"
)
DEFAULT_HVAC_CARRIER_POST_RELOAD_GRACE_TICKS: Final = 2

# TIME-based post-reload settle window. Trip-wire fires only after this
# many seconds have elapsed since the reload AND a qualifying stale zone
# is still present. Default matches cooldown so a second reload cannot be
# structurally blocked before the trip-wire is reachable (review B-HIGH-2).
CONF_HVAC_CARRIER_POST_RELOAD_SETTLE_S: Final = (
    "hvac_carrier_post_reload_settle_s"
)
DEFAULT_HVAC_CARRIER_POST_RELOAD_SETTLE_S: Final = 1800  # 30 min = cooldown

# Blind-corroboration SPAN kW threshold. Reuse AC_ACTIVELY_COOLING_KW_MIN
# (0.5 kW) — the same threshold the arrester uses to declare "AC is
# actively cooling" (hvac_override.py:1210). Distinct constants at
# different values inside the same blower-only band were incoherent
# (review A3).
CARRIER_BLIND_CORROBORATION_KW_THRESHOLD: Final = AC_ACTIVELY_COOLING_KW_MIN

# ha_carrier config-entry domain (as registered by the ha_carrier custom
# integration; the ONLY entry URA is permitted to reload for this feature).
CARRIER_INTEGRATION_DOMAIN: Final = "ha_carrier"


# ==========================================================================
# HVAC-W1-THERMOSTAT-DEFINITION Stage A (behaviour-neutral write governance)
# ==========================================================================
#
# Rung 1 (module constant — change requires review): retention window for
# the per-wire-write ledger. `info` = 7 d, `notable`/`critical` = 30 d
# (database.py:5827-5834). Diagnosis of a stranded-manual episode needs
# ≥30 d for recurrence analysis across weeks.
CLIMATE_WRITE_LOG_IMPORTANCE: Final = "notable"

# Rung 1: files whose `climate` service calls are ALLOWED to bypass the
# emit_set_* funnels (INV-A exclusion). Every entry is a REVIEWED escape
# hatch — additions carry a `reason` and an owning card id so future
# audits can find them. Stage A: only optimizer shadow actions
# (optimization.py:3546 / :3688) are excluded, carded for later routing.
DYNAMIC_DOMAIN_ALLOWLIST: Final = frozenset({"optimization.py"})
DYNAMIC_DOMAIN_ALLOWLIST_REASONS: Final = {
    "optimization.py": (
        "optimizer-shadow-actions-carded-for-later-routing "
        "(HVAC-SETHVACMODE-CHOKEPOINT-1 scope_added_2026_09_25_record_every_write)"
    ),
}


# ==========================================================================
# HVAC Batch C — Custom Preset Ranges (CPR, S10). Plan:
# docs/planning/PLANNING_hvac_enable_custom_preset_ranges.md REV 5 / §6.1.
# S10 edits a zone's NAMED preset profile through the thermostat adapter
# (`set_preset_range`); it never writes a hold. Switch 01 is the kill switch.
# ==========================================================================

# Rung 1 (Carrier cloud call-rate bound — change requires review): a retry of
# the SAME value after a wire attempt waits at least this long, so >= 1
# ha_carrier full read (FULL_RECONCILE_INTERVAL_MINUTES 120 + 5 guard + 5
# slack) lands between a write and its retry.
S10_PRESET_RANGE_MIN_INTERVAL_S: Final = 7800

# Rung 1: writes (and, separately, wire failures) per (zone, preset, mode,
# value) before S10 latches and notifies. Covers a lost write + a transient.
S10_PRESET_RANGE_UNCONFIRMED_LIMIT: Final = 3

# Rung 1 (REV 3.1 F4): minimum spacing between any two attempts on the same
# (zone, preset, mode) regardless of value — bounds a flapping DPM range to
# <= 1 call per 10 min per (zone, preset).
S10_PRESET_RANGE_MIN_SPACING_S: Final = 600

# Rung 1 (REV 3.2 R2, boot-lifecycle invariant): a Custom Preset Ranges
# switch that has not resolved this long after coordinator setup resolves to
# OFF, so the restore pass can never stall on a switch entity that was never
# added.
S10_SWITCH_RESOLUTION_TIMEOUT_S: Final = 300

# Rung 1 (§3.2 step 6): the named presets S10 edits. `wake` is excluded (§12).
S10_PRESET_RANGE_PRESETS: Final = frozenset({"home", "sleep", "away", "vacation"})

# Rung 1 (HVAC-S10-STALE-RANGE-AFTER-PRESET-CHANGE-1, 2026-10-15): S10 defers
# for one Carrier post-write staleness window after any OBSERVED
# (preset_mode | hold_activity) transition on the zone (any writer: S1,
# arrester, S7 restore, AC-reset, egress, excursion, S11/S13, human, Bryant
# schedule). Prevents a stale status-feed read of target_low/high AND the
# matching unresolvable-activity local raise from driving a redundant or
# doomed set_preset_range AND from poisoning a first-visit snapshot. NOT the
# same semantic as SUPPRESS_TTL_SECONDS_PRESET (arrester echo on URA's own
# writes); do not couple them. Measured against the 2026-10-14 incident
# (422 s stale window) + ~180 s margin.
S10_POST_PRESET_CHANGE_SETTLE_S: Final = 600  # seconds

# Rung 1 (HVAC-S10-STALE-RANGE-AFTER-PRESET-CHANGE-1 R4 discharge): a
# rollout zone whose observed-preset-change settle episode has been
# continuously armed (re-stamped before expiring) for this long trips an
# anomaly ledger row (action="s10_settle_held"), at most once per zone per
# calendar day. Covers a full nudge cycle (~25 min x 9 = ~3.75 h) + two
# Bryant schedule block transitions without false-firing on legitimate flap.
S10_SETTLE_HELD_WARN_S: Final = 14_400  # 4 h

# Rung 2 (REV 5 F6, options-flow field on the coordinator-manager entry):
# zones whose presets Custom Preset Ranges may edit. Default EMPTY — a fresh
# install edits nothing until the operator opts a zone in by id; there is no
# "all" value. The RESTORE pass is NOT gated by this field.
CONF_HVAC_S10_ROLLOUT_ZONE_IDS: Final = "hvac_s10_rollout_zone_ids"
DEFAULT_HVAC_S10_ROLLOUT_ZONE_IDS: Final = ()

# Persisted side-key in the HVAC `_zone_state_store` snapshot (§6.3).
S10_STATE_SIDE_KEY: Final = "__s10_preset_ranges"

# HVAC W1-C P2 §4.2a: thermostat-adapter state (ecobee `held` range +
# S10-stored ranges) in the same `_zone_state_store` snapshot. Written only
# when non-empty (a Carrier-only snapshot has no such key).
W1C_ADAPTER_SIDE_KEY: Final = "__w1c_adapter"

# NM re-emit guard for the "default is off after restart" note (§3.5).
S10_DEFAULT_OFF_NM_GUARD_S: Final = 86400
