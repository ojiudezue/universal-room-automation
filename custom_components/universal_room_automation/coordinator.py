"""Data coordinator for Universal Room Automation."""
#
# Universal Room Automation vv5.109.17
# Build: 2026-01-02
# File: coordinator.py
# v3.2.8: Support for active state change listeners in aggregation sensors
# NEW: get_became_occupied_time() for three-tier scanner disambiguation
# FIX: Environmental sensors now read from options (user changes) with data fallback
#

from __future__ import annotations

import asyncio
import logging
import random
import time
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import (
    async_dispatcher_connect,
    async_dispatcher_send,
)
from homeassistant.helpers.event import async_call_later, async_track_state_change_event
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util
from homeassistant.helpers import entity_registry as er

from .const import (
    BLE_ABSENCE_GRACE_S,
    BLE_CHAIN_HOLD_ENABLED,
    D2_PIR_STALENESS_MULTIPLIER,
    CONF_STUCK_SENSOR_DUTYCYCLE_MIN_TICKS,
    CONF_STUCK_SENSOR_DUTYCYCLE_PCT,
    CONF_STUCK_SENSOR_DUTYCYCLE_WINDOW_MIN,
    DEFAULT_STUCK_SENSOR_DUTYCYCLE_MIN_TICKS,
    DEFAULT_STUCK_SENSOR_DUTYCYCLE_PCT,
    DEFAULT_STUCK_SENSOR_DUTYCYCLE_WINDOW_MIN,
    STUCK_D2_FRESH_MOTION_SECONDS,
    STUCK_D2_MIN_MOTION_TRANSITIONS,
    STUCK_EXCLUSION_ENABLED,
    CHATTER_OBSERVATION_WINDOW_S,
    CHATTER_RELEASE_QUIET_S,
    CORROBORATOR_DISAGREE_S,
    CONF_STUCK_SENSOR_EXCLUSION_ENABLED,
    DEFAULT_STUCK_SENSOR_EXCLUSION_ENABLED,
    DOMAIN,
    SCAN_INTERVAL_OCCUPANCY,
    CONF_MOTION_SENSORS,
    CONF_MMWAVE_SENSORS,
    CONF_OCCUPANCY_SENSORS,
    CONF_DOOR_SENSORS,
    CONF_OCCUPANCY_TIMEOUT,
    CONF_OCCUPANCY_DEBOUNCE,
    CONF_TEMPERATURE_SENSOR,
    CONF_HUMIDITY_SENSOR,
    CONF_ILLUMINANCE_SENSOR,
    CONF_POWER_SENSORS,
    CONF_ENERGY_SENSOR,
    CONF_ENERGY_SENSORS,
    DEFAULT_OCCUPANCY_TIMEOUT,
    DEFAULT_OCCUPANCY_DEBOUNCE,
    STATE_OCCUPIED,
    STATE_MOTION_DETECTED,
    STATE_PRESENCE_DETECTED,
    STATE_TEMPERATURE,
    STATE_HUMIDITY,
    STATE_ILLUMINANCE,
    STATE_DARK,
    STATE_TIMEOUT_REMAINING,
    STATE_BLE_PERSONS,
    STATE_OCCUPANCY_SOURCE,
    STATE_RADAR_SOLE_TICK,
    OCCUPANCY_SOURCE_FAN_RECHECK_RELEASE,
    OCCUPANCY_SOURCE_MMWAVE_FAN_DEMOTED,
    MMWAVE_FAN_CORROBORATION_ENABLED,
    FAN_TRANSITION_SUSPECT_WINDOW_S,
    STATE_POWER_CURRENT,
    STATE_ENERGY_TODAY,
    STATE_ENERGY_WEEKLY,
    STATE_ENERGY_MONTHLY,
    STATE_ENERGY_COST_WEEKLY,
    STATE_ENERGY_COST_MONTHLY,
    STATE_COST_PER_HOUR,
    STATE_NEXT_OCCUPANCY_TIME,
    STATE_NEXT_OCCUPANCY_IN,
    STATE_OCCUPANCY_PCT_7D,
    STATE_PEAK_OCCUPANCY_TIME,
    STATE_PRECOOL_START_TIME,
    STATE_PREHEAT_START_TIME,
    STATE_PRECOOL_LEAD_MINUTES,
    STATE_PREHEAT_LEAD_MINUTES,
    STATE_OCCUPANCY_CONFIDENCE,
    STATE_LIGHTS_ON_COUNT,
    STATE_FANS_ON_COUNT,
    STATE_SWITCHES_ON_COUNT,
    STATE_COVERS_OPEN_COUNT,
    STATE_COVERS_POSITION_AVG,
    STATE_TIME_SINCE_MOTION,
    STATE_TIME_SINCE_OCCUPIED,
    DEFAULT_DARK_THRESHOLD,
    CONF_AREA_ID,
    # v3.0.0 entry type constants
    ENTRY_TYPE_INTEGRATION,
    CONF_ENTRY_TYPE,
    CONF_INTEGRATION_ENTRY_ID,
    CONF_OVERRIDE_NOTIFICATIONS,
    CONF_OUTSIDE_TEMP_SENSOR,
    CONF_OUTSIDE_HUMIDITY_SENSOR,
    CONF_WEATHER_ENTITY,
    CONF_SOLAR_PRODUCTION_SENSOR,
    CONF_NOTIFY_SERVICE,
    CONF_NOTIFY_TARGET,
    CONF_NOTIFY_LEVEL,
    CONF_EXIT_LIGHT_ACTION,
    CONF_LIGHT_TRANSITION_OFF,
    EXIT_STILL_ON_PAGE_MIN_PER_DAY,
    EXIT_VERIFY_DELAY_S,
    LIGHT_ACTION_TURN_OFF,
    # v3.10.0: Automation chaining
    CONF_AUTOMATION_CHAINS,
    LUX_DARK_THRESHOLD,
    LUX_BRIGHT_THRESHOLD,
    TRIGGER_ENTER,
    TRIGGER_EXIT,
    TRIGGER_LUX_DARK,
    TRIGGER_LUX_BRIGHT,
    # v3.12.0: M2 coordinator signal triggers
    TRIGGER_HOUSE_STATE_PREFIX,
    TRIGGER_ENERGY_CONSTRAINT,
    TRIGGER_SAFETY_HAZARD,
    TRIGGER_SECURITY_EVENT,
    # v3.12.0: M3 AI NL Rules
    CONF_AI_RULES,
    AI_RULE_ALLOWED_DOMAINS,
    CONF_LIGHTS,
    CONF_NIGHT_LIGHTS,
    CONF_FANS,
    CONF_AUTO_DEVICES,
    CONF_AUTO_SWITCHES,
    CONF_CLIMATE_ENTITY,
    CONF_ROOM_NAME,
)
from .domain_coordinators.signals import (
    SIGNAL_HOUSE_STATE_CHANGED,
    SIGNAL_ENERGY_CONSTRAINT,
    SIGNAL_SAFETY_HAZARD,
    SIGNAL_SECURITY_EVENT,
    SIGNAL_SUBSTRATE_KIND_CHANGED,
    SIGNAL_MMWAVE_FAN_DEMOTED,
)
from .domain_coordinators.energy_billing import _get_effective_rate_kwh
from .domain_coordinators._units import energy_state_to_kwh, power_state_to_w
from .automation import RoomAutomation
from .actuator_reconciler import ActuatorReconciler
from .domain_coordinators.chatter_detector import ChatterDetector
from .domain_coordinators.sensor_exclusion import SensorExclusionSet
from .domain_coordinators.camera_stream_health import (
    CameraInputStreamHealth,
    EXCLUSION_CLIENT as CAMERA_STREAM_EXCLUSION_CLIENT,
    NM_KIND as CAMERA_STREAM_NM_KIND,
    NM_KIND_HOLD_RELEASED as CAMERA_STREAM_NM_KIND_HOLD_RELEASED,
)
from .domain_coordinators.sensor_capability import capability_routing_enabled
from ._humidity_gate import humidity_venting_enabled

_LOGGER = logging.getLogger(__name__)


def _read_house_state_str(hass) -> str | None:
    """Best-effort read of the current house_state (memory-episode attr).

    Returns None on any failure — episode-writer sites treat this as
    additive context, never as a control input.
    """
    try:
        manager = hass.data.get(DOMAIN, {}).get("coordinator_manager")
        presence = (
            getattr(manager, "coordinators", {}).get("presence")
            if manager is not None else None
        )
        if presence is not None:
            state = getattr(presence, "house_state", None)
            if state:
                return str(state)
    except Exception:  # noqa: BLE001
        pass
    return None


async def _fire_stuck_sensor_nm(
    hass: HomeAssistant, room_name: str, entity_id: str, kind: str,
    hours: float | None = None,
    exclusion_engaged: bool = False,
) -> None:
    """Stuck-Signal D4-P22 (+D2 duty-cycle) NM emit via shared helper.

    A-LOW-2 fix-up 2026-07-28: `hours` is optional and only meaningful for
    kind='continuous'. Callers for dutycycle pass None (was: fake 0.0).

    STUCK-SENSOR-1 D2b (MED-2): `exclusion_engaged` propagates through
    to `fire_stuck_signal` — the diagnosis body carries the marker ONLY
    when True. Pre-cycle rows omit the field entirely (byte-identity
    guarantee INV-STUCK-3).
    """
    from .domain_coordinators._stuck_signal_nm import fire_stuck_signal  # noqa: PLC0415
    if kind == "continuous":
        diag = (
            f"room {room_name}: sensor {entity_id} continuously on for "
            f"{hours or 0.0:.1f}h — excluded from occupancy (stuck-sensor rule)"
        )
    else:
        diag = (
            f"room {room_name}: sensor {entity_id} duty-cycle over threshold "
            "with no PIR corroboration — excluded from occupancy"
        )
    await fire_stuck_signal(
        hass,
        kind=kind,
        key=(room_name, entity_id),
        diagnosis=diag,
        remedy="power-cycle the sensor; if recurrent, replace / relocate",
        exclusion_engaged=exclusion_engaged,
    )


async def _fire_p22_bed_cap_nm(
    hass: HomeAssistant, room_name: str, entity_id: str, hours: float,
    cap_hours: float,
) -> None:
    """BED-SENSOR-P22-STILL-HOLDER-1 D3: HIGH trip-wire when a bed-class
    input passes the STUCK_P22_BED_MAX_HOURS cap (one per (room, entity) per
    day through the shared latch; writes its anomaly row there)."""
    from .domain_coordinators._stuck_signal_nm import fire_stuck_signal  # noqa: PLC0415
    await fire_stuck_signal(
        hass,
        kind="p22_bed_cap",
        key=(room_name, entity_id),
        diagnosis=(
            f"room {room_name}: bed sensor {entity_id} on continuously for "
            f"{hours:.1f} h, past the {cap_hours:g} h cap; excluded from "
            "occupancy; likely a stuck bed sensor"
        ),
        remedy="check the bed sensor; power-cycle it if it reads on with the bed empty",
        severity="HIGH",
    )


async def _fire_max_active_failsafe_nm(
    hass: HomeAssistant, room_name: str, minutes: float, limit_min: float,
) -> None:
    """Stuck-Signal D4-P24 RESILIENCE-001 NM emit via shared helper."""
    from .domain_coordinators._stuck_signal_nm import fire_stuck_signal  # noqa: PLC0415
    await fire_stuck_signal(
        hass,
        kind="max_active_failsafe",
        key=(room_name,),
        diagnosis=(
            f"room {room_name}: force-vacated after {minutes:.0f} min "
            f"(failsafe limit {limit_min:.0f} min, PIR signal stale)"
        ),
        remedy="inspect the room's motion/mmwave sensors for stuck-on state",
        # P24_DIAGNOSABILITY_DEFECT (2026-08-10): title carries room +
        # duration so persisted audit rows (`_emit_audit_row` writes
        # `message="[audit]"` as a sentinel) are attributable.
        title_override=(
            f"Stuck signal: max_active_failsafe — {room_name} "
            f"({minutes:.0f} min)"
        ),
    )

async def _fire_ble_hold_cap_nm(
    hass: HomeAssistant, room_name: str,
    duration_seconds: float, cap_seconds: int,
) -> None:
    """ble-bleed-extend-corroboration NM emit via shared helper.

    Fires once per (kind='ble_hold_cap', room_name) per calendar day when
    the room's BLE-only chain-extend is refused because the hold has
    been BLE-only past the per-type cap without any body corroboration
    (PIR/mmwave/occupancy). Distinct kind from the P24
    max_active_failsafe latch so the two NMs do not collide.

    A2/B4: the diagnosis + title carry the OBSERVED elapsed minutes
    (`duration_seconds`), not the cap constant, so downstream triage
    can see how far the hold overran before the cap fired.
    """
    from .domain_coordinators._stuck_signal_nm import fire_stuck_signal  # noqa: PLC0415
    observed_min = duration_seconds / 60
    cap_min = cap_seconds / 60
    diag = (
        f"room {room_name}: BLE-hold cap fired — pure-BLE hold ended "
        f"without body corroboration after {observed_min:.0f} min "
        f"(cap {cap_min:.0f} min; adjacent-room BLE bleed suspected)"
    )
    remedy = (
        "raise BLE_HOLD_CAP_DURATIONS or turn CONF_BLE_HOLD_CAP_ENABLED "
        "off for this room; if nobody home investigate adjacent-room "
        "BLE bleed (scanner placement / phone location)"
    )
    await fire_stuck_signal(
        hass,
        kind="ble_hold_cap",
        key=(room_name,),
        diagnosis=diag,
        remedy=remedy,
        title_override=(
            f"Stuck signal: ble_hold_cap — {room_name} "
            f"({observed_min:.0f} min)"
        ),
    )


# v4.5.15: 4-hour failsafe constant moved to const.DEFAULT_FAILSAFE_DURATION_SECONDS.
# Room-type-keyed durations in const.ROOM_TYPE_FAILSAFE_DURATIONS;
# resolved at runtime by `_get_failsafe_duration_seconds`.


class UniversalRoomCoordinator(DataUpdateCoordinator):
    """Coordinator to manage room automation data."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize the coordinator."""
        # v3.2.8 STARTUP BANNER
        room_name = entry.data.get('room_name', 'Unknown')
        _LOGGER.info("Coordinator initialized for room: %s", room_name)
        
        self.entry = entry
        self._last_motion_time: datetime | None = None
        self._last_occupied_time: datetime | None = None  # Track when room was last occupied
        self._last_occupied_state = False
        # HVAC fast occupancy response (v5.103.20, plan §4.1): HVAC's own
        # evidence clock. `_last_hvac_evidence_time` = the last refresh at
        # which this room had HVAC evidence (any fused sensor active, the
        # unavailability grace-hold of an occupied room, the camera / BLE
        # override blocks' own verdict, or Override Occupied) — plus the
        # first refresh AFTER evidence ends (falling-edge stamp, so `ev` is
        # ~2 s late rather than up to 35 s early). `_hvac_evidence_active`
        # = evidence at the latest refresh. `_hvac_evidence_onset` = start
        # of the current (or last) contiguous evidence stretch — the D5
        # transit filter's episode anchor (plan §4.1 / §5b.2). In memory
        # only: None after a restart until the first evidence (same as
        # _last_motion_time).
        self._last_hvac_evidence_time: datetime | None = None
        self._hvac_evidence_active: bool = False
        self._hvac_evidence_onset: datetime | None = None
        self._last_occupancy_source: str = "none"  # Track source for ble→motion re-entry
        self._last_source_reentry_time: datetime | None = None  # Cooldown for re-entry
        self._became_occupied_time: datetime | None = None  # v3.2.4: When current occupancy session started
        # ble-bleed-extend-corroboration (A1 re-anchor). Timestamp when
        # the current hold most recently transitioned to BLE-only
        # (no Tier-1 corroboration). Reset to None whenever the primary
        # body-signal branch fires (any Tier-1: motion/mmwave/occupancy).
        # The cap measures `now - self._ble_only_hold_since` — so a
        # bather who is still moving under the cap keeps their hold;
        # only a stale, purely-BLE-sustained hold gets evicted.
        self._ble_only_hold_since: datetime | None = None
        # BLE-LOCATION-QUALITY-1 D1 (absence grace). `_ble_absent_since`:
        # first empty BLE read of the currently open grace (None = no open
        # grace). `_ble_grace_used`: the one grace of this BLE-only hold
        # episode has been spent. Both are cleared together with
        # `_ble_only_hold_since` (episode end) at every site that clears it;
        # a present BLE read closes an open grace but does NOT reset
        # `_ble_grace_used`. Not persisted.
        self._ble_absent_since: datetime | None = None
        self._ble_grace_used: bool = False
        # Bathroom-exhaust intelligence cycle (FIX 1): snapshot of
        # _became_occupied_time captured ON THE VACANT TICK, BEFORE the live
        # attribute is cleared (see clears at coordinator.py:1548/1554/2133/
        # 2148). The humidity handler runs LATER in the same tick and needs
        # the duration of the occupancy session that just ended. The handler
        # (automation.py::_humidity_update_presence_runtime) reads this
        # snapshot instead of the live (already-cleared) attribute on the
        # occupied→vacant edge.
        self._last_occupied_since_for_handler: datetime | None = None
        self._unsub_state_listeners = []

        # ROOM-SWITCH-LOOKUP-BY-NAME-1 (2026-10-10): resolve this room's
        # control switches (automation / manual_mode / ai_automation /
        # cover_automation / override_occupied / override_vacant /
        # auto_recovery) via the entity registry by unique_id
        # (`{entry_id}_{suffix}`), not by a built name slug. HA names new
        # rooms as `switch.{slug}_{slug}_{suffix}` (device + entity), so
        # the old name-built lookup silently returned None and gates
        # defaulted to ENABLED while the operator's switch said OFF.
        # Cache the resolved entity_id per suffix; a hass.states miss
        # invalidates it so a user rename re-resolves.
        self._switch_entity_id_cache: dict[str, str] = {}
        # Review-A fix-up (ROOM-SWITCH-LOOKUP-BY-NAME-1): the very first
        # coordinator refresh can race the switch platform's add — resolve
        # legitimately misses because the entities do not yet exist. A
        # bare warn-once set would then burn the single allowed warning
        # on a false positive and silence every real miss thereafter.
        # Count misses per suffix instead; warn exactly once, on the
        # SECOND consecutive miss, which clears the startup race while
        # still surfacing a persistent misconfiguration.
        self._switch_entity_id_miss_count: dict[str, int] = {}

        # Debounce: require sensors active for N seconds before confirming entry
        self._occupancy_first_detected: datetime | None = None
        # v4.0.11: Configurable debounce (default 150ms). Config stores ms, convert to s.
        self._occupancy_debounce_seconds: float = entry.options.get(
            CONF_OCCUPANCY_DEBOUNCE,
            entry.data.get(CONF_OCCUPANCY_DEBOUNCE, DEFAULT_OCCUPANCY_DEBOUNCE)
        ) / 1000.0
        self._debounce_refresh_unsub = None  # cancel handle for scheduled debounce refresh

        # v4.2.0: Infrastructure room flag (always-on equipment rooms)
        merged_config = {**entry.data, **entry.options}
        room_type = merged_config.get("room_type", "generic")
        self._room_type: str = room_type  # v4.5.15: failsafe lookup
        self._infrastructure_room: bool = (room_type == "infrastructure")

        # v4.2.6: Shared timestamp for deferring first-cycle DB operations.
        # Add per-room jitter (0-60s) so 31 rooms don't all hit the 5-min mark
        # simultaneously and recreate the thundering herd.
        _now = dt_util.now() - timedelta(seconds=random.uniform(0, 60))

        # Sensor unavailability grace: hold state if all sensors go unavailable
        self._all_sensors_unavailable_since: datetime | None = None
        self._unavail_grace_seconds: int = 60

        # Stuck sensor tracking: per-sensor continuous-on timestamps
        self._sensor_on_since: dict[str, datetime] = {}
        # S1: was the literal 4.0; now the rung-1 knob STUCK_P22_HOURS.
        from .const import STUCK_P22_HOURS as _P22_HOURS  # noqa: PLC0415
        self._stuck_sensor_hours: float = float(_P22_HOURS)
        # S1 (stuck-sensor truth): RAM-only off-gap bookkeeping for
        # MOTION-class inputs (tolerance > 0). `_p22_off_since` = the start
        # of the CURRENT not-on stretch (off / unavailable / unknown / missing
        # in any mix), set only when the previous observation was `on` or an
        # `off` came back as `off` with a new last_changed (an unseen state
        # sat between, review fix A-1/B-2); `_p22_off_state` = the
        # (state, last_changed) of the last not-on observation;
        # `_p22_last_on_tick` / `_p22_on_lc` = the tick
        # time and the `on` state's last_changed of the last tick that read
        # the input on (bounds an off no tick saw). Not persisted: a
        # restart with the input off pops on the first tick, as before.
        self._p22_off_since: dict[str, datetime] = {}
        self._p22_off_state: dict[str, tuple] = {}
        self._p22_last_on_tick: dict[str, datetime] = {}
        self._p22_on_lc: dict[str, datetime] = {}
        # BED-SENSOR-P22-STILL-HOLDER-1 (plan
        # PLANNING_bed_sensor_p22_still_holder.md D2 / D2b / D4).
        # `_p22_bed_cap_since`: per bed-class input, wall-clock start of the
        # current run as the CAP sees it; set on a tick reading exactly `on`,
        # popped ONLY by a tick reading exactly `off` (unavailable / unknown /
        # missing / restarts never reset it). Persisted in the stuck Store.
        self._p22_bed_cap_since: dict[str, datetime] = {}
        # Bed-class inputs resolved on this tick's stamp (one resolution per
        # input per tick; read by `_p22_stuck_sensor_set`).
        self._p22_bed_inputs_tick: frozenset = frozenset()
        # Registry answer cache per input: (family, device_class). A registry
        # miss is not cached (resolve_sensor_family's rule).
        self._p22_bed_registry_cache: dict[str, tuple] = {}
        # Per-tick producer outputs (entry-reset in `_p22_stuck_sensor_set`):
        # exempt beds -> run start, cap-added beds, run start per bed.
        self._p22_bed_exempt: dict[str, datetime] = {}
        self._p22_bed_capped: set[str] = set()
        self._p22_bed_start: dict[str, datetime] = {}
        # D2b: wall-clock of the last P22 evaluation that read a hold
        # (sleep-family) house state. Persisted; None = no grace.
        self._p22_hold_last_seen: datetime | None = None
        # D4 (review MED-2): the producer's P22 set as of the last tick,
        # assigned once per tick at the call site; display readers use it.
        self._p22_last_tick_set: frozenset = frozenset()

        # Stuck-Signal Watchdog D2 (v5.35.0). Duty-cycle variant of Fix #9:
        # per binary sensor, keep a bounded ring of (monotonic_seconds, bool)
        # samples over the last CONF_STUCK_SENSOR_DUTYCYCLE_WINDOW_MIN
        # minutes. Fix #9's continuous-on rule (above) is evaded by a
        # flapping mmwave (Master Bedroom empty-suite incident) — the
        # duty-cycle rule catches it. See PLANNING_stuck_signal_watchdog.md.
        # Ring is bounded by pruning old samples on every append; per-entity
        # memory is O(samples_in_window) with a hard ceiling from the
        # coordinator's tick interval * window minutes.
        from collections import deque as _deque  # noqa: PLC0415
        self._sensor_dutycycle_rings: dict[str, "_deque[tuple[float, bool]]"] = {}
        # Per-sensor motion-transition timestamps (rolling deque, same
        # window) — used to detect PIR corroboration in the duty-cycle
        # guard: a flapping mmWave with a transitioning motion sensor in
        # the same room is NOT stuck, it's legitimately noisy.
        self._sensor_dutycycle_motion_transitions: dict[
            str, "_deque[float]"
        ] = {}
        self._sensor_last_motion_state: dict[str, bool] = {}
        # Per-sensor stuck-kind label ("continuous" or "dutycycle") for the
        # existing per-room sensor exposure at sensor.py:2188/2245.
        self._stuck_sensor_kinds: dict[str, str] = {}
        # M-3 (B) fix-up 2026-07-28: per-tick fired set to avoid scheduling
        # redundant NM tasks when a sensor stays stuck across many ticks.
        # NM helper itself dedups per-day; this dedup is only about not
        # spamming asyncio task creation between per-day boundaries.
        # Cleared only at day rollover (_schedule_stuck_state_save): a
        # same-day re-stick of the same sensor stays latched (no second NM,
        # DEBUG log only).
        self._stuck_sensor_fired: set[tuple[str, str, str]] = set()

        # STUCK-SENSOR-1 D1 — per-entity last transition timestamp for
        # corroborator-disagreement window. Populated inside
        # `_detect_duty_cycle_stuck` on any observed edge. Missing key
        # means "never observed a transition since init" — treat init
        # time as the last-fire so a genuinely-quiet corroborator does
        # not spuriously block the promotion once boot-settle elapses.
        self._last_corroborator_fire: dict[str, datetime] = {}
        # STUCK-SENSOR-1 D3 (MED-1 restore-poisoning guard) — set of
        # sensor entity_ids observed live-ON at least once post-restart.
        # A restored `_sensor_on_since` timestamp gains NO exclusion
        # consequence until BOTH the sensor is in this set AND
        # `_d2_boot_settle_done()` is True.
        self._post_restart_seen_on: set[str] = set()
        # STUCK-SENSOR-1 D1 — RELEASE-edge tracking. Sensors excluded on
        # the previous tick, so we can fire a paired recovered NM when
        # the corroborator returns / house enters sleep / kill switch flips.
        self._dutycycle_excluded_last_tick: set[str] = set()
        # STUCK-SENSOR-1 D2a — surface the current tick's exclusion set
        # on RoomInsightSensor.
        self._dutycycle_excluded_now: dict[str, datetime] = {}
        # RECORDER-BLOAT-LOGFLOOD-1 (2026-08-21): edge-triggered latch for
        # the "duty-cycle stuck — NOTIFY-ONLY" WARNING. Was firing every
        # tick per stuck sensor (3565 hits in 5h across two sensors),
        # feeding the recorder-bloat flood. A stuck sensor is a persistent
        # state; warn once on entry, once on exit (release scan below).
        # Detection unchanged — only announcement cadence.
        self._dutycycle_notify_active: set[str] = set()
        # STUCK-SENSOR-1 D3 persistence — dedup date stamp so a restart
        # within the same calendar day does not re-fire NM latches.
        self._stuck_sensor_fired_date: str | None = None
        # HIGH-A1 fix-up (2026-08-13): dirty flag for D3 persistence. Only
        # snapshots of `_sensor_on_since` + `_stuck_sensor_fired` are
        # persisted, and only when they actually changed since the last
        # save. Prevents per-tick write-flood (2026-06-09 memory).
        self._stuck_state_last_saved_snapshot: tuple = ()
        # MED-A1 fix-up (2026-08-13): SEPARATE per-day dedup latch for
        # the D1 engage/release notes so a re-engage after release does
        # NOT re-fire the underlying STUCK NM (the pre-cycle contract:
        # 1 stuck NM per (room, sensor) per day). Keyed by
        # ("dutycycle_excluded", room, entity_id). Distinct from
        # `_stuck_sensor_fired` which owns the STUCK NM latch.
        self._stuck_excluded_fired: set[tuple[str, str, str]] = set()
        # M-A1 fix-up (2026-08-19): per-day latch for chatter NM.
        # Mirrors _stuck_sensor_fired to prevent per-tick async_create_task
        # write-flood (the pattern STUCK-1 removed 2026-08-13). Keyed by
        # ("chatter", room, entity_id). Discarded on release so the next
        # engagement re-fires cleanly (suppression-needs-discharge).
        self._chatter_nm_fired: set[tuple[str, str, str]] = set()
        # M-A1: track whether the chatter kill-switch was ON last tick, so
        # B-LOW-4 can fire discharge NMs on a True->False flip.
        self._chatter_kill_switch_last: bool = True
        # D7 HIGH fix-up (2026-08-19): track act-mode last tick so a
        # runtime act->shadow / act->off flip immediately releases
        # currently-promoted chatter exclusions (suppression-needs-
        # discharge). Without this, a still-chattering sensor stays
        # excluded until quiet-release which is NEVER while it's
        # chattering — occupancy stays suppressed indefinitely.
        self._chatter_act_last: bool = False
        # B-MED-1 fix-up (2026-08-13): tick-scoped "detector completed
        # without exception" flag. Set True at the end of the D2 try
        # block; the release-edge scan runs ONLY when True so a mid-
        # detector exception cannot mass-release the exclusion set (which
        # was reset to {} before the try) and unlatch every engagement.
        self._d2_completed_cleanly: bool = False
        # STUCK-SENSOR-1 D1 — last-tick effective corroborator set
        # published by `_detect_duty_cycle_stuck` for the promotion
        # helper. Empty list = no corroborator wired → predicate (3)
        # fails → INV-STUCK-2 (notify-only stays).
        self._effective_corroborators_last_tick: list[str] = []

        # Energy accumulator timing
        self._last_energy_calc_time: datetime | None = None

        # Failsafe tracking
        self._failsafe_fired: bool = False

        # mmWave fan-corroboration Tier-3 D2 — PIR-only motion timestamp.
        # Refreshed ONLY when a CONF_MOTION_SENSORS (PIR) entity fires;
        # NOT by mmWave / occupancy_sensor. Used by the D2 consumer to
        # enforce Invariant M leg (e) — motion is stale ≥ MULT×timeout.
        # Distinct from ``_last_motion_time`` (which any Tier-1 sensor
        # refreshes) so mmwave cannot self-confirm the motion leg.
        # B-4 fix-up: seed with the __init__ anchor so "stale since
        # boot" is measured from a real timestamp rather than being
        # vacuously-True forever. The empty-motion_sensors fail-closed
        # guard in _d2_motion_sensors_present() is the primary
        # defense for rooms with no PIR at all.
        self._last_pir_motion_time: datetime | None = _now
        # D2-PIR-STAMP-FOLLOWS-FAN-IMMUNE-WITNESS-1 fix-up (Review B
        # MED): the P24 max-occupancy failsafe freshness gate keeps the
        # PRE-change semantics — refreshed on ANY motion_detected tick
        # (incl. a radar-derived motion bit). Narrowing the failsafe is
        # a separate policy call (it would force-vacate a sleeping
        # guest in GB1/GB2 held only by the MS600), so it reads this
        # field, not the witness-only ``_last_pir_motion_time``.
        self._last_motion_bit_time: datetime | None = _now

        # mmWave fan-corroboration Tier-3 D2 — observability. Set True
        # on the tick the demotion fires; carried until next tick.
        # Counter is rolling since-boot (A-LOW-2 / B-5 rename: attr key
        # is `mmwave_fan_demotions_since_boot`; no midnight machinery).
        self._mmwave_fan_demoted_last_tick: bool = False
        self._mmwave_fan_demotions_since_boot: int = 0
        self._mmwave_fan_demoted_since: datetime | None = None
        # Flap-protection latch (Reviewer B + C convergent finding):
        # once D2 demotes, the still-firing mmWave sensor would re-
        # create occupancy after debounce → immediate re-demotion →
        # oscillation. While True, mmWave-sole activity cannot recreate
        # occupancy in _async_update_data. Cleared on ANY of: mmWave
        # off (clean edge), PIR motion fires, BLE person arrives in
        # room, fan turns off.
        self._mmwave_demoted_latch: bool = False

        # Fan-transition coincidence gate (AUDIT probe 2026-08-01):
        # since-boot counter of mmwave-sole occupancy CREATIONS that
        # were suppressed because a fan power/speed transition on this
        # room's configured CONF_FANS entity occurred within
        # FAN_TRANSITION_SUSPECT_WINDOW_S. Exposed as attribute
        # `fan_transition_suppressed_count` on the occupied binary
        # sensor for live observability. Not persisted (since-boot
        # only, matches `mmwave_fan_demotions_since_boot`).
        self._fan_transition_suppressed_count: int = 0
        # D-HIGH-1: one-shot per-boot log for rooms with empty PIR
        # motion_sensors config (post-MMWAVE_NAME_PATTERN filter).
        self._d2_no_pir_logged: bool = False
        # MED-B3: one-shot per-boot WARNING latch for the fan-transition
        # gate's terminating `except`. Mirrors `_d2_no_pir_logged` — the
        # first crash surfaces at WARNING w/ exc_info; subsequent errors
        # log at DEBUG (avoid log-flood on a persistent misconfiguration).
        self._fan_gate_error_logged: bool = False

        # Fan-noise Mode-2 mitigation: ring of recent occupancy sources so the
        # room-tier fan-recheck trigger can require N consecutive mmwave-sole
        # ticks (D1 #2). Appended at end of _async_update_data.
        import collections
        self._recent_occupancy_sources: collections.deque[str] = (
            collections.deque(maxlen=10)
        )
        # OCCUPANCY-SOURCE-FOLLOWS-CAPABILITY-1 D1c: parallel ring of the
        # per-tick capability radar-sole bool (STATE_RADAR_SOLE_TICK).
        # Co-created with the label ring; appended at the SAME single tail
        # site so the two always have equal length.
        self._recent_radar_sole_ring: collections.deque[bool] = (
            collections.deque(maxlen=10)
        )

        # v3.20.0: Room state DB backup throttle
        # v4.2.6: Initialize to now() — room state was just restored from DB, no need to save immediately
        self._last_room_state_save: datetime = _now

        # v3.22.12: Skip automation on first refresh to prevent false entry
        # triggers on reload/restart. Cleared after the first _async_update_data.
        self._skip_first_automation: bool = True

        # v4.0.7: Rate limiter for event-driven refresh (monotonic seconds)
        self._last_event_refresh: float = 0.0
        self._trailing_refresh_unsub = None  # Cancel handle for trailing-edge refresh

        # v4.0.10: Phase 3 prediction/energy query cache (5-minute TTL)
        # v4.2.6: Initialize to now() to defer first-cycle reads (5 reads/room × 31 rooms = 155 reads)
        self._last_prediction_query: datetime = _now
        self._cached_predictions: dict = {}

        # Exit verify tracking (for automation health sensor)
        self._last_exit_verify_result: str | None = None  # "skipped_reoccupied" / "skipped_paused" / "retried" / "confirmed" / "retry_failed" / "still_on_after_retry"
        self._last_exit_verify_time: datetime | None = None
        # Review B M1: vacancy-edge sequence; a newer verify supersedes.
        self._exit_verify_seq: int = 0
        
        # Use _get_config for timeout (will work after __init__ completes)
        # Store entry for later _get_config calls
        self._occupancy_timeout = entry.options.get(
            CONF_OCCUPANCY_TIMEOUT, 
            entry.data.get(CONF_OCCUPANCY_TIMEOUT, DEFAULT_OCCUPANCY_TIMEOUT)
        )
        
        # Energy tracking
        self._energy_accumulator = 0.0
        self._last_power_reading = None
        self._last_energy_reset = dt_util.now().replace(hour=0, minute=0, second=0)

        # Energy sensor baselines for delta calculation (when using direct energy sensors)
        # v4.1.0: Per-sensor baselines for multi-energy support
        # v4.2.28: Persisted to URA DB to survive restart; needs_reset tracks
        # baselines that were stale at midnight because sensor was unavailable.
        self._energy_baselines_today: dict[str, float] = {}
        self._energy_baselines_needs_reset: set[str] = set()
        self._energy_baselines_loaded: bool = False
        # Energy unit normalization cycle (Bug Class #30 on the energy device class):
        # one-shot reset gate, set after the version sentinel has been observed
        # so we only attempt the schema-version migration once per process boot.
        self._energy_baselines_schema_checked: bool = False
        # D4: dead-energy-sensor observability — rate-limited WARNING.
        # Keyed by room_id (entry_id); value = monotonic timestamp of last log.
        self._energy_sensors_dead_last_warn: float | None = None
        self._energy_sensors_dead: bool = False
        self._energy_baseline_today = 0.0  # Legacy — kept for weekly/monthly tracking
        self._energy_baseline_week = 0.0
        self._energy_baseline_month = 0.0
        self._last_week_reset = dt_util.now()
        self._last_month_reset = dt_util.now().replace(day=1)
        
        # Environmental data logging
        # v4.2.6: Initialize to now() so first-cycle writes are deferred to 5-min mark.
        # Prevents 31 rooms × 3 writes + 5 reads = 248 ops flooding the DB at startup.
        # Loses ~5 min of env/energy data after restart — trivial gap for a continuous system.
        self._last_env_log = _now
        self._last_energy_log = _now
        
        # Automation tracking
        self._last_trigger_source = None  # "motion", "presence", "door"
        self._last_trigger_entity = None  # entity_id that triggered
        self._last_trigger_time = None    # datetime
        self._last_action_description = None  # "Turned on 3 lights"
        self._last_action_entity = None   # entity_id or list
        self._last_action_type = None     # "turn_on", "turn_off", etc.
        self._last_action_time = None     # datetime
        
        # v3.10.0: Lux trigger zone tracking (dark/mid/bright)
        self._last_lux_zone: str | None = None

        # v3.12.0: M2 signal listener unsub handles
        self._unsub_signal_listeners: list = []

        # Occupancy substrate unification cycle (B-C1 fix-up): dedicated
        # unsub list for SIGNAL_SUBSTRATE_KIND_CHANGED subscription. MUST
        # NOT share storage with _unsub_signal_listeners, because
        # _update_signal_subscriptions() clears that list wholesale every
        # time options-flow saves (and also at first_refresh setup), which
        # would silently unsubscribe the substrate handler and break the
        # D3 actuation-critical path. Cleared only on first_refresh (stale
        # listener purge) and on unload (see __init__.py).
        self._unsub_substrate_listeners: list = []

        # Substrate re-subscribe cycle (D4): per-(entity_id) canary set —
        # once a "substrate gap" WARN fires for a given sensor of this
        # room, mute it for the rest of this HA boot to avoid log spam
        # under sustained poll deliveries. Reset only on process restart.
        # See ``_check_substrate_gap`` in ``_async_update_data``.
        self._substrate_gap_warned: set = set()

        # v3.12.0: M3 AI rule conflict tracking
        self._conflict_detected: bool = False
        self._last_conflicts: list = []
        # AI-ROOM-RULES-TRUST-REPAIR-1 D6: per-rule stats since start, the
        # recent-decision ring (digest), reversal watches.
        self._rule_stats: dict = {}
        self._rule_light_watch: dict = {}
        self._rule_watch_unsubs: list = []
        self._rule_reversals_recent: list = []

        # v3.12.0 M4: Trigger execution tracking
        self._last_trigger_event: str | None = None
        self._last_trigger_time_str: str | None = None

        # v3.2.2.0 FIX: Merge entry.options with entry.data
        # entry.data = initial setup
        # entry.options = user changes via Configure button
        # options should override data!
        config = {**entry.data, **entry.options}
        
        # Automation handler
        self.automation = RoomAutomation(hass, config, self)

        # v4.0.10: Jitter poll interval to prevent thundering herd.
        # 31 rooms starting at the same HA restart time all poll simultaneously,
        # causing 20-39s event loop contention. 0-5s jitter spreads rooms over
        # the window. Kept small to limit occupancy timeout overshoot (max +5s).
        jitter = random.uniform(0, 5)
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN}_{entry.data.get('room_name', 'unknown')}",
            update_interval=timedelta(seconds=30 + jitter),
        )

        # Reconcile-on-Return (v5.8.0, D2): per-room actuator reconciler that
        # re-asserts a light/fan's LIVE-computed desired state when it
        # transitions unavailable -> available. Owns its OWN unsub list, armed
        # in async_config_entry_first_refresh (the rebuild hook) so a rebuild
        # can't orphan it (Bug Class #50). Torn down in async_unload_entry.
        # MUST be constructed AFTER super().__init__() — the reconciler reads
        # ``coordinator.hass``, which DataUpdateCoordinator sets in its __init__.
        # (v5.8.0 setup-crash root cause: it was built before super().__init__,
        # so coordinator.hass did not exist yet — AttributeError on HA 2026.2,
        # RecursionError on HA 2026.7. Reproduced in repro_v580/.)
        self._actuator_reconciler = ActuatorReconciler(self)

        # STEP (Sensor Trust / Exclusion Program) — shared room-tier
        # vote-exclusion primitive, formalising the ad-hoc stuck_sensors
        # local. Multi-writer: P22 continuous-on, STUCK-SENSOR-1 D1
        # dutycycle, chatter. See
        # domain_coordinators/sensor_exclusion.py for the API + invariants.
        self._exclusion_set: SensorExclusionSet = SensorExclusionSet(
            room_name=self.entry.data.get("room_name", "unknown"),
        )
        # Camera input stream health S1 (PLANNING_camera_input_stream_health
        # .md): fourth SensorExclusionSet client, `camera_stream_dead`.
        # Resolution cache cleared on entity-registry updates (listener in
        # async_config_entry_first_refresh). RAM only.
        self._camera_stream_health: CameraInputStreamHealth = (
            CameraInputStreamHealth(self.entry.data.get("room_name", "unknown"))
        )
        # S2: inputs dead on the previous tick, and dead inputs whose zone
        # hold was over (flip detection -> substrate recheck).
        self._camera_stream_prev_dead: frozenset[str] = frozenset()
        self._camera_stream_prev_expired: frozenset[str] = frozenset()
        # S2 review B-L1: True while this room's own tick runs the substrate
        # recheck, so the room's substrate-edge handler does not spawn a
        # second refresh of the room in the middle of this one.
        self._camera_stream_rechecking: bool = False
        # STEP D2/D3 — physics-based chatter detector (first NEW client
        # of the shared primitive). Constructor is side-effect free;
        # listener is armed in _update_signal_subscriptions (idempotent,
        # mirrors ActuatorReconciler pattern). Torn down in
        # __init__.py async_unload_entry.
        self._chatter_detector: ChatterDetector = ChatterDetector(self)
        # v5.85 — sibling scoping for the diagnostic surface. Populated
        # per-tick by mirroring self._chatter_detector.chattering_entities().
        self._chattering_entities: set[str] = set()

    # =========================================================================
    # v3.0.0 CONFIG HELPER METHODS
    # =========================================================================
    
    def _get_config(self, key: str, default: Any = None) -> Any:
        """Get config value from options with data fallback.

        This follows the HA pattern:
        1. First check entry.options (changed via options flow)
        2. Then check entry.data (initial config)
        3. Finally use default
        """
        return self.entry.options.get(
            key, self.entry.data.get(key, default)
        )

    def _get_failsafe_duration_seconds(self) -> int:
        """v4.5.15: Return the max occupancy duration before this room's
        failsafe forces vacancy.

        Closet + bathroom: 60 min (lazy auto-off; catches stuck sensor
        / fan-as-motion / forgotten light). All other room types: 4 hr
        (the original RESILIENCE-001 default).

        Pure lookup against ROOM_TYPE_FAILSAFE_DURATIONS in const.py.
        No config option introduced — keep cycle scope minimal; if
        per-room override is wanted later, add via options flow.
        """
        from .const import (
            ROOM_TYPE_FAILSAFE_DURATIONS,
            DEFAULT_FAILSAFE_DURATION_SECONDS,
        )
        return ROOM_TYPE_FAILSAFE_DURATIONS.get(
            self._room_type, DEFAULT_FAILSAFE_DURATION_SECONDS,
        )

    def _get_ble_hold_cap_seconds(self) -> int:
        """Return the max seconds a BLE-only hold can sustain occupancy
        before the BLE chain-extend is refused (ble-bleed-extend-
        corroboration cycle). Room-type-keyed lookup that mirrors
        :meth:`_get_failsafe_duration_seconds`.
        """
        from .const import (
            BLE_HOLD_CAP_DURATIONS,
            DEFAULT_BLE_HOLD_CAP_SECONDS,
        )
        return BLE_HOLD_CAP_DURATIONS.get(
            self._room_type, DEFAULT_BLE_HOLD_CAP_SECONDS,
        )

    def _ble_hold_cap_exceeded(self, now: datetime) -> tuple[bool, float, int]:
        """Return (exceeded, duration_s, cap_s) for the BLE-only hold cap.

        Shared by the BLE present branch (which logs + fires the cap NM)
        and the absence-grace branch (which only refuses). Fail-open when
        the cap is disabled for the room or `_ble_only_hold_since` is None.
        """
        from .const import (  # noqa: PLC0415
            CONF_BLE_HOLD_CAP_ENABLED,
            ROOM_TYPE_BLE_HOLD_CAP_DEFAULT,
        )
        cap_default = ROOM_TYPE_BLE_HOLD_CAP_DEFAULT.get(self._room_type, False)
        cap_enabled = self._get_config(CONF_BLE_HOLD_CAP_ENABLED, cap_default)
        if not cap_enabled or self._ble_only_hold_since is None:
            return False, 0.0, 0
        cap_seconds = self._get_ble_hold_cap_seconds()
        duration = (now - self._ble_only_hold_since).total_seconds()
        return duration > cap_seconds, duration, cap_seconds

    def _ble_absence_grace_applies(self, now: datetime) -> bool:
        """BLE-LOCATION-QUALITY-1 D1: may an empty BLE read keep the room?

        Called only from the BLE block when no body signal fired, the
        failsafe has not latched, and `get_persons_in_room` is empty.
        True iff ALL hold (plan rev 2 §1.3 predicates 3-7):
          * BLE_CHAIN_HOLD_ENABLED and BLE_ABSENCE_GRACE_S > 0;
          * chain unbroken (`_last_occupied_state`, prev tick) - so the
            grace can never create occupancy;
          * the chain is held by BLE alone (`_ble_only_hold_since` set);
          * the BLE hold cap is not exceeded (no NM from here);
          * one grace per episode: an open grace younger than the window,
            or no grace spent yet (opens one now).
        Never touches `_ble_only_hold_since`, `_became_occupied_time` or
        `_last_motion_time`.
        """
        if not BLE_CHAIN_HOLD_ENABLED or BLE_ABSENCE_GRACE_S <= 0:
            return False
        if not self._last_occupied_state:
            return False
        if self._ble_only_hold_since is None:
            return False
        exceeded, _dur, _cap = self._ble_hold_cap_exceeded(now)
        if exceeded:
            return False
        if self._ble_absent_since is not None:
            return (
                now - self._ble_absent_since
            ).total_seconds() < BLE_ABSENCE_GRACE_S
        if self._ble_grace_used:
            return False
        self._ble_absent_since = now
        self._ble_grace_used = True
        return True

    # =========================================================================
    # v3.10.0 TRIGGER DETECTION & AUTOMATION CHAINING
    # =========================================================================

    def _detect_lux_trigger(self, current_lux: float | None) -> str | None:
        """Detect lux threshold crossing with 3-zone hysteresis.

        Zones: dark (<50), mid (50-200), bright (>200).
        Returns trigger name on zone transition, None otherwise.
        """
        if current_lux is None:
            return None

        if current_lux < LUX_DARK_THRESHOLD:
            new_zone = "dark"
        elif current_lux > LUX_BRIGHT_THRESHOLD:
            new_zone = "bright"
        else:
            new_zone = "mid"

        if new_zone == self._last_lux_zone:
            return None

        old_zone = self._last_lux_zone
        self._last_lux_zone = new_zone

        if old_zone is None:
            return None  # First reading, no transition

        if new_zone == "dark":
            return TRIGGER_LUX_DARK
        elif new_zone == "bright":
            return TRIGGER_LUX_BRIGHT
        return None

    async def _fire_chained_automations(self, triggers: list[str]) -> None:
        """LEGACY executor (kill switch ``ROOM_RULES_UNIFIED_EXECUTOR`` False).

        Fires each legacy ``CONF_AUTOMATION_CHAINS`` binding, now THROUGH
        ``_execute_rule_action`` (INV-R1: no rule-derived call outside the
        gate) with ``skip_condition`` False. The unified path is
        ``_run_room_rules``.
        """
        from .rule_compiler import automation_action, stored_chains  # noqa: PLC0415

        chains = stored_chains(self.entry)
        if not chains:
            return
        room_name = self.entry.data.get("room_name", "unknown")
        for trigger in triggers:
            automation_id = chains.get(trigger)
            if not automation_id:
                continue
            state = self.hass.states.get(automation_id)
            if state is None or state.state in ("unavailable", "off"):
                _LOGGER.warning(
                    "[%s] Chained automation '%s' for trigger '%s' is %s — skipping",
                    room_name, automation_id, trigger,
                    "not found" if state is None else state.state,
                )
                continue
            await self._execute_rule_action(
                automation_action(automation_id, False), room_name,
            )

    # =========================================================================
    # AI-ROOM-RULES-TRUST-REPAIR-1: ONE record, ONE executor (D4-D7)
    # =========================================================================

    def _room_rules(self) -> list[dict]:
        """The adapted rule records for this room (read-time adapter)."""
        from .rule_compiler import rules_for_entry  # noqa: PLC0415

        try:
            return rules_for_entry(self.entry)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("room rules read failed", exc_info=True)
            return []

    def _has_rule_for(self, trigger: str) -> bool:
        """True when an enabled rule (or legacy chain) listens on ``trigger``."""
        return any(
            r.get("enabled", True) and r.get("trigger_type") == trigger
            for r in self._room_rules()
        )

    def _schedule_room_rules(self, triggers: list[str], name: str, event=None) -> None:
        """Run ``_run_room_rules`` as an entry background task (cancelled on
        unload). ``eager_start=False`` (B-HIGH-2): a dispatcher callback must
        not start the coroutine synchronously."""
        async def _go():
            self._last_trigger_event = ", ".join(triggers)
            self._last_trigger_time_str = dt_util.utcnow().isoformat()
            await self._run_room_rules(triggers, event=event)

        self.entry.async_create_background_task(
            self.hass, _go(), name, eager_start=False,
        )

    def _rule_switch_skip(self, trigger: str) -> str | None:
        """INV-R3: the switch gate per trigger class. ``None`` = may run.

        Triggers in ``ROOM_RULE_SWITCH_EXEMPT_TRIGGERS`` (smoke / leaks /
        security) always run; every other trigger needs Manual Mode off
        (``manual_mode``) and the Room Rules switch on (``switch_off``)."""
        from .const import ROOM_RULE_SWITCH_EXEMPT_TRIGGERS  # noqa: PLC0415

        if trigger in ROOM_RULE_SWITCH_EXEMPT_TRIGGERS:
            return None
        if self._get_room_switch_state("manual_mode") is True:
            return "manual_mode"
        if not self._is_ai_automation_enabled():
            return "switch_off"
        return None

    def _rule_house_state(self) -> str | None:
        hs = self._house_state_value()
        if hs is None:
            return None
        return str(getattr(hs, "value", hs)).lower()

    def _rule_is_dark(self) -> bool:
        auto = getattr(self, "automation", None)
        if auto is None:
            return False
        try:
            from .const import STATE_ILLUMINANCE as _ILL  # noqa: PLC0415
            return bool(auto.is_dark((self.data or {}).get(_ILL)))
        except Exception:  # noqa: BLE001
            return False

    def _rule_person_present(self, person: str) -> bool:
        """A person-scoped rule on a non-person trigger: the person is in
        this room by the PersonCoordinator (slug match, person_ids rule)."""
        from .person_ids import slug_of  # noqa: PLC0415

        want = slug_of(person)
        return any(slug_of(p) == want for p in self._get_identified_persons_in_room())

    async def _run_room_rules(self, triggers: list[str], event: dict | None = None) -> None:
        """THE room-rule executor (replaces the chain + AI-rule executors).

        Decision order per rule: match, switch gate (per trigger class,
        INV-R3), person, conditions, then every action through
        ``_execute_rule_action`` (INV-R1). Automation rules run first (old
        chain order); calls stay non-blocking. Every matched rule yields
        exactly one decision (INV-R6): log line, stats, room-memory row.

        ``event`` is set by the person room-change listener (D5): it carries
        the person and matches person-scoped enter/exit rules only. Without
        it (occupancy edge, lux, signals) person-scoped enter/exit rules are
        not matched: they fire on the person, never on the occupancy edge.

        Honest limit: an automation, script or scene a rule triggers runs its
        own actions outside URA's gates (allowlist, climate block, cover
        block, manual hold).
        """
        from .const import ROOM_RULES_UNIFIED_EXECUTOR  # noqa: PLC0415

        if not ROOM_RULES_UNIFIED_EXECUTOR:
            # Kill switch: the old two paths, behind the old gate.
            if not any(self._rule_switch_skip(t) is None for t in triggers):
                return
            await self._fire_chained_automations(triggers)
            await self._execute_ai_rules(triggers)
            return

        from .person_ids import slug_of  # noqa: PLC0415
        from .rule_compiler import (  # noqa: PLC0415
            SOURCE_AUTOMATION,
            evaluate_conditions,
        )

        room_name = self.entry.data.get(CONF_ROOM_NAME, "unknown")
        person_event = event if isinstance(event, dict) and event.get("kind") == "person" else None
        matched: list[dict] = []
        for rule in self._room_rules():
            if not rule.get("enabled", True) or rule.get("needs_parse"):
                continue
            trig = rule.get("trigger_type")
            if trig not in triggers:
                continue
            person = rule.get("person") or ""
            person_trigger = bool(person) and trig in (TRIGGER_ENTER, TRIGGER_EXIT)
            if person_event is not None:
                if not person_trigger:
                    continue
                if slug_of(person_event.get("person_id")) != slug_of(person):
                    continue
            elif person_trigger:
                continue
            matched.append(rule)
        if not matched:
            return
        # Reset-per-evaluation conflict semantics (MEDIUM-1): the conflict
        # binary sensor clears on the next clean evaluation.
        self._conflict_detected = False
        self._last_conflicts = []
        matched.sort(key=lambda r: 0 if r.get("source") == SOURCE_AUTOMATION else 1)
        for rule in matched:
            started = time.monotonic()
            trig = rule.get("trigger_type", "")
            person = rule.get("person") or ""
            decision: dict = {
                "room": room_name,
                "rule_id": rule.get("rule_id"),
                "source": rule.get("source"),
                "trigger": trig,
                "person": (person_event or {}).get("person_id") or person or "",
                "outcome": "fired",
                "guard": "",
                "conditions": {},
                "actions": [],
            }
            skip = self._rule_switch_skip(trig)
            if skip is None and person and person_event is None:
                if not self._rule_person_present(person):
                    skip = "person_absent"
            if skip is None and rule.get("conditions"):
                ok, values, _failed = evaluate_conditions(
                    rule["conditions"],
                    dark_fn=self._rule_is_dark,
                    now_local=dt_util.now(),
                    house_state=self._rule_house_state(),
                )
                decision["conditions"] = values
                if not ok:
                    skip = "condition_false"
            if skip is None and rule.get("source") == SOURCE_AUTOMATION:
                auto_id = rule.get("automation_entity") or ""
                if not auto_id:
                    for a in rule.get("actions") or []:
                        tgt = (a.get("target") or {}).get("entity_id")
                        if isinstance(tgt, str):
                            auto_id = tgt
                st = self.hass.states.get(auto_id) if auto_id else None
                if st is None or st.state in ("off", "unavailable"):
                    skip = "automation_off"
            if skip is None:
                self._detect_ai_rule_conflicts(rule, trig)
                ctx = self._new_rule_context()
                issued: list[dict] = []
                blocked: list[str] = []
                for action in rule.get("actions") or []:
                    if isinstance(action, dict):
                        action = {**action, "rule_id": rule.get("rule_id")}
                    res = await self._execute_rule_action(action, room_name, context=ctx)
                    if res == "issued":
                        issued.append(action)
                    else:
                        blocked.append(str(res or "invalid"))
                decision["actions"] = [
                    f"{a.get('domain')}.{a.get('service')}" for a in issued
                ]
                if not issued:
                    skip = "gate_blocked"
                    decision["guard"] = blocked[0] if blocked else "invalid"
                else:
                    decision["guard"] = ",".join(blocked)
                    self._start_rule_reversal_watch(rule, issued, ctx)
            if skip is not None:
                decision["outcome"] = (
                    f"gate_blocked:{decision['guard']}" if skip == "gate_blocked" else skip
                )
            decision["ms"] = round((time.monotonic() - started) * 1000.0, 1)
            self._record_rule_decision(decision)

    # ------------------------------------------------------------------
    # D6 / D7: decision record, stats, room memory
    # ------------------------------------------------------------------

    def _rule_stats_for(self, rule_id: str) -> dict:
        stats = self.__dict__.setdefault("_rule_stats", {})
        return stats.setdefault(rule_id, {
            "evaluations": 0, "fires": 0, "skips_by_reason": {},
            "last_fire": None, "last_skip_reason": None, "reversals": 0,
        })

    def _record_rule_decision(self, decision: dict) -> None:
        """INV-R6: exactly one log line, one stats update and one room-memory
        row per matched rule evaluation."""
        from collections import deque  # noqa: PLC0415

        now_iso = dt_util.utcnow().isoformat()
        decision["ts"] = now_iso
        rule_id = str(decision.get("rule_id") or "")
        st = self._rule_stats_for(rule_id)
        st["evaluations"] += 1
        outcome = str(decision.get("outcome") or "")
        if outcome == "fired":
            st["fires"] += 1
            st["last_fire"] = now_iso
        else:
            key = outcome
            st["skips_by_reason"][key] = st["skips_by_reason"].get(key, 0) + 1
            st["last_skip_reason"] = key
        recent = self.__dict__.get("_rule_recent")
        if recent is None:
            recent = deque(maxlen=500)
            self._rule_recent = recent
        recent.append((time.time(), rule_id, outcome))
        cond = " ".join(f"{k}={v}" for k, v in (decision.get("conditions") or {}).items())
        _LOGGER.info(
            "Room rule decision room=%s rule_id=%s source=%s trigger=%s person=%s "
            "outcome=%s guard=%s conditions=[%s] actions=%s ms=%s",
            decision.get("room"), rule_id, decision.get("source"),
            decision.get("trigger"), decision.get("person") or "-",
            outcome, decision.get("guard") or "-", cond,
            ",".join(decision.get("actions") or []) or "-", decision.get("ms"),
        )
        self._write_rule_episode(
            "room_rule_decision", dict(decision),
            source_ref=f"rule:{rule_id}:{now_iso}",
        )
        try:
            self.async_update_listeners()
        except Exception:  # noqa: BLE001
            pass

    def _rule_room_node(self) -> str:
        """``room:<slug>`` memory node: the SAME transform music following
        uses for its room nodes (``music_following._slug``), so one room has
        one node. URA's own room name, not an entity-id guess."""
        room = str(self.entry.data.get(CONF_ROOM_NAME, "") or "")
        return "room:" + room.lower().replace(" ", "_")

    def _write_rule_episode(self, episode_type: str, attrs: dict, *, source_ref: str) -> None:
        """One ``memory_episodes`` row (D7), tracked on the entry so it is
        cancelled on unload. ``window_dedup=False`` + ``dedup_source_ref``:
        two fires in ten seconds both land. ``dedup_source_ref=False``: the
        ref carries a microsecond stamp so the check could never match, and it
        costs an unindexed ``source_ref`` scan on the serialized writer."""
        from .const import ROOM_RULE_EPISODE_LOG_PERSIST  # noqa: PLC0415

        if not ROOM_RULE_EPISODE_LOG_PERSIST:
            return
        database = (self.hass.data.get(DOMAIN, {}) or {}).get("database")
        if database is None or not hasattr(database, "log_memory_episode"):
            return
        node = self._rule_room_node()

        async def _write() -> None:
            try:
                await database.log_memory_episode(
                    node_id=node, episode_type=episode_type, attrs=attrs,
                    source_ref=source_ref, window_dedup=False, dedup_source_ref=False,
                )
            except Exception:  # noqa: BLE001 - observational only
                _LOGGER.debug("room rule memory row failed", exc_info=True)

        try:
            self.entry.async_create_background_task(
                self.hass, _write(), "ura_room_rule_episode", eager_start=False,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("room rule episode schedule failed", exc_info=True)

    # ------------------------------------------------------------------
    # D6.3: accuracy from implicit reversal
    # ------------------------------------------------------------------

    def _new_rule_context(self):
        """A fresh HA Context for one rule fire's non-light actions (light /
        switch / scene writes keep the URA mark). Its id lets the reversal
        watch ignore the rule's own state changes."""
        try:
            from homeassistant.core import Context  # noqa: PLC0415
            return Context()
        except Exception:  # noqa: BLE001
            return None

    def _start_rule_reversal_watch(self, rule: dict, issued: list[dict], ctx) -> None:
        """For ``RULE_REVERSAL_WINDOW_S`` after a fire: a person's opposite
        change of a room light (booked by
        ``ActuatorReconciler._note_manual_light_change`` ->
        ``note_rule_reversal_candidate``) or any non-URA state change of
        another target is one reversal."""
        from .const import (  # noqa: PLC0415
            RULE_REVERSAL_IGNORED_STATES,
            RULE_REVERSAL_TARGET_STATE,
            RULE_REVERSAL_WINDOW_S,
        )

        if RULE_REVERSAL_WINDOW_S <= 0:
            return
        # Unload already cancelled the watches: a run still in its action
        # loop must not leave a listener on the dead coordinator.
        if self.__dict__.get("_rule_watches_closed"):
            return
        room_lights = set(self._get_config(CONF_LIGHTS, []) or []) | set(
            self._get_config(CONF_NIGHT_LIGHTS, []) or []
        )
        deadline = time.monotonic() + RULE_REVERSAL_WINDOW_S
        watch = self.__dict__.setdefault("_rule_light_watch", {})
        others: list[str] = []
        targets: dict[str, str] = {}
        for a in issued:
            domain, service = a.get("domain"), a.get("service")
            if domain in ("automation", "scene", "button"):
                continue
            tgt = (a.get("target") or {}).get("entity_id")
            ids = [tgt] if isinstance(tgt, str) else list(tgt or [])
            for eid in ids:
                if domain in ("light", "switch") and eid in room_lights and service in ("turn_on", "turn_off"):
                    # One entry per (light, rule). A later rule with the
                    # opposite direction supersedes earlier owners (their
                    # command is no longer in effect); a same-direction one
                    # shares the light, so a person's undo credits both.
                    direction = "on" if service == "turn_on" else "off"
                    owners = {
                        rid: it for rid, it in (watch.get(eid) or {}).items()
                        if it["direction"] == direction and it["deadline"] >= time.monotonic()
                    }
                    owners[rule.get("rule_id")] = {
                        "rule_id": rule.get("rule_id"),
                        "direction": direction,
                        "deadline": deadline,
                    }
                    watch[eid] = owners
                else:
                    others.append(eid)
                    tgt_state = RULE_REVERSAL_TARGET_STATE.get((domain, service))
                    if tgt_state is not None:
                        targets[eid] = tgt_state
        if not others:
            return
        ctx_id = getattr(ctx, "id", None)
        unsubs: list = []
        rule_id = rule.get("rule_id")

        def _stop() -> None:
            for u in unsubs:
                try:
                    u()
                except Exception:  # noqa: BLE001
                    pass
            unsubs.clear()
            pend = self.__dict__.get("_rule_watch_unsubs") or []
            if _stop in pend:
                pend.remove(_stop)

        @callback
        def _on_change(evt) -> None:
            data = getattr(evt, "data", {}) or {}
            old, new = data.get("old_state"), data.get("new_state")
            if old is None or new is None or old.state == new.state:
                return
            from .ura_context import is_ura_context  # noqa: PLC0415

            # B1: HA drops a call's context 5 s after it was set, so a slow
            # device's last write (cover closing -> closed) arrives with a
            # fresh context. Judge by state, not context: a transitional
            # state or an arrival at the commanded state is never a reversal.
            if new.state in RULE_REVERSAL_IGNORED_STATES:
                return
            commanded = targets.get(data.get("entity_id"))
            if commanded is not None and new.state == commanded:
                return
            c = getattr(new, "context", None)
            if is_ura_context(c) or (ctx_id is not None and getattr(c, "id", None) == ctx_id):
                return
            _stop()
            self._record_rule_reversal(rule_id, data.get("entity_id"), new.state)

        @callback
        def _expire(_now) -> None:
            _stop()

        try:
            unsubs.append(async_track_state_change_event(self.hass, others, _on_change))
            unsubs.append(async_call_later(self.hass, RULE_REVERSAL_WINDOW_S, _expire))
        except Exception:  # noqa: BLE001
            _stop()
            return
        self.__dict__.setdefault("_rule_watch_unsubs", []).append(_stop)

    def note_rule_reversal_candidate(self, entity_id: str, new: str) -> None:
        """Called by ``ActuatorReconciler._note_manual_light_change`` for a
        person's on/off change of a room light (never a URA write)."""
        watch = self.__dict__.get("_rule_light_watch") or {}
        owners = watch.get(entity_id)
        if not owners:
            return
        now = time.monotonic()
        live = {rid: it for rid, it in owners.items() if now <= it["deadline"]}
        undone = [it for it in live.values() if new != it["direction"]]
        if not undone:
            if live:
                watch[entity_id] = live
            else:
                watch.pop(entity_id, None)
            return
        watch.pop(entity_id, None)
        for it in undone:
            self._record_rule_reversal(it["rule_id"], entity_id, new)

    def _record_rule_reversal(self, rule_id, entity_id, new_state) -> None:
        rid = str(rule_id or "")
        st = self._rule_stats_for(rid)
        st["reversals"] += 1
        rev = self.__dict__.setdefault("_rule_reversals_recent", [])
        rev.append((time.time(), rid, entity_id))
        del rev[:-200]
        room_name = self.entry.data.get(CONF_ROOM_NAME, "unknown")
        now_iso = dt_util.utcnow().isoformat()
        _LOGGER.info(
            "Room rule reversal room=%s rule_id=%s entity=%s new_state=%s",
            room_name, rid, entity_id, new_state,
        )
        self._write_rule_episode(
            "room_rule_reversal",
            {"room": room_name, "rule_id": rid, "entity_id": entity_id,
             "new_state": new_state},
            source_ref=f"rulerev:{rid}:{now_iso}",
        )
        try:
            self.async_update_listeners()
        except Exception:  # noqa: BLE001
            pass

    def _cancel_rule_reversal_watches(self) -> None:
        """Unload: drop every open reversal watch (Bug Class #38) and
        refuse new ones (B3: a run still in flight after this point)."""
        self.__dict__["_rule_watches_closed"] = True
        for stop in list(self.__dict__.get("_rule_watch_unsubs") or []):
            try:
                stop()
            except Exception:  # noqa: BLE001
                pass
        self.__dict__.get("_rule_light_watch", {}).clear()

    # ------------------------------------------------------------------
    # D5: person-scoped enter / exit fire on the person's room change
    # ------------------------------------------------------------------

    @callback
    def _on_person_location_change(self, event) -> None:
        """``ura_person_location_change`` (PersonCoordinator, URA-owned room
        display names) -> this room's person-scoped enter / exit rules.
        ``current_location`` / ``previous_location`` are compared casefolded
        against this entry's own ``CONF_ROOM_NAME``: URA data on both sides,
        no entity-id or name guessing. The person comes from the event."""
        data = getattr(event, "data", {}) or {}
        room = str(self.entry.data.get(CONF_ROOM_NAME, "") or "").strip().casefold()
        if not room:
            return
        cur = str(data.get("current_location") or "").strip().casefold()
        prev = str(data.get("previous_location") or "").strip().casefold()
        trigger = None
        if cur == room and prev != room:
            trigger = TRIGGER_ENTER
        elif prev == room and cur != room:
            trigger = TRIGGER_EXIT
        if trigger is None:
            return
        # Same room-tier gate as the occupancy-edge trigger path.
        if not self._is_automation_enabled():
            return
        person_id = data.get("person_id")
        from .person_ids import slug_of  # noqa: PLC0415

        want = slug_of(person_id)
        if not any(
            r.get("enabled", True) and not r.get("needs_parse")
            and r.get("trigger_type") == trigger
            and r.get("person") and slug_of(r.get("person")) == want
            for r in self._room_rules()
        ):
            return
        self._schedule_room_rules(
            [trigger], f"ura_room_rule_person_{self.entry.entry_id[:8]}",
            event={"kind": "person", "person_id": person_id, "trigger": trigger},
        )

    # =========================================================================
    # v3.12.0 M2: COORDINATOR SIGNAL TRIGGER HANDLERS
    # =========================================================================

    # =========================================================================
    # GATING MODEL FOR SIGNAL HANDLERS (documented v4.5.8)
    # =========================================================================
    # The 4 coordinator-signal handlers below have an intentional asymmetry
    # vs. the per-room occupancy/lux trigger path in _async_update_data:
    #
    #   - Occupancy/lux triggers (per-room, frequent):
    #         gated by BOTH _is_automation_enabled() AND _is_ai_automation_enabled()
    #
    #   - House-state, energy-constraint signal handlers (system-level, rare):
    #         gated by _is_ai_automation_enabled() ONLY — NOT by the master
    #         automation switch. Pausing per-room automation does not silence
    #         system-level reactions to house state or energy events.
    #
    #   - Safety, security signal handlers (critical):
    #         NOT gated by either toggle (Review fix F11). A smoke detector
    #         firing or a security event must still execute its chained
    #         automations and AI rules even if the user has paused all
    #         automation. Killing safety with the regular toggle would be
    #         a real bug.
    #
    # This is design intent, not an oversight. Since
    # AI-ROOM-RULES-TRUST-REPAIR-1 the Room Rules switch + Manual Mode gate
    # lives in ONE place, `_rule_switch_skip` inside `_run_room_rules`
    # (ROOM_RULE_SWITCH_EXEMPT_TRIGGERS = safety, security), and every
    # skipped rule records a `switch_off` / `manual_mode` decision.
    # Behavioural coverage: quality/tests/test_room_rules_executor.py
    # (the old source-grep matrix in test_v458_signal_handler_gating.py is
    # converted).
    #
    # =========================================================================

    @callback
    def _on_house_state_changed(self, payload) -> None:
        """Handle house state change signal → fire house_state_* trigger.

        Slice D (v5.103.29) — D4 Away leave-on sweep. When the house
        transitions INTO ``away`` (and only on the transition, no repeat
        while already away), dispatch the room-tier leave-on sweep via
        ``RoomAutomation.handle_away_leave_on_sweep``. The sweep's own
        gates (boot-settle, per-room ``CONF_AWAY_TURN_OFF_LEAVE_ON``,
        non-empty leave-on list) decide whether it does anything.
        Manual holds do NOT block the sweep for leave-on lights (plan
        REV 2.2 precedence); writes are URA-stamped so they cannot open
        a new hold themselves.

        Gating: AI automation toggle ONLY.

        The master `automation` switch does NOT gate this handler — house
        state transitions are system-level events (away ↔ home ↔ sleep ↔
        guest, etc.) and any chained automation or AI rule keyed on
        `house_state_*` should fire regardless of whether per-room
        automation is paused. If the user wants to silence everything
        including house-state reactions, they disable the AI automation
        toggle separately.
        """
        if isinstance(payload, dict):
            new_state = payload.get("new_state", "")
        elif hasattr(payload, "new_state"):
            new_state = payload.new_state
        else:
            new_state = str(payload)

        if not new_state:
            return

        # Slice D (v5.103.29): edge-only Away sweep. Track last observed
        # state per-coordinator so a Home→Away edge dispatches ONCE and
        # a repeat Away signal (no state change) is a no-op — this is the
        # no-flap contract for the Away leave-on action.
        prior_state = getattr(self, "_last_house_state_for_away", "")
        self._last_house_state_for_away = new_state
        if str(new_state).lower() == "away" and str(prior_state).lower() != "away":
            auto = getattr(self, "automation", None)
            if auto is not None and hasattr(auto, "handle_away_leave_on_sweep"):
                try:
                    self.entry.async_create_background_task(
                        self.hass,
                        auto.handle_away_leave_on_sweep(),
                        f"ura_away_leave_on_sweep_{self.entry.entry_id[:8]}",
                        eager_start=False,
                    )
                except Exception:  # noqa: BLE001
                    _LOGGER.debug(
                        "away leave-on sweep dispatch failed",
                        exc_info=True,
                    )

        trigger_key = f"{TRIGGER_HOUSE_STATE_PREFIX}{new_state}"
        # AI-ROOM-RULES-TRUST-REPAIR-1 D4: the switch gate lives in
        # _run_room_rules per trigger class (INV-R3); a switched-off room
        # still records a `switch_off` decision for each matched rule.
        if self._has_rule_for(trigger_key):
            room_name = self.entry.data.get("room_name", "unknown")
            _LOGGER.info("[%s] House state → %s, running room rules", room_name, new_state)
            self._schedule_room_rules(
                [trigger_key], f"ura_fire_house_state_{self.entry.entry_id[:8]}",
            )

    @callback
    def _on_energy_constraint(self, payload) -> None:
        """Handle energy constraint signal → fire energy_constraint trigger.

        Gating: AI automation toggle ONLY (same as _on_house_state_changed).

        Energy constraint signals fire when the energy coordinator changes
        load/shed/coast modes. These are reactive system-level signals and
        any chained automation or AI rule should fire whether or not the
        master `automation` switch is on. See the "GATING MODEL FOR SIGNAL
        HANDLERS" comment block above for the full matrix.
        """
        if self._has_rule_for(TRIGGER_ENERGY_CONSTRAINT):
            room_name = self.entry.data.get("room_name", "unknown")
            mode = payload.mode if hasattr(payload, "mode") else str(payload)
            _LOGGER.info("[%s] Energy constraint '%s', running room rules", room_name, mode)
            self._schedule_room_rules([TRIGGER_ENERGY_CONSTRAINT], "ura_fire_energy_constraint")

    @callback
    def _on_safety_hazard(self, payload) -> None:
        """Handle safety hazard signal → fire safety_hazard trigger.

        Gating: NEITHER toggle (Review fix F11 — DELIBERATE).

        A safety hazard signal (smoke / CO / leak / hard-fail sensor)
        must execute its chained automations and AI rules even if BOTH
        the master automation switch AND the AI automation toggle are
        off. Killing safety with a regular toggle would be a real bug —
        a user who paused automation for the night still expects the
        smoke detector's notify-and-light-the-path automation to run.
        See the "GATING MODEL FOR SIGNAL HANDLERS" comment block above.
        """
        # Review fix F11: safety rules run whatever the toggles
        # (ROOM_RULE_SWITCH_EXEMPT_TRIGGERS, enforced in _run_room_rules).
        if self._has_rule_for(TRIGGER_SAFETY_HAZARD):
            room_name = self.entry.data.get("room_name", "unknown")
            hazard_type = payload.hazard_type if hasattr(payload, "hazard_type") else str(payload)
            _LOGGER.info("[%s] Safety hazard '%s', running room rules", room_name, hazard_type)
            self._schedule_room_rules([TRIGGER_SAFETY_HAZARD], "ura_fire_safety_hazard")

    @callback
    def _on_security_event(self, payload) -> None:
        """Handle security event signal → fire security_event trigger.

        Gating: NEITHER toggle (Review fix F11 — DELIBERATE, same as
        _on_safety_hazard).

        Security events (intrusion, glass break, door forced) must run
        their chained automations regardless of automation toggles —
        the user explicitly does not want a "pause automation" button
        to also disarm the security response. See the "GATING MODEL
        FOR SIGNAL HANDLERS" comment block above.
        """
        # Review fix F11: security rules run whatever the toggles
        # (ROOM_RULE_SWITCH_EXEMPT_TRIGGERS, enforced in _run_room_rules).
        if self._has_rule_for(TRIGGER_SECURITY_EVENT):
            room_name = self.entry.data.get("room_name", "unknown")
            event_type = payload.event_type if hasattr(payload, "event_type") else str(payload)
            _LOGGER.info("[%s] Security event '%s', running room rules", room_name, event_type)
            self._schedule_room_rules([TRIGGER_SECURITY_EVENT], "ura_fire_security_event")

    # =========================================================================
    # v3.12.0 M3: AI NL RULE EXECUTION & CONFLICT DETECTION
    # =========================================================================

    async def _execute_ai_rules(self, triggers: list[str]) -> None:
        """LEGACY executor (kill switch ``ROOM_RULES_UNIFIED_EXECUTOR``
        False only). The unified path is ``_run_room_rules``."""
        rules = self._get_config(CONF_AI_RULES, [])
        if not rules:
            return

        room_name = self.entry.data.get(CONF_ROOM_NAME, "unknown")
        identified_persons = self._get_identified_persons_in_room()

        # Only reset conflict state if at least one rule matches the trigger
        matching = [r for r in rules if r.get("enabled", True) and r.get("trigger_type") in triggers]
        if not matching:
            return
        self._conflict_detected = False
        self._last_conflicts = []

        for rule in matching:

            # Person filter (case-insensitive)
            person_filter = rule.get("person", "").strip()
            if person_filter:
                match = any(
                    person_filter.lower() == p.lower()
                    for p in identified_persons
                )
                if not match:
                    continue

            # Conflict detection (before execution)
            self._detect_ai_rule_conflicts(rule, rule.get("trigger_type", ""))

            _LOGGER.info(
                "[%s] Executing AI rule '%s' (trigger=%s, person='%s'): %s",
                room_name, rule.get("rule_id"), rule.get("trigger_type"),
                person_filter or "any", rule.get("description", ""),
            )

            for action in rule.get("actions", []):
                await self._execute_rule_action(action, room_name)

    # v3.12.0: Domain allowlist for AI rule service calls.
    # Only safe, device-control domains are permitted. Dangerous domains
    # (homeassistant, shell_command, recorder, script, etc.) are blocked
    # to prevent AI hallucination or prompt injection exploits.
    # One definition (const.AI_RULE_ALLOWED_DOMAINS), shared with the
    # compiler (which also drops climate).
    _AI_RULE_ALLOWED_DOMAINS: frozenset = AI_RULE_ALLOWED_DOMAINS

    async def _execute_rule_action(
        self, action: dict, room_name: str, context=None,
    ) -> str:
        """THE gate for every rule-derived service call (INV-R1).

        Applies, in order: the domain allowlist, the climate block, the
        security-owned cover block and the light manual-hold oracle (light /
        switch turn_on / turn_off). Returns ``"issued"`` when the call was
        made, else the guard that stopped it (``invalid``, ``allowlist``,
        ``climate``, ``security_cover``, ``manual_hold``, ``call_failed``).
        ``context`` (optional) is used for non-light domains so the reversal
        watch can tell the rule's own state change from a person's; light /
        switch / scene writes always carry the URA mark."""
        if not isinstance(action, dict):
            return "invalid"
        domain = action.get("domain")
        service = action.get("service")
        target = action.get("target", {})
        if not isinstance(target, dict):
            target = {}
        raw_data = action.get("data", {})
        data = dict(raw_data) if isinstance(raw_data, dict) else {}

        if not domain or not service:
            return "invalid"

        # Security: Only allow safe device-control domains
        if domain not in self._AI_RULE_ALLOWED_DOMAINS:
            _LOGGER.warning(
                "[%s] AI rule blocked: domain '%s' not in allowlist (service=%s.%s)",
                room_name, domain, domain, service,
            )
            return "allowlist"

        # ARREST-COMFORT-1 D-HIGH-2 fix-up (2026-08-10, DECIDED cheap-block):
        # Refuse `climate.{set_temperature,set_preset_mode,set_hvac_mode}`
        # from AI-rules regardless of allowlist — these bypass the HVAC
        # emit_* chokepoints (freeze floor, comfort-delay grace, arrester
        # suppression, coast-precedence, DPM throttle). Live probe confirms
        # zero climate rules configured today; the block is defensive.
        #
        # HONESTY NOTE (D2-LOW-1, 2026-08-10): this block covers DIRECT
        # climate service calls only. Chained routes remain open —
        # `automation.trigger`, `scene.turn_on`, `script.turn_on`, and any
        # `homeassistant.turn_on` invocation targeting a climate entity via
        # a scene/automation can still reach the thermostat WITHOUT
        # traversing the HVAC chokepoints. Closing those requires the
        # parked upgrade (route through emit_set_temperature /
        # emit_set_preset_mode with a zone lookup from entity_id). Until
        # that ships, an AI rule that wants to bypass this block
        # deliberately can do so through a chained action; the block only
        # stops the accidental direct call.
        # HVAC-W1-A D5-b (2026-09-26): expanded from 3 verbs to ALL
        # `climate.*` services. INV-A requires every URA-originated
        # climate write to pass through the emit_set_* funnels;
        # AI-rules must not be able to reach the climate domain
        # directly, regardless of which service they name.
        if domain == "climate":
            rule_id = action.get("rule_id") or "<unknown>"
            _LOGGER.warning(
                "[%s] AI rule %s blocked: direct climate.%s bypasses HVAC "
                "chokepoints (freeze floor / arrester / comfort-delay). "
                "Chained routes (automation.trigger / scene.turn_on / "
                "script.turn_on) remain OPEN until the parked "
                "route-through-chokepoints upgrade lands. To unblock the "
                "direct path, migrate the AI-rule dispatcher to call "
                "emit_set_temperature / emit_set_preset_mode with a zone "
                "lookup.",
                room_name, rule_id, service,
            )
            return "climate"

        entity_id = target.get("entity_id")
        # ROOM-COVERS-NO-GARAGE-DOOR-GUARD-1 (review LOW): AI rules must not
        # move a garage door / gate either — Security owns those covers.
        # GARAGE-ARRIVE-DEPART-AUTO-1 D1 (INV-G1): configured-first check, and
        # extended to button / switch / cover entities on the SAME registry
        # device as an SC-owned garage cover (a relay or button on the opener
        # raises the door as surely as cover.open_cover).
        if domain in ("cover", "button", "switch") and entity_id:
            from .cover_ownership import (  # noqa: PLC0415
                configured_security_garages,
                is_on_security_garage_device,
            )

            _ids = [entity_id] if isinstance(entity_id, str) else list(entity_id)
            _cfg_garages = configured_security_garages(self.hass)
            if any(
                is_on_security_garage_device(self.hass, e, _cfg_garages)
                for e in _ids
            ):
                _LOGGER.warning(
                    "[%s] AI rule %s blocked: %s.%s targets a garage door "
                    "or gate (or its opener device), which only Security "
                    "controls",
                    room_name, action.get("rule_id") or "<unknown>", domain,
                    service,
                )
                return "security_cover"
        if entity_id:
            data["entity_id"] = entity_id

        # Slice D (v5.103.29): AI-rule light writes must RESPECT the manual
        # hold (stamped writes still never open holds — that invariant is
        # preserved by ura_ctx_kwargs below). Filter target entity_ids
        # through the LightPolicyOracle for light/switch turn_on/turn_off
        # calls; a fully-suppressed target is a no-op. Non-light domains
        # are byte-identical.
        if (
            domain in ("light", "switch")
            and service in ("turn_on", "turn_off")
            and data.get("entity_id")
        ):
            try:
                from .domain_coordinators.light_policy_oracle import (  # noqa: PLC0415
                    get_light_oracle,
                )
                oracle = get_light_oracle(self.hass, DOMAIN)
                if oracle is not None:
                    from homeassistant.util import dt as _dt_util  # noqa: PLC0415
                    room_key = self.entry.entry_id
                    direction = "on" if service == "turn_on" else "off"
                    now = _dt_util.now()
                    raw_targets = data["entity_id"]
                    if isinstance(raw_targets, str):
                        targets = [raw_targets]
                    else:
                        targets = list(raw_targets)
                    allowed = oracle.allowed(
                        room_key, targets, direction, now,
                    )
                    if not allowed:
                        _LOGGER.info(
                            "[%s] AI rule %s.%s suppressed by manual hold "
                            "on %s", room_name, domain, service, targets,
                        )
                        return "manual_hold"
                    if allowed != targets:
                        _LOGGER.debug(
                            "[%s] AI rule %s.%s: %d/%d entities passed "
                            "manual-hold gate", room_name, domain, service,
                            len(allowed), len(targets),
                        )
                    data["entity_id"] = allowed
            except Exception:  # noqa: BLE001 — fail-open (today's behaviour)
                _LOGGER.debug("AI-rule hold gate failed", exc_info=True)

        try:
            # Room lighting Slice C (v5.103.28): an AI-rule light write is a
            # URA write — mark it so the D2 manual-change listener ignores it.
            try:
                from .ura_context import ura_ctx_kwargs  # noqa: PLC0415
                _ctx_kw = ura_ctx_kwargs(domain)
            except Exception:  # noqa: BLE001
                _ctx_kw = {}
            if not _ctx_kw and context is not None:
                _ctx_kw = {"context": context}
            await self.hass.services.async_call(
                domain, service, data, blocking=False, **_ctx_kw,
            )
        except Exception as err:
            _LOGGER.error(
                "[%s] AI rule action failed: %s.%s — %s", room_name, domain, service, err,
            )
            return "call_failed"
        return "issued"

    def _get_identified_persons_in_room(self) -> list[str]:
        """Get identified persons from census or BLE fallback."""
        room_name = self.entry.data.get(CONF_ROOM_NAME, "")

        # RA7 (PERSON-AWARENESS-READ-API-1): the dead census hook
        # (``get_room_identified_persons``, which PersonCensus never had) is
        # deleted; room identity is the person coordinator's BLE room, as it
        # always was in practice.
        person_coord = self.hass.data.get(DOMAIN, {}).get("person_coordinator")
        if person_coord is not None:
            return getattr(person_coord, "get_persons_in_room", lambda r: [])(room_name)

        return []

    def _detect_ai_rule_conflicts(self, rule: dict, trigger: str) -> None:
        """Detect entity conflicts between AI rule actions and URA built-in automation.

        Compares entity_ids targeted by the AI rule's parsed actions against
        entities URA's built-in automation acted on for the same trigger.
        """
        # Entities URA built-in automation targeted for this trigger
        ura_entities = set(self._get_builtin_target_entities(trigger))
        if not ura_entities:
            return

        # Entities this AI rule will target
        rule_entities = set()
        for action in rule.get("actions", []):
            target = action.get("target", {})
            entity_id = target.get("entity_id")
            if entity_id:
                if isinstance(entity_id, list):
                    rule_entities.update(entity_id)
                else:
                    rule_entities.add(entity_id)

        # Intersection = conflict
        contested = ura_entities & rule_entities
        if contested:
            conflict = {
                "rule_id": rule.get("rule_id"),
                "rule_description": rule.get("description", ""),
                "trigger": trigger,
                "contested_entities": sorted(contested),
                "timestamp": dt_util.utcnow().isoformat(),
            }
            self._last_conflicts.append(conflict)
            self._conflict_detected = True
            room_name = self.entry.data.get(CONF_ROOM_NAME, "unknown")
            _LOGGER.warning(
                "[%s] AI rule '%s' conflicts with built-in automation on: %s",
                room_name, rule.get("rule_id"), ", ".join(contested),
            )

    def _get_builtin_target_entities(self, trigger: str) -> list[str]:
        """Return entities that URA built-in automation targets for a trigger.

        Enter/lux_dark: configured lights, fans, climate
        Exit/lux_bright: configured lights, fans, auto_devices, auto_switches
        """
        entities: list[str] = []
        if trigger in (TRIGGER_ENTER, TRIGGER_LUX_DARK):
            # NIGHT-LIGHT-ACTION-SELECTOR-1 (REV 3, D5): under the new
            # rule, night lights are a potential entry target in all
            # three regimes (sleep, dark, daytime opt-in). Include them
            # whenever CONF_NIGHT_LIGHTS is non-empty — the AI-rule
            # conflict detector flags an AI rule that proposes a
            # night-light turn-on during entry regardless of which
            # regime is live. Deduped against CONF_LIGHTS.
            _regular = self._get_config(CONF_LIGHTS, []) or []
            _night = self._get_config(CONF_NIGHT_LIGHTS, []) or []
            entities.extend(_regular)
            entities.extend(e for e in _night if e not in _regular)
            entities.extend(self._get_config(CONF_FANS, []))
            if climate := self._get_config(CONF_CLIMATE_ENTITY):
                entities.append(climate)
        elif trigger in (TRIGGER_EXIT, TRIGGER_LUX_BRIGHT):
            # NIGHT-LIGHT-NO-OFF-PATH-1 (D6): widen exit-target set to the
            # union CONF_LIGHTS ∪ CONF_NIGHT_LIGHTS so the AI-rule conflict
            # detector (see _check_ai_rule_conflicts) flags contested
            # night-only entities. No sleep gate here — conflict detection
            # is a SUPERSET surface (runtime sleep gate lives on the
            # emission sites D1/D2/D3/D5).
            _regular = self._get_config(CONF_LIGHTS, []) or []
            _night = self._get_config(CONF_NIGHT_LIGHTS, []) or []
            entities.extend(_regular)
            entities.extend(e for e in _night if e not in _regular)
            entities.extend(self._get_config(CONF_FANS, []))
            entities.extend(self._get_config(CONF_AUTO_DEVICES, []))
            entities.extend(self._get_config(CONF_AUTO_SWITCHES, []))
        return entities

    def _get_integration_entry(self):
        """Get the parent integration entry.

        Room entries store a reference to their integration entry
        via CONF_INTEGRATION_ENTRY_ID.
        """
        integration_id = self.entry.data.get(CONF_INTEGRATION_ENTRY_ID)
        if not integration_id:
            # Fallback: try to find integration entry directly
            for entry in self.hass.config_entries.async_entries(DOMAIN):
                if entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_INTEGRATION:
                    return entry
            return None
        return self.hass.config_entries.async_get_entry(integration_id)
    
    def _get_global_config(self, key: str, default: Any = None) -> Any:
        """Get config value from integration entry.
        
        For integration-level settings like:
        - Outside temp sensor
        - Weather entity
        - Solar production sensor
        - Default electricity rate
        - Default notifications
        """
        integration_entry = self._get_integration_entry()
        if not integration_entry:
            # No integration entry - fall back to room config
            return self._get_config(key, default)
        
        return integration_entry.options.get(
            key, integration_entry.data.get(key, default)
        )
    
    def _get_notification_config(self, key: str, default: Any = None) -> Any:
        """Get notification config with room override support.
        
        If room has override_notifications=True, use room settings.
        Otherwise, use integration defaults.
        """
        if self._get_config(CONF_OVERRIDE_NOTIFICATIONS, False):
            # Room override enabled - use room settings
            return self._get_config(key, default)
        
        # Use integration defaults
        return self._get_global_config(key, default)
    
    async def async_config_entry_first_refresh(self) -> None:
        """Perform first refresh and set up event listeners.
        
        v3.2.2.0 FIX: Moved from async_added_to_hass which never runs on coordinators!
        Coordinators are NOT entities, so async_added_to_hass is never called.
        async_config_entry_first_refresh IS called once during coordinator setup.
        """
        room_name = self.entry.data.get("room_name", "Unknown")
        _LOGGER.debug("async_config_entry_first_refresh called for room: %s", room_name)

        # v3.20.0 D4: Clear stale listeners from any previous reload attempt
        # Prevents listener accumulation on rapid reloads
        for unsub in self._unsub_state_listeners:
            unsub()
        self._unsub_state_listeners.clear()
        for unsub in self._unsub_signal_listeners:
            unsub()
        self._unsub_signal_listeners.clear()
        # B-C1 fix-up: tear down stale substrate-listener subscriptions
        # symmetrically with _unsub_state_listeners / _unsub_signal_listeners.
        for unsub in self._unsub_substrate_listeners:
            unsub()
        self._unsub_substrate_listeners.clear()
        # v4.0.7: Cancel any pending trailing-edge refresh from rate limiter
        if self._trailing_refresh_unsub is not None:
            self._trailing_refresh_unsub()
            self._trailing_refresh_unsub = None

        # STUCK-SENSOR-1 D3: restore per-room stuck-state tally across
        # HA restarts BEFORE the first_refresh tick. Uses HA Store (no
        # net-new SQLite writer per 2026-06-09 write-flood memory).
        # MED-1 guard (in the P22 stuck-set builder above) prevents a
        # restored 3h59m `_sensor_on_since` from firing an instant
        # exclusion — restore is safe by construction.
        try:
            await self._async_load_stuck_state()
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "async_load_stuck_state raised (swallowed) for room %s",
                room_name, exc_info=True,
            )

        # CAMERA-STREAM-RECOVERY-LOW-MISSING-1: re-seed this room's S2 hold
        # page latches (and the shared notified set) from the store BEFORE
        # the first tick, so an outage that spanned the restart gets its LOW.
        await self._async_attach_camera_hold_store()

        # Call parent first_refresh to fetch initial data
        await super().async_config_entry_first_refresh()

        # Camera input stream health S1: resolution cache follows the
        # entity registry.
        try:
            self._subscribe_camera_stream_registry_updates()
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "Room %s: camera stream registry subscribe failed",
                room_name, exc_info=True,
            )

        # NOW set up event listeners (after coordinator is fully initialized)
        # v4.0.7: Two-tier sensor tracking. Only occupancy-affecting sensors
        # trigger immediate refresh. Environmental sensors are read on the
        # 30s poll — their frequent updates were flooding the event loop
        # with ~6500 unnecessary heavy refreshes/hour across 31 rooms.

        # --- Tier 1 (immediate): sensors that affect occupancy detection ---
        motion_sensors = self._get_config(CONF_MOTION_SENSORS, []) or []
        mmwave_sensors = self._get_config(CONF_MMWAVE_SENSORS, []) or []
        occupancy_sensors = self._get_config(CONF_OCCUPANCY_SENSORS, []) or []

        tier1_sensors = list(motion_sensors) + list(mmwave_sensors) + list(occupancy_sensors)

        # Lux is Tier 1: needed for lux_dark/lux_bright automation triggers (v3.10.0)
        if lux := self._get_config(CONF_ILLUMINANCE_SENSOR):
            tier1_sensors.append(lux)

        # --- Tier 2 (poll-only): read by _async_update_data on 30s interval ---
        # Temperature, humidity, and power sensors do NOT need event listeners.
        # They are read via hass.states.get() on every refresh cycle.
        tier2_count = 0
        if self._get_config(CONF_TEMPERATURE_SENSOR):
            tier2_count += 1
        if self._get_config(CONF_HUMIDITY_SENSOR):
            tier2_count += 1
        tier2_count += len(self._get_config(CONF_POWER_SENSORS, []) or [])

        _LOGGER.debug(
            "Room %s: Tier 1 (immediate) sensors: %d %s, Tier 2 (poll-only): %d",
            room_name, len(tier1_sensors), tier1_sensors, tier2_count,
        )

        # Set up event listener for Tier 1 sensors only.
        #
        # Occupancy substrate unification cycle (D3): the room tier's
        # Tier-1 listener is moved from the prior
        # `async_track_state_change_event(tier1_sensors, ...)` over to a
        # subscription on `SIGNAL_SUBSTRATE_KIND_CHANGED` for the
        # configured room. The substrate (owned by PresenceCoordinator)
        # is now the single canonical state-change subscription set for
        # CONF-listed motion/mmwave/occupancy entities across both
        # tiers — so the room tier listens to per-kind edges from the
        # substrate instead of subscribing directly. Substrate sits
        # BENEATH both tiers; this is NOT a deprecation of the room
        # tier, and the room tier's smoothing/timeout/failsafe/camera/
        # BLE-override behavior in `_async_update_data` is UNCHANGED.
        #
        # Lux remains a direct state-change subscription — it is Tier-1
        # for room-tier latency budgeting but is NOT a presence sensor,
        # so it is not part of the substrate's CONF-list-driven
        # discovery surface.
        if tier1_sensors:
            # Pre-build set for O(1) lookup in hot callback path
            occupancy_sensor_set = set(motion_sensors + mmwave_sensors + occupancy_sensors)

            # ---- D3 inline-rate-limited refresh trigger ----
            # The body below preserves the prior `_tier1_state_changed`
            # semantics EXACTLY — 2s rate limiter + trailing-edge
            # refresh + immediate `async_refresh()` on the leading edge
            # (preserves the B-HIGH-1 / Review B, 2026-06-03 decision
            # NOT to route through `async_request_refresh()` because URA
            # does not override the DataUpdateCoordinator default 10s
            # debouncer at `super().__init__` (coordinator.py:285-290),
            # which would stack a 10s quiet period on top of the 2s
            # rate limiter and lift Tier-1 occupant-confirmation latency
            # to ~10s in burst conditions).
            def _trigger_rate_limited_refresh() -> None:
                now_mono = time.monotonic()
                if now_mono - self._last_event_refresh < 2.0:
                    if self._trailing_refresh_unsub is None:
                        remaining = 2.0 - (now_mono - self._last_event_refresh) + 0.05
                        self._trailing_refresh_unsub = async_call_later(
                            self.hass, remaining, self._trailing_refresh_callback,
                        )
                    return
                if self._trailing_refresh_unsub is not None:
                    self._trailing_refresh_unsub()
                    self._trailing_refresh_unsub = None
                self._last_event_refresh = now_mono
                self.entry.async_create_background_task(
                    self.hass, self.async_refresh(),
                    "ura_tier1_refresh",
                )

            # ---- Substrate signal handler (D3 actuation-critical path) ----
            @callback
            def _on_substrate_kind_changed(
                payload_room_name: str,
                payload_kind: str,
                payload_new_state: bool,
            ) -> None:
                """Handle SIGNAL_SUBSTRATE_KIND_CHANGED for this room.

                Substrate dispatches per-kind edges for EVERY configured
                room; filter on `payload_room_name` to react only to our
                own room. The rate limiter + immediate-refresh decision
                inside `_trigger_rate_limited_refresh()` preserves the
                pre-cycle Tier-1 reaction latency at parity.
                """
                if payload_room_name != room_name:
                    return
                if not self._substrate_edge_wants_refresh():
                    return  # S2 B-L1: own tick's stream recheck
                _LOGGER.info(
                    "Room %s: substrate kind=%s edge -> %s",
                    room_name, payload_kind, payload_new_state,
                )
                _trigger_rate_limited_refresh()

            # B-C1 fix-up: append to dedicated substrate-listener list,
            # NOT _unsub_signal_listeners. _update_signal_subscriptions()
            # (called immediately below at first_refresh AND on every
            # options-flow save) clears _unsub_signal_listeners wholesale
            # and only rebuilds the M2 trigger/AI-rule signal set — so
            # routing the substrate sub through it would silently kill
            # the room tier's substrate edges every options save.
            self._unsub_substrate_listeners.append(
                async_dispatcher_connect(
                    self.hass,
                    SIGNAL_SUBSTRATE_KIND_CHANGED,
                    _on_substrate_kind_changed,
                )
            )

            # ---- Lux direct state-change listener (preserved) ----
            # Lux is Tier-1 for latency but lives outside the substrate's
            # CONF presence-sensor lists, so it keeps its own state-change
            # subscription. Reuses the same rate-limited refresh trigger.
            lux_entity = self._get_config(CONF_ILLUMINANCE_SENSOR)
            if lux_entity:
                @callback
                def _on_lux_state_changed(event):
                    """State-change callback for the Tier-1 lux sensor."""
                    new_state = event.data.get("new_state")
                    old_state = event.data.get("old_state")
                    new_val = new_state.state if new_state else "None"
                    old_val = old_state.state if old_state else "None"
                    _LOGGER.debug(
                        "Room %s: lux %s changed %s -> %s",
                        room_name, lux_entity, old_val, new_val,
                    )
                    _trigger_rate_limited_refresh()

                self._unsub_state_listeners.append(
                    async_track_state_change_event(
                        self.hass, [lux_entity], _on_lux_state_changed,
                    )
                )

            # B-H2 fix-up: the count of substrate-routed entities is
            # motion + mmwave + occupancy only. Lux is Tier-1 for
            # latency budgeting but lives outside the substrate's
            # CONF surface — it keeps its own direct state-change
            # listener (registered below). Report lux separately so
            # post-deploy audits comparing the substrate's
            # "subscribed to N Tier-1 entities" log against this line
            # match exactly.
            substrate_routed_count = (
                len(motion_sensors)
                + len(mmwave_sensors)
                + len(occupancy_sensors)
            )
            lux_suffix = (
                " + 1 lux (direct state-change)"
                if self._get_config(CONF_ILLUMINANCE_SENSOR)
                else ""
            )
            _LOGGER.info(
                "Room %s: Event-driven mode — %d substrate-driven Tier-1 "
                "sensors (%d motion / %d mmwave / %d occupancy)%s, "
                "%d Tier 2 sensors (30s poll)",
                room_name, substrate_routed_count,
                len(motion_sensors), len(mmwave_sensors),
                len(occupancy_sensors), lux_suffix, tier2_count,
            )
            # Silence unused-name warnings for the occupancy_sensor_set
            # (kept for diagnostic parity with the pre-substrate body if
            # a future hotfix needs it).
            _ = occupancy_sensor_set
        else:
            _LOGGER.info(
                "Room %s: No motion/occupancy sensors — using 30s polling. "
                "Configure sensors for faster response.",
                room_name,
            )

        # v3.12.0 M2: Subscribe to coordinator signals for trigger/AI-rule
        # detection. NOTE: the reconciler listener re-arm lives at the TOP of
        # _update_signal_subscriptions (B-HIGH-1 / D2.9), so BOTH the
        # first_refresh path AND the in-place options-save rebuild path
        # (_on_entry_update below) re-arm it. Re-arming only here would orphan
        # the listener against the OLD entity set the moment an in-place ROOM
        # rebuild fires (Bug Class #50).
        self._update_signal_subscriptions()

        # v3.12.0: Re-evaluate signal subscriptions when entry options change
        # (e.g., user adds chains/AI rules via config flow after startup).
        # v4.2.24 hotfix: HA 2024+ requires update_listeners to be `async def`
        # so HA can await the result. Previously decorated `@callback` (sync,
        # returns None), which caused HA's _async_save_and_notify to call
        # `async_create_task(None)` -> `TypeError: a coroutine was expected,
        # got None`. Effect: every options-flow save raised an HTTP 500 to
        # the frontend ("Unknown error occurred"), aborted the listener
        # chain (so the reload listener didn't fire), and silently dropped
        # the disk-write schedule. Async wrapper is correct shape; the
        # body is still synchronous.
        async def _on_entry_update(hass, entry) -> None:
            self._update_signal_subscriptions()

        self.entry.async_on_unload(
            self.entry.add_update_listener(_on_entry_update)
        )

    @callback
    def _update_signal_subscriptions(self) -> None:
        """Subscribe to coordinator signals based on current chains/AI rules config.

        Can be called multiple times — clears old subscriptions first.
        """
        # Reconcile-on-Return (v5.8.0, D2.9 / B-HIGH-1): (re-)arm the actuator
        # reconciler's OWN state-change listener at the TOP of this rebuild
        # hook. This hook runs on BOTH the first_refresh path AND the in-place
        # options-save rebuild (_on_entry_update), so a rebuild — including a
        # future in-place ROOM rebuild that does NOT force a full reload —
        # cannot silently orphan the reconciler listener against the OLD entity
        # set (Bug Class #50). The reconciler owns + drains its OWN
        # _unsub_reconciler_listeners list and clears any stale coalesce timer.
        if getattr(self, "_actuator_reconciler", None) is not None:
            self._actuator_reconciler.async_register_listeners()

        # STEP D2 — (re-)arm the chatter detector's OWN state-change listener
        # over the room's blind-time-gated tier-1 sensors. Idempotent
        # (drains any prior listener); rebuilds _entity_to_meta from scratch
        # so config changes are picked up on the very next rebuild.
        if getattr(self, "_chatter_detector", None) is not None:
            self._chatter_detector.async_register_listeners()

        # Clear existing signal subscriptions
        for unsub in self._unsub_signal_listeners:
            unsub()
        self._unsub_signal_listeners.clear()

        # AI-ROOM-RULES-TRUST-REPAIR-1: one record list (rules + legacy
        # chains through the read-time adapter); `chains` stays empty because
        # the adapter already folds the legacy bindings into the records.
        chains: dict = {}
        _records = self._room_rules()
        rule_triggers = {
            r.get("trigger_type") for r in _records
            if r.get("enabled", True) and not r.get("needs_parse")
        }
        room_name = self.entry.data.get(CONF_ROOM_NAME, "unknown")

        _signal_map = {
            SIGNAL_HOUSE_STATE_CHANGED: (
                self._on_house_state_changed,
                any(k.startswith(TRIGGER_HOUSE_STATE_PREFIX) for k in chains)
                or any(t.startswith(TRIGGER_HOUSE_STATE_PREFIX) for t in rule_triggers)
                # Review B HIGH-1: the Away leave-on sweep rides this handler,
                # so any room with leave-on lights and the Away option on
                # must listen even without house-state chains/AI rules.
                or (
                    bool(self._get_config("lights_leave_on_when_empty", []) or [])
                    and bool(self._get_config("away_turn_off_leave_on", True))
                ),
            ),
            SIGNAL_ENERGY_CONSTRAINT: (
                self._on_energy_constraint,
                TRIGGER_ENERGY_CONSTRAINT in chains or TRIGGER_ENERGY_CONSTRAINT in rule_triggers,
            ),
            SIGNAL_SAFETY_HAZARD: (
                self._on_safety_hazard,
                TRIGGER_SAFETY_HAZARD in chains or TRIGGER_SAFETY_HAZARD in rule_triggers,
            ),
            SIGNAL_SECURITY_EVENT: (
                self._on_security_event,
                TRIGGER_SECURITY_EVENT in chains or TRIGGER_SECURITY_EVENT in rule_triggers,
            ),
        }
        subscribed = 0
        for signal, (handler, needed) in _signal_map.items():
            if needed:
                self._unsub_signal_listeners.append(
                    async_dispatcher_connect(self.hass, signal, handler)
                )
                subscribed += 1
        # D5: one bus listener per room, only when a person-scoped enter /
        # exit rule exists. Lives in _unsub_signal_listeners, so an options
        # save rebuilds it and unload drops it.
        if any(
            r.get("person") and r.get("trigger_type") in (TRIGGER_ENTER, TRIGGER_EXIT)
            and r.get("enabled", True) and not r.get("needs_parse")
            for r in _records
        ):
            self._unsub_signal_listeners.append(
                self.hass.bus.async_listen(
                    "ura_person_location_change", self._on_person_location_change,
                )
            )
            subscribed += 1
        if subscribed:
            _LOGGER.debug(
                "Room %s: Subscribed to %d coordinator signals for M2 triggers",
                room_name, subscribed,
            )

    @callback
    def _debounce_refresh_callback(self, _now=None) -> None:
        """Re-evaluate occupancy after debounce period expires."""
        self._debounce_refresh_unsub = None
        # setup/unload symmetry: tracked via the room entry.
        self.entry.async_create_background_task(
            self.hass, self.async_refresh(),
            "ura_debounce_refresh",
        )

    @callback
    def _trailing_refresh_callback(self, _now=None) -> None:
        """Trailing-edge refresh after rate limiter window expires.

        v4.0.7: Ensures the last state change in a burst is always processed
        within 2s. Without this, a motion "off" event rate-limited at t=1.5s
        wouldn't be seen until the 30s poll — delaying occupancy timeout start.
        """
        self._trailing_refresh_unsub = None
        self._last_event_refresh = time.monotonic()
        # setup/unload symmetry: tracked via the room entry.
        self.entry.async_create_background_task(
            self.hass, self.async_refresh(),
            "ura_trailing_refresh",
        )

    # NOTE: Listener cleanup is in __init__.py async_unload_entry(), NOT here.
    # async_will_remove_from_hass is an Entity lifecycle method — never called
    # on DataUpdateCoordinator subclasses. Removed in v3.12.0.

    def _check_substrate_gap(
        self,
        room_name: str,
        motion_sensors: list,
        mmwave_sensors: list,
        occupancy_sensors: list,
    ) -> None:
        """Substrate-gap canary (D4 — substrate re-subscribe cycle).

        If a Tier-1 sensor from THIS room's CONF lists is currently ON
        but is NOT tracked by the shared OccupancySubstrate, the
        substrate must have missed a per-entry lifecycle hook (the
        v4.7.24 → 2026-07-10 regression class). Log ONCE per (room,
        entity) per boot so the failure mode stays visible.

        WRITER: OccupancySubstrate._entity_to_room_kind is populated in
        ``occupancy_substrate.py:async_setup`` / ``refresh_subscriptions``
        only — no other coordinator writes it.

        Extracted from ``_async_update_data`` in the v5.12.0 fix-up pass
        so the canary can be exercised by focused MagicMock tests
        (Review C C-MED-2). Behavior is byte-identical to the inline
        block that shipped in the original v5.12.0 build.
        """
        try:
            substrate = self.hass.data.get(DOMAIN, {}).get("occupancy_substrate")
        except Exception:  # noqa: BLE001 — defensive
            substrate = None
        if substrate is None:
            return
        tracked = getattr(substrate, "_entity_to_room_kind", None)
        if not isinstance(tracked, dict):
            return
        for sensor in (
            list(motion_sensors)
            + list(mmwave_sensors)
            + list(occupancy_sensors)
        ):
            if not sensor or sensor in self._substrate_gap_warned:
                continue
            if sensor in tracked:
                continue
            # Only fire the canary on an actual edge — the sensor is
            # currently ON but substrate isn't tracking it.
            if not self._is_sensor_on(sensor):
                continue
            self._substrate_gap_warned.add(sensor)
            _LOGGER.warning(
                "substrate gap: room=%s sensor=%s is ON but not "
                "in OccupancySubstrate — poll-tick delivered "
                "edge instead of substrate signal. Likely a "
                "per-entry lifecycle hook regression "
                "(v4.7.24-class). One WARN per (room, entity) "
                "per boot.",
                room_name, sensor,
            )

    def get_stuck_sensor_kinds(self) -> dict[str, str]:
        """Public accessor for the per-sensor stuck-kind map (v5.36.0 D1).

        Returns a copy of `_stuck_sensor_kinds` — the per-sensor
        classification ("continuous" or "dutycycle") for sensors currently
        classified as stuck this tick. Consumed by the house-level
        `sensor.ura_stuck_signal_watchdog` aggregator; do NOT reach the
        private attribute cross-module (B L-3 discipline).
        """
        return dict(self._stuck_sensor_kinds or {})

    def _detect_duty_cycle_stuck(
        self,
        now: datetime,
        motion_sensors: list[str],
        mmwave_sensors: list[str],
        occupancy_sensors: list[str],
        room_name: str,
    ) -> set[str]:
        """Stuck-Signal D2 — Fix #9 duty-cycle variant.

        For each mmwave / occupancy sensor in the room, maintain a rolling
        deque of (monotonic_seconds, bool_on) samples over the last
        ``CONF_STUCK_SENSOR_DUTYCYCLE_WINDOW_MIN`` minutes. When the on-
        ratio exceeds ``CONF_STUCK_SENSOR_DUTYCYCLE_PCT`` AND there are
        NO motion transitions in the same window (PIR corroboration
        absent), classify the sensor stuck.

        Motion sensors themselves are NOT candidates — PIR is our
        corroboration source; scoring PIR against itself would double-
        count. This mirrors Fix #9's spirit: the room's motion signal is
        the anchor Fix #9 falls back to when other sensors go bad.

        Warm-up floor: below ``CONF_STUCK_SENSOR_DUTYCYCLE_MIN_TICKS``
        samples in the window, no verdict.
        """
        from collections import deque as _deque  # noqa: PLC0415
        from .const import ENTRY_TYPE_INTEGRATION  # noqa: PLC0415
        # SENSOR-CAPABILITY-1 D3: consult capability layer for candidate /
        # corroborator sets. Positional signature stays; only the SET
        # CONSTRUCTION migrates. Under empty CONF_SENSOR_CAPABILITIES
        # (byte-identical fallback, I1), motion/mmwave/occupancy roles
        # match today's CONF-list membership 1:1.
        from .domain_coordinators.sensor_role import (  # noqa: PLC0415
            RoleQuery, resolve_role,
        )

        merged: dict[str, Any] = {}
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if entry.data.get(CONF_ENTRY_TYPE) == ENTRY_TYPE_INTEGRATION:
                merged = {**entry.data, **entry.options}
                break

        # Per-room merged config for capability lookups. Options override
        # data; a room entry always exists during a room tick.
        try:
            room_config: dict[str, Any] = {
                **(self.entry.data or {}),
                **(self.entry.options or {}),
            }
        except Exception:  # noqa: BLE001 — defensive
            room_config = {}
        window_min = int(merged.get(
            CONF_STUCK_SENSOR_DUTYCYCLE_WINDOW_MIN,
            DEFAULT_STUCK_SENSOR_DUTYCYCLE_WINDOW_MIN,
        ))
        pct_threshold = float(merged.get(
            CONF_STUCK_SENSOR_DUTYCYCLE_PCT,
            DEFAULT_STUCK_SENSOR_DUTYCYCLE_PCT,
        ))
        min_ticks = int(merged.get(
            CONF_STUCK_SENSOR_DUTYCYCLE_MIN_TICKS,
            DEFAULT_STUCK_SENSOR_DUTYCYCLE_MIN_TICKS,
        ))
        window_sec = window_min * 60
        mono = time.monotonic()

        # Boot-settle gate (FIX 3 2026-07-28): honor the shared presence
        # boot-settle predicate — no verdicts until presence has settled.
        if not self._d2_boot_settle_done():
            return set()

        # SENSOR-CAPABILITY-1 fix-up (2026-08-09, new-risk #7): under
        # precedence-aware role resolution, an Aqara-FP2-style device
        # present in BOTH motion AND (mmwave|occupancy) lists resolves
        # to motion — it becomes a TRUSTED, never-examined corroborator.
        # If it sticks on, it is invisible to D2 AND it shields the room
        # by satisfying the corroboration test (the "anchor can be the
        # thing that's broken" failure documented in
        # CATALOG_cross_correlation_primitives.md). We do NOT add new
        # detection here — that belongs to STUCK-SENSOR-1 — but we log
        # the collision once so the operator / a future audit can see
        # which entities got quietly elevated.
        try:
            once = getattr(self, "_capability_collision_logged", None)
            if once is None:
                once = set()
                self._capability_collision_logged = once
            m_set = {m for m in motion_sensors if m}
            for other_name, other_list in (
                ("mmwave", mmwave_sensors),
                ("occupancy", occupancy_sensors),
            ):
                for ent in other_list:
                    if ent and ent in m_set and ent not in once:
                        _LOGGER.warning(
                            "Room %s: entity %s appears in BOTH "
                            "CONF_MOTION_SENSORS and CONF_%s_SENSORS; "
                            "precedence-aware role resolution elevates "
                            "it to a TRUSTED corroborator that D2 will "
                            "NOT itself score for stuck behaviour. If "
                            "it sticks on it will silently shield this "
                            "room. Track under STUCK-SENSOR-1.",
                            room_name, ent, other_name.upper(),
                        )
                        once.add(ent)
        except Exception:  # noqa: BLE001 — defensive; logging must not break D2
            pass

        # SENSOR-CAPABILITY-1 D3: build effective corroborator list.
        # Under NO overrides, this equals the motion_sensors list byte-
        # for-byte (I1). With an override declaring e.g. a bed sensor
        # as strong_evidence, that entity contributes transitions to
        # the corroboration deque even though it lives in
        # CONF_OCCUPANCY_SENSORS. Order-preserving dedup keeps log
        # output stable and prevents double-counting a transition when
        # the same entity_id appears in both a CONF list and as an
        # override.
        effective_corroborators: list[str] = []
        _seen_corr: set[str] = set()
        for src_list in (motion_sensors, mmwave_sensors, occupancy_sensors):
            for candidate in src_list:
                if not candidate or candidate in _seen_corr:
                    continue
                if resolve_role(
                    room_config, candidate,
                    RoleQuery.CORROBORATOR_FOR_ROOM,
                ):
                    effective_corroborators.append(candidate)
                    _seen_corr.add(candidate)

        # Track PIR transitions this tick (any corroborator in the room
        # changing state contributes a corroboration timestamp).
        motion_key = f"__room::{room_name}"
        motion_deque = self._sensor_dutycycle_motion_transitions.setdefault(
            motion_key, _deque(),
        )
        while motion_deque and (mono - motion_deque[0]) > window_sec:
            motion_deque.popleft()
        for msensor in effective_corroborators:
            if not msensor:
                continue
            on_now = self._is_sensor_on(msensor)
            prev = self._sensor_last_motion_state.get(msensor)
            if prev is not None and prev != on_now:
                motion_deque.append(mono)
                # STUCK-SENSOR-1 D1: per-entity wallclock stamp on any
                # observed edge. Defensive getattr so a test-stub coord
                # (`_StubCoord` in test_sensor_capability_and_role.py)
                # without the field does not raise.
                _lcf = getattr(self, "_last_corroborator_fire", None)
                if _lcf is not None:
                    _lcf[msensor] = now
            elif prev is None:
                # First observation this session — seed the baseline
                # so a corroborator quiet forever after boot still has
                # a starting stamp.
                _lcf = getattr(self, "_last_corroborator_fire", None)
                if _lcf is not None:
                    _lcf.setdefault(msensor, now)
            self._sensor_last_motion_state[msensor] = on_now
        # STUCK-SENSOR-1 D1 — publish the effective-corroborator set for
        # the promotion helper (avoids re-computing per-tick outside).
        try:
            self._effective_corroborators_last_tick = list(effective_corroborators)
        except AttributeError:
            pass
        # FIX 4 (A-HIGH-1) 2026-07-28: corroboration shield tightened.
        # A single stale PIR blip inside the 60-min window used to disable
        # detection permanently. Now: corroborated iff ≥2 transitions in
        # the window OR ≥1 within the last STUCK_D2_FRESH_MOTION_SECONDS.
        fresh_cutoff = mono - STUCK_D2_FRESH_MOTION_SECONDS
        fresh_transitions = sum(1 for ts in motion_deque if ts >= fresh_cutoff)
        has_motion_corroboration = (
            len(motion_deque) >= STUCK_D2_MIN_MOTION_TRANSITIONS
            or fresh_transitions >= 1
        )

        stuck: set[str] = set()
        # SENSOR-CAPABILITY-1 D3: candidate set derived via resolve_role.
        # Order-preserving dedup on the mmwave+occupancy concatenation
        # (P15 defensive case: an entity present in BOTH CONF lists
        # MUST be scored EXACTLY once — the pre-migration list-concat
        # semantics double-appended to the ring). Filtering via
        # CANDIDATE_FOR_STUCK demotes any strong_evidence-declared
        # entity (e.g. a bed sensor operator-declared as such) out of
        # the candidate set — it will instead be scored as a
        # corroborator above.
        _seen_cand: set[str] = set()
        candidates: list[str] = []
        for sensor in (mmwave_sensors + occupancy_sensors):
            if not sensor or sensor in _seen_cand:
                continue
            # NOTE (2026-08-09 fix-up, C-LOW-2 / D-HIGH-1): the prior
            # `if sensor in _seen_corr: continue` branch was proven
            # inert by Reviewer C's mutation drill 13 — deleting it
            # left the whole suite green. The elevation-to-
            # corroborator gate is enforced by CANDIDATE_FOR_STUCK
            # itself (the strong_evidence trust class gate in
            # sensor_role.py:105) plus the kind gate (mmwave/occupancy
            # only). A motion entity would not appear in this loop's
            # iteration surface anyway, and a strong-evidence
            # override is already demoted by resolve_role. Removed.
            if not resolve_role(
                room_config, sensor, RoleQuery.CANDIDATE_FOR_STUCK,
            ):
                continue
            candidates.append(sensor)
            _seen_cand.add(sensor)
        for sensor in candidates:
            ring = self._sensor_dutycycle_rings.setdefault(sensor, _deque())
            on_now = self._is_sensor_on(sensor)
            ring.append((mono, on_now))
            while ring and (mono - ring[0][0]) > window_sec:
                ring.popleft()

            if len(ring) < min_ticks:
                continue
            on_count = sum(1 for _, v in ring if v)
            on_ratio = on_count / len(ring)
            if on_ratio < pct_threshold:
                continue
            if has_motion_corroboration:
                # PIR is transitioning — legitimately noisy room, not a
                # stuck mmWave. Skip.
                _LOGGER.debug(
                    "Room %s: sensor %s on_ratio=%.2f exceeds %.2f but "
                    "motion corroboration present — not stuck",
                    room_name, sensor, on_ratio, pct_threshold,
                )
                continue
            stuck.add(sensor)

        # Purge rings for sensors no longer configured (config-reload
        # hygiene — Bug Class #22 mitigation).
        #
        # B-LOW-2 fix-up 2026-08-10: this floor is INTENTIONALLY tighter
        # than the sibling `_sensor_last_motion_state` floor below (which
        # widens to `motion_sensors | effective_corroborators`). Rings
        # are only ever APPENDED to by the candidate loop; an entity
        # demoted from mmwave/occupancy candidate to strong-evidence-
        # elevated corroborator (e.g. a bed sensor operator-declared as
        # such) must have its ring dropped so a later re-promotion
        # doesn't re-use a stale, unrelated on/off history. Keeping the
        # floor as `set(candidates)` is what makes that purge happen.
        # See `test_d2_demoted_candidate_ring_purged`.
        configured = set(candidates)
        for stale in list(self._sensor_dutycycle_rings.keys()):
            if stale not in configured:
                self._sensor_dutycycle_rings.pop(stale, None)

        # B L-2 fix-up 2026-07-28: also purge sibling per-sensor state so
        # a de-configured motion sensor doesn't leave zombie last-state
        # bookkeeping in memory across reloads. SENSOR-CAPABILITY-1: the
        # effective-corroborator set may include capability-elevated
        # non-motion entities; use IT for the purge floor so a bed
        # sensor's last-state doesn't get orphaned.
        configured_all = (
            configured
            | {m for m in motion_sensors if m}
            | set(effective_corroborators)
        )
        for stale in list(self._sensor_last_motion_state.keys()):
            if stale not in configured_all:
                self._sensor_last_motion_state.pop(stale, None)

        return stuck

    def _d2_boot_settle_done(self) -> bool:
        """Shared boot-settle predicate — same source as ActuatorReconciler."""
        try:
            mgr = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
            if mgr is None:
                return True
            presence = getattr(mgr, "coordinators", {}).get("presence")
            if presence is None:
                return True
            return bool(getattr(presence, "_boot_settle_done", True))
        except Exception:  # noqa: BLE001
            return True

    def _d2_debounce_elapsed(self, now: datetime) -> bool:
        """A-CRIT-1 / B-1 fix-up: True when NOT inside vacant→occupied
        debounce window.

        The prior gate ``_occupancy_first_detected is None`` was wrong:
        that field retains its entry stamp for the whole sustained hold
        (cleared only when ALL sensors go off), so D2 never fired in
        the target sustained-mmwave scenario. Correct predicate: allow
        demotion when the field is unset OR at least
        ``_occupancy_debounce_seconds`` have elapsed since the entry
        edge — i.e., the debounce window has closed and we are past
        the entry transition.
        """
        if self._occupancy_first_detected is None:
            return True
        try:
            elapsed = (now - self._occupancy_first_detected).total_seconds()
            return elapsed >= self._occupancy_debounce_seconds
        except Exception:  # noqa: BLE001 — tz/naive safety
            return True

    def _d2_motion_sensors_present(self) -> bool:
        """D-HIGH-1: True if the room has ≥1 fan-immune motion witness
        configured (capability-classified via ``is_fan_immune_witness``;
        a radar mis-filed under CONF_MOTION_SENSORS is dropped by its
        device model — C2 Rev 2).

        Fail-closed: an empty filtered list means the staleness leg is
        UNSATISFIABLE (mmwave itself would have to prove its own
        staleness), so we refuse to demote. Logged once per room per
        boot at DEBUG.
        """
        try:
            from .fan_veto import is_fan_immune_motion_witness  # noqa: PLC0415
            motion = self._get_config(CONF_MOTION_SENSORS, []) or []
            room_config = {**self.entry.data, **(self.entry.options or {})}
            # C2 Rev 2: capability + device-model radar safety net, never
            # the entity name (ZG-204ZV units are named `..._presence`).
            filtered = [
                s for s in motion
                if is_fan_immune_motion_witness(self.hass, room_config, s)
            ]
            if not filtered:
                if not self._d2_no_pir_logged:
                    _LOGGER.debug(
                        "Room %s: D2 skipped — no PIR motion sensors "
                        "configured (leg (e) unsatisfiable, fail-closed)",
                        self.entry.data.get("room_name", "unknown"),
                    )
                    self._d2_no_pir_logged = True
                return False
            return True
        except Exception:  # noqa: BLE001 — fail-closed
            return False

    def _fan_immune_motion_witness_on(self, motion_sensors) -> bool:
        """D2-PIR-STAMP-FOLLOWS-FAN-IMMUNE-WITNESS-1: True iff at least
        one configured motion entity is currently ``on`` AND passes
        ``fan_veto.is_fan_immune_motion_witness`` (capability + device-
        model filter — reuses the leg (e) witness pattern at
        ``_d2_motion_sensors_present`` ~ coordinator.py:2168).

        Used by the PIR-stamp site and by the D2 flap-latch
        ``pir_motion`` clear reason so neither can be refreshed/cleared
        by a radar-derived motion bit (e.g. meross_lan MS600) that a
        fan can fake. Legacy semantics preserved: this is a stricter
        subset of the filtered ``motion_detected`` bit, so under
        capability_routing-off we still filter radars (model-based,
        independent of capability routing — strictly better than the
        pre-existing bug).

        On ANY exception -> False: the latch is NOT cleared (stays
        demoted) and the stamp is NOT refreshed (ages toward D2
        demotion). The stamp direction is bounded by
        ``_d2_motion_sensors_present``, which refuses to demote when
        the same classifier throws; only a per-entity read failure
        lands here.
        """
        try:
            from .fan_veto import is_fan_immune_motion_witness  # noqa: PLC0415
            room_config = {**self.entry.data, **(self.entry.options or {})}
            # Review A HIGH: iterate the SAME stuck/chatter-filtered list
            # motion_detected uses — an excluded-but-on PIR must not
            # count as a witness (it would clear the latch every tick).
            for s in self._fusion_filter_active(list(motion_sensors or [])):
                if not s:
                    continue
                try:
                    if (
                        self._is_sensor_on(s)
                        and is_fan_immune_motion_witness(
                            self.hass, room_config, s,
                        )
                    ):
                        return True
                except Exception:  # noqa: BLE001 — fail-closed per entity
                    continue
            return False
        except Exception:  # noqa: BLE001 — fail-closed
            return False

    def _d2_house_state_allows(self) -> bool:
        """D-CRIT-1: sleep-family veto for D2 (matches
        presence_fan_recheck.py:374 sleep gate + the duty-cycle
        detector's sleeping-bedroom refusal at coordinator.py:1812-1817).

        NEVER demote while house is SLEEP / WAKING / HOME_NIGHT —
        mmwave stillness is expected there and demotion would fight
        the v4.7.13 keep-fans-on-through-sleep doctrine.
        """
        try:
            from .domain_coordinators.house_state import (  # noqa: PLC0415
                HouseState,
            )
            mgr = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
            if mgr is None:
                return True
            presence = getattr(mgr, "coordinators", {}).get("presence")
            if presence is None:
                return True
            hs = getattr(presence, "house_state", "") or ""
            return hs not in (
                HouseState.SLEEP.value,
                HouseState.WAKING.value,
                HouseState.HOME_NIGHT.value,
            )
        except Exception:  # noqa: BLE001 — fail-open (rare edge)
            return True

    def _release_edge_scan_should_run(self) -> bool:
        """STUCK-SENSOR-1 B-MED-1 fix-up (2026-08-13) — bindable guard.

        Extracted from the release-edge scan predicate so mutation
        drills can neuter this single site and immediately red
        `test_d2_exception_preserves_exclusion_no_recovery_storm`.
        Returns True only if the D2 detector completed cleanly this
        tick; a mid-detector exception leaves the flag False (its
        default at tick start), suppressing the release scan so no
        spurious recovery-NM storm fires and no engagement is unlatched.
        """
        return bool(self._d2_completed_cleanly)

    def _p22_stuck_sensor_set(self, now: datetime) -> set[str]:
        """STUCK-SENSOR-1 D3 MED-1 — P22 stuck-set builder with
        restore-poisoning boot guard.

        Extracted from the update-tick body for testability (bind onto
        a stub coord with `_sensor_on_since` + `_post_restart_seen_on`
        + `_d2_boot_settle_done` + `_stuck_sensor_hours` populated).

        Returns the set of sensor entity_ids whose continuous-on
        timestamp has exceeded `_stuck_sensor_hours` AND for which
        BOTH MED-1 guards are satisfied:
          (i) `_d2_boot_settle_done()` is True, AND
          (ii) the sensor has been observed live-ON at least once
               post-restart (in `_post_restart_seen_on`).

        A restored `_sensor_on_since` timestamp gains NO exclusion
        consequence on the first post-restart tick because the sensor
        will not yet be in `_post_restart_seen_on`.
        """
        _boot_settled = self._d2_boot_settle_done()
        # BED-SENSOR-P22-STILL-HOLDER-1: per-tick outputs, entry-reset.
        self._p22_bed_exempt = {}
        self._p22_bed_capped = set()
        self._p22_bed_start = {}
        base = {
            s for s, since in self._sensor_on_since.items()
            if (now - since).total_seconds() / 3600 >= self._stuck_sensor_hours
            and _boot_settled
            and s in self._post_restart_seen_on
        }
        try:
            return self._p22_apply_bed_rule(now, base, _boot_settled)
        except Exception:  # noqa: BLE001 — fail to today's P22 answer
            _LOGGER.debug("P22 bed rule failed (swallowed)", exc_info=True)
            self._p22_bed_exempt = {}
            self._p22_bed_capped = set()
            self._p22_bed_start = {}
            return base

    def _p22_apply_bed_rule(
        self, now: datetime, base: set[str], boot_settled: bool,
    ) -> set[str]:
        """BED-SENSOR-P22-STILL-HOLDER-1 D2 / D2b: the bed exemption + cap
        applied to the P22 set ``base`` (plan
        PLANNING_bed_sensor_p22_still_holder.md).

        Only bed-class inputs (``_p22_bed_inputs_tick``, resolved by this
        tick's stamp) can differ from ``base``; every other input is
        returned exactly as ``base`` has it (INV-BED-NARROW).

        Per bed, run start = the earlier of its cap clock and its P22 run
        clock (the cap clock is never later in steady state; the run clock
        covers a cap clock missing from an older Store). Then:
          1. start age >= STUCK_P22_BED_MAX_HOURS, live `on`, seen live-on
             since boot, boot settled -> IN the set (cap; any house state);
          2. else in the window (house state readable and in
             CROSSING_VISION_ANCHOR_P22_HOLD_STATES, or within
             ``_stuck_sensor_hours`` after the last tick that read one) ->
             NOT in the set (recorded in ``_p22_bed_exempt`` if the plain
             rule had it);
          3. else IN the set iff start age >= ``_stuck_sensor_hours`` with the
             same live / boot guards (a restart's run-clock reset cannot
             add another 4 h).
        Kill switch: cap <= ``_stuck_sensor_hours`` -> ``base`` unchanged.
        """
        from . import const as _const  # noqa: PLC0415

        thr = float(self._stuck_sensor_hours)
        cap_h = float(_const.STUCK_P22_BED_MAX_HOURS)
        if cap_h <= thr:
            return base
        beds = getattr(self, "_p22_bed_inputs_tick", None) or frozenset()
        if not beds:
            return base
        hs = self._house_state_value()
        in_hold = hs is not None and hs in set(
            _const.CROSSING_VISION_ANCHOR_P22_HOLD_STATES
        )
        if in_hold:
            self._p22_hold_last_seen = now
        last = getattr(self, "_p22_hold_last_seen", None)
        in_grace = (
            last is not None
            and last <= now
            and (now - last).total_seconds() < thr * 3600
        )
        window = in_hold or in_grace
        cap_clock = getattr(self, "_p22_bed_cap_since", None) or {}
        seen_on = self._post_restart_seen_on
        result = set(base)
        for s in sorted(beds):
            starts = [
                t for t in (cap_clock.get(s), self._sensor_on_since.get(s))
                if t is not None
            ]
            if not starts:
                result.discard(s)
                continue
            start = min(starts)
            self._p22_bed_start[s] = start
            age_h = (now - start).total_seconds() / 3600
            live = boot_settled and s in seen_on and self._p22_reads_on(s)
            if age_h >= cap_h:
                if live:
                    result.add(s)
                    self._p22_bed_capped.add(s)
                else:
                    result.discard(s)
                continue
            if window:
                if s in result:
                    result.discard(s)
                    self._p22_bed_exempt[s] = start
                continue
            if age_h >= thr and live:
                result.add(s)
            else:
                result.discard(s)
        return result

    def _p22_reads_on(self, sensor: str) -> bool:
        """True iff the input's live state is exactly ``on`` this tick."""
        state = self.hass.states.get(sensor)
        return state is not None and state.state == "on"

    def _p22_bed_class(
        self, sensor: str, room_config: dict | None = None,
    ) -> bool | None:
        """D1: is ``sensor`` a bed-class input of this room? True / False, or
        None when the registry cannot answer yet (miss, error): treated as
        not bed-class for exclusion, and its cap clock is left untouched.

        Override first (``kind: bed`` only, no registry read); else registry
        device family (``fan_veto.resolve_sensor_family``) is a bed family
        AND the entity's registry device class is ``occupancy``. Never the
        entity id.
        """
        try:
            from .domain_coordinators.sensor_capability import (  # noqa: PLC0415
                BED_SENSOR_FAMILIES,
                derive_capability,
                is_p22_bed_class,
            )
            if room_config is None:
                room_config = {**self.entry.data, **(self.entry.options or {})}
            cap = derive_capability(room_config, sensor)
            if cap is None:
                return False
            if cap.source == "override":
                return is_p22_bed_class(cap, "", None)
            cache = self._p22_bed_registry_cache
            hit = cache.get(sensor)
            if hit is None:
                from homeassistant.helpers import (  # noqa: PLC0415
                    device_registry as dr,
                    entity_registry as er,
                )
                from .fan_veto import resolve_sensor_family  # noqa: PLC0415
                ent = er.async_get(self.hass).async_get(sensor)
                if ent is None or not getattr(ent, "device_id", None):
                    return None
                if dr.async_get(self.hass).async_get(ent.device_id) is None:
                    return None
                family = resolve_sensor_family(self.hass, sensor)
                dc = (
                    getattr(ent, "device_class", None)
                    or getattr(ent, "original_device_class", None)
                )
                hit = (family, dc)
                cache[sensor] = hit
            family, dc = hit
            if family not in BED_SENSOR_FAMILIES:
                return False
            return is_p22_bed_class(cap, family, dc)
        except Exception:  # noqa: BLE001 — not bed-class (today's P22)
            return None

    def _p22_bed_cap_stamp(self, now: datetime, inputs: set[str]) -> None:
        """D2(a): keep the bed cap clock for this tick's inputs and publish
        this tick's bed-class set. ``on`` sets (if absent); ``off`` pops;
        any other reading or no state leaves it. An input no longer listed,
        or resolved definitively not bed-class, is pruned; an unresolved
        class (None) keeps its clock and is not bed-class this tick."""
        beds: set[str] = set()
        clock = self._p22_bed_cap_since
        # Review B-L3: one merged room config per tick, not per input.
        room_config = {**self.entry.data, **(self.entry.options or {})}
        for sensor in sorted(inputs):
            cls = self._p22_bed_class(sensor, room_config)
            if cls is None:
                continue
            if not cls:
                clock.pop(sensor, None)
                continue
            beds.add(sensor)
            state = self.hass.states.get(sensor)
            cur = state.state if state is not None else None
            if cur == "on":
                clock.setdefault(sensor, now)
            elif cur == "off":
                clock.pop(sensor, None)
        for sensor in [s for s in clock if s not in inputs]:
            clock.pop(sensor, None)
        self._p22_bed_inputs_tick = frozenset(beds)

    def _p22_off_gap_tolerance_s(self, sensor: str) -> float:
        """S1: off-gap tolerance (seconds) for ``sensor``'s P22 run.

        ``STUCK_P22_OFF_GAP_TOLERANCE_S`` for a MOTION-class input
        (``sensor_capability.is_p22_motion_class``: capability from the
        room config / override, device family from the registry via
        ``fan_veto.resolve_sensor_family``, never the entity name); 0 for a
        still holder, an unknown family, a knob of 0 or any error (= the
        pre-S1 rule: pop on any observed not-on).
        """
        try:
            from . import const as _const  # noqa: PLC0415
            tol = float(_const.STUCK_P22_OFF_GAP_TOLERANCE_S)
            if tol <= 0:
                return 0.0
            from .domain_coordinators.sensor_capability import (  # noqa: PLC0415
                derive_capability,
                is_p22_motion_class,
            )
            from .fan_veto import resolve_sensor_family  # noqa: PLC0415
            room_config = {**self.entry.data, **(self.entry.options or {})}
            cap = derive_capability(room_config, sensor)
            family = resolve_sensor_family(self.hass, sensor)
            return tol if is_p22_motion_class(cap, family) else 0.0
        except Exception:  # noqa: BLE001 — fail to the pre-S1 rule
            return 0.0

    def _p22_stamp_tick(self, now: datetime, sensor_lists) -> None:
        """Fix #9 / P22 continuous-on run bookkeeping (S1, INV-S1).

        Tolerance 0 (still holder, unknown family, knob 0): byte-identical
        to the pre-S1 loop (new run stamped at the tick ``now``; any
        observed not-on pops the run).

        Tolerance > 0 (motion class): a new run is stamped at the ``on``
        state's ``last_changed``; an observed off or dead stretch
        (unavailable / unknown / missing, in any mix) is ONE stretch measured
        from the moment the input stopped reading ``on`` (an ``off`` read
        again with a new ``last_changed`` starts a new stretch: an unseen
        state, possibly an ``on``, sat between) and pops the run once it has lasted
        ``>= tolerance``; an ``on`` after an open off keeps the run when the
        gap (``on.last_changed - off``) is below the tolerance, else
        restarts it at ``on.last_changed``; an ``on`` whose ``last_changed``
        moved since the last on-tick had an off no tick saw, bounded by
        ``on.last_changed - last on-tick``: below the tolerance the run
        continues, else it restarts at ``on.last_changed``.
        """
        seen: set[str] = set()
        for sensor_list in sensor_lists:
            for sensor in sensor_list or []:
                if not sensor or sensor in seen:
                    continue
                seen.add(sensor)
                is_on = self._is_sensor_on(sensor)
                tol = self._p22_off_gap_tolerance_s(sensor)
                if tol <= 0:
                    if is_on:
                        if sensor not in self._sensor_on_since:
                            self._sensor_on_since[sensor] = now
                        # STUCK-SENSOR-1 D3 MED-1: record first post-restart
                        # live-ON observation. Restored `_sensor_on_since`
                        # gains no exclusion consequence until BOTH this
                        # set contains the sensor AND boot-settle is done.
                        self._post_restart_seen_on.add(sensor)
                    else:
                        self._sensor_on_since.pop(sensor, None)
                    self._p22_off_since.pop(sensor, None)
                    self._p22_off_state.pop(sensor, None)
                    self._p22_last_on_tick.pop(sensor, None)
                    self._p22_on_lc.pop(sensor, None)
                    continue
                state = self.hass.states.get(sensor)
                lc = getattr(state, "last_changed", None) if state is not None else None
                if is_on:
                    self._post_restart_seen_on.add(sensor)
                    if lc is None:
                        lc = now
                    off_since = self._p22_off_since.pop(sensor, None)
                    run = self._sensor_on_since.get(sensor)
                    if run is None:
                        self._sensor_on_since[sensor] = lc
                    elif off_since is not None:
                        if (lc - off_since).total_seconds() >= tol:
                            self._sensor_on_since[sensor] = lc
                    else:
                        prev_lc = self._p22_on_lc.get(sensor)
                        last_tick = self._p22_last_on_tick.get(sensor)
                        if (
                            prev_lc is not None and last_tick is not None
                            and lc > prev_lc
                            and (lc - last_tick).total_seconds() >= tol
                        ):
                            self._sensor_on_since[sensor] = lc
                    self._p22_last_on_tick[sensor] = now
                    self._p22_on_lc[sensor] = lc
                else:
                    # One not-on stretch = any mix of off / unavailable /
                    # unknown / missing since the input last read `on`
                    # (review fix A-1/B-2, replay 14:20:04-14:20:17). Its
                    # start is set only when the previous observation was
                    # `on` (or none), or when `off` returns as `off` with a
                    # new last_changed: a state no tick saw sat between
                    # (possibly an `on`, plan `two_polls`), so a new stretch
                    # starts. A dead state seen twice with a new
                    # last_changed stays ONE stretch (plan: a dead stretch
                    # >= tolerance ends the run; an `on` is not guessed into
                    # it). A missing state has no last_changed: the first
                    # tick that saw it missing starts the stretch.
                    cur = state.state if state is not None else None
                    prev = self._p22_off_state.get(sensor)
                    off_since = self._p22_off_since.get(sensor)
                    if off_since is None or prev is None:
                        off_since = lc if lc is not None else now
                    elif (
                        cur == "off" and prev[0] == "off"
                        and lc is not None and lc != prev[1]
                    ):
                        off_since = lc
                    self._p22_off_since[sensor] = off_since
                    self._p22_off_state[sensor] = (cur, lc)
                    if (now - off_since).total_seconds() >= tol:
                        self._sensor_on_since.pop(sensor, None)
        # BED-SENSOR-P22-STILL-HOLDER-1 D2(a): the bed cap clock (its own
        # pop rule; the run clock above is untouched).
        try:
            self._p22_bed_cap_stamp(now, seen)
        except Exception:  # noqa: BLE001 — no bed this tick (today's P22)
            _LOGGER.debug("P22 bed cap stamp failed (swallowed)", exc_info=True)
            self._p22_bed_inputs_tick = frozenset()

    def _emit_p22_stuck_sensor_for_tick(
        self, room_name: str, s: str, on_hours: float,
    ) -> None:
        """STUCK-SENSOR-WARNING-PER-TICK-1 (2026-10-07).

        Emit the per-tick "stuck on" record for a P22-excluded sensor.
        WARNING fires exactly once per episode (same moment the NM
        per-day latch fires); subsequent ticks emit DEBUG with the
        same message. Prior behaviour spammed WARNING on every
        coordinator tick (216 lines / 43 min live). The NM-fire latch,
        kinds map, and exclusion-set bookkeeping are unchanged.
        """
        _fired_key = ("continuous", room_name, s)
        if _fired_key not in self._stuck_sensor_fired:
            _LOGGER.warning(
                "Room %s: Sensor %s stuck on for %.1f hours — ignoring",
                room_name, s, on_hours,
            )
            self._stuck_sensor_fired.add(_fired_key)
            self.hass.async_create_task(_fire_stuck_sensor_nm(  # noqa: untracked-ok
                self.hass, room_name, s, "continuous", on_hours,
            ))
            # Fire-and-forget NM emit — per-day dedup latched inside
            # `_stuck_signal_nm.fire_stuck_signal`; no awaitable state
            # consumed by the coordinator.
        else:
            _LOGGER.debug(
                "Room %s: Sensor %s stuck on for %.1f hours — ignoring",
                room_name, s, on_hours,
            )

    def _emit_p22_bed_cap_for_tick(
        self, room_name: str, s: str, on_hours: float,
    ) -> None:
        """D3: schedule the HIGH ``p22_bed_cap`` page once per (room, bed)
        per day (task latch in ``_stuck_sensor_fired``, persisted and
        cleared at day rollover like the continuous latch; the NM helper
        also latches per day)."""
        _fired_key = ("p22_bed_cap", room_name, s)
        if _fired_key in self._stuck_sensor_fired:
            return
        from . import const as _const  # noqa: PLC0415
        _LOGGER.warning(
            "Room %s: bed sensor %s on for %.1f hours, past the %g h cap "
            "- excluded",
            room_name, s, on_hours, float(_const.STUCK_P22_BED_MAX_HOURS),
        )
        self._stuck_sensor_fired.add(_fired_key)
        self.hass.async_create_task(_fire_p22_bed_cap_nm(  # noqa: untracked-ok
            self.hass, room_name, s, on_hours,
            float(_const.STUCK_P22_BED_MAX_HOURS),
        ))

    def _stuck_store_key(self) -> str:
        """STUCK-SENSOR-1 D3 — per-room HA Store key."""
        return f"stuck_state_{self.entry.entry_id}"

    async def _async_load_stuck_state(self) -> None:
        """STUCK-SENSOR-1 D3 — restore `_sensor_on_since` +
        `_stuck_sensor_fired` from HA Store on boot.

        MED-1 guard ensures restored `_sensor_on_since` cannot trigger
        an instant P22 exclusion — the sensor must be observed live-ON
        AND boot-settle must be done. Same-calendar-day dedup survives
        so a restart within a day does not re-fire NM latches.
        """
        try:
            from homeassistant.helpers.storage import Store  # noqa: PLC0415
            store: Store = Store(
                self.hass, version=1, key=self._stuck_store_key(),
            )
            self._stuck_store = store
            data = await store.async_load()
            if not data or not isinstance(data, dict):
                return
            since_map = data.get("sensor_on_since", {}) or {}
            for eid, iso_ts in since_map.items():
                try:
                    self._sensor_on_since[eid] = dt_util.parse_datetime(iso_ts)
                except Exception:  # noqa: BLE001
                    continue
            # BED-SENSOR-P22-STILL-HOLDER-1: the bed cap clock and the D2b
            # last-hold-tick stamp. A bad / missing value is skipped (no
            # clock, no grace: fail closed).
            bed_map = data.get("bed_cap_since", {}) or {}
            if isinstance(bed_map, dict):
                for eid, iso_ts in bed_map.items():
                    try:
                        ts = dt_util.parse_datetime(iso_ts)
                    except Exception:  # noqa: BLE001
                        ts = None
                    # Review B-L1 (not taken): a restored clock older than
                    # the cap is deliberately KEPT. Dropping it would give a
                    # stuck bed a fresh 12 h after every restart (breaks
                    # INV-BED-CAP); keeping it errs toward excluding.
                    if ts is not None and ts.tzinfo is not None:
                        self._p22_bed_cap_since[eid] = ts
            hold_iso = data.get("hold_last_seen")
            try:
                hold_ts = (
                    dt_util.parse_datetime(hold_iso)
                    if isinstance(hold_iso, str) else None
                )
            except Exception:  # noqa: BLE001
                hold_ts = None
            if hold_ts is not None and hold_ts.tzinfo is not None:
                self._p22_hold_last_seen = hold_ts
            fired = data.get("stuck_sensor_fired", []) or []
            excluded_fired = data.get("stuck_excluded_fired", []) or []
            fired_date = data.get("fired_date")
            today = dt_util.now().date().isoformat()
            if fired_date == today:
                for entry in fired:
                    if isinstance(entry, (list, tuple)) and len(entry) == 3:
                        self._stuck_sensor_fired.add(tuple(entry))
                for entry in excluded_fired:
                    if isinstance(entry, (list, tuple)) and len(entry) == 3:
                        self._stuck_excluded_fired.add(tuple(entry))
                self._stuck_sensor_fired_date = fired_date
            # STUCK-SENSOR-WARNING-PER-TICK-1 review LOW: a sensor already
            # latched today logs only DEBUG after a restart, so name the
            # still-latched "continuous" sensors once here.
            _latched = sorted(
                k[2] for k in self._stuck_sensor_fired if k[0] == "continuous"
            )
            _LOGGER.info(
                "Restored stuck-state for room %s: %d sensor_on_since "
                "entries, %d fired-latches (date=%s); stuck sensors "
                "already reported today: %s",
                self.entry.data.get("room_name", "unknown"),
                len(since_map), len(self._stuck_sensor_fired), fired_date,
                ", ".join(_latched) or "none",
            )
        except Exception:  # noqa: BLE001 — fail-open
            _LOGGER.debug(
                "load_stuck_state failed (swallowed)", exc_info=True,
            )

    def _stuck_state_snapshot(self) -> tuple:
        """HIGH-A1 fix-up (2026-08-13) — hashable snapshot of the two
        persistable fields, used to decide whether a save is needed.

        Uses a sorted-tuple shape so equal states hash equal regardless
        of dict/set iteration order.
        """
        today = dt_util.now().date().isoformat()
        # BED-SENSOR-P22-STILL-HOLDER-1 D2b: the last-hold-tick stamp floored
        # to STUCK_P22_HOLD_STAMP_PERSIST_QUANTUM_S (dirty-gate value only;
        # the payload writes the exact stamp). None when unset.
        _p22_hold_bucket = None
        _hold_last = getattr(self, "_p22_hold_last_seen", None)
        if _hold_last is not None:
            from . import const as _const  # noqa: PLC0415
            _q = max(1, int(_const.STUCK_P22_HOLD_STAMP_PERSIST_QUANTUM_S))
            _p22_hold_bucket = int(_hold_last.timestamp()) // _q
        return (
            tuple(sorted(
                (eid, ts.isoformat())
                for eid, ts in self._sensor_on_since.items()
                if ts is not None
            )),
            tuple(sorted(tuple(k) for k in self._stuck_sensor_fired)),
            tuple(sorted(tuple(k) for k in self._stuck_excluded_fired)),
            today,
            # BED-SENSOR-P22-STILL-HOLDER-1 (appended after `today`, which
            # the scheduler reads as snapshot[3]): the bed cap clock and the
            # last-hold-tick stamp floored to the persist quantum.
            tuple(sorted(
                (eid, ts.isoformat())
                for eid, ts in (
                    getattr(self, "_p22_bed_cap_since", None) or {}
                ).items()
                if ts is not None
            )),
            _p22_hold_bucket,
        )

    def _schedule_stuck_state_save(self) -> None:
        """HIGH-A1 fix-up (2026-08-13) — dirty-gated + delayed persist.

        Only schedules a Store write when the (sensor_on_since,
        stuck_sensor_fired, today) snapshot has actually changed since
        the last save. Routes through `Store.async_delay_save` with a
        60s coalescing window so a burst of ticks that flip the same
        state collapses to one write. Contrast with the initial-build
        code path which called `store.async_save` unconditionally per
        tick — that path caused write-flood risk (2026-06-09 memory).

        Note: `Store.async_save` does NOT internally debounce; only
        `async_delay_save` does. The prior comment claiming otherwise
        was FALSE and has been deleted.
        """
        try:
            snapshot = self._stuck_state_snapshot()
            if snapshot == self._stuck_state_last_saved_snapshot:
                return
            self._stuck_state_last_saved_snapshot = snapshot
            store = getattr(self, "_stuck_store", None)
            if store is None:
                from homeassistant.helpers.storage import (  # noqa: PLC0415
                    Store,
                )
                store = Store(
                    self.hass, version=1, key=self._stuck_store_key(),
                )
                self._stuck_store = store
            today = snapshot[3]
            # Cross-midnight rollover: drop stale fired-set BEFORE
            # snapshotting for save so the persisted payload matches
            # what a fresh boot would compute.
            if self._stuck_sensor_fired_date not in (None, today):
                self._stuck_sensor_fired.clear()
                self._stuck_excluded_fired.clear()
            self._stuck_sensor_fired_date = today
            payload_provider = self._stuck_state_payload_provider
            store.async_delay_save(payload_provider, 60.0)
        except Exception:  # noqa: BLE001 — fail-open
            _LOGGER.debug(
                "schedule_stuck_state_save failed (swallowed)",
                exc_info=True,
            )

    def _stuck_state_payload_provider(self) -> dict[str, Any]:
        """HIGH-A1 fix-up (2026-08-13) — payload callable passed to
        `Store.async_delay_save`; called by HA at flush time so the
        persisted snapshot reflects the freshest state at that moment
        (not the state at schedule time)."""
        today = dt_util.now().date().isoformat()
        return {
            "sensor_on_since": {
                eid: ts.isoformat()
                for eid, ts in self._sensor_on_since.items()
                if ts is not None
            },
            "stuck_sensor_fired": [
                list(k) for k in self._stuck_sensor_fired
            ],
            "stuck_excluded_fired": [
                list(k) for k in self._stuck_excluded_fired
            ],
            "fired_date": today,
            # BED-SENSOR-P22-STILL-HOLDER-1 D2 / D2b.
            "bed_cap_since": {
                eid: ts.isoformat()
                for eid, ts in (
                    getattr(self, "_p22_bed_cap_since", None) or {}
                ).items()
                if ts is not None
            },
            "hold_last_seen": (
                self._p22_hold_last_seen.isoformat()
                if getattr(self, "_p22_hold_last_seen", None) is not None
                else None
            ),
        }

    async def _async_save_stuck_state(self) -> None:
        """STUCK-SENSOR-1 D3 — DEPRECATED direct-save path.

        Retained only as a wrapper around `_schedule_stuck_state_save`
        so any external caller / test that still awaits it does not
        break; the actual write goes through the delayed-save path.
        """
        self._schedule_stuck_state_save()

    def _fusion_filter_active(self, sensors) -> list[str]:
        """Return the sensors from ``sensors`` NOT currently excluded.

        Extracted (C-CRIT-1 de-hollow 2026-08-19) so a real behavioural
        test can drive it directly and a source-mutation drill can
        confirm every fusion leg routes through this helper. The 6
        fusion sites in _async_update_data all delegate to this filter.
        """
        return [
            s for s in sensors
            if s and not self._exclusion_set.is_excluded(s)
        ]

    def _camera_stream_registry(self):
        """Entity registry for camera stream health resolution (HA seam)."""
        return er.async_get(self.hass)

    def _apply_camera_stream_health_tick(
        self, now, room_name: str, motion_sensors, mmwave_sensors,
        occupancy_sensors,
    ) -> None:
        """Camera input stream health S1 tick site (INV-STREAM).

        Promotes every dead-stream input into the shared exclusion set and
        schedules the stuck-signal NMs (HIGH page once the exclusion has
        lasted CAMERA_INPUT_STREAM_DEAD_NM_AFTER_S; LOW recovered on
        release). Kill switch False -> no promotion, no NM.
        """
        inputs = (
            list(motion_sensors or [])
            + list(mmwave_sensors or [])
            + list(occupancy_sensors or [])
        )
        # Review B-M1: the v3.5.1 camera override reads these person sensors
        # too; watch them so a dead stream cannot hold the room that way.
        dead, to_page, to_recover = self._camera_stream_health.evaluate(
            now, inputs, self.hass.states.get, self._camera_stream_registry,
            extra_inputs=self._camera_override_person_sensors(),
        )
        for _eid, (_cam, _since) in dead.items():
            self._exclusion_set.promote(
                CAMERA_STREAM_EXCLUSION_CLIENT, _eid,
                reason=f"{_cam} unavailable since {_since.isoformat()}",
            )
        # S2 discharge: the zone tier (occupancy substrate) is event-driven
        # and a frozen input sends no event, so tell it which inputs flipped
        # dead / live this tick; it re-reads those kinds through the getter.
        # The hold end (CAMERA_INPUT_STREAM_DEAD_HOLD_MAX_S) is a flip too:
        # a held input turns RELEASED with no event either.
        _dead_set = frozenset(dead)
        _expired_set = self._camera_stream_health.hold_expired_now
        # Review D-M1: an input held from t0 (unavailable with its camera)
        # that this tick confirms as an ordinary sensor outage (camera live)
        # turns off with no event either. (Its other exits need no flip: a
        # recovery is a state event, a dead camera is a dead flip.)
        _flipped = (
            (_dead_set ^ self._camera_stream_prev_dead)
            | (_expired_set ^ self._camera_stream_prev_expired)
            | self._camera_stream_health.newly_plain_now
        )
        self._camera_stream_prev_dead = _dead_set
        self._camera_stream_prev_expired = _expired_set
        if _flipped:
            self._notify_substrate_stream_flips(_flipped)
        self._fire_camera_hold_pages(now, room_name)
        if not (to_page or to_recover):
            return
        from .domain_coordinators import (  # noqa: PLC0415
            camera_stream_health as _csh,
        )
        from .domain_coordinators._stuck_signal_nm import (  # noqa: PLC0415
            fire_stuck_signal_recovered,
            stuck_signal_dispatch_ready,
            stuck_signal_notified,
        )
        tracker = self._camera_stream_health
        today = now.date().isoformat()
        for _eid, _cam, _since in to_page:
            # Ship 3b §6.6: a device in the twin owner's map is paged by the
            # owner; while the owner is not map-ready the page is deferred
            # (no latch is set, the candidate comes back next tick).
            if self._camera_stream_page_policy(_cam, now) != _csh.POLICY_PAGE:
                continue
            # Review D-L2 (caps 0): the owner already sent this device's
            # group S1 page (it paged before a CM reload, or the device was
            # in U): adopt it as this input's HIGH; no second one.
            _gkey = self._camera_stream_page_key(_cam)
            if stuck_signal_notified(
                CAMERA_STREAM_NM_KIND, (_csh.GROUP_S1_KEY, _gkey),
            ):
                tracker.adopt_group_s1(_eid, today, _gkey)
                continue
            if not stuck_signal_dispatch_ready(self.hass):
                continue  # review B-L6: NM off: no task; re-offered next tick
            tracker.begin_send(CAMERA_STREAM_NM_KIND, _eid)
            self.hass.async_create_task(_csh.send_page_and_mark(  # noqa: untracked-ok
                self.hass, tracker, _eid, today,
                kind=CAMERA_STREAM_NM_KIND,
                key=(room_name, _eid),
                diagnosis=(
                    f"room {room_name}: input {_eid} no longer counts; its "
                    f"camera {_cam} has been unavailable since "
                    f"{_since.isoformat()}"
                ),
                remedy="restart the camera app or stream (homelab watchdog)",
                title_override=f"Camera stream dead: {room_name}",
                exclusion_engaged=True,
                severity="HIGH",
            ))
        for _eid, _cam in to_recover:
            _gkey = tracker.pop_adopted_group_s1(_eid)
            if (
                _cam
                and self._camera_stream_page_policy(_cam, now)
                == _csh.POLICY_SUPPRESS
            ):
                continue  # in the owner's map: the owner sends the LOW
            _msg = (
                f"room {room_name}: input {_eid} counts again "
                f"(camera {_cam or 'stream'} back)"
            )
            self.hass.async_create_task(fire_stuck_signal_recovered(  # noqa: untracked-ok
                self.hass,
                kind=CAMERA_STREAM_NM_KIND,
                key=(room_name, _eid),
                message=_msg,
            ))
            if _gkey:
                # Review D-L2: this room owns the adopted group page's end.
                self.hass.async_create_task(fire_stuck_signal_recovered(  # noqa: untracked-ok
                    self.hass,
                    kind=CAMERA_STREAM_NM_KIND,
                    key=(_csh.GROUP_S1_KEY, _gkey),
                    message=_msg,
                ))

    async def _async_attach_camera_hold_store(self) -> None:
        """Attach the persisted S2 hold-page latches to this room's tracker
        (CAMERA-STREAM-RECOVERY-LOW-MISSING-1). Fail-open: RAM only."""
        try:
            from .domain_coordinators import (  # noqa: PLC0415
                camera_stream_health as _csh,
            )
            store = await _csh.async_get_hold_paged_store(self.hass)
            # Review B-M1: keyed by the stable config entry_id, not the name.
            self._camera_stream_health.attach_hold_store(
                store, self.entry.entry_id,
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "camera hold-page store attach failed (RAM only)", exc_info=True,
            )

    def _fire_camera_hold_pages(self, now, room_name: str) -> None:
        """S2 hold-release page (operator 2026-11-14): once a dead camera
        passes the first positive hold cap its inputs are released, and a
        camera dead that long is a hardware or host failure, not a normal
        outage (audit: ordinary outages end within 6.3 min). ONE HIGH page
        per camera per outage (key = camera, shared by every room; the
        per-day latch is cleared by the LOW recovery), LOW when it streams
        again."""
        pages = list(self._camera_stream_health.hold_pages)
        recoveries = list(self._camera_stream_health.hold_recoveries)
        if not (pages or recoveries):
            return
        from .domain_coordinators import (  # noqa: PLC0415
            camera_stream_health as _csh,
        )
        from .domain_coordinators._stuck_signal_nm import (  # noqa: PLC0415
            stuck_signal_dispatch_ready,
        )
        tracker = self._camera_stream_health
        today = now.date().isoformat()
        for _own_cam, _since, _cap in pages:
            # Ship 3b §6.6: owner-mapped devices page through the owner; a
            # deferred page sets no latch. The page key is the PURE
            # page_camera_key (the Frigate camera of a W1-paired device),
            # so a room page and an owner page of one camera share a key.
            if self._camera_stream_page_policy(_own_cam, now) != _csh.POLICY_PAGE:
                continue
            if not stuck_signal_dispatch_ready(self.hass):
                continue  # review B-L6: NM off: no task; re-offered next tick
            _cam = self._camera_stream_page_key(_own_cam)
            _mins = int((now - _since).total_seconds() // 60)
            tracker.begin_send(CAMERA_STREAM_NM_KIND_HOLD_RELEASED, _own_cam)
            self.hass.async_create_task(_csh.send_page_and_mark(  # noqa: untracked-ok
                self.hass, tracker, _own_cam, today, page_key=_cam,
                kind=CAMERA_STREAM_NM_KIND_HOLD_RELEASED,
                key=(_cam,),
                diagnosis=(
                    f"camera {_cam} has been dead for {_mins} min (unavailable "
                    f"since {_since.isoformat()}): hardware or host failure, "
                    f"not a normal outage. Its inputs no longer hold occupancy "
                    f"or the census (hold cap {int(_cap)} s; seen by room "
                    f"{room_name})."
                ),
                remedy=(
                    "check the camera's power / network and its NVR or "
                    "kiosk host"
                ),
                title_override=f"Camera dead {_mins} min: {_cam}",
                exclusion_engaged=True,
                severity="HIGH",
            ))
        for _cam in recoveries:
            if self._camera_stream_page_policy(_cam, now) == _csh.POLICY_SUPPRESS:
                tracker.finish_hold_recovery(_cam, True)  # owner sends the LOW
                continue  # in the owner's map: the owner sends the LOW
            # Fix-up A-MEDIUM: keeps the latch if NM could not take the LOW.
            self.hass.async_create_task(_csh.send_hold_recovery_and_mark(  # noqa: untracked-ok
                self.hass, tracker, _cam,
                f"camera {_cam} streams again; its inputs count again",
            ))

    def camera_input_stream_unavailable_held(self, input_eid: str) -> bool | None:
        """Review D-M1 getter: None = not this room's resolved input; True =
        the input reads ``unavailable`` and no tick has seen its camera live
        in this episode (held from t0, not off)."""
        return self._camera_stream_health.is_unavailable_held(input_eid)

    def camera_input_room_quarantined(self, input_eid: str) -> bool | None:
        """Review D-L2 getter: True iff this room's exclusion set currently
        quarantines the input (any client); None otherwise (no opinion)."""
        try:
            return True if self._exclusion_set.is_excluded(input_eid) else None
        except Exception:  # noqa: BLE001
            return None

    def camera_input_room_stuck_excluded(self, input_eid: str) -> bool | None:
        """P3-D8 getter (crossing ledger anchor). True iff this room's
        exclusion set currently excludes the input under one of the stuck
        clients ``CROSSING_VISION_ANCHOR_STUCK_CLIENTS`` (P22 continuous-on,
        chatter promoted in act mode, duty-cycle promoted). Never the
        camera-stream client, never the label map (``get_stuck_sensor_kinds``
        labels a sleeper's duty cycle and shadow chatter without excluding
        them). Review D-M1: ``p22_continuous`` does not count while the house
        state is in ``CROSSING_VISION_ANCHOR_P22_HOLD_STATES`` (a still
        sleeper on a radar), read as ``_d2_house_state_allows`` reads it.
        False = this room lists the input (motion / presence / occupancy)
        and does not stuck-exclude it, or the read failed; None = not this
        room's input (no opinion). The house wrapper releases only when every
        room with an opinion says True (review D-L1)."""
        try:
            from . import const as _const  # noqa: PLC0415

            clients = self._exclusion_set.clients_for(input_eid) & set(
                _const.CROSSING_VISION_ANCHOR_STUCK_CLIENTS
            )
            if "p22_continuous" in clients:
                hs = self._house_state_value()
                # Unknown house state (no manager / presence, e.g. at boot)
                # fails CLOSED: P22 keeps holding (orchestrator 2026-11-15).
                if hs is None or hs in set(
                    _const.CROSSING_VISION_ANCHOR_P22_HOLD_STATES
                ):
                    clients.discard("p22_continuous")
            if clients:
                return True
            listed = set()
            for key in (CONF_MOTION_SENSORS, CONF_MMWAVE_SENSORS, CONF_OCCUPANCY_SENSORS):
                listed.update(self._get_config(key, []) or [])
            return False if input_eid in listed else None
        except Exception:  # noqa: BLE001 - fails toward holding
            return False

    def _house_state_value(self) -> str | None:
        """House state string, read exactly as ``_d2_house_state_allows``
        reads it (coordinator manager -> presence ``house_state``); None
        when there is no manager / presence or the read fails."""
        try:
            mgr = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
            if mgr is None:
                return None
            presence = getattr(mgr, "coordinators", {}).get("presence")
            if presence is None:
                return None
            return getattr(presence, "house_state", "") or None
        except Exception:  # noqa: BLE001
            return None

    def _camera_override_live_person_sensors(self) -> list[str]:
        """Override person sensors minus those whose own camera stream is
        dead (S1 client ``camera_stream_dead`` only, review D-M1). P22 /
        duty-cycle / chatter exclusions are deliberately NOT applied: the
        v3.5.1 override reads those sensors raw, as on develop."""
        return [
            s for s in self._camera_override_person_sensors()
            if CAMERA_STREAM_EXCLUSION_CLIENT
            not in self._exclusion_set.clients_for(s)
        ]

    def _camera_stream_device_registry(self):
        """Device registry for the ship 3b page key (HA seam)."""
        from homeassistant.helpers import device_registry as dr  # noqa: PLC0415
        return dr.async_get(self.hass)

    def _camera_stream_page_policy(self, camera_eid: str, now) -> str:
        """Ship 3b §6.6: may this room page / recover for the camera's own
        device (the twin owner's map decides; never the pure pairing)?
        Never raises (no answer = page, as before 3b)."""
        from .domain_coordinators import (  # noqa: PLC0415
            camera_stream_health as _csh,
        )
        try:
            device = _csh.camera_device_for_entity(
                self._camera_stream_registry(), camera_eid,
            )
            return _csh.room_page_policy(self.hass, device, now)
        except Exception:  # noqa: BLE001
            return _csh.POLICY_PAGE

    def _camera_stream_page_key(self, own_camera: str) -> str:
        """The pure ``page_camera_key`` of the camera's own device (falls
        back to the own camera: no device registry / unresolved)."""
        from .domain_coordinators import (  # noqa: PLC0415
            camera_stream_health as _csh,
        )
        try:
            registry = self._camera_stream_registry()
            getter = getattr(self, "_camera_stream_device_registry", None)
            try:
                dreg = getter() if callable(getter) else None
            except Exception:  # noqa: BLE001
                dreg = None
            device = _csh.camera_device_for_entity(registry, own_camera)
            return _csh.page_camera_key(registry, dreg, device) or own_camera
        except Exception:  # noqa: BLE001
            return own_camera

    def _camera_override_person_sensors(self) -> list[str]:
        """Person sensors the v3.5.1 camera override reads for this room's
        area (camera manager). One lookup for the override block and the
        camera stream health tick (shared with the ship 3b owner's watched
        set: ``camera_stream_health.camera_override_person_sensors``). Never
        raises; [] on any miss."""
        try:
            from .domain_coordinators.camera_stream_health import (  # noqa: PLC0415
                camera_override_person_sensors,
            )
            return camera_override_person_sensors(self.hass, self._get_room_area())
        except Exception:  # noqa: BLE001 — never break the room tick
            _LOGGER.debug(
                "camera override person sensor lookup raised (swallowed)",
                exc_info=True,
            )
            return []

    def camera_input_stream_dead(self, input_eid: str) -> bool | None:
        """THE camera input stream health getter (plan S1; read by S2 zone /
        fan recheck / census and any later NVR-witness layer, never
        re-derived elsewhere).

        Inputs = the room's motion / presence / occupancy lists plus the
        person sensors its camera override reads.
        ``None``: the input is not one of this room's inputs, or its device
        does not resolve to exactly one enabled camera entity (no opinion).
        ``True``: the input is excluded this tick because its camera entity
        has read ``unavailable`` past CAMERA_INPUT_STREAM_DEAD_GRACE_S.
        ``False``: resolved and counting (always False for a resolved input
        while CAMERA_INPUT_STREAM_HEALTH_ENABLED is False).
        """
        return self._camera_stream_health.is_dead(input_eid)

    def camera_input_stream_hold_expired(
        self, input_eid: str, census: bool = False,
    ) -> bool | None:
        """S2 hold getter: None = not this room's resolved input; True =
        dead AND its hold is over this tick (zone cap
        CAMERA_INPUT_STREAM_DEAD_HOLD_MAX_S, or with ``census`` the census
        cap CAMERA_INPUT_STREAM_DEAD_CENSUS_HOLD_MAX_S); False otherwise."""
        return self._camera_stream_health.is_hold_expired(input_eid, census)

    def camera_stream_hold_expired(
        self, camera_eid: str, census: bool = False,
    ) -> bool | None:
        """Camera-keyed form of ``camera_input_stream_hold_expired``."""
        return self._camera_stream_health.camera_hold_expired(camera_eid, census)

    def camera_stream_dead(self, camera_eid: str) -> bool | None:
        """Camera-keyed form of the getter above (same tick evaluation):
        None = this room does not watch that camera; True = an input of it
        is excluded this tick; False = watched and live."""
        return self._camera_stream_health.camera_is_dead(camera_eid)

    def _notify_substrate_stream_flips(self, flipped) -> None:
        """Ask the occupancy substrate to re-read the kinds of inputs whose
        dead-stream answer changed (S2 discharge). Never raises."""
        try:
            substrate = self.hass.data.get(DOMAIN, {}).get("occupancy_substrate")
            if substrate is None:
                return
            self._camera_stream_rechecking = True
            substrate.recheck_entities(sorted(flipped))
        except Exception:  # noqa: BLE001 — never break the room tick
            _LOGGER.debug(
                "camera stream health substrate recheck raised (swallowed)",
                exc_info=True,
            )
        finally:
            self._camera_stream_rechecking = False

    def _substrate_edge_wants_refresh(self) -> bool:
        """S2 review B-L1: an edge the substrate dispatched while THIS
        room's tick runs its stream recheck needs no extra refresh (the
        room tier already decided this tick through S1)."""
        return not self._camera_stream_rechecking

    def camera_stream_health_snapshot(self) -> dict[str, Any]:
        """Display attributes for sensor.<room>_unavailable_entities."""
        return self._camera_stream_health.snapshot()

    @callback
    def _subscribe_camera_stream_registry_updates(self) -> None:
        """Clear the camera stream resolution cache on entity-registry
        updates. Unsub kept in _unsub_state_listeners (cleared on re-setup
        and on unload, __init__.py)."""
        try:
            from homeassistant.helpers.entity_registry import (  # noqa: PLC0415
                EVENT_ENTITY_REGISTRY_UPDATED,
            )
        except Exception:  # noqa: BLE001 — test stubs without the constant
            return
        health = self._camera_stream_health

        @callback
        def _on_registry_updated(_event) -> None:
            health.invalidate()

        self._unsub_state_listeners.append(
            self.hass.bus.async_listen(
                EVENT_ENTITY_REGISTRY_UPDATED, _on_registry_updated,
            )
        )
        # An update between the first tick and this subscription is caught
        # by rebuilding once now.
        health.invalidate()

    def _apply_chatter_tick(self, stuck_sensors: set[str], room_name: str) -> None:
        """STEP D2/D3 chatter tick-site block (extracted for testability).

        Contract (all invariants from PLANNING_sensor_health_surfacing.md
        §D2, §D3, §D6, plus fix-up round M-A1 / B-LOW-2 / B-LOW-4):

        * Mode-resolved via ``_chatter_mode()`` (off / shadow / act).
          "off" -> zero promotions (INV-CHATTER-4). D7 fix-up F3
          retired the legacy ``_chatter_quarantine_enabled()`` helper —
          the Select's "off" option is now the single operator kill
          switch (see the retirement note on ``_chatter_mode``).
          B-LOW-4: on a True->False flip, immediately
          fire recovered-NM for each previously-latched (kind='chatter',
          entity) pair to discharge the per-day latch — otherwise the
          latch would stay armed and a legitimate future chatter would
          be silently suppressed until midnight.
        * Release-before-promote (D3 first, D2 second). A released
          entity gets its exclusion released, the D5 surface set
          discards it, and — B-LOW-2 — ``_stuck_sensor_kinds`` is
          popped ONLY when no OTHER client still promotes it (chatter
          release must not blank the label for a still-stuck-dutycycle
          sensor).
        * M-A1 per-day latch: ``fire_stuck_signal(kind='chatter', ...)``
          is scheduled at most ONCE per (chatter, room, entity) per
          day via ``_chatter_nm_fired`` — the per-tick task-spam pattern
          STUCK-1 removed 2026-08-13. Discharged on release AND on
          kill-switch True->False flip.
        """
        # D7 (2026-08-19): mode replaces the bare enabled/disabled
        # branch. Precedence: off short-circuits (byte-identical to
        # kill-switch-off pre-D7); shadow runs detection+surface but
        # skips the fusion promote; act promotes as before.
        mode = self._chatter_mode()
        enabled = mode != "off"

        # F2 fix-up (2026-08-19): release-on-act-flip runs FIRST so
        # its per-entity `_chatter_nm_fired.discard` clears the latch
        # keys BEFORE `_discharge_chatter_latches` sweeps the residual
        # set. Result: exactly one recovered-NM per (chatter, room,
        # entity) per transition. Previously the two paths overlapped
        # on act->off — same entity got 2 tasks + 2 log lines even
        # though the NM latch dedup made the actual NM a no-op.

        # D7 HIGH fix-up (2026-08-19): act->non-act (shadow OR off)
        # transition MUST release stale chatter exclusions this tick.
        # Otherwise a still-chattering sensor's exclusion never quiet-
        # releases (quiet requires ZERO edges, which a chatterer cannot
        # produce) and room occupancy stays suppressed indefinitely.
        # STEP-EXCLUDE-3 preserved: any concurrent stuck_dutycycle
        # promotion still holds.
        is_act_now = mode == "act"
        if self._chatter_act_last and not is_act_now:
            self._release_all_chatter_exclusions(room_name)
        self._chatter_act_last = is_act_now

        # B-LOW-4: kill-switch True->False discharge (mode->off transition).
        # By running AFTER the release helper, entities the helper just
        # discharged from `_chatter_nm_fired` are no longer in the set,
        # so this sweep only drains the residual latches (e.g. shadow-
        # mode WOULD-quarantine latches on shadow->off transition, or
        # stale keys the release couldn't reach because the entity had
        # dropped out of the exclusion set earlier this tick).
        if self._chatter_kill_switch_last and not enabled:
            self._discharge_chatter_latches(room_name)
        self._chatter_kill_switch_last = enabled

        if not enabled:
            # Kill switch off: still surface diagnostically (D5 stays
            # useful during dogfood) but do NOT promote into the shared
            # set and do NOT emit NM. INV-CHATTER-4 holds byte-identical.
            try:
                self._chattering_entities = set(
                    self._chatter_detector.chattering_entities(),
                )
            except Exception:  # noqa: BLE001
                self._chattering_entities = set()
            return

        # Auto-release first — a released entity may not need re-promotion
        # this tick if the storm stopped.
        released = self._chatter_detector.check_release()
        for _rel in released:
            self._exclusion_set.release("chatter", _rel)
            self._chattering_entities.discard(_rel)
            # B-LOW-2 fix-up: only pop the diagnostic-surface kind if
            # NO OTHER client still promotes this entity. A concurrent
            # stuck_dutycycle promotion would legitimately keep the
            # sensor labeled — blanking it is a diagnostic regression.
            if not self._exclusion_set.clients_for(_rel):
                self._stuck_sensor_kinds.pop(_rel, None)
            # Discharge the per-day chatter NM latch on release so a
            # legitimate re-flap after replacement fires cleanly.
            self._chatter_nm_fired.discard(("chatter", room_name, _rel))
            try:
                from .domain_coordinators._stuck_signal_nm import (  # noqa: PLC0415
                    fire_stuck_signal_recovered,
                )
                self.hass.async_create_task(fire_stuck_signal_recovered(  # noqa: untracked-ok
                    self.hass,
                    kind="chatter",
                    key=(_rel,),
                    message=(
                        f"room {room_name}: sensor {_rel} chatter "
                        f"released (quiet {int(CHATTER_RELEASE_QUIET_S)}s)"
                    ),
                ))
            except Exception:  # noqa: BLE001 — fail-open
                _LOGGER.debug(
                    "Room %s: chatter recovered-NM raise swallowed for %s",
                    room_name, _rel, exc_info=True,
                )

        # Promote currently-chattering entities into the shared set
        # (act mode) OR surface-only (shadow mode). Load-bearing D7
        # shadow-vs-act seam.
        chatter_current = self._chatter_detector.chattering_entities()
        self._chattering_entities = set(chatter_current)
        is_act = mode == "act"
        for _ceid in chatter_current:
            if is_act:
                # ACT: full quarantine — fusion excludes the vote.
                self._exclusion_set.promote(
                    "chatter", _ceid, reason="physics_violation",
                )
                stuck_sensors.add(_ceid)
            # SHADOW: DO NOT promote; DO NOT add to stuck_sensors —
            # occupancy fusion is byte-identical to no-chatter.
            # Chatter kind label wins over dutycycle/continuous
            # (chatter = hardware fault, more actionable).
            self._stuck_sensor_kinds[_ceid] = "chatter"
            # M-A1: per-day NM latch — schedule the async_create_task
            # ONLY on the first day-tick after promotion. Prevents the
            # per-tick write-flood STUCK-1 removed 2026-08-13.
            _nm_key = ("chatter", room_name, _ceid)
            if _nm_key in self._chatter_nm_fired:
                continue
            self._chatter_nm_fired.add(_nm_key)
            _detail = self._chatter_detector.chatter_detail(_ceid)
            _n = _detail.get("sub_floor_events") if _detail else 0
            try:
                from .domain_coordinators._stuck_signal_nm import (  # noqa: PLC0415
                    fire_stuck_signal,
                )
                self.hass.async_create_task(fire_stuck_signal(  # noqa: untracked-ok
                    self.hass,
                    kind="chatter",
                    key=(_ceid,),
                    diagnosis=(
                        f"{_ceid}: {_n} sub-floor impossibility events "
                        f"in {int(CHATTER_OBSERVATION_WINDOW_S)}s window "
                        "— physically impossible for this device class; "
                        "hardware fault"
                    ),
                    remedy=(
                        f"Replace sensor {_ceid} — chatter pattern "
                        "indicates hardware fault"
                    ),
                    title_override=(
                        f"Chattering sensor: {room_name} — {_ceid}"
                        if is_act else
                        f"WOULD quarantine sensor (shadow): {room_name} "
                        f"— {_ceid}"
                    ),
                ))
            except Exception:  # noqa: BLE001 — fail-open
                _LOGGER.debug(
                    "Room %s: chatter stuck_signal NM raise swallowed "
                    "for %s",
                    room_name, _ceid, exc_info=True,
                )

    def _discharge_chatter_latches(self, room_name: str) -> None:
        """B-LOW-4 (2026-08-19): kill-switch True->False discharge.

        Suppression-needs-discharge: if the operator flips the chatter
        kill switch off while a chatter latch is armed, fire the paired
        recovered-NM so the per-day dedup in _stuck_signal_nm._LATCHES
        clears — otherwise a future re-enable + legitimate chatter is
        silently suppressed until calendar midnight.
        """
        drain = [k for k in list(self._chatter_nm_fired) if k[1] == room_name]
        for _kind, _rn, _eid in drain:
            self._chatter_nm_fired.discard((_kind, _rn, _eid))
            try:
                from .domain_coordinators._stuck_signal_nm import (  # noqa: PLC0415
                    fire_stuck_signal_recovered,
                )
                self.hass.async_create_task(fire_stuck_signal_recovered(  # noqa: untracked-ok
                    self.hass,
                    kind="chatter",
                    key=(_eid,),
                    message=(
                        f"room {_rn}: sensor {_eid} chatter latch "
                        "discharged (kill switch disabled)"
                    ),
                ))
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "Room %s: chatter discharge NM raise swallowed for %s",
                    _rn, _eid, exc_info=True,
                )
        # D2-LOW-1 (2026-08-19): removed a no-op `self._exclusion_set`
        # bare-attribute read that had an incorrect comment. The
        # attribute is initialised in __init__; a bare read is dead code.

    def _release_all_chatter_exclusions(self, room_name: str) -> None:
        """D7 HIGH fix-up (2026-08-19): release every chatter-client
        promotion this tick.

        Called on any act -> non-act (shadow OR off) mode transition so
        room occupancy immediately un-suppresses. Iterates the shared
        SensorExclusionSet.entities_for_client("chatter") and releases
        each. STEP-EXCLUDE-3 preserves any concurrent stuck_dutycycle
        or p22_continuous promotion.

        For each released entity: pops the diagnostic label only when
        no other client still promotes it (B-LOW-2 provenance guard),
        discharges _chatter_nm_fired, and fires the paired
        fire_stuck_signal_recovered so the per-day chatter latch clears
        (mirror of D3 auto-release semantics).
        """
        try:
            currently_chatter = self._exclusion_set.entities_for_client(
                "chatter",
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug(
                "Room %s: entities_for_client('chatter') raised (swallowed)",
                room_name, exc_info=True,
            )
            return
        for _eid in list(currently_chatter):
            self._exclusion_set.release("chatter", _eid)
            self._chattering_entities.discard(_eid)
            if not self._exclusion_set.clients_for(_eid):
                self._stuck_sensor_kinds.pop(_eid, None)
            self._chatter_nm_fired.discard(("chatter", room_name, _eid))
            try:
                from .domain_coordinators._stuck_signal_nm import (  # noqa: PLC0415
                    fire_stuck_signal_recovered,
                )
                self.hass.async_create_task(fire_stuck_signal_recovered(  # noqa: untracked-ok
                    self.hass,
                    kind="chatter",
                    key=(_eid,),
                    message=(
                        f"room {room_name}: sensor {_eid} chatter "
                        "exclusion released (mode flipped act -> non-act)"
                    ),
                ))
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "Room %s: chatter mode-flip recovered-NM raise swallowed "
                    "for %s", room_name, _eid, exc_info=True,
                )
        if currently_chatter:
            _LOGGER.info(
                "Room %s: released %d chatter exclusion(s) on mode flip "
                "act -> non-act", room_name, len(currently_chatter),
            )

    def _chatter_mode(self) -> str:
        """D7 (2026-08-19) — resolved operational MODE.

        Returns one of "off" / "shadow" / "act". The mode is the
        LOAD-BEARING shadow-vs-act seam: `_apply_chatter_tick` gates
        the fusion promote on ``self._chatter_mode() == 'act'`` so a
        SHADOW-mode chatterer is DETECTED + SURFACED + NM'd but its
        vote is NOT excluded.

        D7 fix-up B-MED-1/2 (2026-08-19): the module-const
        `CHATTER_QUARANTINE_ENABLED` still short-circuits to "off"
        (reviewed-code-change kill switch — safety bound). The
        rung-2 `CONF_CHATTER_QUARANTINE_ENABLED` toggle is RETIRED
        from this resolver — the CONF_CHATTER_MODE Select is now the
        single operator-facing kill switch (mode="off" IS the disable
        UI). This ends the two-mechanism drift where a pre-D7 operator
        with the old bool False had no UI to recover from. Preserving
        the operator's disable intent is handled by `async_migrate_entry`
        (__init__.py), which flips CONF_CHATTER_MODE to "off" on any
        pre-D7 entry whose CONF_CHATTER_QUARANTINE_ENABLED was False.
        """
        try:
            from .const import (  # noqa: PLC0415
                CHATTER_QUARANTINE_ENABLED,
                CHATTER_MODE_OFF,
                CHATTER_MODES,
                DEFAULT_CHATTER_MODE,
            )
        except Exception:  # noqa: BLE001
            return "off"
        if not CHATTER_QUARANTINE_ENABLED:
            return CHATTER_MODE_OFF
        try:
            # S3a (CHATTER-MODE-SELECT-NOT-WIRED-1): the operator's select
            # lives on the INTEGRATION entry; read it there first (CM entry
            # and the default are the fallbacks). `nm_cycle_a_knob` read the
            # CM entry only, so the select never reached the rooms.
            from .domain_coordinators._nm_cycle_a import (  # noqa: PLC0415
                chatter_mode_option,
            )
            mode = chatter_mode_option(self.hass)
            if isinstance(mode, str) and mode in CHATTER_MODES:
                return mode
            return DEFAULT_CHATTER_MODE
        except Exception:  # noqa: BLE001
            return DEFAULT_CHATTER_MODE

    # D7 fix-up F3 (2026-08-19): `_chatter_quarantine_enabled()` DELETED.
    # It was retired by B-MED-1/2 (single-kill-switch UI via
    # `select.ura_chatter_mode` "off" option); after that, the only
    # remaining references were in the test-extract wanted-set — dead
    # production code. `_chatter_mode()` is the sole resolver now.

    def _stuck_exclusion_enabled(self) -> bool:
        """STUCK-SENSOR-1 D1 predicate (1): AND-composed kill switches.

        Rung 1 module const AND rung 2 options-flow toggle. Either False
        disables the promotion; behaviour reverts to pre-cycle notify-only.
        """
        if not STUCK_EXCLUSION_ENABLED:
            return False
        try:
            from .domain_coordinators._nm_cycle_a import (  # noqa: PLC0415
                nm_cycle_a_knob,
            )
            return bool(nm_cycle_a_knob(
                self.hass,
                CONF_STUCK_SENSOR_EXCLUSION_ENABLED,
                DEFAULT_STUCK_SENSOR_EXCLUSION_ENABLED,
            ))
        except Exception:  # noqa: BLE001 — fail-safe (default enabled)
            return DEFAULT_STUCK_SENSOR_EXCLUSION_ENABLED

    def _dutycycle_notify_warn_on_enter(
        self, sensor: str, room_name: str,
    ) -> bool:
        """RECORDER-BLOAT-LOGFLOOD-1 (2026-08-21) — edge-triggered WARN
        for the "duty-cycle stuck — NOTIFY-ONLY" line. Thin adapter over
        ``_dutycycle_notify.notify_warn_on_enter`` so the real logic is
        hermetically testable without the full HA import graph."""
        from .domain_coordinators._dutycycle_notify import (  # noqa: PLC0415
            notify_warn_on_enter,
        )
        return notify_warn_on_enter(
            self._dutycycle_notify_active, sensor, room_name, _LOGGER,
        )

    def _dutycycle_notify_release(
        self, current_notify: set[str], room_name: str,
    ) -> set[str]:
        """RECORDER-BLOAT-LOGFLOOD-1 — release-edge scan. Thin adapter."""
        from .domain_coordinators._dutycycle_notify import (  # noqa: PLC0415
            notify_release,
        )
        return notify_release(
            self._dutycycle_notify_active, current_notify, room_name, _LOGGER,
        )

    def _promote_dutycycle_to_exclusion(
        self, sensor: str, now: datetime,
    ) -> bool:
        """STUCK-SENSOR-1 D1 — the four AND-composed promotion predicates.

        Returns True iff a duty-flagged sensor should be added to the
        room's `stuck_sensors` exclusion set THIS TICK. See
        docs/planning/PLANNING_stuck_sensor_consequence.md §D1 for the
        derivation of each predicate.

        Predicates (all must hold):
          (1) STUCK_EXCLUSION_ENABLED (const) AND
              CONF_STUCK_SENSOR_EXCLUSION_ENABLED (options) both True.
          (2) `_d2_house_state_allows()` True (i.e., house NOT in
              SLEEP / WAKING / HOME_NIGHT). INV-STUCK-2 comfort guard.
          (3) ≥1 entity in `_effective_corroborators_last_tick`. Empty
              set = notify-only stays (INV-STUCK-2; matches the
              AUDIT_away_transition no-corroborator class).
          (4) Every effective corroborator reads OFF AND has been OFF
              for ≥ CORROBORATOR_DISAGREE_S seconds (per-entity
              wallclock timestamp maintained by `_detect_duty_cycle_stuck`).
        """
        # BED-SENSOR-P22-STILL-HOLDER-1 review B-M1: a bed the P22 bed rule
        # exempts this tick (sleep family or the post-sleep grace, which
        # runs in home_day where predicate (2) passes) is never promoted.
        if sensor in (getattr(self, "_p22_bed_exempt", None) or {}):
            return False
        # (1) kill switches.
        if not self._stuck_exclusion_enabled():
            return False
        # (2) sleep-doctrine defer.
        if not self._d2_house_state_allows():
            return False
        # (3) at least one wired corroborator.
        corroborators = self._effective_corroborators_last_tick or []
        if not corroborators:
            return False
        # (4) every corroborator OFF AND OFF for ≥ CORROBORATOR_DISAGREE_S.
        for c in corroborators:
            try:
                if self._is_sensor_on(c):
                    return False
                last_fire = self._last_corroborator_fire.get(c)
                if last_fire is None:
                    # No baseline observed yet — treat as still-in-window
                    # (fail-safe: refuse to exclude on cold state).
                    return False
                if (now - last_fire).total_seconds() < CORROBORATOR_DISAGREE_S:
                    return False
            except Exception:  # noqa: BLE001 — fail-safe
                return False
        return True

    def _evaluate_mmwave_demoted_latch(
        self, room_name: str, motion_detected: bool,
        presence_detected: bool, radar_sole: bool | None = None,
        motion_witness_detected: bool | None = None,
    ) -> None:
        """Clear the D2 flap-protection latch on any recovery signal.

        Clear conditions (per Reviewer B + C latch spec):
          - mmWave reads off (clean edge — presence_detected False)
          - PIR motion fires (fan-immune witness on — see
            D2-PIR-STAMP-FOLLOWS-FAN-IMMUNE-WITNESS-1; the raw
            ``motion_detected`` bit can include a radar-derived motion
            tick that a fan can fake, so we require witness evidence
            via ``_fan_immune_motion_witness_on`` here)
          - BLE person arrives in room
          - Fan turns off (tracker._fan_on_since drops the room)
        """
        if not getattr(self, "_mmwave_demoted_latch", False):
            return
        reason: str | None = None
        if capability_routing_enabled():
            # D2 (OCCUPANCY-SOURCE-FOLLOWS-CAPABILITY-1): clear when the
            # tick is not capability radar-sole (a radar filed outside
            # presence_sensors keeps the latch instead of clearing on
            # presence_detected=False every tick).
            if not radar_sole:
                reason = "radar_absent"
        elif not presence_detected:
            reason = "mmwave_off"
        # D2-PIR-STAMP-FOLLOWS-FAN-IMMUNE-WITNESS-1: a fan-faked radar
        # motion bit must NOT clear the latch — require an actual
        # fan-immune witness. Callers that don't pass the explicit
        # bool fall back to the legacy raw motion_detected to preserve
        # existing semantics for direct callers.
        if motion_witness_detected is None:
            pir_fire = motion_detected
        else:
            pir_fire = bool(motion_witness_detected)
        if reason is None and pir_fire:
            reason = "pir_motion"
        elif reason is None:
            # BLE person in room?
            try:
                person_coord = self.hass.data.get(DOMAIN, {}).get(
                    "person_coordinator",
                )
                if person_coord is not None:
                    persons = person_coord.get_persons_in_room(
                        room_name,
                    ) or []
                    if persons:
                        reason = "ble_person"
            except Exception:  # noqa: BLE001 — defensive
                pass
        if reason is None:
            # Fan off in room?
            try:
                mgr = self.hass.data.get(DOMAIN, {}).get(
                    "coordinator_manager",
                )
                presence = (
                    getattr(mgr, "coordinators", {}).get("presence")
                    if mgr is not None else None
                )
                if presence is not None and hasattr(
                    presence, "tracker_for_room",
                ):
                    tracker = presence.tracker_for_room(room_name)
                    if tracker is not None:
                        fan_since = getattr(
                            tracker, "_fan_on_since", {},
                        ) or {}
                        if room_name not in fan_since:
                            reason = "fan_off"
            except Exception:  # noqa: BLE001 — defensive
                pass
        if reason is not None:
            self._mmwave_demoted_latch = False
            _LOGGER.info(
                "Room %s: mmwave-fan demotion latch CLEARED (%s)",
                room_name, reason,
            )

    def _is_sensor_on(self, entity_id: str) -> bool:
        """Check if a binary sensor is on."""
        state = self.hass.states.get(entity_id)
        if state is None:
            return False
        if state.state in ("unavailable", "unknown"):
            _LOGGER.debug(
                "Sensor %s is %s - treating as off for room %s",
                entity_id, state.state,
                self.entry.data.get("room_name", "unknown"),
            )
            return False
        return state.state == "on"
    
    def _get_sensor_value(self, entity_id: str | None, default: Any = None) -> Any:
        """Get numeric sensor value with fallback."""
        if not entity_id:
            return default
        
        state = self.hass.states.get(entity_id)
        if state is None or state.state in ("unknown", "unavailable"):
            return default
        
        try:
            return float(state.state)
        except (ValueError, TypeError):
            return default
    
    def _get_room_area(self) -> str | None:
        """Return the HA area_id for this room.

        Reads CONF_AREA_ID from the room config entry (options override data).
        Returns None if no area is configured.
        """
        return self._get_config(CONF_AREA_ID)

    def _get_entities_in_area(self, area_id: str, domain: str) -> list[str]:
        """Entities of ``domain`` in ``area_id`` (HA precedence).

        SLEEP-GATE-LEAVES-MAIN-LIGHTS-ON-1 D3: entity area wins, else the
        device's area (most lights carry only a device area). Indexed
        registry helpers, no full-registry scan. URA's own entities are
        skipped.
        """
        if not area_id:
            return []
        from homeassistant.helpers import device_registry as dr  # noqa: PLC0415

        ent_reg = er.async_get(self.hass)
        dev_reg = dr.async_get(self.hass)
        found: dict[str, Any] = {}
        for entry in er.async_entries_for_area(ent_reg, area_id):
            found[entry.entity_id] = entry
        for device in dr.async_entries_for_area(dev_reg, area_id):
            for entry in er.async_entries_for_device(ent_reg, device.id):
                if entry.area_id is None:
                    found.setdefault(entry.entity_id, entry)
        return [
            entity_id
            for entity_id, entry in found.items()
            if entry.domain == domain and entry.platform != DOMAIN
        ]
    
    def _calculate_device_counts(self, area_id: str) -> dict[str, Any]:
        """Calculate device counts in area."""
        counts = {
            "lights_on": 0,
            "fans_on": 0,
            "switches_on": 0,
            "covers_open": 0,
            "covers_position_avg": 0,
        }
        
        if not area_id:
            return counts
        
        # Count lights (guard against removed entities)
        lights = self._get_entities_in_area(area_id, "light")
        counts["lights_on"] = sum(
            1 for light in lights
            if (s := self.hass.states.get(light)) is not None and s.state == "on"
        )

        # Count fans
        fans = self._get_entities_in_area(area_id, "fan")
        counts["fans_on"] = sum(
            1 for fan in fans
            if (s := self.hass.states.get(fan)) is not None and s.state == "on"
        )

        # Count switches
        switches = self._get_entities_in_area(area_id, "switch")
        counts["switches_on"] = sum(
            1 for switch in switches
            if (s := self.hass.states.get(switch)) is not None and s.state == "on"
        )

        # Count and average covers
        covers = self._get_entities_in_area(area_id, "cover")
        open_covers = 0
        total_position = 0
        cover_count = 0

        for cover in covers:
            state = self.hass.states.get(cover)
            if state is None:
                continue
            if state.state == "open":
                open_covers += 1
            if position := state.attributes.get("current_position"):
                total_position += position
                cover_count += 1
        
        counts["covers_open"] = open_covers
        counts["covers_position_avg"] = (
            total_position / cover_count if cover_count > 0 else 0
        )
        
        return counts
    
    def _resolve_room_switch_entity_id(self, suffix: str) -> str | None:
        """Resolve this room's control-switch entity_id for ``suffix``.

        ROOM-SWITCH-LOOKUP-BY-NAME-1 (2026-10-10): the switches are owned
        by this room's config entry and registered under unique_id
        ``{entry_id}_{suffix}`` (see entity.UniversalRoomEntity). Resolve
        via the entity registry — survives HA's double-prefix entity_id
        slug on new rooms and any operator rename. Fall back to the old
        name-built slug only if the registry lookup misses (legacy
        single-prefix installs). On total miss, WARN once per
        (entry, suffix) and return None.
        """
        cached = self._switch_entity_id_cache.get(suffix)
        if cached is not None and self.hass.states.get(cached) is not None:
            return cached
        # Registry resolution by unique_id — the durable identity.
        resolved: str | None = None
        unique_id = f"{self.entry.entry_id}_{suffix}"
        try:
            from homeassistant.helpers import entity_registry as er  # noqa: PLC0415
            registry = er.async_get(self.hass)
            resolved = registry.async_get_entity_id("switch", DOMAIN, unique_id)
        except Exception:  # noqa: BLE001 — never break the gate on a registry hiccup
            resolved = None
        if resolved is not None:
            self._switch_entity_id_cache[suffix] = resolved
            self._switch_entity_id_miss_count.pop(suffix, None)
            return resolved
        # Fallback: legacy single-prefix name-built id.
        room_slug = self.entry.data.get('room_name', 'unknown').lower().replace(' ', '_')
        fallback = f"switch.{room_slug}_{suffix}"
        # ROOM-OCCUPIED-ENTITY-REGISTRY-RESOLVE-1 rev 3 R3-4: counted,
        # logged last-resort fallback (not deleted; gated on this counter).
        try:
            from .room_entities import note_name_fallback_read  # noqa: PLC0415
            note_name_fallback_read(self.entry.entry_id, suffix, fallback)
        except Exception:  # noqa: BLE001
            pass
        if self.hass.states.get(fallback) is not None:
            self._switch_entity_id_cache[suffix] = fallback
            self._switch_entity_id_miss_count.pop(suffix, None)
            return fallback
        # Neither path resolved. Warn exactly once per suffix, on the
        # SECOND consecutive miss — tolerating the brand-new-room first-
        # refresh race where the switch platform has not yet set up.
        misses = self._switch_entity_id_miss_count.get(suffix, 0) + 1
        self._switch_entity_id_miss_count[suffix] = misses
        if misses == 2:
            _LOGGER.warning(
                "Room %s: control switch '%s' not found (unique_id=%s, "
                "fallback name=%s); using default gate semantics",
                self.entry.data.get('room_name'), suffix, unique_id, fallback,
            )
        return None

    def _get_room_switch_state(self, suffix: str) -> bool | None:
        """Check a room-level switch state. Returns None if switch not found."""
        entity_id = self._resolve_room_switch_entity_id(suffix)
        if entity_id is None:
            return None
        state = self.hass.states.get(entity_id)
        if state is None:
            # Entity renamed or disappeared since cache — invalidate once
            # and re-resolve from the registry.
            self._switch_entity_id_cache.pop(suffix, None)
            entity_id = self._resolve_room_switch_entity_id(suffix)
            if entity_id is None:
                return None
            state = self.hass.states.get(entity_id)
            if state is None:
                return None
        return state.state == "on"

    def _is_automation_enabled(self) -> bool:
        """Check if automation switch is enabled."""
        # v3.20.0: ManualModeSwitch ON disables ALL automation
        manual = self._get_room_switch_state("manual_mode")
        if manual is True:
            return False
        # Original automation switch check
        auto = self._get_room_switch_state("automation")
        if auto is None:
            return True  # Default to enabled if switch not found
        return auto

    def _is_cover_automation_enabled(self) -> bool:
        """Check if cover automation switch is enabled."""
        state = self._get_room_switch_state("cover_automation")
        if state is None:
            return True  # Default to enabled if switch not found
        return state

    def _is_ai_automation_enabled(self) -> bool:
        """Check if AI automation switch is enabled for this room.

        v3.21.0 D7: Per-room toggle for AI rules and automation chaining.
        Review fix R2-F11: Also respect ManualMode — if manual mode is ON,
        AI automation is disabled regardless of the AI toggle.
        """
        # ManualMode overrides everything
        manual = self._get_room_switch_state("manual_mode")
        if manual is True:
            return False
        state = self._get_room_switch_state("ai_automation")
        if state is None:
            return True  # Default to enabled if switch not found
        return state

    def _is_override_occupied(self) -> bool:
        """Check if OverrideOccupied switch forces room occupied."""
        return self._get_room_switch_state("override_occupied") is True

    def _is_override_vacant(self) -> bool:
        """Check if OverrideVacant switch forces room vacant."""
        return self._get_room_switch_state("override_vacant") is True
    
    async def _run_shared_space_failsafe(self, data: dict[str, Any]) -> None:
        """SHARED-SPACE-AUTO-OFF-FAILSAFE-1: hand this tick's occupancy to
        the shared-space night failsafe (called from the periodic block of
        ``_async_update_data``)."""
        await self.automation.check_scheduled_auto_off(
            data.get(STATE_OCCUPIED, False)
        )

    async def _async_update_data(self) -> dict[str, Any]:
        """Fetch data from sensors."""
        now = dt_util.now()
        data = {}
        
        # === Phase 1: Occupancy Detection ===
        # v3.2.3.2: Use _get_config for all sensor lists
        motion_sensors = self._get_config(CONF_MOTION_SENSORS, [])
        mmwave_sensors = self._get_config(CONF_MMWAVE_SENSORS, [])
        occupancy_sensors = self._get_config(CONF_OCCUPANCY_SENSORS, [])
        room_name = self.entry.data.get("room_name", "unknown")

        # BUG-001: Log unavailable sensors for diagnostics
        for sensor_list_name, sensor_list in [
            ("motion", motion_sensors),
            ("mmwave", mmwave_sensors),
            ("occupancy", occupancy_sensors),
        ]:
            for sensor in sensor_list:
                if sensor:
                    s = self.hass.states.get(sensor)
                    if s and s.state in ("unavailable", "unknown"):
                        _LOGGER.debug(
                            "Room %s: %s sensor %s is %s",
                            room_name, sensor_list_name, sensor, s.state,
                        )

        # === Fix #10: Sensor unavailability grace period ===
        all_sensors = [s for s in (motion_sensors + mmwave_sensors + occupancy_sensors) if s]
        all_unavailable = all_sensors and all(
            (st := self.hass.states.get(s)) is not None and st.state in ("unavailable", "unknown")
            for s in all_sensors
        )
        grace_hold = False
        if all_unavailable:
            if self._all_sensors_unavailable_since is None:
                self._all_sensors_unavailable_since = now
                _LOGGER.warning(
                    "Room %s: All %d sensors unavailable — holding occupancy state for %ds",
                    room_name, len(all_sensors), self._unavail_grace_seconds,
                )
            grace_elapsed = (now - self._all_sensors_unavailable_since).total_seconds()
            if grace_elapsed < self._unavail_grace_seconds:
                grace_hold = True
        else:
            self._all_sensors_unavailable_since = None

        # === Fix #9: Stuck sensor detection (before detection + trigger tracking) ===
        # S1: per-input run bookkeeping (off-gap tolerance for motion class).
        self._p22_stamp_tick(
            now, (motion_sensors, mmwave_sensors, occupancy_sensors),
        )

        # STUCK-SENSOR-1 D3 — persist (dirty-gated + 60s delayed-save).
        # HIGH-A1 fix-up (2026-08-13): the scheduler no-ops when the
        # (sensor_on_since, stuck_sensor_fired, today) snapshot is
        # unchanged, and routes through `Store.async_delay_save` so a
        # burst of state-changing ticks collapses to one write. Prior
        # per-tick `store.async_save` scheduling was a write-flood risk.
        # B-LOW-1: silent-re-engage-after-restart is intentional here —
        # engaged-set is not persisted (kill-switch flip / house-state
        # transitions re-derive it), only the underlying `_sensor_on_since`
        # + fired latches restore; a still-flapping mmwave will re-engage
        # exclusion on the next tick after restart without a "recovered"
        # NM for the pre-restart episode.
        self._schedule_stuck_state_save()

        # STUCK-SENSOR-1 D3 MED-1 restore-poisoning guard: filter the
        # P22 exclusion set to only sensors we have observed live-ON
        # post-restart AND after boot-settle has elapsed. A restored
        # 3h59m timestamp cannot instant-exclude at first post-restart
        # tick. On first live-ON observation, the sensor enters
        # `_post_restart_seen_on` and normal semantics resume.
        # STEP D1 — reset the shared per-tick exclusion set BEFORE any
        # writer populates it AND BEFORE the STUCK-SENSOR-1 D1 _prev_excluded
        # snapshot below (per §D1.1 ordering: reset_tick -> snapshot -> P22
        # -> STUCK-1 -> chatter). Byte-identity guarantee: with all three
        # clients quiet, the fusion output equals pre-cycle behaviour.
        self._exclusion_set.reset_tick()

        stuck_sensors = self._p22_stuck_sensor_set(now)
        # BED-SENSOR-P22-STILL-HOLDER-1 D4: the producer's set for this tick,
        # stored once for the display readers (before the duty-cycle loop
        # below adds its promotions to the local `stuck_sensors`).
        self._p22_last_tick_set = frozenset(stuck_sensors)
        # STEP D1 mirror: P22 promotions go into the shared set alongside
        # the local stuck_sensors alias (used unchanged by the STUCK-SENSOR-1
        # D1 recovered-NM scan below — per §D1.1 point 1 each writer keeps
        # its own bookkeeping authoritative).
        for _p22_eid in stuck_sensors:
            self._exclusion_set.promote(
                "p22_continuous", _p22_eid, reason="continuous_on",
            )
        # Reset the per-sensor kind labels each tick — a sensor no longer
        # stuck this tick must drop from the diagnostic surface.
        self._stuck_sensor_kinds = {}
        if stuck_sensors:
            for s in stuck_sensors:
                # A bed's run start is its cap-aware start (the P22 run clock
                # may have been reset by an unavailable tick).
                _p22_start = (
                    (getattr(self, "_p22_bed_start", None) or {}).get(s)
                    or self._sensor_on_since[s]
                )
                on_hours = (now - _p22_start).total_seconds() / 3600
                self._stuck_sensor_kinds[s] = "continuous"
                # D3 (review A-L1): a bed past the 12 h cap pages HIGH only
                # (once per day); it does not also send the MEDIUM
                # `continuous` page. Its label stays "continuous".
                if s in (getattr(self, "_p22_bed_capped", None) or ()):
                    self._emit_p22_bed_cap_for_tick(room_name, s, on_hours)
                else:
                    self._emit_p22_stuck_sensor_for_tick(room_name, s, on_hours)

        # STUCK-SENSOR-1 D1: reset per-tick exclusion set BEFORE the D2
        # loop populates it. `_dutycycle_excluded_last_tick` snapshots
        # the previous tick so we can fire paired recovered NMs below.
        # B-MED-1 fix-up (2026-08-13): reset the tick-scoped
        # "detector-ran-cleanly" flag to False. The release-edge scan
        # will run ONLY when the flag is True at the end of the try
        # block. Without this guard, a mid-detector exception would
        # leave `_dutycycle_excluded_now={}` and mass-release every
        # previously-engaged sensor (an empty engaged-set - prev-excluded
        # = every prev-excluded → recovery-NM storm + latch unlatch).
        self._d2_completed_cleanly = False
        _prev_excluded = set(self._dutycycle_excluded_last_tick)
        self._dutycycle_excluded_now = {}

        # === Stuck-Signal D2 (v5.35.0): Fix #9 duty-cycle variant ===
        # Continuous-on evades a flapping mmWave (Master Bedroom empty-
        # suite incident). The duty-cycle rule catches on-ratio anomalies
        # over a rolling window even when off-ticks reset _sensor_on_since.
        # Guarded by warm-up floor + PIR corroboration to prevent boot-
        # transient false-positives and legitimately noisy rooms. Fail-open:
        # any exception restores byte-identical Fix #9-only behavior.
        try:
            dc_stuck = self._detect_duty_cycle_stuck(
                now=now,
                motion_sensors=motion_sensors,
                mmwave_sensors=mmwave_sensors,
                occupancy_sensors=occupancy_sensors,
                room_name=room_name,
            )
            # RECORDER-BLOAT-LOGFLOOD-1: current-tick notify-only set for
            # edge-triggered release below.
            _current_notify: set[str] = set()
            for s in dc_stuck:
                if s in stuck_sensors:
                    # Continuous rule already caught this one; keep the
                    # existing kind label. Continuous rule DOES exclude.
                    continue
                # FIX 2 (B H-1) 2026-07-28: D2 is NOTIFY + DIAGNOSTIC ONLY.
                # Do NOT insert into stuck_sensors — a sleeping person is
                # ~100% mmWave duty cycle with zero PIR, and excluding
                # would vacate sleeping bedrooms (home_night trust gap).
                # Exclusion graduates in a later cycle behind a house-state
                # gate once the detector earns trust (stage-1 doctrine).
                self._stuck_sensor_kinds[s] = "dutycycle"
                # STUCK-SENSOR-1 D1: promote to exclusion iff all four
                # AND-composed predicates hold. Fail-safe: predicate
                # helper returns False on any exception — behaviour
                # reverts to pre-cycle notify-only for this sensor.
                _exclusion_engaged = self._promote_dutycycle_to_exclusion(s, now)
                if _exclusion_engaged:
                    stuck_sensors.add(s)
                    self._dutycycle_excluded_now[s] = now
                    # STEP D1 mirror (per §D1.1 point 2: lock-step with
                    # _dutycycle_excluded_now — one call site, both writes,
                    # no drift). STUCK-SENSOR-1's own book remains
                    # authoritative for the recovered-NM scan below.
                    self._exclusion_set.promote(
                        "stuck_dutycycle", s, reason="dutycycle_stuck",
                    )
                    _LOGGER.info(
                        "Room %s: Sensor %s duty-cycle stuck AND corroborator "
                        "disagreement (≥%ds) — EXCLUDED from occupancy "
                        "(D1 promotion)",
                        room_name, s, int(CORROBORATOR_DISAGREE_S),
                    )
                else:
                    # RECORDER-BLOAT-LOGFLOOD-1 (2026-08-21): edge-triggered
                    # WARN via helper (behavioural anchor for tests).
                    _current_notify.add(s)
                    self._dutycycle_notify_warn_on_enter(s, room_name)
                # M-3 fix-up: caller-side latch pre-check to avoid per-tick
                # task spam. `_stuck_signal_nm` still per-day-dedups the
                # NM itself; this just prevents scheduling redundant tasks.
                #
                # MED-A1 fix-up (2026-08-13): two DIFFERENT per-day latches
                # apply here to preserve the pre-cycle contract "1 dutycycle
                # STUCK NM per (room, sensor) per day" while ALSO carrying
                # the paired engage/release ("exclusion note") transitions:
                #   * `_stuck_sensor_fired` keyed ("dutycycle", ...) —
                #     the STUCK NM latch. Set on the FIRST detection of
                #     the day; NEVER discarded by a release edge (an
                #     engage → release → re-engage flap must NOT re-fire
                #     the underlying STUCK NM row).
                #   * `_stuck_excluded_fired` keyed ("dutycycle_excluded",
                #     ...) — the exclusion-engage note latch. Discarded
                #     by the release scan below so a subsequent engage
                #     re-emits the note (engage/release notes are per
                #     transition, not per day).
                _stuck_key = ("dutycycle", room_name, s)
                _fired_this_day = _stuck_key in self._stuck_sensor_fired
                _excl_key = ("dutycycle_excluded", room_name, s)
                _excl_note_pending = (
                    _exclusion_engaged
                    and _excl_key not in self._stuck_excluded_fired
                )
                if not _fired_this_day:
                    # First STUCK NM of the day for this (room, sensor).
                    self._stuck_sensor_fired.add(_stuck_key)
                    if _exclusion_engaged:
                        self._stuck_excluded_fired.add(_excl_key)
                    self.hass.async_create_task(_fire_stuck_sensor_nm(  # noqa: untracked-ok
                        self.hass, room_name, s, "dutycycle", None,
                        exclusion_engaged=_exclusion_engaged,
                    ))
                    # MED-2: exclusion_engaged flag propagates ONLY when
                    # True — pre-cycle fixture rows omit it entirely
                    # (byte-identity preserved).
                elif _excl_note_pending:
                    # STUCK NM already fired today (no re-emit — pre-cycle
                    # contract preserved); but this is a NEW engage-after-
                    # release edge in the same day, so fire an engagement
                    # note on the separate latch. Uses the recovered NM
                    # helper's shape at a fresh key so the notification
                    # channel receives an operator-visible engage message.
                    self._stuck_excluded_fired.add(_excl_key)
                    from .domain_coordinators._stuck_signal_nm import (  # noqa: PLC0415
                        fire_stuck_signal,
                    )
                    self.hass.async_create_task(fire_stuck_signal(  # noqa: untracked-ok
                        self.hass,
                        kind="dutycycle_excluded",
                        key=(room_name, s),
                        diagnosis=(
                            f"room {room_name}: sensor {s} exclusion "
                            f"re-engaged (corroborator quiet again)"
                        ),
                        exclusion_engaged=True,
                    ))
            # RECORDER-BLOAT-LOGFLOOD-1: release edge for the notify-only
            # WARN latch (behavioural anchor for tests).
            self._dutycycle_notify_release(_current_notify, room_name)
            # B-MED-1: reached only if the try body did NOT raise. Every
            # `_dutycycle_excluded_now` write above is now trustworthy,
            # so the release-edge scan is safe to run.
            self._d2_completed_cleanly = True
        except Exception:  # noqa: BLE001 — fail-open (Fix #9 unchanged)
            _LOGGER.debug(
                "Room %s: duty-cycle stuck detection raised (swallowed)",
                room_name, exc_info=True,
            )

        # STUCK-SENSOR-1 D2b: paired recovered NM on the RELEASE edge —
        # a sensor excluded on the previous tick that is no longer
        # excluded this tick (corroborator returned, house entered
        # sleep, or kill switch flipped).
        #
        # B-MED-1 fix-up (2026-08-13): ONLY runs when the D2 detector
        # completed cleanly this tick. A mid-detector exception would
        # otherwise leave `_dutycycle_excluded_now={}` (reset above,
        # before the try) and mass-release the entire previous engaged
        # set — spurious recovery-NM storm + latch unlatch.
        #
        # MED-A1 fix-up (2026-08-13): the release edge discards the
        # SEPARATE exclusion-note latch key
        # ("dutycycle_excluded", room, sensor), NOT the STUCK NM latch
        # ("dutycycle", room, sensor). The pre-cycle contract "1 stuck
        # NM per (room, sensor) per day" is preserved across flaps.
        if self._release_edge_scan_should_run():
            for _released in _prev_excluded - set(self._dutycycle_excluded_now):
                try:
                    from .domain_coordinators._stuck_signal_nm import (  # noqa: PLC0415
                        fire_stuck_signal_recovered,
                    )
                    self.hass.async_create_task(fire_stuck_signal_recovered(  # noqa: untracked-ok
                        self.hass,
                        kind="dutycycle_excluded",
                        key=(room_name, _released),
                        message=(
                            f"room {room_name}: sensor {_released} "
                            "exclusion released (corroborator returned "
                            "or sleep engaged)"
                        ),
                    ))
                    # Allow re-engage NOTE (not re-emit of the stuck NM)
                    # in same day: drop only the exclusion-note key.
                    self._stuck_excluded_fired.discard(
                        ("dutycycle_excluded", room_name, _released),
                    )
                except Exception:  # noqa: BLE001 — fail-open
                    _LOGGER.debug(
                        "Room %s: release-edge NM raise swallowed for %s",
                        room_name, _released, exc_info=True,
                    )
            self._dutycycle_excluded_last_tick = set(self._dutycycle_excluded_now)
        else:
            # B-MED-1: preserve last-tick engaged set so a transient
            # detector exception does not silently release exclusions.
            _LOGGER.debug(
                "Room %s: D2 detector did not complete cleanly this "
                "tick — preserving engaged exclusion set (%d sensors); "
                "no release NMs emitted.",
                room_name, len(_prev_excluded),
            )
            self._dutycycle_excluded_last_tick = _prev_excluded
            self._dutycycle_excluded_now = {
                s: now for s in _prev_excluded
            }
            # STEP D1.1 Reading A (byte-identity to shipped v5.75.0): on
            # the D2-raise codepath we DO NOT re-populate the
            # SensorExclusionSet mirror. reset_tick() already cleared the
            # set at tick start, and the D1 promotion loop above never
            # ran. Therefore this failure tick's fusion excludes ONLY the
            # P22 entities already promoted earlier — byte-identical to
            # the pre-cycle P22-only exclusion, per plan §D1.1 point 3.
            # Adding a compensating promote("stuck_dutycycle", ...) here
            # is the forbidden Reading B and is asserted against by
            # test_d2_raise_fusion_byte_identity_reading_a.

        # STEP D2/D3 — chatter client tick site.
        # Extracted to _apply_chatter_tick for testability (C-CRIT-2/3
        # de-hollow). See its docstring for the full contract: kill-switch
        # composition, §D1.1 ordering, M-A1 per-day NM latch, B-LOW-2
        # provenance-guarded kind pop, B-LOW-4 kill-switch-flip discharge.
        try:
            self._apply_chatter_tick(stuck_sensors, room_name)
        except Exception:  # noqa: BLE001 — fail-safe: chatter never breaks the tick
            _LOGGER.debug(
                "Room %s: chatter tick-site raised (swallowed)",
                room_name, exc_info=True,
            )

        # Camera input stream health S1 — an input whose own camera entity
        # has read `unavailable` past the grace stops counting (client
        # `camera_stream_dead`). After reset_tick (so it re-promotes every
        # tick) and before the fusion legs. Fail-open: a raise leaves this
        # tick with no stream promotion (pre-S1 fusion).
        try:
            self._apply_camera_stream_health_tick(
                now, room_name, motion_sensors, mmwave_sensors, occupancy_sensors,
            )
        except Exception:  # noqa: BLE001 — never break the room tick
            _LOGGER.debug(
                "Room %s: camera stream health tick raised (swallowed)",
                room_name, exc_info=True,
            )

        # Check motion (excluding stuck sensors) — STEP D1: every fusion
        # leg routes through _fusion_filter_active() so a single
        # extracted helper is the sole is_excluded() consumer (C-CRIT-1
        # de-hollow — testable + mutation-anchored).
        motion_detected = any(
            self._is_sensor_on(s)
            for s in self._fusion_filter_active(motion_sensors)
        )
        data[STATE_MOTION_DETECTED] = motion_detected

        presence_detected = any(
            self._is_sensor_on(s)
            for s in self._fusion_filter_active(mmwave_sensors)
        )
        data[STATE_PRESENCE_DETECTED] = presence_detected

        occupancy_detected = any(
            self._is_sensor_on(s)
            for s in self._fusion_filter_active(occupancy_sensors)
        )

        # Override detection to false during grace hold
        if grace_hold:
            motion_detected = False
            presence_detected = False
            occupancy_detected = False
            data[STATE_MOTION_DETECTED] = False
            data[STATE_PRESENCE_DETECTED] = False

        # Track which sensor triggered (after stuck filtering)
        if motion_detected and (not self.data or not self.data.get(STATE_MOTION_DETECTED)):
            for sensor in motion_sensors:
                if sensor and sensor in self._fusion_filter_active([sensor]) and self._is_sensor_on(sensor):
                    self._last_trigger_source = "motion"
                    self._last_trigger_entity = sensor
                    self._last_trigger_time = now
                    break

        if presence_detected and (not self.data or not self.data.get(STATE_PRESENCE_DETECTED)):
            for sensor in mmwave_sensors:
                if sensor and sensor in self._fusion_filter_active([sensor]) and self._is_sensor_on(sensor):
                    self._last_trigger_source = "presence"
                    self._last_trigger_entity = sensor
                    self._last_trigger_time = now
                    break

        if occupancy_detected:
            for sensor in occupancy_sensors:
                if sensor and sensor in self._fusion_filter_active([sensor]) and self._is_sensor_on(sensor):
                    if not motion_detected and not presence_detected:
                        self._last_trigger_source = "occupancy"
                        self._last_trigger_entity = sensor
                        self._last_trigger_time = now
                    break

        any_sensor_active = motion_detected or presence_detected or occupancy_detected

        # OCCUPANCY-SOURCE-FOLLOWS-CAPABILITY-1 D1b: per-tick capability
        # radar-sole bool over the fusion-filtered on-set of ALL three CONF
        # lists (empty under grace_hold, matching the zeroed detections).
        # Written on EVERY tick; trust gates read this, not the
        # occupancy_source LIST label.
        radar_sole = (
            False if grace_hold
            else self._radar_sole_on_set(
                motion_sensors, mmwave_sensors, occupancy_sensors,
            )
        )
        data[STATE_RADAR_SOLE_TICK] = radar_sole

        # Tier-3 D2 flap-protection: evaluate + apply the mmwave-demoted
        # latch. When latched, mmwave-sole activity cannot recreate
        # occupancy (post-demote the still-firing mmwave would flip us
        # back to occupied after debounce → immediate re-demote →
        # oscillation). Clear on any real recovery signal (mmwave off,
        # PIR fire, BLE person, fan off) via the helper.
        # D2-PIR-STAMP-FOLLOWS-FAN-IMMUNE-WITNESS-1: a fan-faked radar
        # motion bit (e.g. meross MS600) must not clear the latch; pass
        # the explicit witness-on bool so the pir_motion reason only
        # fires on a real fan-immune witness. Fail-closed on exception.
        motion_witness_detected = (
            False if grace_hold
            else self._fan_immune_motion_witness_on(motion_sensors)
        )
        self._evaluate_mmwave_demoted_latch(
            room_name, motion_detected, presence_detected,
            radar_sole=radar_sole,
            motion_witness_detected=motion_witness_detected,
        )

        # PATH-ALPHA D4 (phantom_retro): detector-INDEPENDENT retro-
        # phantom writer. Fires on a mmwave on→off edge when the
        # room's tracker has a recent CLEAN fan-off transition within
        # PHANTOM_RETRO_RELEASE_WINDOW_S AND the preceding fan-on
        # hold was ≥ PHANTOM_RETRO_MIN_HOLD_S. Observational only —
        # never touched by any actuation path (memory-ineligible
        # boundary, arch §8). Rate-bounded BY CONSTRUCTION via the
        # two module-constant windows above.
        try:
            _prev_presence = bool(
                (self.data or {}).get(STATE_PRESENCE_DETECTED, False)
            )
            if _prev_presence and not presence_detected:
                _mgr = self.hass.data.get(DOMAIN, {}).get(
                    "coordinator_manager",
                )
                _pres = (
                    getattr(_mgr, "coordinators", {}).get("presence")
                    if _mgr is not None else None
                )
                _tracker = (
                    _pres.tracker_for_room(room_name)
                    if _pres is not None
                    and hasattr(_pres, "tracker_for_room")
                    else None
                )
                _fan_off_map = getattr(_tracker, "_fan_off_at", None) or {}
                _entry = _fan_off_map.get(room_name)
                if _entry is not None:
                    _fan_off_ts, _fan_on_since = _entry
                    from .memory_writers import (  # noqa: PLC0415
                        write_phantom_retro,
                    )
                    _caps = {
                        "has_pir": bool(motion_sensors),
                        "has_ble": False,
                        "has_camera": False,
                    }
                    write_phantom_retro(
                        self.hass,
                        room_name=room_name,
                        fan_off_ts=_fan_off_ts,
                        mmwave_off_ts=now,
                        fan_on_since=_fan_on_since,
                        room_capabilities=_caps,
                    )
                    # Consume the entry so a subsequent mmwave flicker
                    # cannot double-write against the same fan-off.
                    _fan_off_map.pop(room_name, None)
        except Exception:  # noqa: BLE001 — defensive, observational only
            _LOGGER.debug(
                "D4 phantom_retro edge-check failed (non-fatal)",
                exc_info=True,
            )
        if getattr(self, "_mmwave_demoted_latch", False):
            if capability_routing_enabled():
                # D2 (OCCUPANCY-SOURCE-FOLLOWS-CAPABILITY-1): capability
                # radar-sole, so a radar filed outside presence_sensors
                # is suppressed too.
                mmwave_sole_here = radar_sole
            else:
                mmwave_sole_here = (
                    presence_detected
                    and not motion_detected
                    and not occupancy_detected
                )
            if mmwave_sole_here:
                any_sensor_active = False

        # ---- Substrate-gap canary (D4 — substrate re-subscribe cycle) ----
        self._check_substrate_gap(
            room_name, motion_sensors, mmwave_sensors, occupancy_sensors,
        )

        # === Fan-transition coincidence gate — CREATION suppressor ===
        # ---- Fan-transition coincidence gate (AUDIT probe 2026-08-01) ----
        #
        # Three-mechanism complementarity: the presence stack already has
        # (1) fan-recheck / fan_veto = actuation-side veto, and
        # (2) D2 mmwave-fan demotion = SUSTAIN gate. Neither covers the
        # CREATION direction — a mmwave-sole rising edge coincident with a
        # fan transition creates occupancy first, then gets demoted. This
        # gate covers exactly that one direction — CREATION only — leaving
        # sustain / actuation / recheck untouched.
        #
        # Predicate (all must hold):
        #   (a) FAN_TRANSITION_SUSPECT_WINDOW_S > 0     (kill switch)
        #   (b) any_sensor_active True this tick        (would-create)
        #   (c) not self._last_occupied_state           (creation, not sustain)
        #   (d) presence_detected AND not motion_detected AND not
        #       occupancy_detected                       (mmwave-sole)
        #   (e) (now - fan_last_transition[room]) <=
        #       FAN_TRANSITION_SUSPECT_WINDOW_S          (coincidence)
        #
        # When the gate fires, `any_sensor_active` is cleared so the
        # creation path (`data[STATE_OCCUPIED] = True`) does not execute
        # this tick. PIR/BLE/camera co-firing inside the window flunks
        # (d) and admits normally. An already-occupied room flunks (c)
        # — sustain is NEVER interrupted by this gate. Kill switch:
        # FAN_TRANSITION_SUSPECT_WINDOW_S = 0.0 disables the gate.
        #
        # HIGH-B1 fix-up: when the gate suppresses, we also set the
        # local flag `_fan_gate_suppressed` so the debounce fall-through
        # (~30 lines below) does NOT reset `_occupancy_first_detected`
        # or cancel the pending debounce refresh. Without this, a PIR
        # corroboration on the very next tick would restart the debounce
        # clock from zero — silently contradicting the "creation-only"
        # intent by adding latency to the corroborated re-admit.
        #
        # MED-B2 (same-tick event-ordering race): HA fires state_changed
        # events synchronously to listeners in subscription order. If
        # the room coordinator's mmWave-triggered refresh happens BEFORE
        # `_handle_fan_change` runs and stamps `_fan_last_transition`
        # for the same underlying tick, the gate will miss on THIS tick
        # (last_transition is stale / None). This is deliberate: the
        # sibling D2 sustain-demotion path backstops the miss on the
        # next cadence tick — three-mechanism complementarity (creation
        # gate + sustain demotion + actuation veto) means no single
        # ordering hole loses the phantom-suppression guarantee.
        _fan_gate_suppressed = False
        try:
            if (
                FAN_TRANSITION_SUSPECT_WINDOW_S > 0
                and any_sensor_active
                and not self._last_occupied_state
                and presence_detected
                and not motion_detected
                and not occupancy_detected
            ):
                mgr = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
                presence = (
                    getattr(mgr, "coordinators", {}).get("presence")
                    if mgr is not None else None
                )
                last_transition = None
                if presence is not None and hasattr(
                    presence, "get_fan_last_transition"
                ):
                    last_transition = presence.get_fan_last_transition(
                        room_name,
                    )
                if last_transition is not None:
                    delta = (now - last_transition).total_seconds()
                    if 0 <= delta <= FAN_TRANSITION_SUSPECT_WINDOW_S:
                        self._fan_transition_suppressed_count += 1
                        _LOGGER.debug(
                            "Room %s: fan-transition gate SUPPRESSED "
                            "mmwave-sole creation (Δt=%.2fs, window=%.1fs, "
                            "count=%d)",
                            room_name, delta,
                            float(FAN_TRANSITION_SUSPECT_WINDOW_S),
                            self._fan_transition_suppressed_count,
                        )
                        any_sensor_active = False
                        _fan_gate_suppressed = True
                        # Hierarchical memory (Stage 1) — record the
                        # suppression event as an adjudicated phantom
                        # (the gate IS the adjudicator: mmwave-sole
                        # rising edge coincident with fan transition).
                        try:
                            _db = self.hass.data.get(
                                DOMAIN, {},
                            ).get("database")
                            if _db is not None and hasattr(
                                _db, "log_memory_episode",
                            ):
                                _slug = (
                                    room_name or ""
                                ).lower().replace(
                                    " ", "_",
                                ).replace("-", "_")
                                # untracked-ok: memory-episode write is
                                # observational; failure is silent and
                                # never blocks the actuation gate.
                                self.hass.async_create_task(  # noqa: untracked-ok
                                    _db.log_memory_episode(
                                        node_id=f"room:{_slug}",
                                        episode_type=(
                                            "fan_transition_suppressed"
                                        ),
                                        adjudication="phantom",
                                        adjudicated_by=(
                                            "fan_transition_gate"
                                        ),
                                        attrs={
                                            "delta_s": delta,
                                            "window_s": float(
                                                FAN_TRANSITION_SUSPECT_WINDOW_S
                                            ),
                                            "count": (
                                                self._fan_transition_suppressed_count
                                            ),
                                            "house_state": (
                                                _read_house_state_str(
                                                    self.hass,
                                                )
                                            ),
                                        },
                                        source_ref=(
                                            "coordinator.py:fan_transition_gate"
                                        ),
                                    ),
                                )
                        except Exception:  # noqa: BLE001 — defensive
                            _LOGGER.debug(
                                "memory episode write failed "
                                "(non-fatal)", exc_info=True,
                            )
        except Exception:  # noqa: BLE001 — defensive: never let gate crash update
            # MED-B3: one-shot WARNING with exc_info on first crash per
            # boot (mirrors `_d2_no_pir_logged` sibling pattern);
            # subsequent errors log at DEBUG to avoid flood.
            if not self._fan_gate_error_logged:
                _LOGGER.warning(
                    "Room %s: fan-transition gate evaluation raised "
                    "(non-fatal, one-shot WARNING)",
                    room_name, exc_info=True,
                )
                self._fan_gate_error_logged = True
            else:
                _LOGGER.debug(
                    "Room %s: fan-transition gate evaluation raised "
                    "(non-fatal)",
                    room_name, exc_info=True,
                )

        # === Fan-transition coincidence gate — END ===

        # TODO (AUDIT probe 2026-08-01 §e): still_energy corroborator.
        # For LD2410-equipped rooms, phantom vs human separates cleanly on
        # still_energy distribution: phantom = tight low band (33-47,
        # CV 0.20, 60s-autocorr 0.86); human = high/wide (median 79,
        # CV 0.34, autocorr 0.16). The disabled per-unit still_energy
        # entities (`sensor.hlk_ld2410_{07cb,3616,aff4,bdbc}_still_energy`
        # / `_detection_distance`, `disabled_by: integration`) are the
        # required feed; enabling them is a config action handled outside
        # this build. Once enabled, add a rolling-median + autocorr
        # corroborator here to strengthen creation-time confidence for
        # LD2410 rooms.

        # === Fix #6: Entry debouncing (time-based) ===
        # Require sensors active for N seconds before confirming new entry.
        # When debounce blocks, schedule a follow-up refresh so we don't
        # wait for the 30s polling interval to confirm occupancy.
        if any_sensor_active:
            if not self._last_occupied_state:
                if self._occupancy_first_detected is None:
                    self._occupancy_first_detected = now
                elapsed = (now - self._occupancy_first_detected).total_seconds()
                if elapsed < self._occupancy_debounce_seconds:
                    _LOGGER.debug(
                        "Room %s: Occupancy debounce %.1f/%.1fs — waiting",
                        room_name, elapsed, self._occupancy_debounce_seconds,
                    )
                    any_sensor_active = False
                    # Schedule follow-up refresh after debounce expires
                    if self._debounce_refresh_unsub is None:
                        remaining = self._occupancy_debounce_seconds - elapsed + 0.05
                        self._debounce_refresh_unsub = async_call_later(
                            self.hass,
                            remaining,
                            self._debounce_refresh_callback,
                        )
                else:
                    # Debounce passed — cancel any pending follow-up
                    if self._debounce_refresh_unsub is not None:
                        self._debounce_refresh_unsub()
                        self._debounce_refresh_unsub = None
        else:
            # HIGH-B1: when the fan-transition gate cleared
            # any_sensor_active this tick, preserve any in-progress
            # debounce clock. Resetting `_occupancy_first_detected` and
            # cancelling `_debounce_refresh_unsub` here would restart
            # debounce from zero on the next tick's corroboration
            # (e.g. a PIR fire), silently adding latency that
            # contradicts the gate's "creation-only" intent.
            if not _fan_gate_suppressed:
                self._occupancy_first_detected = None
                if self._debounce_refresh_unsub is not None:
                    self._debounce_refresh_unsub()
                    self._debounce_refresh_unsub = None

        # Determine occupancy (any detection method)
        # Track which source is driving occupancy for sensor exposure
        data[STATE_BLE_PERSONS] = []
        if grace_hold:
            # Hold previous occupancy state during sensor unavailability grace
            data[STATE_OCCUPIED] = self._last_occupied_state
            data[STATE_TIMEOUT_REMAINING] = self._occupancy_timeout if self._last_occupied_state else 0
            data[STATE_OCCUPANCY_SOURCE] = "grace_hold" if self._last_occupied_state else "none"
        elif any_sensor_active:
            self._last_motion_time = now
            self._failsafe_fired = False  # Reset failsafe flag on genuine activity
            # ble-bleed-extend-corroboration A1: real body signal this
            # tick clears the BLE-only-hold anchor so the cap always
            # measures freshness FROM the last real corroboration,
            # never from session start.
            self._ble_only_hold_since = None
            self._ble_absent_since = None
            self._ble_grace_used = False
            data[STATE_OCCUPIED] = True
            data[STATE_TIMEOUT_REMAINING] = self._occupancy_timeout
            # Determine primary source
            if motion_detected:
                data[STATE_OCCUPANCY_SOURCE] = "motion"
                # Tier-3 D2: PIR-only motion timestamp for Invariant M
                # leg (e). Refreshed ONLY on true PIR fire — mmWave and
                # occupancy_sensor branches deliberately do NOT touch
                # this so mmwave can't self-confirm the staleness gate.
                #
                # D2-PIR-STAMP-FOLLOWS-FAN-IMMUNE-WITNESS-1: a radar-
                # derived motion bit (e.g. meross_lan MS600, which can
                # be faked by a fan) must NOT refresh this stamp or
                # the pir_stale leg (e) stays False forever and D2
                # cannot demote. Only stamp when at least one on
                # motion entity passes
                # fan_veto.is_fan_immune_motion_witness (capability +
                # device-model filter — same classifier used at
                # _d2_motion_sensors_present ~coordinator.py:2168).
                # Fail-closed: exception -> helper returns False ->
                # NOT stamped. STATE_OCCUPANCY_SOURCE="motion" is
                # intentionally unchanged (card constraint).
                self._last_motion_bit_time = now  # failsafe (legacy)
                if motion_witness_detected:
                    self._last_pir_motion_time = now
            elif presence_detected:
                data[STATE_OCCUPANCY_SOURCE] = "mmwave"
            else:
                data[STATE_OCCUPANCY_SOURCE] = "occupancy_sensor"

            # Update last occupied time when becoming occupied
            if not self._last_occupied_state:
                self._last_occupied_time = now
                self._became_occupied_time = now
        else:
            # Calculate timeout
            if self._last_motion_time:
                elapsed = (now - self._last_motion_time).total_seconds()
                remaining = max(0.0, self._occupancy_timeout - elapsed)
                data[STATE_TIMEOUT_REMAINING] = int(remaining)
                data[STATE_OCCUPIED] = remaining > 0

                # Keep last_occupied_time updated while still occupied
                if data[STATE_OCCUPIED]:
                    self._last_occupied_time = now
                    data[STATE_OCCUPANCY_SOURCE] = "timeout"
                else:
                    # P24 fix (2026-08-10): DO NOT clear _became_occupied_time
                    # here. If camera/BLE overrides rescue occupancy this
                    # tick, the failsafe timer must keep counting from the
                    # ORIGINAL session start (bug pre-fix: overrides reseeded
                    # to `now`, restarting the failsafe timer every motion
                    # timeout → override-held rooms never accumulated duration.
                    # Ziri Bathroom: 10.79h occupied, 1.10h max session).
                    # The snapshot + clear now happen AFTER overrides run —
                    # see the "TRUE VACANCY FINALIZE" block below.
                    data[STATE_OCCUPANCY_SOURCE] = "none"
            else:
                data[STATE_TIMEOUT_REMAINING] = 0
                data[STATE_OCCUPIED] = False
                data[STATE_OCCUPANCY_SOURCE] = "none"
                # P24 fix (2026-08-10): same deferred-clear as above.
        
        # Calculate time since last motion
        if self._last_motion_time:
            data[STATE_TIME_SINCE_MOTION] = int((now - self._last_motion_time).total_seconds())
        else:
            data[STATE_TIME_SINCE_MOTION] = None
        
        # Calculate time since last occupied
        if self._last_occupied_time:
            data[STATE_TIME_SINCE_OCCUPIED] = int((now - self._last_occupied_time).total_seconds())
        else:
            data[STATE_TIME_SINCE_OCCUPIED] = None

        # Max-active-duration failsafe: MOVED to after the BLE
        # override + "Always populate ble_persons" block (2026-08-10
        # P24 fix). Search "P24 FAILSAFE (moved after overrides)" for
        # the live code. The check now runs AFTER camera/BLE overrides
        # so override-held occupancy (Ziri Bathroom: 10.79h) can
        # accumulate the failsafe duration.

        # === v3.5.1: Camera extends room occupancy ===
        # If motion/mmWave have timed out but a camera in this room's area still
        # sees a person, override vacancy and keep the room occupied.
        # Fix #8: Skip camera override if failsafe just fired (prevents stuck camera defeating failsafe)
        # Camera input stream health (review B-M1, narrowed by D-M1): a
        # person sensor whose own camera stream is dead cannot hold the room
        # through this path. Only the S1 client is honoured here; P22 /
        # duty-cycle / chatter exclusions keep develop's override semantics
        # (the override reads those sensors raw).
        if not data.get(STATE_OCCUPIED) and not self._failsafe_fired:
            person_sensors = self._camera_override_live_person_sensors()
            for person_sensor in person_sensors:
                state = self.hass.states.get(person_sensor)
                if state and state.state == "on":
                    data[STATE_OCCUPIED] = True
                    data[STATE_OCCUPANCY_SOURCE] = "camera"
                    data[STATE_TIMEOUT_REMAINING] = self._occupancy_timeout
                    if not self._last_motion_time:
                        self._last_motion_time = now
                    # Ensure failsafe timer tracks camera-held occupancy
                    if self._became_occupied_time is None:
                        self._became_occupied_time = now
                    # HIGH-1: camera-visible person is real body
                    # corroboration; clear the BLE-only anchor
                    # so a camera→BLE handoff does not carry a
                    # stale motion-timeout clock into the cap.
                    self._ble_only_hold_since = None
                    self._ble_absent_since = None
                    self._ble_grace_used = False
                    if not self._last_occupied_state:
                        self._last_occupied_time = now
                    _LOGGER.debug(
                        "Room %s: Camera person sensor %s overrides vacancy — "
                        "person detected",
                        room_name,
                        person_sensor,
                    )
                    break

        # === v3.8.8: BLE/Bermuda extends room occupancy ===
        # If motion/mmWave/camera have timed out but person_coordinator knows
        # a tracked person is in this room via BLE, override vacancy.
        # Respects failsafe like camera override.
        # v3.8.9: Sparse BLE hardening — rooms using a shared scanner
        # (Tier 2 / CONF_SCANNER_AREAS) require recent motion/mmWave
        # confirmation. BLE alone cannot create occupancy for those rooms.
        if not data.get(STATE_OCCUPIED) and not self._failsafe_fired:
            person_coordinator = self.hass.data.get(DOMAIN, {}).get(
                "person_coordinator"
            )
            if person_coordinator:
                ble_persons = person_coordinator.get_persons_in_room(room_name)
                if ble_persons:
                    # BLE-LOCATION-QUALITY-1 D1: a present read closes an
                    # open absence grace (does NOT reset _ble_grace_used).
                    self._ble_absent_since = None
                    # Check if this room has direct BLE coverage (Tier 1)
                    # or shared/indirect coverage (Tier 2)
                    direct_ble = person_coordinator.is_room_direct_ble(
                        room_name
                    )

                    # ble_extend_not_create — CHAIN-ONLY admission
                    # (BLE-WARM-CREATE-1, 2026-08-10).
                    #
                    # BLE may EXTEND a motion-confirmed occupancy but
                    # NEVER CREATE one — for any room, direct or shared
                    # scanner. A cold room (no recent motion, chain
                    # broken) whose BLE flaps in/out from Bermuda noise
                    # must not strobe entry actions.
                    #
                    # History:
                    #   - v5.22.0 (2026-07-17) introduced a two-leg
                    #     admission: (a) CHAIN + (b) MOTION within
                    #     BLE_MOTION_CONFIRM_MULTIPLIER x occupancy_timeout.
                    #     Leg (b) was framed as a "handoff tick" bridge.
                    #   - 2026-08-10 measurement (Master Bathroom,
                    #     09:53:32 + 10:19:35 — reproducible on every
                    #     toilet visit via adjacent-room BLE bleed)
                    #     showed leg (b) was a CREATE, not a bridge:
                    #     `tier1_provenance` all-False, fresh
                    #     `became_occupied_time`, source='ble' on a
                    #     previously-vacant room. Adjudication
                    #     (kanban card BLE-WARM-CREATE-1):
                    #       * leg (b)'s handoff purpose is COVERED by
                    #         the chain leg — `_last_occupied_state` is
                    #         only mutated LATE in _async_update_data,
                    #         so at the timeout tick this read is still
                    #         True and the chain leg admits;
                    #       * the still-body-recovery case is the chain
                    #         leg + mmWave's job; leg (b) cannot
                    #         distinguish flap-recovery from adjacent-
                    #         room bleed and admitted both.
                    #     Leg (b) DELETED — see kanban.data.yaml
                    #     `BLE-WARM-CREATE-1` for the full incident,
                    #     operator challenge, and adjudication.
                    #
                    # CHAIN leg (sole survivor):
                    #   `self._last_occupied_state` is only mutated LATE
                    #   in _async_update_data (grep for anchors — they
                    #   drift), well AFTER this block, so here it
                    #   reflects prev-tick state. A still-body BLE hold
                    #   extends INDEFINITELY through this leg while the
                    #   BLE person keeps being reported present. The
                    #   4-hour failsafe does NOT bound BLE-sustained
                    #   occupancy — it requires occupied=True at its
                    #   check point, where BLE ticks are still False
                    #   (pre-existing for Tier-1; forgotten-phone
                    #   mitigation lives in PersonPhoneLeftBehindSensor,
                    #   not here).
                    #
                    # PIR-only rooms (no mmWave) lose the narrow BLE
                    # recovery path leg (b) provided as a consequence —
                    # operator ruling 2026-08-10: rare enough not to
                    # warrant retaining a create leg. Room inventory in
                    # AUDIT_mmwave_only_rooms_2026-07-31.md +
                    # BLE-WARM-CREATE-1 kanban card.
                    #
                    # MULTIPLIER > 0 gates the chain leg. MULT=0 is the
                    # KILL SWITCH — BLE hold disabled entirely. In THIS
                    # block the multiplier no longer scales a window
                    # (it did while leg (b) lived); it is purely the
                    # on/off gate. The constant remains a real
                    # multiplier in the D2 mmWave-fan demotion block
                    # below, which reads it as a PIR-staleness
                    # threshold — do NOT interpret it as pure-kill
                    # globally.
                    # MULT split 2026-08-10: this block's kill switch is
                    # BLE_CHAIN_HOLD_ENABLED (bool). Semantically ==
                    # BLE_MOTION_CONFIRM_MULTIPLIER>0 pre-split; the D2
                    # arithmetic use case has moved to
                    # D2_PIR_STALENESS_MULTIPLIER (see D2 block below).
                    ble_allowed = False
                    if BLE_CHAIN_HOLD_ENABLED:
                        chain_unbroken = self._last_occupied_state
                        ble_allowed = chain_unbroken

                    # ble-bleed-extend-corroboration: per-room BLE hold
                    # cap. A1 re-anchor (operator-decided): the anchor
                    # is `_ble_only_hold_since` — how long the hold has
                    # been BLE-only since the last real body signal —
                    # NOT the whole-session `_became_occupied_time`. A
                    # bather who moved <cap ago keeps their hold (the
                    # primary Tier-1 branch resets the anchor on any
                    # motion/mmwave/occupancy fire).
                    # Fail-OPEN when `_ble_only_hold_since is None`
                    # (first tick since a body fire, or restart pin
                    # before any BLE-only admit has been observed).
                    # `cap_refused_this_tick` guards the pre-existing
                    # "shared scanner — no recent motion confirmation"
                    # log below so a cap eviction does not emit the
                    # misleading cause; the cap's own info log carries
                    # the true reason.
                    cap_refused_this_tick = False
                    if ble_allowed:
                        cap_exceeded, duration, cap_seconds = (
                            self._ble_hold_cap_exceeded(now)
                        )
                        if cap_exceeded:
                            _LOGGER.info(
                                "Room %s: BLE hold cap fired after "
                                "%.0f min BLE-only (cap %.0f min) — "
                                "refusing BLE extend without body "
                                "corroboration",
                                room_name, duration / 60,
                                cap_seconds / 60,
                            )
                            ble_allowed = False
                            cap_refused_this_tick = True
                            # A2/B4: pass the OBSERVED duration so the
                            # NM diagnosis/title carries the real
                            # elapsed minutes, not just the cap
                            # constant.
                            self.hass.async_create_task(  # noqa: untracked-ok
                                _fire_ble_hold_cap_nm(
                                    self.hass, room_name,
                                    duration, cap_seconds,
                                )
                            )

                    if ble_allowed:
                        data[STATE_OCCUPIED] = True
                        data[STATE_OCCUPANCY_SOURCE] = "ble"
                        data[STATE_BLE_PERSONS] = list(ble_persons)
                        data[STATE_TIMEOUT_REMAINING] = self._occupancy_timeout
                        # Seed `_last_motion_time` if unset so
                        # STATE_TIME_SINCE_MOTION reads meaningfully for
                        # BLE-held rooms (e.g. restart mid-hold while
                        # `_last_occupied_state` is truthy). Post
                        # BLE-WARM-CREATE-1 (leg (b) deleted 2026-08-10)
                        # this seed no longer feeds any admission
                        # predicate in this block — the motion-leg
                        # self-confirmation concern is moot. Kept inside
                        # the admitted branch (never seed from a rejected
                        # BLE tick) both to preserve historical behavior
                        # and to keep any future re-introduction of a
                        # motion-based leg safe by default.
                        if not self._last_motion_time:
                            self._last_motion_time = now
                        # Ensure failsafe timer tracks BLE-held occupancy
                        if self._became_occupied_time is None:
                            self._became_occupied_time = now
                        # A1 anchor: this is a BLE-only admit (the BLE
                        # block only enters when `not data[STATE_OCCUPIED]`
                        # was true at block-entry — i.e. no primary body
                        # signal fired this tick). Seed the BLE-only
                        # anchor on first admit; leave it alone on
                        # subsequent BLE-only ticks so the cap can
                        # measure elapsed BLE-only time.
                        if self._ble_only_hold_since is None:
                            self._ble_only_hold_since = now
                        # (B M-B1 2026-08-10) A `not _last_occupied_state`
                        # branch stood here; post leg-(b) deletion the
                        # admit path REQUIRES that value truthy, so the
                        # branch was unreachable and was removed.
                        _LOGGER.debug(
                            "Room %s: BLE persons %s override vacancy "
                            "(tier=%s)",
                            room_name,
                            ble_persons,
                            "direct" if direct_ble else "shared+confirmed",
                        )
                    else:
                        # Populate ble_persons for diagnostic visibility
                        # even though BLE is not driving occupancy.
                        data[STATE_BLE_PERSONS] = list(ble_persons)
                        # B6: suppress the misleading "shared scanner —
                        # no recent motion confirmation" message when
                        # the cap refused THIS tick. The cap's own
                        # _LOGGER.info above carries the true cause;
                        # emitting both would attribute the eviction to
                        # the wrong subsystem in log triage.
                        if not cap_refused_this_tick:
                            _LOGGER.debug(
                                "Room %s: BLE persons %s present but shared "
                                "scanner — no recent motion confirmation, "
                                "skipping BLE override",
                                room_name,
                                ble_persons,
                            )
                elif self._ble_absence_grace_applies(now):
                    # BLE-LOCATION-QUALITY-1 D1: absence grace. The chain
                    # is held by BLE alone and this tick reads nobody;
                    # bridge ONE short absence per BLE-only episode
                    # (bounded by BLE_ABSENCE_GRACE_S) instead of ending
                    # the session on a one-tick Bermuda blip. Same source
                    # label "ble" so the failsafe deferral, HVAC evidence
                    # stamp and ble->body re-entry treat it as the hold it
                    # continues. No create path: the helper requires the
                    # unbroken chain.
                    data[STATE_OCCUPIED] = True
                    data[STATE_OCCUPANCY_SOURCE] = "ble"
                    data[STATE_BLE_PERSONS] = []
                    data[STATE_TIMEOUT_REMAINING] = self._occupancy_timeout
                    data["ble_absence_grace"] = True
                    _LOGGER.debug(
                        "Room %s: BLE absence grace %.0fs/%ds",
                        room_name,
                        (now - self._ble_absent_since).total_seconds(),
                        BLE_ABSENCE_GRACE_S,
                    )

        # === mmWave fan-corroboration Tier-3 D2 — DEMOTION consumer ===
        # Passive backstop to the pause-based fan-recheck (v5.23.0).
        # Fires when mmwave-sole occupancy is sustained past its natural
        # timeout AND the fan-on grace has elapsed AND no PIR motion in
        # ≥MULT×occupancy_timeout AND no BLE-trustworthy person AND we
        # are past boot-settle AND no recheck is in-flight for this
        # room. Invariant M (planning doc §D2).
        #
        # Precedence (highest first):
        #   1) fan-recheck (pause-based)  — recheck gets first crack;
        #      D2 defers while it is in-flight.
        #   2) D2 vs fan-interference HOLD (D1) — D-PRIME-CRIT-1
        #      adjudication (supersedes B-2/D-HIGH-2 defer-to-hold,
        #      which was unreachable: the hold re-stamps every tick a
        #      room stays suspect). Same evidence, different horizons:
        #      the hold is short-window decay protection; D2's bar is
        #      strictly higher/longer. Once D2's bar is met it
        #      OUTRANKS the hold — demotes and clears the room's hold
        #      entry atomically. Blast radius stays ROOM-TIER ONLY
        #      (zone-side `_room_occupied` is held up by sustained
        #      mmwave provenance, not the hold).
        #   3) D2 (this block) — backstop for recheck-ineligible /
        #      rate-capped rooms.
        # NEVER fires while any of {motion=True, occupancy=True, BLE
        # person in room, camera-person in covered room} holds — the
        # truth-preserving invariant delegates those checks to the
        # presence-side ``_compute_fan_interference_rooms`` primitive.
        # Blast radius: room-tier only (this coord's `data` dict).
        try:
            if (
                data.get(STATE_OCCUPIED)
                and MMWAVE_FAN_CORROBORATION_ENABLED
                and D2_PIR_STALENESS_MULTIPLIER > 0
                and self._d2_boot_settle_done()
                and self._d2_debounce_elapsed(now)
                and self._d2_motion_sensors_present()
                and self._d2_house_state_allows()
                and (
                    # OCCUPANCY-SOURCE-FOLLOWS-CAPABILITY-1 D2: capability
                    # radar-sole tick, not the occupancy_source LIST label.
                    bool(data.get(STATE_RADAR_SOLE_TICK, False))
                    if capability_routing_enabled()
                    else str(data.get(STATE_OCCUPANCY_SOURCE, "")) == "mmwave"
                )
            ):
                # PIR-only motion staleness (Invariant M leg (e)).
                stale_threshold_s = (
                    D2_PIR_STALENESS_MULTIPLIER * self._occupancy_timeout
                )
                pir_stale = True
                if self._last_pir_motion_time is not None:
                    try:
                        pir_age = (
                            now - self._last_pir_motion_time
                        ).total_seconds()
                        if 0 <= pir_age < stale_threshold_s:
                            pir_stale = False
                    except Exception:  # noqa: BLE001 — tz/naive dt safety
                        pir_stale = True
                if pir_stale:
                    manager = self.hass.data.get(DOMAIN, {}).get(
                        "coordinator_manager"
                    )
                    presence = (
                        getattr(manager, "coordinators", {}).get("presence")
                        if manager is not None else None
                    )
                    demoted = False
                    if presence is not None and hasattr(
                        presence, "is_room_mmwave_fan_demoted"
                    ):
                        demoted = bool(
                            presence.is_room_mmwave_fan_demoted(room_name)
                        )
                    if demoted:
                        # Recheck-in-flight guard — recheck gets first crack.
                        recheck_in_flight = False
                        try:
                            fr_mgr = getattr(
                                presence, "_fan_recheck_manager", None,
                            )
                            if fr_mgr is not None and hasattr(
                                fr_mgr, "get_room_state",
                            ):
                                _state = fr_mgr.get_room_state(room_name)
                                if _state and _state != "idle":
                                    recheck_in_flight = True
                        except Exception:  # noqa: BLE001 — defensive
                            recheck_in_flight = False
                        # FAN-RECHECK-D2-DEADLOCK-1 (2026-08-19): recheck-
                        # ELIGIBLE guard. The prior ``recheck_in_flight``
                        # gate only trips once ctx.state != idle, but the
                        # recheck cannot leave idle without
                        # ``data[STATE_OCCUPIED] == True`` — which this
                        # D2 block sets to False on the very tick before
                        # the recheck's own 60s driver can arm. Break the
                        # deadlock by asking the manager "would a periodic
                        # tick RIGHT NOW arm this room?". If yes, D2
                        # yields for this tick so the recheck can arm on
                        # its next drive; then the pre-existing
                        # ``recheck_in_flight`` gate keeps D2 deferred
                        # through arm/pause/window. Read-only probe —
                        # ``is_recheck_eligible`` MUST NOT mutate
                        # veto counters or ctx state (see
                        # presence_fan_recheck._INERT_SINK contract).
                        recheck_eligible = False
                        try:
                            if fr_mgr is not None and hasattr(
                                fr_mgr, "is_recheck_eligible",
                            ):
                                recheck_eligible = bool(
                                    fr_mgr.is_recheck_eligible(room_name),
                                )
                        except Exception:  # noqa: BLE001 — defensive:
                            # Symmetric with recheck_in_flight above —
                            # broken/boot-not-ready manager defaults to
                            # False so D2 fires as backstop (never
                            # silently disables D2 house-wide).
                            recheck_eligible = False
                        # D-PRIME-CRIT-1 (supersedes the B-2/D-HIGH-2
                        # defer-to-hold adjudication): the D1 fan-
                        # interference hold is RE-STAMPED every presence
                        # tick while the room stays fan-suspect
                        # (presence.py ~3643 "Refresh on every tick"),
                        # so a defer-to-hold gate can never win in the
                        # sustained case — it re-created the A-CRIT-1
                        # unreachability at the arbitration level. The
                        # two mechanisms act on the same evidence at
                        # DIFFERENT horizons: the hold is short-window
                        # truth-preservation during signal decay; D2's
                        # bar (fan-on >= grace AND PIR-stale >= 2x
                        # timeout AND no BLE/camera) is strictly higher
                        # and longer. Once D2's bar is met, D2 OUTRANKS
                        # the hold: demote and clear the room's hold
                        # entry atomically. Zone-side `_room_occupied`
                        # is unaffected in the sustained case either
                        # way (mmwave provenance keeps it up), so the
                        # pinned room-tier-only blast radius holds.
                        # OR-composed defer: BOTH gates remain (Advisory-5).
                        # ``recheck_in_flight`` covers the in-cycle case
                        # (ctx.state ARMED/PAUSED/RESTORING/COOLDOWN);
                        # ``recheck_eligible`` covers the pre-arm case
                        # this cycle exists to fix. Skip demotion this
                        # tick if EITHER holds.
                        if recheck_in_flight or recheck_eligible:
                            # Deferral: preserve the pre-existing outer-
                            # else semantic (D2 did not fire this tick).
                            self._mmwave_fan_demoted_last_tick = False
                            if _LOGGER.isEnabledFor(logging.DEBUG):
                                _LOGGER.debug(
                                    "Room %s: D2 defer -> %s",
                                    room_name,
                                    (
                                        "fan-recheck-defer:in-flight"
                                        if recheck_in_flight
                                        else "fan-recheck-defer:eligible"
                                    ),
                                )
                        else:
                            # Atomically clear this room's D1 hold so
                            # the tracker's extend-only view cannot
                            # resurrect a just-demoted room-tier state.
                            try:
                                if presence is not None and hasattr(
                                    presence, "tracker_for_room",
                                ):
                                    _tr_hold = presence.tracker_for_room(
                                        room_name,
                                    )
                                    if _tr_hold is not None:
                                        getattr(
                                            _tr_hold,
                                            "_fan_interference_hold_until",
                                            {},
                                        ).pop(room_name, None)
                            except Exception:  # noqa: BLE001 — defensive
                                pass
                            # Apply demotion.
                            fan_since_iso: str | None = None
                            try:
                                tracker = None
                                if hasattr(presence, "tracker_for_room"):
                                    tracker = presence.tracker_for_room(
                                        room_name,
                                    )
                                if tracker is not None:
                                    _stamp = (
                                        getattr(tracker, "_fan_on_since", {})
                                        or {}
                                    ).get(room_name)
                                    if _stamp is not None:
                                        fan_since_iso = _stamp.isoformat()
                                        _fan_on_duration_s = (
                                            now - _stamp
                                        ).total_seconds()
                                    else:
                                        _fan_on_duration_s = None
                                else:
                                    _fan_on_duration_s = None
                            except Exception:  # noqa: BLE001 — never fail
                                fan_since_iso = None
                                _fan_on_duration_s = None

                            # A-LOW-1: capture pre-demotion source
                            # before we reassign so the log carries the
                            # true prior value (not the post-write one).
                            _pre_source = data.get(STATE_OCCUPANCY_SOURCE)
                            data[STATE_OCCUPIED] = False
                            data[STATE_OCCUPANCY_SOURCE] = (
                                OCCUPANCY_SOURCE_MMWAVE_FAN_DEMOTED
                            )
                            data[STATE_TIMEOUT_REMAINING] = 0
                            self._last_motion_time = None
                            if self._became_occupied_time is not None:
                                self._last_occupied_since_for_handler = (
                                    self._became_occupied_time
                                )
                            self._became_occupied_time = None
                            # HIGH-1: clear BLE-only anchor on true
                            # vacancy so a stale hours-old value cannot
                            # poison the next occupancy session.
                            self._ble_only_hold_since = None
                            self._ble_absent_since = None
                            self._ble_grace_used = False
                            self._mmwave_fan_demoted_last_tick = True
                            self._mmwave_fan_demoted_since = now
                            self._mmwave_fan_demotions_since_boot += 1
                            # Flap-protection latch (B + C): while set,
                            # mmwave-sole activity CANNOT recreate
                            # occupancy in this room. Cleared on
                            # recovery signal (see
                            # _evaluate_mmwave_demoted_latch).
                            self._mmwave_demoted_latch = True
                            _LOGGER.info(
                                "Room %s: mmwave-fan demotion latch SET",
                                room_name,
                            )
                            _pir_age_str = (
                                f"{(now - self._last_pir_motion_time).total_seconds():.0f}s"
                                if self._last_pir_motion_time else "None"
                            )
                            _LOGGER.info(
                                "Room %s: mmwave-fan-corroboration DEMOTE "
                                "(fan_on_for=%.0fs, pir_last=%s, source was "
                                "%r) — releasing to vacant",
                                room_name,
                                (_fan_on_duration_s or 0.0),
                                _pir_age_str,
                                _pre_source,
                            )
                            try:
                                async_dispatcher_send(
                                    self.hass,
                                    SIGNAL_MMWAVE_FAN_DEMOTED,
                                    {
                                        "room_name": room_name,
                                        "reason": (
                                            "mmwave_sole_fan_on_no_corroboration"
                                        ),
                                        "fan_on_since": fan_since_iso,
                                        "last_pir_motion_time": (
                                            self._last_pir_motion_time.isoformat()
                                            if self._last_pir_motion_time
                                            else None
                                        ),
                                    },
                                )
                            except Exception:  # noqa: BLE001 — defensive
                                _LOGGER.debug(
                                    "D2 dispatch failed (non-fatal)",
                                    exc_info=True,
                                )
                            # Hierarchical memory (Stage 1): the D2
                            # demotion IS the phantom-adjudication event.
                            # Fire-and-forget through the DB write queue.
                            try:
                                _db = self.hass.data.get(
                                    DOMAIN, {},
                                ).get("database")
                                if _db is not None and hasattr(
                                    _db, "log_memory_episode",
                                ):
                                    _slug = (
                                        room_name or ""
                                    ).lower().replace(
                                        " ", "_",
                                    ).replace("-", "_")
                                    # untracked-ok: D2-demotion memory-
                                    # episode write is observational
                                    # (adjudication of the phantom); a
                                    # queue failure must not block the
                                    # dispatch/demotion path.
                                    self.hass.async_create_task(  # noqa: untracked-ok
                                        _db.log_memory_episode(
                                            node_id=f"room:{_slug}",
                                            episode_type=(
                                                "occupancy_phantom"
                                            ),
                                            adjudication="phantom",
                                            adjudicated_by="d2_demotion",
                                            attrs={
                                                "reason": (
                                                    "mmwave_sole_fan_on_"
                                                    "no_corroboration"
                                                ),
                                                "fan_on_since": (
                                                    fan_since_iso
                                                ),
                                                "fan_on_duration_s": (
                                                    _fan_on_duration_s
                                                ),
                                                "prior_source": (
                                                    _pre_source
                                                ),
                                                "house_state": (
                                                    _read_house_state_str(
                                                        self.hass,
                                                    )
                                                ),
                                            },
                                            source_ref=(
                                                "coordinator.py:d2_demotion"
                                            ),
                                        ),
                                    )
                            except Exception:  # noqa: BLE001 — defensive
                                _LOGGER.debug(
                                    "memory episode write failed "
                                    "(non-fatal)", exc_info=True,
                                )
                    else:
                        self._mmwave_fan_demoted_last_tick = False
                else:
                    self._mmwave_fan_demoted_last_tick = False
            else:
                self._mmwave_fan_demoted_last_tick = False
        except Exception:  # noqa: BLE001 — never let D2 break refresh
            _LOGGER.debug(
                "mmwave fan-corroboration demotion evaluation failed "
                "(non-fatal)",
                exc_info=True,
            )
            self._mmwave_fan_demoted_last_tick = False

        # Always populate ble_persons even when occupied by other sources
        # (single lookup, avoids double-call when BLE override already set it)
        if not data.get(STATE_BLE_PERSONS):
            person_coordinator = self.hass.data.get(DOMAIN, {}).get(
                "person_coordinator"
            )
            if person_coordinator:
                data[STATE_BLE_PERSONS] = list(
                    person_coordinator.get_persons_in_room(room_name)
                )

        # === P24 FAILSAFE (moved after overrides — 2026-08-10) ===
        # RESILIENCE-001: Maximum active duration failsafe.
        # See AUDIT_detector_silence_and_restart_causes.md (cards
        # P24_VERDICT_2026_08_09 / P24_DIAGNOSABILITY_DEFECT) and
        # AUDIT_mmwave_only_rooms_2026-07-31.md (no-PIR room inventory).
        #
        # Falsifiable invariant (do not weaken silently):
        #   The failsafe fires ONLY when ALL hold:
        #     (i)  the room has ≥1 real PIR sensor (post
        #          MMWAVE_NAME_PATTERN filter) — no-PIR rooms are
        #          EXEMPT because their freshness gate is
        #          unsatisfiable (a sleeping body has no PIR to
        #          refresh) and a per-4h force-vacate would evict
        #          them nightly; and
        #     (ii) no live override asserts this tick — i.e.
        #          `STATE_OCCUPANCY_SOURCE` is NOT in {"camera",
        #          "ble"} — because a visible camera-person or a
        #          BLE chain-hold is *evidence of presence*, not a
        #          stuck sensor, and force-vacating them AND
        #          latching `_failsafe_fired` would lock the
        #          visibly-present person out of subsequent
        #          override ticks; and
        #     (iii) `_last_pir_motion_time` is stale (age ≥
        #          2 × occupancy_timeout, or None).
        #
        # Assert-then-knock-down ordering: the room's occupancy is
        # left alone by the failsafe unless (i)+(ii)+(iii) all hold;
        # the failsafe cannot suppress the legitimate camera/BLE
        # override, and cannot suppress mmWave-only rooms (they lack
        # the PIR needed to satisfy (i)). No intra-window reader
        # inspects the failsafe decision between the check and the
        # write — the block runs late in `_async_update_data`.
        #
        # (a) Freshness gate uses `_last_pir_motion_time` (real PIR
        #     fires only) instead of `_last_motion_time` (which the
        #     current tick's write refreshes → tautological skip;
        #     27/27 suppressions over 7.3d were the theorem). Sleeping-
        #     body protection is preserved for rooms WITH PIR: real
        #     PIR fires periodically.
        # (b) Runs AFTER camera/BLE overrides + AFTER "Always populate
        #     ble_persons" so override-held occupancy can accumulate
        #     duration (Ziri Bathroom: 10.79h occupied, 1.10h max
        #     session pre-fix). Combined with the deferred
        #     `_became_occupied_time = None` clear (moved to the TRUE
        #     VACANCY block below), the override "seed-if-None" pattern
        #     no longer restarts the failsafe timer on every motion-
        #     timeout tick.
        # (c) Boot fail-open: on a fresh boot with no PIR history yet
        #     `_last_pir_motion_time` is seeded to `_now` at
        #     `__init__` (~coordinator.py:331), so the freshness
        #     branch reads AGE≈0 and defers — the failsafe cannot
        #     fire on a still-warming coordinator that has simply
        #     not seen a real PIR fire yet. Combined with (i), no-PIR
        #     rooms are additionally exempt from the whole gate.
        # (d) Decoupling: (i) uses a has-PIR PREDICATE (bool) and is
        #     independent of `D2_PIR_STALENESS_MULTIPLIER` (the D2
        #     block's *staleness threshold multiplier*). MULT=0 kills
        #     D2 demotion; it MUST NOT be conflated with the P24
        #     has-PIR predicate — that constant is a D2-only knob.
        # Placement is AFTER the BLE-block extractor delimiter used by
        # `quality/tests/test_ble_extend_not_create.py` so the extract
        # does not pull the failsafe call into a self-contained exec.
        if (data.get(STATE_OCCUPIED)
                and self._became_occupied_time
                # CRIT-A1: no-PIR rooms are EXEMPT — leg (i) of the
                # invariant above. Mirrors _d2_motion_sensors_present()
                # (~coordinator.py:1749). Six mmwave-only rooms exist
                # per AUDIT_mmwave_only_rooms_2026-07-31.md; without
                # this guard they were force-vacated every 4h.
                and self._d2_motion_sensors_present()
                # HIGH-A2: live camera/BLE override this tick MUST
                # defer the failsafe — leg (ii) of the invariant.
                # Neither `_failsafe_fired` latch nor a knock-down
                # is safe against a *visible* present person.
                and data.get(STATE_OCCUPANCY_SOURCE) not in (
                    "camera", "ble",
                )):
            duration = (now - self._became_occupied_time).total_seconds()
            failsafe_seconds = self._get_failsafe_duration_seconds()
            if duration > failsafe_seconds:
                signal_stale = True
                signal_age = None
                if self._last_motion_bit_time:
                    try:
                        signal_age = (
                            now - self._last_motion_bit_time
                        ).total_seconds()
                    except (TypeError, ValueError):
                        signal_age = None
                    # Threshold = 2 × room's motion timeout (preserved
                    # from prior semantics). Clock-skew defense
                    # (negative age → stale) also preserved.
                    if signal_age is not None and (
                        0 <= signal_age < 2 * self._occupancy_timeout
                    ):
                        signal_stale = False
                if signal_stale:
                    _LOGGER.warning(
                        "Room %s (%s): Forcing vacancy after %.1f min "
                        "(failsafe — limit %.0f min, PIR stale)",
                        room_name, self._room_type,
                        duration / 60, failsafe_seconds / 60,
                    )
                    data[STATE_OCCUPIED] = False
                    data[STATE_OCCUPANCY_SOURCE] = "failsafe"
                    data[STATE_TIMEOUT_REMAINING] = 0
                    # M1/L2: `_last_motion_time = None` on fire is a
                    # PINNED property — the next tick sees a fresh
                    # STATE_TIME_SINCE_MOTION = None so downstream
                    # readers cannot mistake the force-vacate for
                    # sustained silent occupancy.
                    self._last_motion_time = None
                    self._failsafe_fired = True
                    # Stuck-Signal D4-P24 NM emit (per-day latch). Notify
                    # only — the failsafe action above is UNCHANGED.
                    # P24_DIAGNOSABILITY_DEFECT fix: title override
                    # carries room + duration so persisted audit rows
                    # are attributable.
                    self.hass.async_create_task(_fire_max_active_failsafe_nm(  # noqa: untracked-ok
                        self.hass, room_name, duration / 60,
                        failsafe_seconds / 60,
                    ))
                else:
                    _LOGGER.debug(
                        "Room %s (%s): skipping failsafe at %.1f min — "
                        "PIR fresh (%.0fs ago, threshold %.0fs)",
                        room_name, self._room_type, duration / 60,
                        signal_age if signal_age is not None else -1,
                        2 * self._occupancy_timeout,
                    )

        # === TRUE VACANCY FINALIZE (P24 fix — 2026-08-10) ===
        # If overrides did not rescue occupancy AND failsafe did not
        # keep it, THIS is the true vacancy edge. Snapshot the session-
        # start timestamp for the humidity handler (moved from the
        # earlier vacant branch, which now defers the clear per the
        # `_became_occupied_time` deferred-clear comment above) and
        # clear `_became_occupied_time` so the next occupancy session
        # starts a fresh failsafe timer.
        if not data.get(STATE_OCCUPIED) and self._became_occupied_time is not None:
            self._last_occupied_since_for_handler = (
                self._became_occupied_time
            )
            self._became_occupied_time = None
            # HIGH-1: clear BLE-only anchor on true vacancy so a stale
            # hours-old value cannot poison the next occupancy session.
            self._ble_only_hold_since = None
            self._ble_absent_since = None
            self._ble_grace_used = False

        # === Phase 1: Environmental Sensors ===
        # v3.2.3.2 FIX: Use _get_config to read from options (user changes) with data fallback
        # Previously used self.entry.data.get() which ignored options flow changes
        data[STATE_TEMPERATURE] = self._get_sensor_value(
            self._get_config(CONF_TEMPERATURE_SENSOR)
        )
        data[STATE_HUMIDITY] = self._get_sensor_value(
            self._get_config(CONF_HUMIDITY_SENSOR)
        )
        data[STATE_ILLUMINANCE] = self._get_sensor_value(
            self._get_config(CONF_ILLUMINANCE_SENSOR), 100
        )
        data[STATE_DARK] = data[STATE_ILLUMINANCE] < DEFAULT_DARK_THRESHOLD
        
        # === Phase 2: Energy Tracking ===
        # v3.2.3.2: Use _get_config for power/energy sensors.
        # Power sums now route through ``power_state_to_w`` so a
        # kW-reporting source (e.g. Envoy current_power_consumption)
        # is normalized to Watts before summing — same Bug Class #30
        # sibling fix being applied to WholeHousePowerSensor. Room
        # power sensors are mostly Shelly/SPAN native Watts so the
        # change is a no-op in the common case; the helper protects
        # any future kW-reporting source. Downstream consumers of
        # STATE_POWER_CURRENT (energy_forecast RoomPowerProfile EMA,
        # EnergyWasteIdle >5W threshold, zone power total, cost/hour)
        # self-correct via EMA on the new scale; no migration needed.
        power_sensors = self._get_config(CONF_POWER_SENSORS, [])
        total_power = 0.0
        for sensor in power_sensors:
            if not sensor:
                continue
            try:
                state = self.hass.states.get(sensor)
                watts = power_state_to_w(state)
            except Exception:
                watts = None
            if watts is not None:
                total_power += watts
        data[STATE_POWER_CURRENT] = total_power
        
        # Energy accumulation — supports multiple energy sensors (v4.1.0)
        # Try plural key first, fall back to singular for backward compatibility
        energy_sensors = self._get_config(CONF_ENERGY_SENSORS, [])
        if not energy_sensors:
            singular = self._get_config(CONF_ENERGY_SENSOR)
            if singular:
                energy_sensors = [singular]

        if energy_sensors:
            # Direct energy sensors (usually TOTAL_INCREASING from smart plugs)
            # v4.2.28: Persistence + unavailable-at-midnight handling + sanity
            # guard. Previously: in-memory baselines lost on restart, and a
            # sensor that was unavailable at midnight kept its old baseline
            # forever (until a coordinator restart), producing
            # multi-day-cumulative values like "5306 kWh today" with
            # power=0W now.
            total_delta = 0.0
            midnight_reset = now.date() > self._last_energy_reset.date()

            # Lazy-load baselines from DB on first refresh.
            # v4.2.28: set flag BEFORE await to prevent concurrent re-entry
            # double-loading (Tier 1 review HIGH #1 — race-on-first-refresh).
            if not self._energy_baselines_loaded:
                self._energy_baselines_loaded = True  # Set first; await below cannot re-enter
                db = self.hass.data.get(DOMAIN, {}).get("database")
                if db is not None:
                    persisted = await db.load_room_energy_baselines(self.entry.entry_id)
                    for sid, info in persisted.items():
                        self._energy_baselines_today[sid] = info["baseline_value"]
                        if info.get("needs_reset"):
                            self._energy_baselines_needs_reset.add(sid)

                    # v4.2.28: Tier 2 review CRITICAL — if persisted baselines
                    # are from BEFORE today's midnight (URA was offline across
                    # the midnight rollover), force a midnight_reset on this
                    # update. Otherwise on a 6am restart we'd compute delta
                    # against yesterday's-midnight baseline = 24h+ of usage
                    # incorrectly attributed to "today".
                    if persisted:
                        today_midnight_utc = dt_util.as_utc(
                            dt_util.now().replace(
                                hour=0, minute=0, second=0, microsecond=0
                            )
                        )
                        oldest_set_at = None
                        for info in persisted.values():
                            set_at_str = info.get("baseline_set_at")
                            if not set_at_str:
                                continue
                            try:
                                set_at_dt = dt_util.parse_datetime(set_at_str)
                            except Exception:
                                continue
                            if set_at_dt is None:
                                continue
                            set_at_utc = dt_util.as_utc(set_at_dt)
                            if oldest_set_at is None or set_at_utc < oldest_set_at:
                                oldest_set_at = set_at_utc

                        if (
                            oldest_set_at is not None
                            and oldest_set_at < today_midnight_utc
                        ):
                            # Backdate _last_energy_reset so the upcoming
                            # midnight_reset check fires; the energy loop will
                            # then reset all baselines to current_value, lose
                            # the part-of-today-before-restart energy, and
                            # start counting STATE_ENERGY_TODAY freshly. Better
                            # than reporting 24h+ accumulation.
                            self._last_energy_reset = (
                                dt_util.now() - timedelta(days=1)
                            ).replace(
                                hour=0, minute=0, second=0, microsecond=0
                            )
                            _LOGGER.info(
                                "Room %s: persisted baselines are pre-midnight "
                                "(oldest=%s); forcing baseline reset on this "
                                "update — STATE_ENERGY_TODAY will start from now",
                                self._get_config(CONF_ROOM_NAME, "?"),
                                oldest_set_at.isoformat(),
                            )

                        _LOGGER.info(
                            "Room %s: loaded %d persisted energy baseline(s) from DB",
                            self._get_config(CONF_ROOM_NAME, "?"),
                            len(persisted),
                        )

            # D1 schema-version migration (Bug Class #30 fix on energy class).
            # Once per process boot, check the version sentinel and reset all
            # baselines if the persisted version pre-dates the new
            # unit-normalization read path. Without this, a Wh-stored baseline
            # minus a kWh-normalized current_value would go hugely negative
            # and silently be max(0,·)-clipped to 0 forever.
            #
            # Fix-up pass A-M1: atomic check-and-set via
            # ``migrate_energy_baselines_if_needed`` (single queued write
            # transaction) so concurrent room coordinators don't race —
            # the first one to hit the DAO performs the reset + sentinel
            # write; subsequent callers see the new sentinel and no-op.
            # Fix-up pass A-M2: transient read errors return ``None`` from
            # the underlying check; the DAO treats that as "skip migration
            # this boot" instead of spuriously firing a full reset.
            if not self._energy_baselines_schema_checked:
                self._energy_baselines_schema_checked = True
                _db_for_migration = self.hass.data.get(DOMAIN, {}).get("database")
                if _db_for_migration is not None:
                    try:
                        from .const import ENERGY_BASELINE_SCHEMA_VERSION
                        ran, deleted = await (
                            _db_for_migration.migrate_energy_baselines_if_needed(
                                ENERGY_BASELINE_SCHEMA_VERSION
                            )
                        )
                        if ran:
                            # Also clear in-memory baselines loaded above so the
                            # next read establishes a fresh baseline from the
                            # normalized current_value (else we'd carry the
                            # stale-unit value through the cycle).
                            self._energy_baselines_today.clear()
                            self._energy_baselines_needs_reset.clear()
                            _LOGGER.info(
                                "Room %s: energy baseline schema migrated "
                                "→ %d; %d legacy row(s) reset to "
                                "force kWh-normalized re-establishment",
                                self._get_config(CONF_ROOM_NAME, "?"),
                                ENERGY_BASELINE_SCHEMA_VERSION,
                                deleted,
                            )
                    except Exception as err:
                        _LOGGER.warning(
                            "Energy baseline schema migration check failed: %s",
                            err,
                        )

            db = self.hass.data.get(DOMAIN, {}).get("database")  # may be None during early startup

            # Sanity cap: if a single update reports a delta larger than this,
            # the baseline is almost certainly stale (sensor entity_id reuse,
            # SPAN circuit relabel, or missed midnight). Reset and log instead
            # of polluting STATE_ENERGY_TODAY with multi-day accumulation.
            # v4.2.28: 500 kWh accommodates legit multi-day outages on EV/solar
            # circuits (40-50 kWh/day × 5–10 days). Tier 1 review HIGH #3.
            SANE_MAX_DELTA_KWH = 500.0

            # D4: per-cycle dead-sensor accounting. If all configured energy
            # sensors are unavailable this cycle we set STATE_ENERGY_TODAY=None
            # (not 0.0) so downstream `if energy:` consumers cleanly skip
            # the room instead of treating dead-as-zero.
            dead_count = 0

            for sensor_id in energy_sensors:
                state = self.hass.states.get(sensor_id)
                sensor_available = (
                    state is not None
                    and state.state not in ("unknown", "unavailable")
                )

                if not sensor_available:
                    dead_count += 1
                    # If midnight rolled over while this sensor was offline,
                    # mark the baseline as stale. Next available read will
                    # set baseline = current_value (cleanly capturing the
                    # post-midnight start) and clear the flag.
                    if midnight_reset and sensor_id in self._energy_baselines_today:
                        self._energy_baselines_needs_reset.add(sensor_id)
                        if db is not None:
                            try:
                                await db.save_room_energy_baseline(
                                    self.entry.entry_id, sensor_id,
                                    baseline_value=self._energy_baselines_today[sensor_id],
                                    set_at=dt_util.utcnow().isoformat(),  # v4.2.28: UTC for cleanup-cutoff sortability
                                    needs_reset=True,
                                )
                            except Exception as err:
                                _LOGGER.warning(
                                    "Save needs_reset baseline failed for %s: %s",
                                    sensor_id, err,
                                )
                    continue  # No delta contribution while unavailable

                # D1 (Bug Class #30): normalize energy reading to kWh based
                # on the source entity's unit_of_measurement. A Wh-reporting
                # sensor pre-fix inflated STATE_ENERGY_TODAY 1000× and poisoned
                # cost/coverage cascades. Returns None on unparseable / dead /
                # unrecognized-uom; treat as not-contributing for this cycle.
                current_value = energy_state_to_kwh(state)
                if current_value is None:
                    continue

                first_seen = sensor_id not in self._energy_baselines_today
                stale = sensor_id in self._energy_baselines_needs_reset

                if midnight_reset or first_seen or stale:
                    old_baseline = self._energy_baselines_today.get(sensor_id)
                    self._energy_baselines_today[sensor_id] = current_value
                    self._energy_baselines_needs_reset.discard(sensor_id)
                    if stale and old_baseline is not None:
                        _LOGGER.info(
                            "Room %s: sensor %s baseline cleared (was stale=%.2f, "
                            "now=%.2f) — sensor became available after midnight",
                            self._get_config(CONF_ROOM_NAME, "?"),
                            sensor_id, old_baseline, current_value,
                        )
                    if db is not None:
                        try:
                            await db.save_room_energy_baseline(
                                self.entry.entry_id, sensor_id,
                                baseline_value=current_value,
                                set_at=dt_util.utcnow().isoformat(),  # v4.2.28: UTC for cleanup-cutoff sortability
                                needs_reset=False,
                            )
                        except Exception as err:
                            _LOGGER.warning(
                                "Save baseline failed for %s: %s", sensor_id, err,
                            )

                baseline = self._energy_baselines_today[sensor_id]
                raw_delta = current_value - baseline

                # Sanity guard: implausibly large deltas indicate baseline drift.
                # Reset baseline to current value, contribute 0 this cycle, log.
                # D1: also catches NEGATIVE drift (raw_delta < -SANE_MAX_DELTA_KWH).
                # A negative drift here means baseline-unit and current-unit
                # disagree (Bug Class #30) — e.g. legacy Wh baseline minus a
                # newly-normalized kWh current would yield a huge negative.
                # Without this branch the max(0, raw_delta) clamp at end of
                # loop silently zeros the room until midnight.
                if abs(raw_delta) > SANE_MAX_DELTA_KWH:
                    _LOGGER.warning(
                        "Room %s: sensor %s implausible delta %.1f kWh (baseline=%.1f, "
                        "current=%.1f) — resetting baseline. Likely cause: stale baseline "
                        "from before integration restart, sensor entity_id reuse, or "
                        "unit-of-measurement mismatch between baseline and current read.",
                        self._get_config(CONF_ROOM_NAME, "?"),
                        sensor_id, raw_delta, baseline, current_value,
                    )
                    self._energy_baselines_today[sensor_id] = current_value
                    if db is not None:
                        try:
                            await db.save_room_energy_baseline(
                                self.entry.entry_id, sensor_id,
                                baseline_value=current_value,
                                set_at=dt_util.utcnow().isoformat(),  # v4.2.28: UTC for cleanup-cutoff sortability
                                needs_reset=False,
                            )
                        except Exception as err:
                            _LOGGER.warning(
                                "Save sanity-reset baseline failed for %s: %s",
                                sensor_id, err,
                            )
                    continue  # No delta contribution this cycle

                # Fix-up pass A-M3: a small negative delta in (-SANE, 0)
                # is a genuine counter reset (e.g. SPAN circuit cleared
                # mid-day → reading 300 → 0). The original ``max(0,
                # raw_delta)`` clamp left the stale baseline in place so
                # the room would contribute 0 until midnight even after
                # the counter started accumulating again. Re-anchor the
                # baseline to the current value, contribute 0 this cycle,
                # debug-log. (The large-magnitude case is handled above.)
                if raw_delta < 0:
                    _LOGGER.debug(
                        "Room %s: sensor %s small negative delta %.3f kWh "
                        "(baseline=%.3f, current=%.3f) — re-anchoring (likely "
                        "counter reset).",
                        self._get_config(CONF_ROOM_NAME, "?"),
                        sensor_id, raw_delta, baseline, current_value,
                    )
                    self._energy_baselines_today[sensor_id] = current_value
                    if db is not None:
                        try:
                            await db.save_room_energy_baseline(
                                self.entry.entry_id, sensor_id,
                                baseline_value=current_value,
                                set_at=dt_util.utcnow().isoformat(),
                                needs_reset=False,
                            )
                        except Exception as err:
                            _LOGGER.warning(
                                "Save counter-reset baseline failed for %s: %s",
                                sensor_id, err,
                            )
                    continue

                total_delta += raw_delta

            if midnight_reset:
                self._last_energy_reset = now

            # D4: dead-energy-sensor observability. If EVERY configured sensor
            # was unavailable this cycle, return None so downstream truthiness
            # checks skip the room. Log WARNING rate-limited at most once
            # per hour per room (Bug Class #26 spirit). Surface state for the
            # `energy_sensors_dead` attribute on EnergyTodaySensor.
            all_dead = dead_count == len(energy_sensors) and len(energy_sensors) > 0
            self._energy_sensors_dead = all_dead
            if all_dead:
                _now_mono = time.monotonic()
                if (
                    self._energy_sensors_dead_last_warn is None
                    or (_now_mono - self._energy_sensors_dead_last_warn) >= 3600.0
                ):
                    self._energy_sensors_dead_last_warn = _now_mono
                    _LOGGER.warning(
                        "Room %s: all %d configured energy sensor(s) unavailable "
                        "this cycle — STATE_ENERGY_TODAY held as None. "
                        "(Likely SPAN circuit rename or sensor entity_id reuse.) "
                        "Sensors: %s",
                        self._get_config(CONF_ROOM_NAME, "?"),
                        len(energy_sensors),
                        list(energy_sensors),
                    )
                data[STATE_ENERGY_TODAY] = None
            else:
                data[STATE_ENERGY_TODAY] = total_delta
        else:
            # Integrate power over time (for rooms without direct energy sensor)
            if self._last_power_reading is not None and self._last_energy_calc_time is not None:
                elapsed_hours = (now - self._last_energy_calc_time).total_seconds() / 3600
                avg_power = (total_power + self._last_power_reading) / 2
                self._energy_accumulator += (avg_power * elapsed_hours) / 1000  # Wh to kWh
            self._last_power_reading = total_power
            self._last_energy_calc_time = now
            
            # Reset at midnight
            if now.date() > self._last_energy_reset.date():
                self._energy_accumulator = 0.0
                self._last_energy_reset = now
            
            data[STATE_ENERGY_TODAY] = self._energy_accumulator
        
        # === Phase 2: Device Counts ===
        area_id = self._get_config(CONF_AREA_ID)
        if area_id:
            device_counts = self._calculate_device_counts(area_id)
            data[STATE_LIGHTS_ON_COUNT] = device_counts["lights_on"]
            data[STATE_FANS_ON_COUNT] = device_counts["fans_on"]
            data[STATE_SWITCHES_ON_COUNT] = device_counts["switches_on"]
            data[STATE_COVERS_OPEN_COUNT] = device_counts["covers_open"]
            data[STATE_COVERS_POSITION_AVG] = device_counts["covers_position_avg"]
        
        # Track occupancy transition for DB logging (must be before _last_occupied_state update)
        was_occupied = self._last_occupied_state

        # v3.20.0: Override switches — force occupancy state regardless of sensors
        # Review fix: also update _last_occupied_state so transitions are
        # detected correctly when override is toggled off
        if self._is_override_occupied():
            data[STATE_OCCUPIED] = True
            data[STATE_OCCUPANCY_SOURCE] = "override"
            self._last_occupied_state = True
            if not self._became_occupied_time:
                self._became_occupied_time = now
        elif self._is_override_vacant():
            data[STATE_OCCUPIED] = False
            data[STATE_OCCUPANCY_SOURCE] = "override"
            self._last_occupied_state = False
            # FIX 1: snapshot before clear.
            if self._became_occupied_time is not None:
                self._last_occupied_since_for_handler = (
                    self._became_occupied_time
                )
            self._became_occupied_time = None
            # HIGH-1: clear BLE-only anchor on true vacancy so a stale
            # hours-old value cannot poison the next occupancy session.
            self._ble_only_hold_since = None
            self._ble_absent_since = None
            self._ble_grace_used = False

        # === HVAC fast occupancy response (v5.103.20) — evidence stamp ===
        # ONE stamp site (plan §4.1), after the override switches and before
        # skip-first so the first refresh after a restart stamps too.
        # `any_sensor_active` and `grace_hold` are the post-filter values
        # that drove lighting above. Camera / BLE count ONLY through the
        # override blocks' own verdict this tick (`source in ("camera",
        # "ble")`), so they inherit the failsafe guards, the BLE chain rule
        # and the BLE cap — BLE can never arm a cold room. A suppressed
        # source (fan-demoted mmWave, failsafe, fan-recheck release) gives
        # neither a stamp nor a falling-edge stamp, so a fan-induced or
        # stuck signal cannot extend the HVAC hold. Override Vacant = no
        # evidence. This block writes ONLY the three `_hvac_evidence*`
        # fields — nothing that lighting reads.
        self._stamp_hvac_evidence(data, any_sensor_active, grace_hold, now)

        # FIX A (second fix-up): capture skip-first BEFORE the if-block
        # consumes it. The hoisted humidity call below uses this to decide
        # whether the VENTING path is allowed this tick (cap-only is
        # always allowed regardless).
        _skip_first_this_tick = self._skip_first_automation

        # === v3.22.12: Skip automation on first refresh ===
        # On reload/restart, the first refresh sees sensors and may detect
        # occupancy. Without this guard, occupied != _last_occupied_state (False)
        # triggers a full entry automation (lights on, fans on, etc.) even
        # though the room was already in that state before the reload.
        # We sync _last_occupied_state from sensor truth and skip automation.
        if self._skip_first_automation:
            self._skip_first_automation = False
            self._last_occupied_state = data[STATE_OCCUPIED]
            self._last_occupancy_source = data.get(STATE_OCCUPANCY_SOURCE, "none")
            if data[STATE_OCCUPIED] and not self._became_occupied_time:
                self._became_occupied_time = now
            elif not data[STATE_OCCUPIED]:
                # FIX C (second fix-up): snapshot before clear so the
                # humidity handler can read a just-ended session's
                # duration on the skip-first restart path (would have
                # been silently bypassed otherwise).
                if self._became_occupied_time is not None:
                    self._last_occupied_since_for_handler = (
                        self._became_occupied_time
                    )
                self._became_occupied_time = None
                # HIGH-1: clear BLE-only anchor on true vacancy so a
                # stale hours-old value cannot poison the next session.
                self._ble_only_hold_since = None
                self._ble_absent_since = None
                self._ble_grace_used = False
            _LOGGER.info(
                "Room %s: First refresh — synced occupancy state to %s "
                "(skipped automation to prevent false trigger on restart)",
                room_name,
                data[STATE_OCCUPIED],
            )
            # Skip was_occupied-based DB logging too — no real transition happened
            was_occupied = data[STATE_OCCUPIED]

        # === Automation Logic ===
        elif self._is_automation_enabled():
            # Handle occupancy changes (edge + v3.16 source re-trigger).
            # Extracted to a method (SLEEP-GATE-LEAVES-MAIN-LIGHTS-ON-1) so
            # the edge wiring is driven by behavioural tests.
            await self._dispatch_occupancy_automation(
                data, was_occupied, room_name, now,
            )

            # Periodic automation tasks (refresh config for options flow changes)
            self.automation._refresh_config()
            try:
                # Temperature-based fan control.
                # HVAC Batch D fix-up 1 (operator ruling 2026-09-29): the
                # room's Fan Mode alone decides (const.fan_owner, read inside
                # the handler). The v3.20.0 ClimateAutomationSwitch gate is
                # RETIRED — it was found by a slug-built entity id that did
                # not match renamed rooms, and it was OFF on rooms whose
                # fans were meant to run.
                await self.automation.handle_temperature_based_fan_control(
                    data.get(STATE_TEMPERATURE),
                    data.get(STATE_OCCUPIED, False)
                )

                # FIX A (second fix-up — D-HIGH-1): humidity call HOISTED OUT
                # of the master-automation gate to the post-block unconditional
                # site below, so the safety cap can fire under master-off /
                # ManualMode / toggle-#3-off.

                # SHARED-SPACE-FAILSAFE-PAUSED-ROOMS (option A): the
                # shared-space night failsafe call is HOISTED OUT of the
                # master-automation gate to the post-block site below (same
                # precedent as the humidity safety cap), so it also runs in
                # rooms whose automation switch is OFF ("paused").

                # v3.6.38: Timed cover open/close (sunrise/sunset/time-based)
                # v3.20.0: Gated by CoverAutomationSwitch
                # v4.2.22: Cover automation now also runs in the `else` branch
                # below when master automation is OFF — Option A independence.
                if self._is_cover_automation_enabled():
                    await self.automation.check_timed_cover_open()
                    await self.automation.check_timed_cover_close()

            except Exception as e:
                _LOGGER.error("Error in periodic automation: %s", e)

            # === v3.10.0: Trigger detection + automation chaining ===
            triggers_fired: list[str] = []

            # Enter/exit (from occupancy transition already detected above)
            if data[STATE_OCCUPIED] != was_occupied:
                if data[STATE_OCCUPIED]:
                    triggers_fired.append(TRIGGER_ENTER)
                else:
                    triggers_fired.append(TRIGGER_EXIT)

            # Lux threshold crossing (only if a lux sensor is configured)
            if self._get_config(CONF_ILLUMINANCE_SENSOR):
                lux_trigger = self._detect_lux_trigger(data.get(STATE_ILLUMINANCE))
                if lux_trigger:
                    triggers_fired.append(lux_trigger)

            # AI-ROOM-RULES-TRUST-REPAIR-1 D4: one executor. The Room Rules
            # switch + Manual Mode gate is inside _run_room_rules (INV-R3),
            # so a switched-off room records `switch_off` decisions.
            if triggers_fired and any(self._has_rule_for(t) for t in triggers_fired):
                # v3.12.0 M4: Track trigger execution
                self._last_trigger_event = ", ".join(triggers_fired)
                self._last_trigger_time_str = dt_util.utcnow().isoformat()
                try:
                    await self._run_room_rules(triggers_fired)
                except Exception as e:  # noqa: BLE001
                    _LOGGER.error("Error running room rules: %s", e)
        else:
            # Even with automation disabled, track state for DB logging
            self._last_occupied_state = data[STATE_OCCUPIED]

            # v4.2.22: Cover automation runs independently of the master
            # automation switch (Option A). Timed open/close are
            # occupancy-independent (sunrise/sunset/time-based), so they
            # should still fire when a user has disabled lights/fans
            # automation but left CoverAutomationSwitch on.
            #
            # Review fix H2: respect _skip_first_automation just like the
            # master `elif` branch does — on first refresh after restart,
            # don't fire blind commands until the next cycle (sensors may
            # not have settled and dedup state is fresh).
            if (
                not self._skip_first_automation
                and self._is_cover_automation_enabled()
            ):
                self.automation._refresh_config()
                try:
                    await self.automation.check_timed_cover_open()
                    await self.automation.check_timed_cover_close()
                except Exception as e:
                    _LOGGER.error(
                        "Error in independent cover automation: %s", e
                    )

        # FIX A (second fix-up — D-HIGH-1): humidity handler runs EXACTLY
        # ONCE per tick, REGARDLESS of master-automation / skip-first /
        # toggle-#3 state. The handler itself honors the gate stack:
        #   - VENTING (turn-on, off-threshold, EMA spike, presence-runtime,
        #     sleep-policy off) requires `automation_enabled=True` AND
        #     toggle #3 ON inside the handler.
        #   - The max-runtime SAFETY CAP fires universally — it is the
        #     backstop, not comfort automation.
        # Skip-first suppresses venting (anchor just seeded ⇒ elapsed≈0
        # so the cap won't false-fire); the cap still evaluates so a
        # post-restart fan that was already past its cap is force-off'd.
        try:
            await self.automation.handle_humidity_based_fan_control(
                data.get(STATE_HUMIDITY),
                room_occupied=data.get(STATE_OCCUPIED),
                # D1 (bathroom-exhaust occupancy-and-resend): humidity
                # venting is decoupled from the master-automation switch.
                # The `automation_enabled` kw here now carries ONLY the
                # skip-first gate; the handler itself consults toggle #3
                # for the venting path, and the safety cap runs regardless.
                automation_enabled=humidity_venting_enabled(
                    _skip_first_this_tick,
                ),
            )
        except Exception as e:
            _LOGGER.error("Error in humidity-fan automation: %s", e)

        # SHARED-SPACE-FAILSAFE-PAUSED-ROOMS (option A): the vacancy-gated
        # shared-space night failsafe runs EXACTLY ONCE per tick whether or
        # not the room's master automation switch is on — it is a safety
        # net, not daytime occupancy automation (Kitchen 2026-11: paused
        # room left the overhead on all night). Gates kept here:
        #   - skip-first (first refresh after restart): occupancy has not
        #     been synced to a real tick yet, so never act on it.
        #   - ManualMode ON: the operator's "hands off this room" switch
        #     (it folds into _is_automation_enabled, but is distinct from
        #     the master pause) — kept, conservatively.
        # Override occupied/vacant already shaped data[STATE_OCCUPIED].
        # The body (automation.check_scheduled_auto_off) owns shared-space,
        # hour window, once-per-night and boot-settle gates.
        if (
            not _skip_first_this_tick
            and self._get_room_switch_state("manual_mode") is not True
        ):
            try:
                self.automation._refresh_config()
                # Review B HIGH: in an enabled room a person's manual-ON
                # light hold ends when the room empties (handle_occupancy_
                # change -> release_light_holds_on_vacancy). That handler
                # never runs in a PAUSED room, so the hold would make the
                # failsafe skip the very light it exists to catch. Mirror
                # the enabled-room release on a paused + vacant tick.
                # Enabled-room semantics are unchanged.
                if (
                    not data.get(STATE_OCCUPIED, False)
                    and not self._is_automation_enabled()
                ):
                    self.automation.release_light_holds_on_vacancy()
                await self._run_shared_space_failsafe(data)
            except Exception as e:
                _LOGGER.error("Error in shared-space night failsafe: %s", e)

        # === Data Logging (for Phase 3 & 4) ===
        database = self.hass.data[DOMAIN].get("database")
        if database:
            # Log occupancy changes (use was_occupied captured before _last_occupied_state update)
            await self._async_log_occupancy_edge(
                database, data, was_occupied, now,
            )
            
            # Log environmental data (every 5 minutes)
            if self._last_env_log is None or (now - self._last_env_log).total_seconds() >= 300:
                await database.log_environmental_data(
                    self.entry.entry_id,
                    {
                        'temperature': data.get(STATE_TEMPERATURE),
                        'humidity': data.get(STATE_HUMIDITY),
                        'illuminance': data.get(STATE_ILLUMINANCE),
                        'occupied': data.get(STATE_OCCUPIED),
                    }
                )
                self._last_env_log = now
            
            # Log energy snapshots (every 5 minutes)
            if self._last_energy_log is None or (now - self._last_energy_log).total_seconds() >= 300:
                await database.log_energy_snapshot(
                    self.entry.entry_id,
                    {
                        'power_watts': total_power,
                        'occupied': data.get(STATE_OCCUPIED),
                        'lights_on': data.get(STATE_LIGHTS_ON_COUNT, 0),
                        'fans_on': data.get(STATE_FANS_ON_COUNT, 0),
                        'switches_on': data.get(STATE_SWITCHES_ON_COUNT, 0),
                        'covers_open': data.get(STATE_COVERS_OPEN_COUNT, 0),
                    }
                )
                self._last_energy_log = now
        
        # === Phase 2+3: Energy & Prediction Queries (cached, 5-min TTL) ===
        # v4.0.10: These DB queries were running every 30s across 31 rooms,
        # causing 3-15s of DB contention per refresh. The data changes slowly
        # (hourly/daily patterns), so a 5-minute cache eliminates ~90% of queries.
        if database:
            cache_age = (
                (now - self._last_prediction_query).total_seconds()
                if self._last_prediction_query else 999
            )
            if cache_age >= 300:
                cache = {}

                # Energy: weekly + monthly
                week_ago = now - timedelta(days=7)
                cache[STATE_ENERGY_WEEKLY] = await database.get_energy_for_period(
                    self.entry.entry_id, week_ago, now,
                )
                month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
                cache[STATE_ENERGY_MONTHLY] = await database.get_energy_for_period(
                    self.entry.entry_id, month_start, now,
                )

                # Predictions
                prediction = await database.get_next_occupancy_prediction(self.entry.entry_id)
                if prediction:
                    cache["_next_time"] = prediction[0]
                    cache["_next_confidence"] = prediction[1]
                else:
                    cache["_next_time"] = None
                    cache["_next_confidence"] = None

                occupancy_pct = await database.get_occupancy_percentage(self.entry.entry_id, days=7)
                if occupancy_pct is not None:
                    cache[STATE_OCCUPANCY_PCT_7D] = round(occupancy_pct, 1)

                peak_hour = await database.get_peak_occupancy_hour(self.entry.entry_id, days=7)
                if peak_hour is not None:
                    import datetime as _dt
                    t = _dt.time(hour=peak_hour)
                    cache[STATE_PEAK_OCCUPANCY_TIME] = t.strftime("%I:00 %p")

                self._cached_predictions = cache
                self._last_prediction_query = now  # Set AFTER cache to ensure retry on failure

            # Apply cached values to data dict
            if STATE_ENERGY_WEEKLY in self._cached_predictions:
                data[STATE_ENERGY_WEEKLY] = self._cached_predictions[STATE_ENERGY_WEEKLY]
            if STATE_ENERGY_MONTHLY in self._cached_predictions:
                data[STATE_ENERGY_MONTHLY] = self._cached_predictions[STATE_ENERGY_MONTHLY]

            # Energy costs (computed fresh from cached energy values)
            # v4.6.8: Use TOU-aware rate via helper (EC first, then global, default).
            electricity_rate, _rate_src = _get_effective_rate_kwh(self.hass)
            if data.get(STATE_ENERGY_WEEKLY) is not None:
                data[STATE_ENERGY_COST_WEEKLY] = round(data[STATE_ENERGY_WEEKLY] * electricity_rate, 2)
            if data.get(STATE_ENERGY_MONTHLY) is not None:
                data[STATE_ENERGY_COST_MONTHLY] = round(data[STATE_ENERGY_MONTHLY] * electricity_rate, 2)
            if data.get(STATE_POWER_CURRENT) is not None:
                power_kw = data[STATE_POWER_CURRENT] / 1000.0
                data[STATE_COST_PER_HOUR] = round(power_kw * electricity_rate, 3)

            # Prediction values — next_occupancy_in recomputed each cycle (countdown)
            next_time = self._cached_predictions.get("_next_time")
            if next_time is not None:
                data[STATE_NEXT_OCCUPANCY_TIME] = next_time
                data[STATE_OCCUPANCY_CONFIDENCE] = self._cached_predictions.get("_next_confidence")
                now_aware = now.replace(tzinfo=next_time.tzinfo) if next_time.tzinfo else now
                minutes_until = int((next_time - now_aware).total_seconds() / 60)
                data[STATE_NEXT_OCCUPANCY_IN] = max(0, minutes_until)
                precool_lead = 15
                preheat_lead = 20
                data[STATE_PRECOOL_START_TIME] = next_time - timedelta(minutes=precool_lead)
                data[STATE_PREHEAT_START_TIME] = next_time - timedelta(minutes=preheat_lead)
                data[STATE_PRECOOL_LEAD_MINUTES] = precool_lead
                data[STATE_PREHEAT_LEAD_MINUTES] = preheat_lead

            if STATE_OCCUPANCY_PCT_7D in self._cached_predictions:
                data[STATE_OCCUPANCY_PCT_7D] = self._cached_predictions[STATE_OCCUPANCY_PCT_7D]
            if STATE_PEAK_OCCUPANCY_TIME in self._cached_predictions:
                data[STATE_PEAK_OCCUPANCY_TIME] = self._cached_predictions[STATE_PEAK_OCCUPANCY_TIME]

        # v3.20.0: Throttled room state DB backup (every 5 minutes)
        if (
            self._last_room_state_save is None
            or (now - self._last_room_state_save).total_seconds() > 300
        ):
            self._last_room_state_save = now
            db = self.hass.data.get(DOMAIN, {}).get("database")
            if db:
                room_id = self.entry.entry_id
                state = {
                    "became_occupied_time": (
                        self._became_occupied_time.isoformat()
                        if self._became_occupied_time
                        else None
                    ),
                    "last_occupied_state": self._last_occupied_state,
                    "occupancy_first_detected": (
                        self._occupancy_first_detected.isoformat()
                        if self._occupancy_first_detected
                        else None
                    ),
                    "failsafe_fired": self._failsafe_fired,
                    "last_trigger_source": self._last_trigger_source,
                    "last_lux_zone": self._last_lux_zone,
                    "last_timed_open_date": (
                        self.automation._last_timed_open_date
                        if hasattr(self, "automation") and self.automation
                        else None
                    ),
                    "last_timed_close_date": (
                        self.automation._last_timed_close_date
                        if hasattr(self, "automation") and self.automation
                        else None
                    ),
                }
                # v3.20.0 review fix: await directly instead of fire-and-forget
                # (Bug Class #19 — aiosqlite INSERT is sub-ms, won't block refresh)
                await db.save_room_state(room_id, state)

        self._recent_occupancy_sources.append(
            str(data.get(STATE_OCCUPANCY_SOURCE, "none"))
        )
        self._recent_radar_sole_ring.append(
            bool(data.get(STATE_RADAR_SOLE_TICK, False))
        )

        # Reconcile-on-Return (v5.8.0, D2.7 grace + D2.11 quarantine): once the
        # presence boot-settle gate has released, arm the reconciler's post-boot
        # grace window (idempotent), then poll for stability-proven quarantine
        # release. Both are cheap, in-memory, and take ZERO DB writes (D2.8).
        reconciler = getattr(self, "_actuator_reconciler", None)
        if reconciler is not None:
            # D-MED: quarantine release is single-sourced by this poll, so it
            # must survive a degraded grace-arm. Guard the two calls SEPARATELY
            # so a failure arming grace cannot strand a quarantined device
            # forever (and vice versa).
            try:
                if reconciler._boot_settle_done():
                    reconciler.note_boot_settle_released()
            except Exception:  # noqa: BLE001 — must never fail refresh
                _LOGGER.debug("reconciler grace-arm raised", exc_info=True)
            try:
                reconciler.check_quarantine_release()
            except Exception:  # noqa: BLE001 — must never fail refresh
                _LOGGER.debug("reconciler quarantine poll raised", exc_info=True)

        return data

    def recent_occupancy_sources(self) -> list[str]:
        """Return the recent-tick occupancy_source ring as a list (newest last)."""
        return list(self._recent_occupancy_sources)

    def recent_radar_sole_ring(self) -> list[bool]:
        """D1d: recent-tick capability radar-sole ring (newest last)."""
        return list(self._recent_radar_sole_ring)

    def is_radar(self, entity_id: str) -> bool:
        """D1a: positive-evidence radar classification for this room
        (override > CONF kind mmwave > device family). Fail-closed."""
        try:
            from .fan_veto import is_radar_entity  # noqa: PLC0415
            room_config = {**self.entry.data, **(self.entry.options or {})}
            return bool(is_radar_entity(self.hass, room_config, entity_id))
        except Exception:  # noqa: BLE001 — fail-closed
            return False

    def _live_on_set(self, *sensor_lists) -> list[str]:
        """Fusion-filtered, currently-on entities across ``sensor_lists``
        (deduped, order-preserving)."""
        out: list[str] = []
        for sensors in sensor_lists:
            for s in self._fusion_filter_active(sensors or []):
                if s not in out and self._is_sensor_on(s):
                    out.append(s)
        return out

    def _radar_sole_on_set(
        self, motion_sensors, mmwave_sensors, occupancy_sensors,
    ) -> bool:
        """D1b: on-set non-empty AND every on entity is radar-bearing."""
        on_set = self._live_on_set(
            motion_sensors, mmwave_sensors, occupancy_sensors,
        )
        return bool(on_set) and all(self.is_radar(e) for e in on_set)

    def any_radar_bearing_on_now(self) -> bool:
        """D1d: True iff any radar-bearing entity (any CONF list) is on
        right now — the recheck VACATED gate's live read."""
        on_set = self._live_on_set(
            self._get_config(CONF_MOTION_SENSORS, []),
            self._get_config(CONF_MMWAVE_SENSORS, []),
            self._get_config(CONF_OCCUPANCY_SENSORS, []),
        )
        return any(self.is_radar(e) for e in on_set)

    def apply_fan_recheck_release(self) -> None:
        """Force vacancy from the room-tier fan-recheck mechanism.

        Mirrors the failsafe clear path (coordinator.py:1509-1513): clears
        _last_motion_time + _became_occupied_time so the next tick sees a
        clean unoccupied state. Marks STATE_OCCUPANCY_SOURCE with the
        new "fan_recheck_release" value so HVAC + dashboards can see why.
        Does NOT touch _failsafe_fired — this is a separate mechanism and
        composes with failsafe.
        """
        if self.data is None:
            self.data = {}
        self.data[STATE_OCCUPIED] = False
        self.data[STATE_OCCUPANCY_SOURCE] = OCCUPANCY_SOURCE_FAN_RECHECK_RELEASE
        self.data[STATE_TIMEOUT_REMAINING] = 0
        self._last_motion_time = None
        # FIX C (second fix-up): snapshot before clear so the humidity
        # handler can read the just-ended session's duration on the
        # Mode-2 fan-recheck vacancy force path (was silently bypassed,
        # leaving the post-vacancy presence-runtime window mis-armed).
        if self._became_occupied_time is not None:
            self._last_occupied_since_for_handler = (
                self._became_occupied_time
            )
        self._became_occupied_time = None
        # HIGH-1: clear BLE-only anchor on true vacancy so a stale
        # hours-old value cannot poison the next occupancy session.
        self._ble_only_hold_since = None
        self._ble_absent_since = None
        self._ble_grace_used = False
        was_occupied = self._last_occupied_state
        self._last_occupied_state = False
        # Review (occupancy-dwell branch): this release sets
        # _last_occupied_state False OUT OF BAND, so the next tick sees no
        # occupied->vacant edge and writes no exit row. Write it here (the
        # motion stamp is already cleared, so duration is NULL), through the
        # same writer. Only on a real occupied->vacant change.
        database = self.hass.data.get(DOMAIN, {}).get("database")
        if was_occupied and database is not None:
            self.entry.async_create_background_task(
                self.hass,
                self._async_log_occupancy_edge(
                    database, {STATE_OCCUPIED: False}, True, dt_util.now(),
                ),
                "ura_fan_recheck_exit_row",
            )
        # HVAC fast occupancy response (plan §4.1): a fan-recheck release
        # ends HVAC evidence WITHOUT stamping (no falling-edge stamp either)
        # — the release is a correction of a fan-induced signal, not a last
        # sighting. The next refresh carries OCCUPANCY_SOURCE_FAN_RECHECK_
        # RELEASE, which the stamp treats as suppressed.
        self._hvac_evidence_active = False
        room_name = self.entry.data.get("room_name", "unknown")
        _LOGGER.info(
            "Room %s: fan-recheck released occupancy (mmwave drop confirmed "
            "with fan off)",
            room_name,
        )

    async def _dispatch_occupancy_automation(
        self,
        data: dict[str, Any],
        was_occupied: bool,
        room_name: str,
        now: datetime,
    ) -> None:
        """Occupancy-edge automation (automation enabled, not first refresh).

        A real edge calls ``handle_occupancy_change`` (edge=True) and, on a
        vacancy of a ``turn_off`` room, schedules the RESILIENCE-003 exit
        verify. The v3.16 BLE -> real-sensor re-trigger (room already
        occupied) calls it with ``edge=False``.
        """
        # Handle occupancy changes
        if data[STATE_OCCUPIED] != self._last_occupied_state:
            self._last_occupied_state = data[STATE_OCCUPIED]
            self._last_occupancy_source = data.get(STATE_OCCUPANCY_SOURCE, "none")
            try:
                await self.automation.handle_occupancy_change(
                    data[STATE_OCCUPIED],
                    data
                )
            except Exception as e:
                _LOGGER.error("Error in occupancy automation: %s", e)

            # Activity log: occupancy entry/exit
            activity_logger = self.hass.data.get(DOMAIN, {}).get("activity_logger")
            if activity_logger:
                occ_source = data.get(STATE_OCCUPANCY_SOURCE, "unknown")
                occ_action = "occupancy_entry" if data[STATE_OCCUPIED] else "occupancy_exit"
                occ_desc = (
                    f"Room occupied (source: {occ_source})"
                    if data[STATE_OCCUPIED]
                    else "Room vacated"
                )
                # setup/unload symmetry: tracked via the room entry.
                self.entry.async_create_background_task(
                    self.hass,
                    activity_logger.log(
                        coordinator="room",
                        action=occ_action,
                        description=occ_desc,
                        room=room_name,
                        details={"source": occ_source},
                    ),
                    # B-MED-3: bound task name to entry_id slice
                    # (was f"ura_activity_log_{occ_action}_{room_name}"
                    # — unbounded room_name values were polluting HA's
                    # _tasks debug surface).
                    f"ura_activity_log_occ_{self.entry.entry_id[:8]}",
                )

            # RESILIENCE-003: Verify vacancy exit — non-blocking delayed task
            if was_occupied and not data[STATE_OCCUPIED]:
                exit_action = self._get_config(CONF_EXIT_LIGHT_ACTION, LIGHT_ACTION_TURN_OFF)
                if exit_action == LIGHT_ACTION_TURN_OFF:
                    # setup/unload symmetry: tracked via the room
                    # entry so the delayed verify is cancelled
                    # on entry unload/reload.
                    # Review B M1: a newer vacancy edge supersedes an
                    # in-flight verify (sequence number; the old task bails
                    # after its wait) so one stuck episode is retried and
                    # counted once.
                    self._exit_verify_seq = getattr(self, "_exit_verify_seq", 0) + 1
                    self.entry.async_create_background_task(
                        self.hass,
                        self._delayed_exit_verify(
                            room_name, data, seq=self._exit_verify_seq,
                        ),
                        # B-MED-3: bound task name to entry_id slice.
                        f"ura_delayed_exit_verify_{self.entry.entry_id[:8]}",
                    )

        # v3.16: Re-trigger entry when occupancy source transitions from
        # BLE-only to a real sensor (motion/mmwave/occupancy). BLE may have
        # been holding the room "occupied" while lights were off or timed out.
        # Physical entry should ensure lights turn on.
        # 60s cooldown prevents rapid re-entry thrashing from flaky sensors.
        elif data[STATE_OCCUPIED] and self._last_occupied_state:
            current_source = data.get(STATE_OCCUPANCY_SOURCE, "none")
            prev_source = self._last_occupancy_source
            if prev_source == "ble" and current_source in (
                "motion", "mmwave", "occupancy_sensor",
            ):
                cooldown_ok = (
                    self._last_source_reentry_time is None
                    or (now - self._last_source_reentry_time).total_seconds() > 60
                )
                if cooldown_ok:
                    self._last_source_reentry_time = now
                    _LOGGER.info(
                        "Room %s: Source transition ble→%s — re-triggering entry",
                        room_name, current_source,
                    )
                    try:
                        # Not an occupancy edge (room already occupied):
                        # never uses the sleep-gate quick-return record.
                        await self.automation.handle_occupancy_change(
                            True, data, edge=False,
                        )
                    except Exception as e:
                        _LOGGER.error("Error in source-transition entry: %s", e)
            self._last_occupancy_source = current_source

    def _exit_verify_superseded(self, seq: int | None) -> bool:
        """A newer vacancy edge scheduled another verify (Review B M1)."""
        return seq is not None and seq != getattr(self, "_exit_verify_seq", seq)

    async def _delayed_exit_verify(
        self, room_name: str, data: dict[str, Any], seq: int | None = None,
    ) -> None:
        """RESILIENCE-003: verify the exit turned the room's lights off.

        SLEEP-GATE-LEAVES-MAIN-LIGHTS-ON-1 D3: counts only what the room's
        exit controls (``automation.exit_verify_targets``, i.e.
        ``effective_exit_set``), waits ``EXIT_VERIFY_DELAY_S`` + the room's
        off transition, retries once with lights only
        (``automation.retry_exit_lights``: no record write, no bypass reset,
        no hold release, no covers / switches), re-reads once, and feeds D4.
        """
        vacancy_wall = dt_util.utcnow()
        try:
            transition = float(self._get_config(CONF_LIGHT_TRANSITION_OFF, 3) or 0)
        except (TypeError, ValueError):
            transition = 0.0
        delay = EXIT_VERIFY_DELAY_S + max(transition, 0.0)
        await asyncio.sleep(delay)
        if self._exit_verify_superseded(seq):
            return
        self._last_exit_verify_time = dt_util.now()
        # Re-check: if room became occupied again, skip retry
        if self.data and self.data.get(STATE_OCCUPIED):
            _LOGGER.debug("Room %s: Re-occupied during exit verify delay — skipping retry", room_name)
            self._last_exit_verify_result = "skipped_reoccupied"
            return
        # ROOM-OVERRIDE-SWITCH-FORGOTTEN-1: the room was paused (Automation
        # switch off / Manual Mode on) during the 3 s delay — a paused room
        # never has its lights turned off by automation.
        if not self._is_automation_enabled():
            _LOGGER.debug("Room %s: Paused during exit verify delay — skipping retry", room_name)
            self._last_exit_verify_result = "skipped_paused"
            return
        still_on = self._exit_targets_on()
        if not still_on:
            self._last_exit_verify_result = "confirmed"
            return
        _LOGGER.warning(
            "Room %s: Exit automation may have failed — %d light(s) still "
            "on (%s). Retrying lights only.",
            room_name, len(still_on), still_on,
        )
        try:
            await self.automation.retry_exit_lights()
        except Exception as e:  # noqa: BLE001
            _LOGGER.error(
                "Room %s: Retry exit automation also failed: %s",
                room_name, e,
            )
            self._last_exit_verify_result = "retry_failed"
            return
        self._last_exit_verify_result = "retried"
        await asyncio.sleep(delay)
        if self._exit_verify_superseded(seq):
            return
        # Re-occupied or paused during the second wait: lights legitimately on.
        if (self.data and self.data.get(STATE_OCCUPIED)) or (
            not self._is_automation_enabled()
        ):
            return
        still_on = self._exit_targets_on()
        if not still_on:
            return
        self._last_exit_verify_result = "still_on_after_retry"
        # D4: ignore entities a person turned on after the vacancy (non-URA
        # context with last_changed past the vacancy time).
        from .ura_context import is_ura_context  # noqa: PLC0415
        unexplained = []
        for entity_id in still_on:
            st = self.hass.states.get(entity_id)
            ctx = getattr(st, "context", None)
            changed = getattr(st, "last_changed", None)
            person_on = (
                not is_ura_context(ctx)
                and changed is not None
                and changed > vacancy_wall
            )
            if not person_on:
                unexplained.append(entity_id)
        if not unexplained:
            return
        _LOGGER.warning(
            "Room %s: exit lights still on after retry: %s",
            room_name, unexplained,
        )
        count = self.automation.note_exit_still_on()
        if EXIT_STILL_ON_PAGE_MIN_PER_DAY > 0 and count >= EXIT_STILL_ON_PAGE_MIN_PER_DAY:
            from .domain_coordinators._stuck_signal_nm import (  # noqa: PLC0415
                fire_stuck_signal,
            )
            await fire_stuck_signal(
                self.hass,
                kind="exit_lights_still_on",
                key=(self.entry.entry_id,),
                severity="HIGH",
                diagnosis=(
                    f"{room_name}: lights still on after the exit retry on "
                    f"{count} vacancies today ({', '.join(unexplained)})."
                ),
                remedy=(
                    "Check the light is reachable and that its integration "
                    "accepts turn_off; see the room's Automation Health sensor."
                ),
                title_override=f"Exit lights still on: {room_name}",
            )

    def _exit_targets_on(self) -> list[str]:
        """D3: members of the room's exit target set that read ``on``.

        ``unavailable`` / ``unknown`` are not ``on``.
        """
        targets = self.automation.exit_verify_targets()
        out = []
        for entity_id in targets:
            st = self.hass.states.get(entity_id)
            if st is not None and st.state == "on":
                out.append(entity_id)
        return out

    def set_last_action(
        self,
        action_type: str,
        description: str,
        entity: str | list[str] | None = None
    ) -> None:
        """
        Record the last automation action for tracking.
        Called by automation.py methods after performing actions.

        Args:
            action_type: Type of action ("turn_on", "turn_off", "set_temperature", etc.)
            description: Human-readable description ("Turned on 3 lights", "Set fan to medium")
            entity: Single entity_id or list of entity_ids affected
        """
        self._last_action_type = action_type
        self._last_action_description = description
        self._last_action_entity = entity
        self._last_action_time = dt_util.now()

        _LOGGER.debug(
            "Action recorded for %s: %s (%s)",
            self.entry.data.get("room_name"),
            description,
            action_type
        )

        # Activity log: light on/off from set_last_action (sync method)
        activity_logger = self.hass.data.get(DOMAIN, {}).get("activity_logger")
        if activity_logger:
            room_name = self.entry.data.get("room_name")
            entity_id = entity[0] if isinstance(entity, list) and entity else entity
            # setup/unload symmetry: tracked via the room entry.
            self.entry.async_create_background_task(
                self.hass,
                activity_logger.log(
                    coordinator="room",
                    action=f"light_{action_type}",
                    description=description,
                    room=room_name,
                    entity_id=entity_id,
                ),
                # B-MED-3: bound task name to entry_id slice.
                f"ura_activity_log_light_{self.entry.entry_id[:8]}",
            )
    
    def get_last_trigger_info(self) -> dict[str, Any]:
        """Get last trigger information for sensors."""
        return {
            "source": self._last_trigger_source,
            "entity": self._last_trigger_entity,
            "time": self._last_trigger_time,
        }
    
    def get_last_action_info(self) -> dict[str, Any]:
        """Get last action information for sensors."""
        return {
            "type": self._last_action_type,
            "description": self._last_action_description,
            "entity": self._last_action_entity,
            "time": self._last_action_time,
        }

    async def _async_log_occupancy_edge(
        self, database, data: dict, was_occupied, now: datetime,
    ) -> None:
        """Write the occupancy_events entry/exit row for this tick's edge.

        The exit row is ALWAYS written on the in-tick occupied->vacant edge.
        The fan-demote and failsafe paths clear ``_last_motion_time`` inside
        the tick, so the edge is still seen here and ``duration`` (seconds
        since last motion) is None. The fan-recheck release sets
        ``_last_occupied_state`` False out of band, so the tick sees no edge;
        ``apply_fan_recheck_release`` calls this writer itself. A missing exit
        row made the episode readers count phantom occupancy (review A,
        occupancy-dwell branch; live 2026-10: 50 entry->entry vs 1586
        entry->exit in 7 days).
        """
        if data[STATE_OCCUPIED] == was_occupied:
            return
        if data[STATE_OCCUPIED]:
            trigger = data.get(STATE_OCCUPANCY_SOURCE, "motion")
            await database.log_occupancy_event(
                self.entry.entry_id, "entry", trigger,
            )
            return
        duration = (
            int((now - self._last_motion_time).total_seconds())
            if self._last_motion_time else None
        )
        await database.log_occupancy_event(
            self.entry.entry_id, "exit", None, duration,
        )

    def get_became_occupied_time(self) -> datetime | None:
        """
        Get timestamp when the room became occupied in the current session.
        
        v3.2.4: Used by PersonTrackingCoordinator for Tier 3 disambiguation
        when multiple rooms share a BLE scanner. The most recently occupied
        room wins when both rooms are occupied.
        
        Returns:
            datetime when room became occupied, or None if not currently occupied
        """
        return self._became_occupied_time

    def occupied_since(self) -> datetime | None:
        """Arc step 8 (PLANNING_identity_actions_v6.md §5.5): the room's
        current occupancy onset, for the arrival "occupied before this
        person" gate. Read-only; the same value as
        ``get_became_occupied_time`` (REUSED, one source: delegates to it).
        Set at the vacant-to-occupied edge and by the camera override;
        None while the room is not occupied.
        """
        return self.get_became_occupied_time()

    def _stamp_hvac_evidence(
        self,
        data: dict[str, Any],
        any_sensor_active: bool,
        grace_hold: bool,
        now: datetime,
    ) -> bool:
        """HVAC fast occupancy response (v5.103.20, plan §4.1) — the ONE
        evidence stamp, called from `_async_update_data` after the override
        switches and before skip-first. Returns `evidence_now`.

        `any_sensor_active` / `grace_hold` are the post-filter values that
        drove lighting this refresh. Camera / BLE count ONLY through the
        override blocks' own verdict (`source in ("camera", "ble")`), so they
        inherit the failsafe guards, the BLE chain rule and the BLE cap —
        BLE can never arm a cold room. A suppressed source (fan-demoted
        mmWave, failsafe, fan-recheck release) gives neither a stamp nor a
        falling-edge stamp, so a fan-induced or stuck signal cannot extend
        the HVAC hold. Override Vacant = no evidence. Writes ONLY the three
        `_hvac_evidence*` fields — nothing that lighting reads.
        """
        source = data.get(STATE_OCCUPANCY_SOURCE)
        suppressed = source in (
            OCCUPANCY_SOURCE_MMWAVE_FAN_DEMOTED,
            "failsafe",
            OCCUPANCY_SOURCE_FAN_RECHECK_RELEASE,
        )
        evidence_now = (
            (not suppressed)
            and (not self._is_override_vacant())
            and (
                bool(any_sensor_active)
                or (bool(grace_hold) and bool(self._last_occupied_state))
                or source in ("camera", "ble")
                or self._is_override_occupied()
            )
        )
        if evidence_now and not self._hvac_evidence_active:
            # Onset of a new evidence stretch (plan §4.1). Kept across the
            # falling edge so D5 can join stretches into one episode.
            self._hvac_evidence_onset = now
        if evidence_now or (self._hvac_evidence_active and not suppressed):
            # Rising / held: stamp. Falling edge: stamp once (~2 s late is
            # safer than up to 35 s early).
            self._last_hvac_evidence_time = now
        self._hvac_evidence_active = evidence_now
        return evidence_now

    def get_last_hvac_evidence_time(self) -> datetime | None:
        """HVAC fast occupancy response (v5.103.20): last refresh at which
        this room had HVAC evidence (plus the falling-edge refresh). None
        until the first evidence after a restart. Read by the HVAC producer
        (`hvac_zones.update_room_conditions`) and the fast-path listener;
        readers MUST accept it via `isinstance(ev, datetime)`."""
        return self._last_hvac_evidence_time

    def is_hvac_evidence_active(self) -> bool:
        """True iff the room had HVAC evidence at its latest refresh. Covers
        hold 0 and holds shorter than a poll: while a sensor is on the room
        stays HVAC-occupied regardless of the hold value."""
        return bool(self._hvac_evidence_active)

    def get_hvac_evidence_onset(self) -> datetime | None:
        """Start of the current (or most recent) contiguous HVAC-evidence
        stretch (plan §4.1). D5 (`hvac_zones._d5_update`) joins stretches
        whose onset is within J of the previous evidence into one episode.
        None until the first evidence after a restart."""
        return self._hvac_evidence_onset
