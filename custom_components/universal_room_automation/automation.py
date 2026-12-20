"""Automation logic for Universal Room Automation."""
# v4.5.2 D1: PEP 563 deferred annotation evaluation. Production runs on
# Python 3.14+ where `float | None` works natively, but the dev test
# environment (Python 3.9.6) cannot compile such hints at module load,
# blocking test collection. `from __future__ import annotations` defers
# annotation evaluation to string form, restoring 3.9-compat without any
# runtime behavior change. Zero risk on 3.14+.
from __future__ import annotations

#
# Universal Room Automation vv4.5.0.4
# Build: 2026-01-04
# File: automation.py
# v3.3.1.1: Added int() cast to get_auto_off_hour to handle NumberSelector float values
# v3.2.9: Added switch support for temperature-based fans (not just humidity fans)
# v3.2.8.2: Multi-domain auto/manual devices (lights, fans, switches, input_booleans)
# v3.2.8.2: Multi-domain humidity fans (fans, switches)
#

import asyncio
import logging
import math
import time as _time
from collections import deque
from datetime import datetime, time, timedelta
from typing import Any

from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers import sun

from .cover_ownership import (
    configured_security_garages,
    is_security_owned_cover_by_registry,
    is_security_owned_or_configured_cover,
)
from homeassistant.util import dt as dt_util
from homeassistant.const import (
    STATE_ON,
    STATE_OFF,
    SERVICE_TURN_ON,
    SERVICE_TURN_OFF,
)

from .const import (
    # Automation behavior
    CONF_ENTRY_LIGHT_ACTION,
    CONF_EXIT_LIGHT_ACTION,
    CONF_ILLUMINANCE_THRESHOLD,
    CONF_LIGHT_BRIGHTNESS_PCT,
    CONF_LIGHT_TRANSITION_ON,
    CONF_LIGHT_TRANSITION_OFF,
    # Slice B' role pickers
    CONF_LIGHTS_ON_ENTRY,
    CONF_LIGHTS_LEAVE_ON_WHEN_EMPTY,
    CONF_AWAY_TURN_OFF_LEAVE_ON,
    CONF_ENTRY_COVER_ACTION,
    CONF_EXIT_COVER_ACTION,
    CONF_OPEN_TIMING_MODE,
    CONF_OPEN_TIME_START,
    CONF_OPEN_TIME_END,
    CONF_SUNRISE_OFFSET,
    CONF_CLOSE_TIMING_MODE,
    CONF_CLOSE_TIME,
    CONF_SUNSET_OFFSET,
    CONF_TIMED_CLOSE_ENABLED,
    # v3.6.39: New cover open/close config
    CONF_COVER_OPEN_MODE,
    COVER_OPEN_NONE,
    COVER_OPEN_ON_ENTRY,
    COVER_OPEN_AT_TIME,
    COVER_OPEN_ON_ENTRY_AFTER_TIME,
    COVER_OPEN_AT_TIME_OR_ON_ENTRY,
    CONF_COVER_OPEN_TIME_SOURCE,
    TIME_SOURCE_SUNRISE,
    TIME_SOURCE_SPECIFIC_HOUR,
    CONF_COVER_OPEN_HOUR,
    DEFAULT_COVER_OPEN_HOUR,
    CONF_COVER_CLOSE_TIME_SOURCE,
    TIME_SOURCE_SUNSET,
    CONF_COVER_CLOSE_HOUR,
    DEFAULT_COVER_CLOSE_HOUR,
    # Light actions
    LIGHT_ACTION_NONE,
    LIGHT_ACTION_TURN_ON,
    LIGHT_ACTION_TURN_ON_IF_DARK,
    LIGHT_ACTION_TURN_OFF,
    LIGHT_ACTION_LEAVE_ON,
    # Cover actions (legacy)
    COVER_ACTION_NONE,
    COVER_ACTION_ALWAYS,
    COVER_ACTION_SMART,
    COVER_ACTION_AFTER_SUNSET,
    # Timing modes (legacy)
    TIMING_MODE_SUN,
    TIMING_MODE_TIME,
    TIMING_MODE_BOTH_LATEST,
    TIMING_MODE_BOTH_EARLIEST,
    # Climate
    CONF_CLIMATE_ENTITY,
    CONF_HVAC_COORDINATION_ENABLED,
    CONF_FAN_CONTROL_ENABLED,
    CONF_FAN_TEMP_THRESHOLD,
    CONF_FAN_SPEED_LOW_TEMP,
    CONF_FAN_SPEED_MED_TEMP,
    CONF_FAN_SPEED_HIGH_TEMP,
    CONF_HUMIDITY_FAN_THRESHOLD,
    CONF_HUMIDITY_FAN_TIMEOUT,
    CONF_HUMIDITY_FAN_MAX_RUNTIME,
    CONF_FAN_VACANCY_HOLD,
    DEFAULT_FAN_VACANCY_HOLD,
    CONF_FAN_MANUAL_ON_HOLD_S,
    DEFAULT_FAN_MANUAL_OFF_COOLDOWN_S,
    DEFAULT_FAN_MANUAL_ON_HOLD_S,
    DEFAULT_HUMIDITY_THRESHOLD,
    DEFAULT_HUMIDITY_FAN_TIMEOUT,
    DEFAULT_HUMIDITY_FAN_MAX_RUNTIME,
    DEFAULT_HUMIDITY_FAN_HYSTERESIS,
    # Bathroom-exhaust intelligence cycle
    CONF_HUMIDITY_FAN_CONTROL_ENABLED,
    DEFAULT_HUMIDITY_FAN_CONTROL_ENABLED,
    CONF_WET_ROOM,
    CONF_HUMIDITY_FAN_SPIKE_ENABLED,
    CONF_HUMIDITY_FAN_SPIKE_DELTA_PCT,
    CONF_HUMIDITY_FAN_SPIKE_EMA_ALPHA_S,
    CONF_HUMIDITY_FAN_SPIKE_BASELINE_MODE,
    HUMIDITY_FAN_SPIKE_MODE_EMA,
    HUMIDITY_FAN_SPIKE_MODE_WINDOW_MIN,
    DEFAULT_HUMIDITY_FAN_SPIKE_DELTA_PCT,
    DEFAULT_HUMIDITY_FAN_SPIKE_EMA_ALPHA_S,
    DEFAULT_HUMIDITY_FAN_SPIKE_BASELINE_MODE,
    CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_ENABLED,
    CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_BASE_S,
    CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_PER_MIN_S,
    CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_CAP_S,
    CONF_HUMIDITY_FAN_OCCUPANCY_DWELL_ENABLED,
    CONF_HUMIDITY_FAN_OCCUPANCY_DWELL_S,
    DEFAULT_HUMIDITY_FAN_OCCUPANCY_DWELL_S,
    HUMIDITY_FAN_REASSERT_INTERVAL_S,
    HUMIDITY_FAN_MANUAL_OFF_RESPECT_S,
    CONF_MOTION_SENSORS,
    CONF_OCCUPANCY_SENSORS,
    DEFAULT_HUMIDITY_FAN_PRESENCE_RUNTIME_BASE_S,
    DEFAULT_HUMIDITY_FAN_PRESENCE_RUNTIME_PER_MIN_S,
    DEFAULT_HUMIDITY_FAN_PRESENCE_RUNTIME_CAP_S,
    # Sleep protection
    CONF_SLEEP_PROTECTION_ENABLED,
    CONF_SLEEP_START_HOUR,
    CONF_SLEEP_END_HOUR,
    CONF_SLEEP_BYPASS_MOTION,
    CONF_SLEEP_BLOCK_COVERS,
    CONF_FAN_SLEEP_POLICY,
    CONF_SLEEP_FAN_ON_TEMP_F,
    DEFAULT_SLEEP_FAN_ON_TEMP_F,
    SLEEP_FAN_ON_REARM_S,
    FAN_SLEEP_OFF,
    FAN_SLEEP_REDUCE,
    DEFAULT_FAN_SLEEP_POLICY,
    ENTRY_TYPE_COORDINATOR_MANAGER,
    CONF_ENTRY_TYPE,
    # Devices
    CONF_LIGHTS,
    CONF_LIGHT_CAPABILITIES,
    CONF_FANS,
    CONF_HUMIDITY_FANS,
    CONF_COVERS,
    CONF_AUTO_SWITCHES,  # Legacy - still supported
    CONF_MANUAL_SWITCHES,  # Legacy - still supported
    CONF_AUTO_DEVICES,  # v3.2.8.2: New multi-domain
    CONF_MANUAL_DEVICES,  # v3.2.8.2: New multi-domain
    LIGHT_CAPABILITY_BASIC,
    LIGHT_CAPABILITY_BRIGHTNESS,
    LIGHT_CAPABILITY_FULL,
    # v3.2.2.5: Night lights
    CONF_NIGHT_LIGHTS,
    CONF_NIGHT_LIGHTS_BY_DAY,
    DEFAULT_NIGHT_LIGHTS_BY_DAY,
    CONF_NIGHT_LIGHT_QUIET_ENABLED,
    CONF_NIGHT_LIGHT_QUIET_START,
    DEFAULT_NIGHT_LIGHT_QUIET_ENABLED,
    DEFAULT_NIGHT_LIGHT_QUIET_START,
    CONF_NIGHT_LIGHT_SLEEP_BRIGHTNESS,
    CONF_NIGHT_LIGHT_SLEEP_COLOR,
    CONF_NIGHT_LIGHT_DAY_BRIGHTNESS,
    CONF_NIGHT_LIGHT_DAY_COLOR,
    DEFAULT_NIGHT_LIGHT_SLEEP_BRIGHTNESS,
    DEFAULT_NIGHT_LIGHT_SLEEP_COLOR,
    # NIGHTLIGHT-RED-RECONCILE-PARITY-1: the red-hue decision lives in
    # ``lighting.resolver.night_light_turn_on_params`` now; this module
    # only consumes the composed params dict and no longer references
    # ``NIGHT_LIGHT_SLEEP_HUE`` / ``NIGHT_LIGHT_SLEEP_RED_RGB`` directly.
    DEFAULT_NIGHT_LIGHT_SLEEP_HUE,
    DEFAULT_NIGHT_LIGHT_DAY_BRIGHTNESS,
    DEFAULT_NIGHT_LIGHT_DAY_COLOR,
    # State
    STATE_OCCUPIED,
    STATE_MOTION_DETECTED,
    STATE_DARK,
    STATE_ILLUMINANCE,
    STATE_TEMPERATURE,
    STATE_HUMIDITY,
    # v3.1.0: Shared space and alerts
    CONF_SHARED_SPACE,
    CONF_SHARED_SPACE_AUTO_OFF_HOUR,
    CONF_SHARED_SPACE_AUTO_OFF_CUTOFF_HOUR,
    CONF_ALERT_LIGHTS,
    CONF_ALERT_LIGHT_COLOR,
    ALERT_COLOR_RGB,
    ALERT_COLOR_AMBER,
    DEFAULT_SHARED_SPACE_AUTO_OFF_HOUR,
    DEFAULT_SHARED_SPACE_AUTO_OFF_CUTOFF_HOUR,
    # v3.18.1: HVAC deconfliction
    CONF_ROOM_NAME,
    # v4.7.16.2: bedroom gate for sleep-state occupied fan trust
    CONF_ROOM_TYPE,
    ROOM_TYPE_BEDROOM,
    ROOM_TYPE_GENERIC,
    DOMAIN,
)
# B-L1 fix: hoisted to module top (no import cycle — fan_veto imports
# .const + .domain_coordinators.house_state, no back-reference to automation).
from .fan_veto import should_veto_comfort_fan  # noqa: E402
from .const import FAN_OWNER_HVAC, fan_owner  # noqa: E402
from .const import PREFILL_DETRITUS_TOKEN_RE  # noqa: E402
from .const import (  # noqa: E402
    ARRIVAL_SCENE_RESULT_APPLIED,
    ARRIVAL_SCENE_RESULT_ERROR,
    ARRIVAL_SCENE_RESULT_FALLBACK_APPLIED,
    ARRIVAL_SCENE_RESULT_FALLBACK_FAILED,
    ARRIVAL_SCENE_RESULT_HOLD,
    ARRIVAL_SCENE_RESULT_UNAVAILABLE,
)
# ROOM-CREATE-AREA-PREFILL-DETRITUS-1 (D3): shared production regex.
_PREFILL_DETRITUS_TOKEN_RE = PREFILL_DETRITUS_TOKEN_RE


def _classify_detritus_id(reg, entity_id, token_re, ura_domain):
    """ROOM-CREATE-AREA-PREFILL-DETRITUS-1 (D3) pure classifier.

    Returns a rule_id string if the id is detritus, else None. Shared by
    the runtime guard (`RoomAutomation._actuatable_ids`) and the boot
    scan (`__init__._scan_prefill_detritus`) — single source of truth
    for the three runtime rules (ura_domain / config_category /
    name_backstop). Pure: no logging, no registry read (caller passes
    the already-fetched registry entry).
    """
    if reg is not None:
        if getattr(reg, "platform", None) == ura_domain:
            return "ura_domain"
        if getattr(reg, "entity_category", None) is not None:
            return "config_category"
    if token_re is not None:
        try:
            object_id = entity_id.split(".", 1)[1]
        except IndexError:
            object_id = entity_id
        if token_re.search(object_id):
            return "name_backstop"
    return None
from .const import (  # noqa: E402
    CONF_LIGHT_MANUAL_OFF_COOLDOWN_S,
    CONF_LIGHT_MANUAL_ON_HOLD_S,
    DEFAULT_LIGHT_MANUAL_OFF_COOLDOWN_S,
    DEFAULT_LIGHT_MANUAL_ON_HOLD_S,
    LIGHT_SLOT_DAY,
    LIGHT_SLOT_EVENING,
    LIGHT_SLOT_SLEEP,
    SLEEP_GATE_MAIN_LIGHTS_OFF_ENABLED,
    SLEEP_GATE_QUICK_RETURN_WINDOW_S,
    SLEEP_GATE_RESTORE_SLACK_S,
)
# NIGHTLIGHT-RED-RECONCILE-PARITY-1: hoist the night-light param helper
# out of ``_turn_on_night_lights`` (was a function-local import, Bug
# Class #34). The resolver is HA-free and safe to import at module
# load; the function-local pattern was belt-and-braces for the
# unit-test harness that stubs this package, which the sibling helpers
# already handle at module top (see ``fan_veto`` / ``cover_ownership``
# imports above).
from .lighting.resolver import night_light_turn_on_params as _nl_params  # noqa: E402
from .lighting.resolver import light_transition as _light_transition  # noqa: E402

_LOGGER = logging.getLogger(__name__)


def _humidity_fan_ctx():
    """Return a fresh URA write context for humidity-fan actuations.

    Bathroom-exhaust occupancy-and-resend cycle (2026-10-14, D2 Rev 2
    finding #5). Humidity-fan writes stamp a URA context so the manual-
    OFF state-change listener (``RoomAutomation._on_humidity_fan_state_change``)
    never books a URA emission as a human change. Mirrors
    ``ura_context.ura_write_context`` but is importable from inside this
    module without the test-harness-sensitive guards.
    """
    try:
        from .ura_context import ura_write_context  # noqa: PLC0415
        return ura_write_context()
    except Exception:  # noqa: BLE001
        return None


def _humidity_fan_ctx_is_ura(ctx) -> bool:
    """Return True iff ``ctx`` was minted by :func:`_humidity_fan_ctx`."""
    try:
        from .ura_context import is_ura_context  # noqa: PLC0415
        return is_ura_context(ctx)
    except Exception:  # noqa: BLE001
        return False


def _ura_ctx_kwargs(domain: str) -> dict:
    """``{"context": <URA write context>}`` for light/switch writes, else ``{}``.

    Slice C (v5.103.28). Import is guarded: some unit-test harnesses load
    this module under a package stub without ``__path__``; production
    always resolves it.
    """
    try:
        from .ura_context import ura_ctx_kwargs

        return ura_ctx_kwargs(domain)
    except Exception:  # noqa: BLE001
        return {}

# v4.2.22: Cover command verification tuning.
# Hunter Douglas (and other RF-bridged covers) accept hub-level group calls
# even when individual blinds miss the RF burst. We send per-cover with pacing,
# wait for blinds to physically reach state, then re-issue to stragglers only.
COVER_PACE_SECONDS = 0.3       # delay between per-cover commands
COVER_SETTLE_SECONDS = 8.0     # wait after a batch before re-checking state
COVER_MAX_RETRIES = 2          # retry attempts for stragglers (3 total tries)
COVER_RETRY_BACKOFF_BASE = 2.0 # 2s, 4s between retries


def _get_fan_oracle(hass):
    """FAN-LAYER-1 Session 2: fetch the FanPolicyOracle singleton or None.

    Non-throwing accessor. Called from RoomAutomation @property descriptors
    that delegate `_fan_manual_off_until` / `_fan_manual_on_until` reads and
    writes to the oracle so state lives in ONE place per PLAN §7.10 (adopted
    via delegation rather than hard-remove per coordinator direction).
    """
    try:
        if hass is None:
            return None
        return hass.data.get(DOMAIN, {}).get("fan_oracle")
    except Exception:  # noqa: BLE001 — accessor must never raise
        return None


class RoomAutomation:
    """Handles automation logic for a room."""

    # FAN-LAYER-1 Sessions 2..3 fix-up (2026-08-11): the two fan-hold fields
    # are oracle-backed @property descriptors. The oracle (constructed in
    # CoordinatorManager.__init__, PLAN §7.7) is the SINGLE SOURCE OF TRUTH
    # for manual-ON hold and manual-OFF cooldown state.
    #
    # Key discipline (A-HIGH-1 fix-up): the ledger is keyed by the room's
    # ``config_entry.entry_id`` — a stable HA-managed UUID — NOT the
    # human-editable CONF_ROOM_NAME. The prior CONF_ROOM_NAME-with-""-fallback
    # keying collided when two rooms lacked a name (both wrote to key "")
    # and lost isolation.
    #
    # Coalesced read (A-HIGH-2 / B-HIGH-1 fix-up): if the oracle exists but
    # returns None for a field AND we have a local write cached in
    # ``__dict__``, we HYDRATE the oracle from the local value and return
    # local. This closes the race where a hold was set before the oracle
    # attached; without the hydrate the hold would silently die when the
    # oracle appeared. Idempotent: after hydration, subsequent reads see
    # the oracle value and skip the hydrate branch.
    #
    # Fallback (A-MED-5): every fallback read/write to __dict__ logs a
    # WARN so a lifecycle regression that keeps us in fallback is
    # discoverable.

    _LOCAL_FAN_OFF_KEY = "_fan_manual_off_until_local"
    _LOCAL_FAN_ON_KEY = "_fan_manual_on_until_local"

    def _fan_ledger_key(self) -> str:
        """Return the stable room key used to index the oracle ledger.

        FAN-LAYER-2 D1 (PLAN §5.2 Option A): prefer ``room:{NFC(name)}``
        so the room-tier surface (RoomAutomation) and the HVAC-tier
        surface (RoomFanState via ``_room_key`` in ``hvac_fans.py``)
        derive the SAME string for the same room, closing INV-DTA.

        Fallback (name missing / config unreadable): entry_id sentinel
        (preserved from A-HIGH-1 fix-up so two nameless rooms still
        don't collide on ""). Legacy ``entry:<eid>`` rows written by
        previous versions are moot on RAM-only ledger (restart wipes)
        and cleaned by ``FanPolicyOracle.migrate_legacy_entry_keys``
        if the CM invokes it post-attach.
        """
        try:
            name = self.config.get(CONF_ROOM_NAME, "")
        except Exception:  # noqa: BLE001
            name = ""
        if name:
            # FAN-LAYER-2 D2 fix-up B-MED-1: _room_key now SANITIZES control
            # chars (WARN + returns f"room:{sanitized}") instead of raising,
            # so the divergent per-tier fallback (previously returning
            # f"entry:{eid}" here vs the HVAC tier's raw string) is dead
            # for the control-char case. The entry_id fallback below is
            # RESERVED for the empty-name case only (two nameless rooms
            # would otherwise collide on "room:__unkeyed__").
            from .domain_coordinators.hvac_fans import _room_key
            return _room_key(name)
        entry = getattr(self, "_config_entry", None)
        if entry is not None:
            eid = getattr(entry, "entry_id", None)
            if eid:
                return f"entry:{eid}"
        return "__unkeyed__"

    def _fallback_warn(self, side: str) -> None:
        """A-MED-5: WARN when a read/write is served by the local fallback."""
        try:
            key = self._fan_ledger_key()
        except Exception:  # noqa: BLE001
            key = "?"
        # FAN-ORACLE-BOOT-FALLBACK-NOISE-1: before the CoordinatorManager has
        # EVER attached the oracle (boot order: rooms set up first), fallback
        # is expected — the local value is hydrated into the oracle on the
        # first post-attach read. Log DEBUG then; keep the WARN for genuine
        # post-attach fallback (lifecycle regression).
        try:
            attached_once = bool(
                self.hass.data.get(DOMAIN, {}).get("fan_oracle_attached_once")
            )
        except Exception:  # noqa: BLE001
            attached_once = False
        if not attached_once:
            _LOGGER.debug(
                "FanPolicyOracle fallback (pre-attach, expected at boot): "
                "%s stored locally for room=%s", side, key,
            )
            return
        _LOGGER.warning(
            "FanPolicyOracle fallback: %s served from RoomAutomation "
            "__dict__ (oracle unavailable) for room=%s — check CoordinatorManager lifecycle",
            side, key,
        )

    @property
    def _fan_manual_off_until(self):
        local = self.__dict__.get(self._LOCAL_FAN_OFF_KEY)
        oracle = _get_fan_oracle(getattr(self, "hass", None))
        if oracle is None:
            if local is not None:
                self._fallback_warn("read_off")
            return local
        try:
            key = self._fan_ledger_key()
            oracle_val = oracle.get_state(key).manual_off_cooldown_until
            if oracle_val is None and local is not None:
                oracle.set_manual_off_cooldown(key, local)
                return local
            return oracle_val
        except Exception:  # noqa: BLE001
            if local is not None:
                self._fallback_warn("read_off_exc")
            return local

    @_fan_manual_off_until.setter
    def _fan_manual_off_until(self, value):
        self.__dict__[self._LOCAL_FAN_OFF_KEY] = value
        oracle = _get_fan_oracle(getattr(self, "hass", None))
        if oracle is None:
            self._fallback_warn("write_off")
            return
        try:
            oracle.set_manual_off_cooldown(self._fan_ledger_key(), value)
        except Exception:  # noqa: BLE001
            self._fallback_warn("write_off_exc")

    @property
    def _fan_manual_on_until(self):
        local = self.__dict__.get(self._LOCAL_FAN_ON_KEY)
        oracle = _get_fan_oracle(getattr(self, "hass", None))
        if oracle is None:
            if local is not None:
                self._fallback_warn("read_on")
            return local
        try:
            key = self._fan_ledger_key()
            oracle_val = oracle.get_state(key).manual_on_hold_until
            if oracle_val is None and local is not None:
                oracle.set_manual_on_hold(key, local)
                return local
            return oracle_val
        except Exception:  # noqa: BLE001
            if local is not None:
                self._fallback_warn("read_on_exc")
            return local

    @_fan_manual_on_until.setter
    def _fan_manual_on_until(self, value):
        self.__dict__[self._LOCAL_FAN_ON_KEY] = value
        oracle = _get_fan_oracle(getattr(self, "hass", None))
        if oracle is None:
            self._fallback_warn("write_on")
            return
        try:
            oracle.set_manual_on_hold(self._fan_ledger_key(), value)
        except Exception:  # noqa: BLE001
            self._fallback_warn("write_on_exc")

    def __init__(self, hass: HomeAssistant, config: dict[str, Any], coordinator) -> None:
        """Initialize room automation."""
        # v3.2.8 STARTUP BANNER
        room_name = config.get('room_name', 'Unknown')
        _LOGGER.info("Automation module initialized for room: %s", room_name)
        
        self.hass = hass
        self.config = config
        self._config_entry = coordinator.entry  # Live reference for fresh reads
        # ROOM-CREATE-AREA-PREFILL-DETRITUS-1 (D3): per-instance dedup set
        # for `URA-PREFILL-DETRITUS-GUARD` WARN emission. Keyed by
        # (entry_id, entity_id, rule_id); lifetime = instance (restart WARN
        # per id is operator-useful).
        self._prefill_detritus_logged: set[tuple[str, str, str]] = set()
        self._sleep_motion_count = 0
        # SLEEP-GATE-LEAVES-MAIN-LIGHTS-ON-1 D2: quick-return record
        # (entities, t_monotonic, t_wall_utc) written only by a real
        # sleep-gated vacancy edge; RAM only (lost on restart, plan R3).
        self._sg_restore: tuple[tuple[str, ...], float, datetime] | None = None
        # D4 counters (Automation Health attributes, local-midnight reset).
        self._sg_main_off_today: int = 0
        self._sg_restores_today: int = 0
        self._exit_still_on_today: int = 0
        # NIGHT-LIGHT-QUIET-HOURS-1: canonical entry / sleep-gate events
        # today in which quiet suppressed >= 1 night light (at most one per
        # event; reconciler skips are not counted); rolls with
        # _sg_roll_counters.
        self._nlq_suppressed_today: int = 0
        self._nlq_event_counted: bool = False
        self._nlq_logged_window: str | None = None
        self._nlq_bad_time_logged: bool = False
        self._sg_counter_date: str = dt_util.now().strftime("%Y-%m-%d")
        self.coordinator = coordinator
        self._humidity_fan_triggered_time: datetime | None = None
        # v4.6.2.1: Max-runtime gate — set on fan on-transition, cleared on off.
        # Separate from _humidity_fan_triggered_time (min-runtime gate).
        self._humidity_on_since: datetime | None = None
        # v4.6.2.1: Suppression after max-runtime cap fires.
        self._humidity_cap_suppressed: bool = False
        # Bathroom-exhaust intelligence cycle:
        # D2 — EMA-baseline humidity-spike detection.
        self._humidity_ema: float | None = None
        self._humidity_ema_samples: int = 0
        self._humidity_ema_warmup_seen_at: datetime | None = None
        self._humidity_ema_last_sample_ts: datetime | None = None
        # D2 — `window_min` baseline-mode rolling buffer.
        self._humidity_window: deque[tuple[datetime, float]] = deque()
        # D2 — whether the active fan-on cycle was spike-triggered (drives
        # baseline-relative OFF).
        self._humidity_spike_was_trigger: bool = False
        # D3 — presence/usage-proportional post-vacancy runtime window.
        self._humidity_presence_runtime_until: datetime | None = None
        self._humidity_last_room_occupied: bool | None = None
        # Bathroom-exhaust occupancy-and-resend cycle (2026-10-14):
        # D2 — transition-gated re-assert + external manual-OFF respect.
        self._humidity_fan_last_asserted_at: datetime | None = None
        self._humidity_fan_manual_off_until: datetime | None = None
        # D3 — occupancy-dwell "number-2" trigger anchor (set when the
        # dwell path fires; cleared on any OFF emission).
        self._humidity_dwell_fan_on_at: datetime | None = None
        # Fix-up (Review A MED): dwell-OFF fallback in no-humidity rooms —
        # stamped when the room transitions to vacant while a dwell anchor
        # is live. Used only when ``_humidity_presence_runtime_until`` is
        # None (presence-runtime disabled or window never armed).
        self._humidity_dwell_vacant_at: datetime | None = None
        # Fix-up (Review A MED): in a no-humidity room, the cap-suppression
        # latch must hold until the room has been physically vacant at
        # least once — otherwise a stuck-ON occupancy sensor re-fires dwell
        # on the very next tick, defeating the cap.
        self._humidity_cap_awaits_vacancy: bool = False
        # Teardown handles for the per-fan state_change listeners
        # registered in :meth:`_register_humidity_fan_manual_off_listeners`.
        self._humidity_fan_unsub_listeners: list = []
        # v3.1.0: Shared space - track last auto-off to prevent repeated triggers.
        # SHARED-SPACE-AUTO-OFF-FAILSAFE-1: holds the NIGHT key (the date the
        # window opened), not the calendar date. In memory only: a restart
        # after a sweep can re-fire once on a vacant room (idempotent offs).
        self._last_auto_off_date: str | None = None
        # v3.1.0: Alert light state tracking
        self._alert_lights_active: bool = False
        self._alert_light_original_states: dict[str, dict] = {}
        # Timed cover open/close dedup
        self._last_timed_open_date: str | None = None
        self._last_timed_close_date: str | None = None
        # v4.2.22: Cover verification + straggler retry tracking.
        # Set to True while a verify-and-retry runner is active so the periodic
        # coordinator update doesn't schedule a second concurrent runner.
        self._cover_op_in_flight: bool = False
        self._cover_failures_today: int = 0
        self._cover_attempts_today: int = 0
        self._cover_failure_reset_date: str = dt_util.now().strftime("%Y-%m-%d")
        self._last_cover_failure_time: datetime | None = None
        self._last_cover_failure_entities: list[str] = []
        # Service call tracking (for automation health sensor)
        self._service_calls_today: int = 0
        self._service_failures_today: int = 0
        self._service_call_reset_date: str = dt_util.now().strftime("%Y-%m-%d")
        # v3.18.0: Fan vacancy hold tracking
        self._fan_vacancy_start: datetime | None = None
        # FIX C (fan manual-off cooldown, room-tier).
        # Symmetric to hvac_fans.py:207-217 which sets a 1h cooldown when
        # an external actor turns off an HVAC-managed fan. Room-tier had
        # no such memory, so a user off-tap on a room-owned fan was
        # re-armed on the next 30s tick. See
        # docs/planning/PLANNING_fan_manual_off_cooldown.md D1.
        # FAN-LAYER-1 Session 2: field is class-level @property backed by
        # the FanPolicyOracle (see class-level descriptor above). The
        # explicit assignment here still fires — it flows through the
        # setter, seeding the local fallback dict and (if the oracle is
        # live) resetting the room's ledger entry to None. Preserved so
        # that the visible semantics ("field initialized to None on
        # construction") stay byte-identical.
        self._fan_manual_off_until = None
        # FAN-MANUAL-1 (2026-08-10): symmetric ON-side hold. When an
        # external actor turns the room's fans ON, honor the intent for
        # DEFAULT_FAN_MANUAL_ON_HOLD_S seconds (per-room override:
        # CONF_FAN_MANUAL_ON_HOLD_S). While the hold is live, URA must
        # NOT emit turn_off against the fans except for the discharge
        # conditions enumerated in PLANNING_fan_manual_on_override §5.3.
        # RAM-only (matches OFF cooldown; boot re-adopts an
        # externally-lit fan and re-opens a fresh hold).
        # FAN-LAYER-1 Session 2: same class-level @property delegation as
        # the OFF-side field above. Setter routes to
        # ``oracle._get_record(room).manual_on_hold_until``; get returns
        # ``oracle.get_state(room).manual_on_hold_until``.
        self._fan_manual_on_until = None
        # Mirror of ``_fan_off_issued_this_tick``. Set True when THIS
        # coordinator dispatches a fan turn_on so the ON-detector below
        # does not misread its own write as an external ON.
        self._fan_on_issued_this_tick: bool = False
        # Boot-edge policy (revised — Review A-HIGH-1 fix-up, 2026-08-10):
        # There is NO tick-1 detection swallow. If tick-1 observes a fan
        # ON — for ANY reason (boot-lit / physical switch / operator ON
        # before tick-1 / reload with fan still on) — we OPEN a manual-ON
        # hold. Conservative toward the human (the fan is on; honor
        # that) and symmetric with HVAC-tier adoption which already
        # opens a hold on adoption. URA-issued ON at tick-1 is exempted
        # because ``_fan_on_issued_this_tick`` is set BEFORE the
        # detection block runs (sleep-onset sets it; temp-branch ON is
        # sequenced after detection). Any external URA caller
        # (e.g. the ActuatorReconciler) invokes ``mark_fan_on_issued``
        # which additionally bridges ``_last_seen_any_fan_on`` so a
        # between-tick URA ON does not register as an external transition
        # on the following tick.
        # Field retained for back-compat (was gate for tick-1 skip);
        # unused post-fix-up. Kept to avoid AttributeError on any
        # external readers that survived across the fix-up landing.
        self._fan_on_detector_seeded: bool = True
        # Baseline for external-off detection: tracks whether we saw any
        # fan ON on the PREVIOUS tick, so a transition to all-off that
        # wasn't caused by our own service call is diagnosable as
        # external. False on first tick — cold-boot fan-already-off state
        # does NOT open a cooldown.
        self._last_seen_any_fan_on: bool = False
        # We turned a fan OFF ourselves this tick — used to distinguish
        # our own off-write from an external off transition. Cleared on
        # every entry to handle_temperature_based_fan_control.
        self._fan_off_issued_this_tick: bool = False
        # HVAC Batch D fix-up 1 (B-M1): recheck-pause window (None = none).
        self._recheck_pause_until: datetime | None = None
        # FIX C D2: once-per-boot HVAC-managed-mismatch WARN gate.
        self._fan_hvac_mismatch_warned: bool = False
        # feature/sleep-fans-and-flash: room-tier sleep-onset one-shot latch.
        # Mirror of FanController._sleep_onset_fired for room-owned bedrooms
        # (includes the Study-A class where hvac_coordination_enabled=True
        # but the room isn't in HVAC's _room_fans dict). Reset when the
        # house leaves FAN_TRUST_STATES so the next sleep entry re-arms.
        self._sleep_onset_fired: bool = False
        self._last_seen_house_state: str = ""
        # Re-arm guard (scar: 2026-08-03 06:00 spurious flap). Once
        # sleep-onset fires (or is skipped for ineligibility), no
        # re-fire for SLEEP_FAN_ON_REARM_S even if the house flaps
        # out-of-trust-states and back.
        self._sleep_onset_last_fire_at: datetime | None = None

    def _resolve_fan_manual_on_hold_s(self) -> int:
        """Return the effective manual-ON hold window seconds for this room.

        FAN-MANUAL-1: per-room override via CONF_FAN_MANUAL_ON_HOLD_S,
        default DEFAULT_FAN_MANUAL_ON_HOLD_S. Kill switch: 0 disables
        the feature (either rung). Returns int seconds; on any parse
        error falls back to the module default rather than silently
        disabling the feature.
        """
        try:
            raw = self.config.get(
                CONF_FAN_MANUAL_ON_HOLD_S, DEFAULT_FAN_MANUAL_ON_HOLD_S,
            )
            if raw is None or raw == "":
                return DEFAULT_FAN_MANUAL_ON_HOLD_S
            return max(0, int(raw))
        except (TypeError, ValueError):
            return DEFAULT_FAN_MANUAL_ON_HOLD_S

    def is_fan_in_manual_on_hold(self) -> bool:
        """True while the room-tier fan manual-ON hold window is live.

        FAN-MANUAL-1: symmetric to ``is_fan_in_manual_cooldown``. Cheap
        read; does NOT clear expired windows (expiry handled organically
        by ``handle_temperature_based_fan_control`` on the next tick).
        Consumed by every URA fan-OFF-emitting site to enforce INV-FMH.
        """
        try:
            until = self._fan_manual_on_until
            if until is None:
                return False
            return dt_util.now() < until
        except Exception:  # noqa: BLE001
            return False

    def note_recheck_pause(self, until: datetime | None) -> None:
        """HVAC Batch D fix-up 1 (B-M1): the presence fan RECHECK paused this
        room's comfort fan (Fan Mode "Room temperature" — the room tier owns
        it, the write went through the HVAC FanController).

        Until the recheck restores it (``note_recheck_restore`` — the
        discharge) or ``until`` passes (the backstop: the recheck's own
        suppress-until), ``handle_temperature_based_fan_control`` neither
        reads the pause OFF / restore ON as a person (no 1 h off-cooldown,
        no manual-ON hold) nor re-drives the fan over the recheck.
        """
        self._recheck_pause_until = until
        self._last_seen_any_fan_on = False

    def is_recheck_paused(self) -> bool:
        """True while a fan recheck pause owns this room's fan (B-M1)."""
        try:
            until = getattr(self, "_recheck_pause_until", None)
            return until is not None and dt_util.now() < until
        except Exception:  # noqa: BLE001
            return False

    def note_recheck_restore(self, restored_on: bool) -> None:
        """HVAC Batch D fix-up 1 (B-M1): the recheck is over (discharge).
        A restored ON is URA's own write (``mark_fan_on_issued``)."""
        self._recheck_pause_until = None
        if restored_on:
            self.mark_fan_on_issued()

    def mark_fan_on_issued(self) -> None:
        """Authored-by marker: this coordinator issued a fan turn_on.

        FAN-MANUAL-1 (Review B-HIGH-2 / A-MED-4, 2026-08-10): every URA
        code path that dispatches ``turn_on`` against this room's fans
        MUST call this helper BEFORE the service call. It sets:

        * ``_fan_on_issued_this_tick`` — prevents the ON-detector from
          opening a spurious manual-ON hold on the CURRENT tick when the
          dispatch happens inside ``handle_temperature_based_fan_control``.
        * ``_last_seen_any_fan_on = True`` — bridges to the NEXT tick when
          the dispatch happens BETWEEN ticks (e.g. ActuatorReconciler,
          which fires from state-change callbacks). Without this bridge
          the next tick would observe (prev=off, curr=on) with the tick
          marker reset to False, misdetect it as an external ON, and
          open a bogus hold. Symmetric to the sleep-onset site at
          automation.py:2700 which set both fields inline pre-fix-up.

        Cheap; safe to call on every URA-owned ON dispatch.

        FAN-LAYER-1 Session 2 (2026-08-10): additionally emits an
        ``oracle.note_actuation(direction="on", source="ura")`` edge so
        the shared ledger records the URA-issued ON. The oracle
        deduplicates by (room, trigger_path, hold_id) per PLAN §7.14, so
        repeat calls within the same hold generation collapse to a
        single ledger row.
        """
        self._fan_on_issued_this_tick = True
        self._last_seen_any_fan_on = True
        oracle = _get_fan_oracle(getattr(self, "hass", None))
        if oracle is not None:
            try:
                from .const import FAN_TRIGGER_TEMP_ROOM_ON  # noqa: PLC0415
                # A-HIGH-1 fix-up (2026-08-11): key by stable entry_id.
                key = self._fan_ledger_key()
                oracle.note_actuation(
                    key, "on", FAN_TRIGGER_TEMP_ROOM_ON,
                    source="ura", now=dt_util.now(),
                )
            except Exception:  # noqa: BLE001 — telemetry never breaks caller
                _LOGGER.debug(
                    "mark_fan_on_issued: oracle.note_actuation failed",
                    exc_info=True,
                )

    def is_fan_in_manual_cooldown(self) -> bool:
        """True while the room-tier fan manual-off cooldown window is live.

        Consumed by ActuatorReconciler._resolve_fan so the reconciler does
        NOT re-arm a room-owned fan that the operator just turned off
        (symmetric to hvac_fans.py's HVAC-tier cooldown). Cheap read: does
        NOT clear expired windows — expiry is handled organically by
        handle_temperature_based_fan_control on the next tick.
        """
        try:
            until = self._fan_manual_off_until
            if until is None:
                return False
            return dt_util.now() < until
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Slice C (v5.103.28) — D2 light manual hold (LightPolicyOracle).
    # ------------------------------------------------------------------

    def _light_oracle(self):
        try:
            from .domain_coordinators.light_policy_oracle import get_light_oracle

            return get_light_oracle(self.hass, DOMAIN)
        except Exception:  # noqa: BLE001
            return None

    def _light_room_key(self) -> str:
        try:
            return str(self._config_entry.entry_id)
        except Exception:  # noqa: BLE001
            return str(self.config.get(CONF_ROOM_NAME, ""))

    def light_hold_allowed(self, entities, direction: str) -> list:
        """Subset of ``entities`` URA may turn ``direction`` ("on"/"off").

        A person's ON while occupied blocks URA's OFF (until the room
        empties); a person's OFF blocks URA's ON for the cooldown window.
        No oracle ⇒ everything allowed (today's behaviour).
        """
        entities = list(entities or [])
        # NIGHT-LIGHT-QUIET-HOURS-1 (plan §3 / D1): quiet filter runs BEFORE
        # the oracle-None early return and the try, so neither a missing
        # oracle nor an oracle exception can bypass it. ON only: quiet
        # never blocks a turn_off (INV-NLQ-OFF).
        if direction == "on":
            entities = self._nlq_filter(entities)
        oracle = self._light_oracle()
        if oracle is None or not entities:
            return entities
        try:
            return oracle.allowed(
                self._light_room_key(), entities, direction, dt_util.now(),
            )
        except Exception:  # noqa: BLE001
            return entities

    # ------------------------------------------------------------------
    # NIGHT-LIGHT-QUIET-HOURS-1 (PLANNING_night_light_quiet_hours.md)
    # ------------------------------------------------------------------

    def night_light_quiet_active(self) -> bool:
        """Is this room's night-light quiet window active right now?"""
        cfg = self.config or {}
        if not bool(cfg.get(CONF_NIGHT_LIGHT_QUIET_ENABLED, DEFAULT_NIGHT_LIGHT_QUIET_ENABLED)):
            return False
        from .lighting.resolver import night_light_quiet_active, parse_quiet_start

        raw = cfg.get(CONF_NIGHT_LIGHT_QUIET_START, DEFAULT_NIGHT_LIGHT_QUIET_START)
        if parse_quiet_start(raw) is None:
            if not getattr(self, "_nlq_bad_time_logged", False):
                self._nlq_bad_time_logged = True
                _LOGGER.warning(
                    "Night-light quiet [%s]: unreadable start time %r; quiet disabled",
                    cfg.get("room_name", "Unknown"), raw,
                )
            return False
        return night_light_quiet_active(
            cfg, dt_util.now(), self._read_current_house_state(),
        )

    def night_light_quiet_status(self) -> str:
        """Diagnostic: ``off`` (toggle off) / ``active`` / ``inactive``."""
        cfg = self.config or {}
        if not bool(cfg.get(CONF_NIGHT_LIGHT_QUIET_ENABLED, DEFAULT_NIGHT_LIGHT_QUIET_ENABLED)):
            return "off"
        return "active" if self.night_light_quiet_active() else "inactive"

    def _nlq_filter(self, entities: list, count: bool = True) -> list:
        """Drop this room's night lights from an ON target list while quiet.

        No-op (same list back) when no night light is in ``entities`` or
        quiet is not active. When ``count`` is True (canonical paths) the daily counter is bumped
        at most once per event (``_nlq_event_counted`` is reset at the top of
        ``handle_occupancy_change`` / ``_control_lights_entry``); the
        reconciler passes ``count=False``. Logs INFO once per quiet window.
        """
        if not entities:
            return entities
        cfg = self.config or {}
        night = set(cfg.get(CONF_NIGHT_LIGHTS) or [])
        if not night or not any(e in night for e in entities):
            return entities
        if not self.night_light_quiet_active():
            return entities
        kept = [e for e in entities if e not in night]
        if count and not getattr(self, "_nlq_event_counted", False):
            self._nlq_event_counted = True
            self._sg_roll_counters()
            self._nlq_suppressed_today = getattr(self, "_nlq_suppressed_today", 0) + 1
        start = cfg.get(CONF_NIGHT_LIGHT_QUIET_START, DEFAULT_NIGHT_LIGHT_QUIET_START)
        now = dt_util.now()
        day = now
        try:
            from .lighting.resolver import parse_quiet_start

            hms = parse_quiet_start(start)
            if hms is not None and (now.hour, now.minute, now.second) < hms:
                day = now - timedelta(days=1)
        except Exception:  # noqa: BLE001
            pass
        window_key = f"{day.strftime('%Y-%m-%d')}|{start}"
        if getattr(self, "_nlq_logged_window", None) != window_key:
            self._nlq_logged_window = window_key
            _LOGGER.info(
                "Night-light quiet [%s]: not turning on %s (quiet from %s until the house wakes)",
                cfg.get("room_name", "Unknown"),
                [e for e in entities if e in night], start,
            )
        return kept

    def night_light_quiet_blocks(self, entity_id: str) -> bool:
        """Reconciler seam: True when quiet suppresses turning ``entity_id`` on."""
        return not self._nlq_filter([entity_id], count=False)

    def note_manual_light(self, entity_id: str, direction: str) -> None:
        """Record a person's change to a room light (listener / Room lights)."""
        oracle = self._light_oracle()
        if oracle is None:
            return
        # Slice D (v5.103.29): Lighting-step overrides are ADVANCED-only
        # (hidden unless the user profile is in Advanced mode). ABSENT ⇒
        # rung-1 module constants. Stored per-room values still win when
        # present (advanced-mode operator has legitimately opted in).
        cfg = self.config
        oracle.note_manual(
            self._light_room_key(), entity_id, direction,
            now=dt_util.now(),
            on_hold_s=cfg.get(
                CONF_LIGHT_MANUAL_ON_HOLD_S, DEFAULT_LIGHT_MANUAL_ON_HOLD_S,
            ),
            off_cooldown_s=cfg.get(
                CONF_LIGHT_MANUAL_OFF_COOLDOWN_S,
                DEFAULT_LIGHT_MANUAL_OFF_COOLDOWN_S,
            ),
        )

    def release_light_holds_on_vacancy(self) -> None:
        """The room counts as empty: end ON holds so the vacancy sweep applies."""
        oracle = self._light_oracle()
        if oracle is not None:
            oracle.release_on_vacancy(self._light_room_key())

    # ------------------------------------------------------------------
    # Slice D (v5.103.29) — D4 house-state Away leave-on sweep
    # ------------------------------------------------------------------
    def _away_boot_settle_done(self) -> bool:
        """Reuse the presence coordinator's existing settle primitive.

        Fails OPEN (True) if presence isn't wired — same safe direction
        as ``fan_veto._boot_settle_done``. See ``AWAY_LEAVE_ON_BOOT_SETTLE_S``
        in const.py for the documented bound (no new listener/timer).
        """
        try:
            mgr = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
            if mgr is None:
                return True
            presence = getattr(mgr, "coordinators", {}).get("presence")
            if presence is None:
                return True
            return bool(getattr(presence, "_boot_settle_done", True))
        except Exception:  # noqa: BLE001 — fail-open
            return True

    async def handle_away_leave_on_sweep(self) -> None:
        """Plan D4: on HouseState → away, turn off ONLY leave-on lights.

        Semantics (plan REV 2.2 / REV 2.3 R2-6):
          * Only entities in ``CONF_LIGHTS_LEAVE_ON_WHEN_EMPTY`` are
            touched. Everything else was already swept off when the room
            emptied.
          * Gated by per-room ``CONF_AWAY_TURN_OFF_LEAVE_ON`` (default True).
            False ⇒ inert.
          * Manual holds do NOT block this action (operator explicitly
            opted the leave-on list into the Away sweep). Everywhere
            else, hold vetoes URA.
          * Boot-settle: skip while the house state is still settling
            after a restart (``_boot_settle_done`` gate).

        Writes route through ``_safe_service_call`` so they are URA-stamped
        and cannot open a manual hold themselves (Slice C invariant).
        """
        self._refresh_config()
        room_name = self.config.get("room_name", "unknown")

        if not self._away_boot_settle_done():
            _LOGGER.debug(
                "[%s] Away leave-on sweep: boot-settle gate active — skip",
                room_name,
            )
            return

        # Operator ruling 2026-09-30: a paused room (master Automation
        # switch off) is left alone at Away too. Checked here, not in the
        # coordinator's house-state handler (system reactions there must
        # not consult the per-room toggle — v4.5.8 gating model).
        try:
            if not self.coordinator._is_automation_enabled():
                _LOGGER.debug("[%s] Away leave-on sweep: room automation off — skip", room_name)
                return
        except AttributeError:
            pass

        if not self.config.get(CONF_AWAY_TURN_OFF_LEAVE_ON, True):
            _LOGGER.debug(
                "[%s] Away leave-on sweep: CONF_AWAY_TURN_OFF_LEAVE_ON=False",
                room_name,
            )
            return

        leave_on = list(self.config.get(CONF_LIGHTS_LEAVE_ON_WHEN_EMPTY, []) or [])
        if not leave_on:
            _LOGGER.debug(
                "[%s] Away leave-on sweep: leave-on list empty — inert",
                room_name,
            )
            return

        lights = [e for e in leave_on if e.startswith("light.")]
        switches = [e for e in leave_on if e.startswith("switch.")]

        _LOGGER.info(
            "[%s] House → Away: sweeping off leave-on lights (%d entities)",
            room_name, len(leave_on),
        )
        if lights:
            await self._safe_service_call(
                "light", "turn_off",
                {
                    "entity_id": lights,
                    "transition": _light_transition(self.config, on=False),
                },
            )
        if switches:
            await self._safe_service_call(
                "switch", "turn_off", {"entity_id": switches},
            )

    async def _safe_service_call(
        self,
        domain: str,
        service: str,
        service_data: dict,
        blocking: bool = False,
        timeout: float = 5.0,
        max_retries: int = 0,
        context: Any = None,
    ) -> bool:
        """Call a service with timeout, error handling, and optional retry.

        Args:
            max_retries: Number of retry attempts (0 = no retry, fire-and-forget).
                         Use max_retries=2 for critical operations (locks, exit automation).
        """
        entity_ids = service_data.get("entity_id", "unknown")
        attempts = 1 + max_retries
        # Reset daily counters
        today = dt_util.now().strftime("%Y-%m-%d")
        if today != self._service_call_reset_date:
            self._service_calls_today = 0
            self._service_failures_today = 0
            self._service_call_reset_date = today
        self._service_calls_today += 1
        # Slice C (v5.103.28): URA-wide write mark. Every room-tier write
        # (entry / exit / sleep / shared-space / warning flash / room alert
        # lights / reconciler / Room lights switch) carries a URA context so
        # the D2 manual-change listener never books it as a person's change.
        # Bathroom-exhaust D2 (2026-10-14): callers may pass an explicit
        # URA context (humidity-fan writes stamp one so the manual-OFF
        # state-change listener never books a URA emission as a human).
        if context is not None:
            ctx_kw = {"context": context}
        else:
            ctx_kw = _ura_ctx_kwargs(domain)
        for attempt in range(attempts):
            try:
                await asyncio.wait_for(
                    self.hass.services.async_call(
                        domain, service, service_data, blocking=blocking,
                        **ctx_kw,
                    ),
                    timeout=timeout,
                )
                return True
            except asyncio.TimeoutError:
                _LOGGER.error(
                    "Service call timeout after %.1fs: %s.%s for %s in room %s (attempt %d/%d)",
                    timeout, domain, service, entity_ids,
                    self.config.get("room_name", "unknown"),
                    attempt + 1, attempts,
                )
            except Exception as e:
                _LOGGER.error(
                    "Service call failed: %s.%s for %s in room %s: %s (attempt %d/%d)",
                    domain, service, entity_ids,
                    self.config.get("room_name", "unknown"), e,
                    attempt + 1, attempts,
                )
            if attempt < max_retries:
                backoff = 1 * (2 ** attempt)  # 1s, 2s exponential backoff
                await asyncio.sleep(backoff)
        self._service_failures_today += 1
        return False

    # ------------------------------------------------------------------
    # v4.2.22: Cover send-with-verify + straggler retry
    # ------------------------------------------------------------------
    def _maybe_reset_cover_counters(self) -> None:
        """Reset daily cover counters if the day has rolled over.

        Review fix M1: also clear last-failure metadata so the diagnostic
        sensor doesn't show stale failure entities/timestamp from yesterday
        when failures_today is 0.
        """
        today = dt_util.now().strftime("%Y-%m-%d")
        if today != self._cover_failure_reset_date:
            self._cover_failures_today = 0
            self._cover_attempts_today = 0
            self._cover_failure_reset_date = today
            self._last_cover_failure_time = None
            self._last_cover_failure_entities = []

    def _schedule_cover_runner(
        self, runner_coro, room_name: str, label: str,
    ) -> None:
        """Schedule a cover verify-and-retry runner as a tracked background task.

        Review fixes:
          - C1: on schedule failure, reset _cover_op_in_flight so we don't
            silently lock out all future cover operations until restart.
          - H1: use entry.async_create_background_task (HA 2024.5+) so the
            runner is tracked and cancelled on entry unload, instead of
            fire-and-forget hass.async_create_task. Prevents leaked
            self-references mutating state after the entry is gone.
        """
        try:
            self._config_entry.async_create_background_task(
                self.hass, runner_coro,
                f"ura_cover_{label}_{room_name}",
            )
        except Exception as e:
            self._cover_op_in_flight = False
            try:
                runner_coro.close()
            except Exception:
                pass
            _LOGGER.warning(
                "Cover %s [%s]: failed to schedule runner: %s",
                label, room_name, e,
            )

    @staticmethod
    def _cover_at_target(state, target_state: str, cover_type: str = "shade") -> bool:
        """Check if a cover state object is at the commanded target.

        Review fix H3: HA cover entities with `current_position` attribute
        report state="open" for any position > 0. A blind partially closed
        at position=10 still reports state="open" — naive state.state
        comparison would mark it a permanent straggler. Use position with
        a 5%-tolerance window when available.

        v4.5.0.4: For venetian/tilt blinds (cover_type="tilt"), check
        `current_tilt_position` instead of `current_position`. The tilt
        action moves the slats while the blind stays at fixed position;
        `current_position` may always read 100 even when slats are fully
        closed. Pre-fix, every tilt blind looked like a permanent
        straggler because position never changed.
        """
        if state is None:
            return False
        attrs = getattr(state, "attributes", None) or {}

        # v4.5.0.4: tilt-blind verify — check tilt_position attribute first.
        if cover_type == "tilt":
            tilt_pos = attrs.get("current_tilt_position")
            if tilt_pos is not None:
                try:
                    tp = float(tilt_pos)
                except (TypeError, ValueError):
                    tp = None
                if tp is not None:
                    if target_state == "closed":
                        return tp <= 5.0
                    if target_state == "open":
                        return tp >= 95.0
            # Fallback if integration doesn't expose tilt_position: trust
            # state.state (which most tilt-capable integrations DO update).
            return state.state == target_state

        # Default (roller-shade) path — unchanged from v4.5.0.3.
        position = attrs.get("current_position")
        if position is not None:
            try:
                pos = float(position)
            except (TypeError, ValueError):
                pos = None
            if pos is not None:
                if target_state == "closed":
                    return pos <= 5.0
                if target_state == "open":
                    return pos >= 95.0
        return state.state == target_state

    async def _send_covers_with_verify(
        self,
        cover_ids: list[str],
        action: str,
        settle_seconds: float = COVER_SETTLE_SECONDS,
        max_retries: int = COVER_MAX_RETRIES,
    ) -> tuple[bool, list[str]]:
        """Send cover command per-cover, verify state after settle, retry stragglers only.

        Args:
            cover_ids: List of cover entity_ids to command.
            action: "open_cover" or "close_cover".
            settle_seconds: Time to wait after a batch before re-checking state.
            max_retries: Number of retry attempts for stragglers (in addition to
                the initial attempt). Total tries = 1 + max_retries.

        Returns:
            (all_succeeded, failed_entities). Increments
            self._cover_failures_today by the number of stragglers that never
            reached commanded state. Caller is responsible for setting any
            dedup based on the returned success flag.

        Hub-acceptance is not per-cover success — Hunter Douglas + similar
        RF-bridged hubs report success on group calls even when individual
        blinds miss the RF burst. We:
          1. send per-cover (not as a group) with pacing to ease hub queueing,
          2. wait `settle_seconds` for blinds to physically reach state,
          3. re-issue commands only to entities that didn't reach state,
          4. backoff between retries.
        """
        if action not in ("open_cover", "close_cover"):
            raise ValueError(f"Unsupported cover action: {action}")

        self._maybe_reset_cover_counters()
        target_state = "open" if action == "open_cover" else "closed"
        room_name = self.config.get("room_name", "Unknown")

        # ROOM-COVERS-NO-GARAGE-DOOR-GUARD-1: defence-in-depth. Callers
        # already pre-filter via _get_available_covers, but any future
        # direct caller (or a stale pre-computed list captured before a
        # room-config edit that added a garage cover) must NOT reach the
        # cover.open_cover / cover.close_cover service. INFO-logged once
        # per (room, cover_id) via the same dedup set as _get_available_covers.
        garage_skip_logged = getattr(self, "_garage_skip_logged", None)
        if garage_skip_logged is None:
            garage_skip_logged = set()
            self._garage_skip_logged = garage_skip_logged
        filtered_cover_ids: list[str] = []
        # GARAGE-ARRIVE-DEPART-AUTO-1 D1: configured SC garages first (the
        # device-class leg alone fails open on a garage whose class is unset).
        _cfg_garages = set(configured_security_garages(self.hass))
        for cover_id in cover_ids:
            # Registry-only variant at the choke point (no hass.states.get
            # here — device_class is static and registry is authoritative;
            # avoids a redundant state read against a mid-flight entity).
            if cover_id in _cfg_garages or is_security_owned_cover_by_registry(
                self.hass, cover_id
            ):
                if cover_id not in garage_skip_logged:
                    garage_skip_logged.add(cover_id)
                    _LOGGER.info(
                        "Room %s: refusing %s on Security-owned cover %s "
                        "(device_class garage/gate).",
                        room_name, action, cover_id,
                    )
                continue
            filtered_cover_ids.append(cover_id)
        cover_ids = filtered_cover_ids
        if not cover_ids:
            return True, []

        # v4.5.0.4 hotfix: dispatch tilt service for venetian blinds.
        # Pre-fix, the room form let the user pick "Venetian Blinds (Tilt)"
        # as cover_type, but `automation.py` and `_cover_at_target` ignored
        # the value entirely — every blind got `cover.open_cover` /
        # `cover.close_cover`, which raises/lowers the WHOLE blind on a
        # tilt cover, leaving slats unchanged. The dead read of
        # CONF_COVER_TYPE has been latent since the option was added.
        from .const import CONF_COVER_TYPE, COVER_TYPE_SHADE, COVER_TYPE_TILT
        cover_type = self.config.get(CONF_COVER_TYPE, COVER_TYPE_SHADE)
        if cover_type == COVER_TYPE_TILT:
            # cover.open_cover_tilt / cover.close_cover_tilt — moves slats.
            service_name = f"{action}_tilt"
        else:
            service_name = action
        # v4.2.26 (review M1): dedupe input. A misconfigured covers list
        # (same entity appearing twice) would otherwise send the command
        # twice per cycle and waste an RF burst.
        pending = list(dict.fromkeys(cover_ids))
        self._cover_attempts_today += len(pending)

        for attempt in range(max_retries + 1):
            if not pending:
                break
            if attempt > 0:
                backoff = COVER_RETRY_BACKOFF_BASE * attempt
                _LOGGER.info(
                    "Cover %s [%s]: retry %d/%d for %d straggler(s) after %.1fs: %s",
                    service_name, room_name, attempt, max_retries,
                    len(pending), backoff, pending,
                )
                await asyncio.sleep(backoff)

            # Send per-cover with pacing. Review fix M3: max_retries=0 —
            # the outer settle+verify loop is the authoritative retry path.
            # v4.2.23: blocking=False — Hunter Douglas group covers can take
            # 30-60s for all sub-blinds to settle physically, far longer
            # than any reasonable per-call timeout. blocking=True caused
            # 294 false service_failures in one Living Room session because
            # async_call awaited group settle past the 10s timeout. The
            # outer settle+verify loop is what confirms physical state, so
            # we don't need per-call blocking confirmation.
            for cover_id in pending:
                # v4.2.26 (review M3): timeout is meaningless when blocking=False
                # — async_call returns immediately. Outer settle is the gate.
                # v4.5.0.4: service_name is `<action>_tilt` for venetian.
                await self._safe_service_call(
                    "cover",
                    service_name,
                    {"entity_id": cover_id},
                    blocking=False,
                    max_retries=0,
                )
                # Pace inter-cover commands to reduce RF/hub collision.
                # Skip the trailing pause on the last cover of a batch.
                if cover_id != pending[-1]:
                    await asyncio.sleep(COVER_PACE_SECONDS)

            # Wait for blinds to physically settle, then re-evaluate.
            await asyncio.sleep(settle_seconds)

            new_pending: list[str] = []
            for cover_id in pending:
                state = self.hass.states.get(cover_id)
                if state is None:
                    # Entity vanished mid-flight; don't count as straggler.
                    continue
                if state.state in ("unavailable", "unknown"):
                    # Don't retry an offline cover; not a fixable straggler.
                    continue
                # v4.5.0.4: pass cover_type so tilt blinds verify via
                # current_tilt_position attribute instead of current_position.
                if self._cover_at_target(state, target_state, cover_type):
                    continue
                # opening/closing/partial -> still moving or stuck: retry.
                new_pending.append(cover_id)
            pending = new_pending

        success = len(pending) == 0
        if not success:
            self._cover_failures_today += len(pending)
            self._last_cover_failure_time = dt_util.now()
            self._last_cover_failure_entities = list(pending)
            _LOGGER.warning(
                "Cover %s [%s]: %d cover(s) did not reach '%s' after %d attempt(s): %s",
                service_name, room_name, len(pending), target_state,
                max_retries + 1, pending,
            )
        return success, pending

    def _refresh_config(self) -> None:
        """Refresh config from entry options (picks up options flow changes without reload)."""
        self.config = {**self._config_entry.data, **self._config_entry.options}

    def is_sleep_lighting_active(self) -> bool:
        """Sleep semantics for CHOOSING LIGHTS only (night lights on entry).

        Operator ruling 2026-09-30 (REV 2.5): house-state Sleep OR the room's
        sleep clock. Nothing else reads house-state Sleep, so an early or
        forced house Sleep never blocks covers, exits or fans.
        """
        if self.is_sleep_mode_active():
            return True
        if not self.config.get(CONF_SLEEP_PROTECTION_ENABLED, False):
            return False
        try:
            return (self._read_current_house_state() or "").lower() == "sleep"
        except Exception:  # noqa: BLE001 — fail-open to clock
            return False

    def _house_state_is_sleep(self) -> bool:
        """Narrow helper: house_state == 'sleep' (ignores per-room sleep gate).

        Used ONLY by the non-sleep night-light turn-on paths so a room
        without sleep protection enabled still gets SLEEP-slot
        brightness/colour on its night lights under house Sleep. Does
        NOT widen ``is_sleep_lighting_active`` — the main-light sleep
        authority (``_turn_off_non_night_lights`` in canonical and
        ``sleep_non_night_off`` in the reconciler) is unchanged.
        """
        try:
            return (self._read_current_house_state() or "").lower() == "sleep"
        except Exception:  # noqa: BLE001 — fail-safe
            return False

    def is_sleep_mode_active(self) -> bool:
        """Check if sleep protection is currently active.

        Clock-only (operator ruling 2026-09-30, REV 2.5): exits, covers,
        fans and every other sleep consumer stay on the per-room sleep
        clock. House-state Sleep only chooses night lights — see
        ``is_sleep_lighting_active``.
        """
        if not self.config.get(CONF_SLEEP_PROTECTION_ENABLED, False):
            return False

        now = dt_util.now().time()
        sleep_start = time(hour=int(self.config.get(CONF_SLEEP_START_HOUR, 22)))
        sleep_end = time(hour=int(self.config.get(CONF_SLEEP_END_HOUR, 7)))

        # Handle sleep period that crosses midnight
        if sleep_start > sleep_end:
            return now >= sleep_start or now < sleep_end
        else:
            return sleep_start <= now < sleep_end

    def can_bypass_sleep_mode(self, motion_detected: bool) -> bool:
        """Check if enough motion has occurred to bypass sleep mode."""
        if not self.is_sleep_mode_active():
            return True

        if motion_detected:
            self._sleep_motion_count += 1

        bypass_threshold = self.config.get(CONF_SLEEP_BYPASS_MOTION, 3)
        return self._sleep_motion_count >= bypass_threshold

    def reset_sleep_bypass(self) -> None:
        """Reset sleep bypass counter."""
        self._sleep_motion_count = 0

    def is_dark(self, illuminance: float | None) -> bool:
        """Check if room is dark based on illuminance threshold.

        ROOM-LIGHTING-SETUP-REDESIGN-1 Slice B (v5.103.28): when the
        primary lux reading is None (no sensor, or sensor `unavailable`
        / `unknown`), fall through to
        ``lighting.darkness.is_dark_fallback`` — optional borrowed lux
        then sun elevation. Kill-switch per-room via
        ``CONF_LIGHT_DARK_USE_SUN_FALLBACK`` (default True). Both
        callers reach this fallback: automation.py entry path (:1032)
        and actuator_reconciler.py entry-action (:794 via
        ``automation.is_dark``).
        """
        if illuminance is not None:
            threshold = self.config.get(CONF_ILLUMINANCE_THRESHOLD, 20)
            return illuminance < threshold
        # Primary lux unusable — try borrowed lux, then sun.
        try:
            from .lighting.darkness import is_dark_fallback
            return is_dark_fallback(self.config, getattr(self, "hass", None))
        except Exception:  # noqa: BLE001 — fail-safe
            _LOGGER.debug("is_dark fallback path failed", exc_info=True)
            return False

    def should_execute_automation(self, state_data: dict[str, Any]) -> bool:
        """Check if automation should execute (respects sleep mode)."""
        if not self.is_sleep_mode_active():
            return True

        # During sleep mode, check bypass
        return self.can_bypass_sleep_mode(state_data.get(STATE_MOTION_DETECTED, False))

    async def handle_occupancy_change(
        self,
        occupied: bool,
        state_data: dict[str, Any],
        *,
        edge: bool = True,
    ) -> None:
        """Handle occupancy state change.

        ``edge`` is False only for the v3.16 BLE -> real-sensor source
        re-trigger (the room was already occupied): that call never uses
        or writes the sleep-gate quick-return record (D2).
        """
        self._refresh_config()
        self._nlq_event_counted = False  # NLQ: one counted suppression per event
        room_name = self.config.get('room_name', 'Unknown')
        # SLEEP-GATE-LEAVES-MAIN-LIGHTS-ON-1 D5 (F1): evaluate the gate ONCE
        # per call. It used to run inside the debug-log arguments too (always
        # evaluated), so a motion-bearing gated event counted twice toward
        # ``CONF_SLEEP_BYPASS_MOTION``.
        should_execute = self.should_execute_automation(state_data)
        _LOGGER.debug("Occupancy change [%s]: occupied=%s, should_execute=%s",
                       room_name, occupied, should_execute)

        # Slice C (v5.103.28) D2 / REV 2.3.1: the manual ON hold is bounded
        # by occupancy — the room counting as empty ends it, BEFORE the
        # exit sweep and before the sleep gate below, so the vacancy rule
        # applies to hand-switched lights too.
        if not occupied:
            self.release_light_holds_on_vacancy()

        if not should_execute:
            _LOGGER.debug("Skipping automation - sleep mode active")
            # NIGHT-LIGHT-ACTION-SELECTOR-1 operator ruling 2026-10-09:
            # the per-room sleep-clock gate (``is_sleep_mode_active`` +
            # ``CONF_SLEEP_BYPASS_MOTION`` not reached) keeps MAIN lights /
            # covers / fans from coming ON. Night lights still follow the
            # normal occupancy rule:
            #   - occupied -> ON at sleep brightness/colour
            #   - vacant   -> OFF (minus ``CONF_LIGHTS_LEAVE_ON_WHEN_EMPTY``)
            # SLEEP-GATE-LEAVES-MAIN-LIGHTS-ON-1 (operator option A,
            # 2026-12-17): with ``SLEEP_GATE_MAIN_LIGHTS_OFF_ENABLED`` the
            # gated VACANCY runs the main-light exit path too (lights only;
            # covers / fans / auto + manual switches stay suppressed), and a
            # real re-entry within ``SLEEP_GATE_QUICK_RETURN_WINDOW_S``
            # restores the mains URA turned off. Guard every branch with
            # try/except so a failure here cannot poison the gate return.
            night_lights = self.config.get(CONF_NIGHT_LIGHTS, []) or []
            if occupied:
                if night_lights:
                    try:
                        _LOGGER.info(
                            "Sleep-gate [%s]: main suppressed, firing night lights",
                            room_name,
                        )
                        await self._turn_on_night_lights(mode="sleep")
                    except Exception:  # noqa: BLE001 — fail-safe
                        _LOGGER.exception(
                            "Sleep-gate night-light turn-on failed [%s]", room_name,
                        )
                if edge:
                    try:
                        await self._sleep_gate_quick_return_restore()
                    except Exception:  # noqa: BLE001 — fail-safe
                        _LOGGER.exception(
                            "Sleep-gate quick-return restore failed [%s]",
                            room_name,
                        )
            elif SLEEP_GATE_MAIN_LIGHTS_OFF_ENABLED:
                # D1 step 1: capture the record BEFORE any await. The
                # ``edge`` check is defensive: today no non-edge caller
                # reaches a gated vacancy (the exit-verify retry uses
                # retry_exit_lights, the v3.16 re-trigger is occupied-only).
                if edge and self.config.get(
                    CONF_EXIT_LIGHT_ACTION, LIGHT_ACTION_TURN_OFF,
                ) == LIGHT_ACTION_TURN_OFF:
                    self._sg_restore = self._sleep_gate_capture_record()
                    if self._sg_restore is not None:
                        self._sg_roll_counters()
                        self._sg_main_off_today += 1
                try:
                    await self._control_lights_exit(state_data)
                except Exception:  # noqa: BLE001 — fail-safe
                    _LOGGER.exception(
                        "Sleep-gate main-light turn-off failed [%s]", room_name,
                    )
                self.reset_sleep_bypass()
            elif night_lights:
                # Kill switch off: today's night-light-only gated vacancy.
                try:
                    await self._sleep_gate_turn_off_night_lights()
                except Exception:  # noqa: BLE001 — fail-safe
                    _LOGGER.exception(
                        "Sleep-gate night-light turn-off failed [%s]", room_name,
                    )
                self.reset_sleep_bypass()
            return

        # Any non-gated entry / exit ends the quick-return record (D2).
        self._sg_restore = None
        if occupied:
            _LOGGER.debug("Occupancy [%s]: Calling _handle_entry", room_name)
            await self._handle_entry(state_data)
        else:
            _LOGGER.debug("Occupancy [%s]: Calling _handle_exit", room_name)
            await self._handle_exit(state_data)
            self.reset_sleep_bypass()

    # ------------------------------------------------------------------
    # SLEEP-GATE-LEAVES-MAIN-LIGHTS-ON-1 — D2 quick-return, D3 retry, D4
    # ------------------------------------------------------------------
    def _sg_monotonic(self) -> float:
        """Clock seam for the quick-return window (monotonic seconds)."""
        return _time.monotonic()

    def _sg_roll_counters(self) -> None:
        """Local-midnight reset of the D4 Automation Health counters."""
        today = dt_util.now().strftime("%Y-%m-%d")
        if today != getattr(self, "_sg_counter_date", None):
            self._sg_main_off_today = 0
            self._sg_restores_today = 0
            self._exit_still_on_today = 0
            self._nlq_suppressed_today = 0
            self._sg_counter_date = today

    def _sleep_gate_capture_record(
        self,
    ) -> tuple[tuple[str, ...], float, datetime] | None:
        """Non-night members of the exit set reading ``on`` right now.

        Synchronous: called before any await of the gated vacancy so the
        states read are the ones URA is about to turn off.
        """
        from .lighting.resolver import effective_exit_set
        night_set = set(self.config.get(CONF_NIGHT_LIGHTS, []) or [])
        mains: list[str] = []
        for entity_id in effective_exit_set(self.config):
            if entity_id in night_set:
                continue
            st = self.hass.states.get(entity_id)
            if st is not None and st.state == "on":
                mains.append(entity_id)
        if not mains:
            return None
        return (tuple(mains), self._sg_monotonic(), dt_util.utcnow())

    async def _sleep_gate_quick_return_restore(self) -> None:
        """D2: turn back on the mains a sleep-gated vacancy turned off.

        Runs at a real gated occupied edge. One use per record: the record
        is cleared whether or not anything turns on. A light whose
        ``last_changed`` moved past the vacancy bound (a person cycled it,
        whatever context it carries) is skipped; a person's OFF
        cooldown is honoured via ``light_hold_allowed``.
        """
        record = getattr(self, "_sg_restore", None)
        if record is None:
            return
        self._sg_restore = None
        window = SLEEP_GATE_QUICK_RETURN_WINDOW_S
        entities, t_mono, t_wall = record
        if window <= 0 or (self._sg_monotonic() - t_mono) > window:
            return
        try:
            transition = float(self.config.get(CONF_LIGHT_TRANSITION_OFF, 3) or 0)
        except (TypeError, ValueError):
            transition = 0.0
        bound = t_wall + timedelta(
            seconds=transition + SLEEP_GATE_RESTORE_SLACK_S,
        )
        candidates: list[str] = []
        for entity_id in entities:
            st = self.hass.states.get(entity_id)
            if st is None or st.state != "off":
                continue
            last_changed = getattr(st, "last_changed", None)
            # Review A M1: the bound is MANDATORY. No URA-context shortcut:
            # a person toggling URA's own Room lights switch leaves a URA
            # context, and a late retry off past the bound fails safe.
            if last_changed is not None and last_changed <= bound:
                candidates.append(entity_id)
        candidates = self.light_hold_allowed(candidates, "on")
        if not candidates:
            return
        lights = [e for e in candidates if not e.startswith("switch.")]
        switches = [e for e in candidates if e.startswith("switch.")]
        if lights:
            await self._safe_service_call(
                "light", SERVICE_TURN_ON, {"entity_id": lights}, blocking=False,
            )
        if switches:
            await self._safe_service_call(
                "switch", SERVICE_TURN_ON, {"entity_id": switches},
                blocking=False,
            )
        self._sg_roll_counters()
        self._sg_restores_today += 1
        _LOGGER.info(
            "Sleep-gate [%s]: quick return, restored %d main light(s): %s",
            self.config.get("room_name", "Unknown"), len(candidates), candidates,
        )

    def _sleep_gate_blocks_now(self) -> bool:
        """The sleep gate would block right now. Reads the bypass count
        without incrementing it (the D3 retry must not move it)."""
        if not self.is_sleep_mode_active():
            return False
        threshold = self.config.get(CONF_SLEEP_BYPASS_MOTION, 3)
        return self._sleep_motion_count < threshold

    def exit_verify_targets(self) -> list[str]:
        """D3: what this room's exit turns off right now.

        ``effective_exit_set`` (leave-on members excluded), narrowed to the
        night-light subset when the exit action is not ``turn_off`` or when
        the sleep gate blocks with the D1 kill switch off (mains are left on
        on purpose then).
        """
        from .lighting.resolver import effective_exit_set
        self._refresh_config()
        targets = list(effective_exit_set(self.config))
        action = self.config.get(CONF_EXIT_LIGHT_ACTION, LIGHT_ACTION_TURN_OFF)
        if action != LIGHT_ACTION_TURN_OFF or (
            self._sleep_gate_blocks_now()
            and not SLEEP_GATE_MAIN_LIGHTS_OFF_ENABLED
        ):
            night_set = set(self.config.get(CONF_NIGHT_LIGHTS, []) or [])
            targets = [e for e in targets if e in night_set]
        return targets

    async def retry_exit_lights(self) -> None:
        """D3: lights-only exit retry for the exit verify.

        No quick-return record write, no bypass reset, no hold release, no
        covers / fans / auto or manual switches.
        """
        self._refresh_config()
        if self._sleep_gate_blocks_now() and not SLEEP_GATE_MAIN_LIGHTS_OFF_ENABLED:
            await self._sleep_gate_turn_off_night_lights()
        else:
            await self._control_lights_exit({})

    def note_exit_still_on(self) -> int:
        """D4: count one still-on-after-retry vacancy; return today's count."""
        self._sg_roll_counters()
        self._exit_still_on_today += 1
        return self._exit_still_on_today

    async def _handle_entry(self, state_data: dict[str, Any]) -> None:
        """Handle room entry automation."""
        # Light control
        await self._control_lights_entry(state_data)

        # Auto switches - turn on
        await self._control_auto_switches(True)

        # Covers - open if configured (v3.20.0: gated by CoverAutomationSwitch)
        if self.coordinator._is_cover_automation_enabled():
            await self._control_covers_entry(state_data)

    async def _handle_exit(self, state_data: dict[str, Any]) -> None:
        """Handle room exit automation."""
        # Light control
        await self._control_lights_exit(state_data)

        # Auto switches - turn off
        await self._control_auto_switches(False)

        # Manual switches - turn off
        await self._control_manual_switches_off()

        # Covers - close if configured (v3.20.0: gated by CoverAutomationSwitch)
        if self.coordinator._is_cover_automation_enabled():
            await self._control_covers_exit(state_data)

    async def _control_lights_entry(self, state_data: dict[str, Any]) -> None:
        """Control lights on entry with night light support."""
        self._nlq_event_counted = False  # NLQ: one counted suppression per event
        room_name = self.config.get('room_name', 'Unknown')

        action = self.config.get(CONF_ENTRY_LIGHT_ACTION, LIGHT_ACTION_NONE)
        _LOGGER.debug("Entry light control [%s]: action=%s", room_name, action)

        # NIGHT-LIGHT-ACTION-SELECTOR-1 (REV 3, H1/H3): read night lights
        # BEFORE the main-action and lights-empty guards. A night-light-
        # only room (CONF_LIGHTS=[], CONF_NIGHT_LIGHTS=[L]) and a
        # main=NONE room must still reach the sleep + non-sleep night-
        # light branches. Collapsed no-op return handled at the tail.
        lights = self.config.get(CONF_LIGHTS, [])
        is_sleep_hours = self.is_sleep_lighting_active()
        night_lights = self.config.get(CONF_NIGHT_LIGHTS, [])
        nl_by_day = self.config.get(
            CONF_NIGHT_LIGHTS_BY_DAY, DEFAULT_NIGHT_LIGHTS_BY_DAY,
        )
        _LOGGER.debug(
            "Entry light control [%s]: lights=%s (count=%d) night_lights=%s nl_by_day=%s",
            room_name, lights, len(lights), night_lights, nl_by_day,
        )

        if not lights and not night_lights:
            _LOGGER.debug(
                "Entry light control [%s]: no lights/night lights configured, skipping",
                room_name,
            )
            return

        if is_sleep_hours and night_lights:
            # SLEEP MODE: Only night lights, no darkness check.
            # Slice E D6: an operator-configured Sleep scene wins over the
            # per-light night-lights path.
            _LOGGER.info("Sleep mode active - turning on night lights only")
            if await self._maybe_activate_slot_scene(LIGHT_SLOT_SLEEP, night_lights):
                # scene.turn_on already dispatched; still sweep non-night
                # so the sleep contract "only night lights on" holds.
                await self._turn_off_non_night_lights()
                return
            await self._turn_on_night_lights(mode="sleep")
            await self._turn_off_non_night_lights()
            return

        # NORMAL MODE: Check darkness if needed
        illuminance = state_data.get(STATE_ILLUMINANCE)
        is_dark = self.is_dark(illuminance)
        _LOGGER.debug("Entry light control [%s]: illuminance=%s, is_dark=%s", room_name, illuminance, is_dark)

        main_should_on = (
            bool(lights)
            and (
                action == LIGHT_ACTION_TURN_ON
                or (action == LIGHT_ACTION_TURN_ON_IF_DARK and is_dark)
            )
        )
        nl_should_on = bool(night_lights) and (
            is_dark is True or bool(nl_by_day)
        )
        _LOGGER.debug(
            "Entry light control [%s]: main_should_on=%s nl_should_on=%s",
            room_name, main_should_on, nl_should_on,
        )

        if not main_should_on and not nl_should_on:
            _LOGGER.debug(
                "Entry light control [%s]: no main / night-light turn-on applies, skipping",
                room_name,
            )
            return

        # NIGHT-LIGHT-ACTION-SELECTOR-1 (REV 3, M1): night-light only
        # path — main lights don't qualify, but night lights do (dusk
        # or by-day opt-in). Bypass slot scenes (M1: no slot scene when
        # only night lights qualify) and route through the SAME helper
        # canonical uses so the reconciler asserts identical params.
        if not main_should_on and nl_should_on:
            from .lighting.resolver import resolve_slot as _resolve_slot
            _slot = _resolve_slot(is_sleep_hours=False, is_dark=is_dark)
            _mode = "evening" if _slot == LIGHT_SLOT_EVENING else "day"
            # v5.103.42 post-deploy fix: when the house is in Sleep,
            # night lights should take the SLEEP brightness/colour slot
            # even for rooms with CONF_SLEEP_PROTECTION_ENABLED=False.
            # Narrow helper — does NOT widen is_sleep_lighting_active, so
            # the main-light sleep authority is untouched.
            if self._house_state_is_sleep():
                _mode = "sleep"
            _sent = await self._turn_on_night_lights(mode=_mode) or []
            # NLQ review LOW-1: report what was actually dispatched.
            _held = [e for e in night_lights if e not in _sent]
            _msg = f"Turned on {len(_sent)} night light(s) ({_mode})"
            if _held and self.night_light_quiet_active():
                _msg += f"; {len(_held)} held off by night-light quiet"
            self.coordinator.set_last_action("turn_on", _msg, list(_sent))
            return

        # Slice B' (v5.103.28): resolver decides the entry set. ABSENT
        # CONF_LIGHTS_ON_ENTRY ⇒ today's CONF_LIGHTS ∪ CONF_NIGHT_LIGHTS
        # (day mode). PRESENT ⇒ operator's picker wins; dark-only subset
        # is removed when not is_dark.
        # NIGHT-LIGHT-ACTION-SELECTOR-1 (REV 3, R3-H1): the resolver
        # drops night-light members from the main set when
        # ``is_dark is not True and not nl_by_day`` so the main-path
        # turn-on never lights a night light by day. Night lights are
        # driven ONLY through the dedicated nl_should_on path above.
        from .lighting.resolver import effective_entry_set
        entry_set = effective_entry_set(
            self.config,
            is_sleep_hours=False,
            is_dark=is_dark,
            night_lights_by_day=bool(nl_by_day),
        )
        _LOGGER.debug(
            "Entry light control [%s]: entry_set=%s (%d)", room_name, entry_set, len(entry_set),
        )
        # v3.2.5 FIX: Calculate actual_lights and switches_as_lights locally
        # (Previously these were undefined, causing NameError)
        # NIGHT-LIGHT-ACTION-SELECTOR-1 (REV 3, R3-M1): membership in
        # CONF_NIGHT_LIGHTS wins — the night rule decides those entities,
        # never the main-light brightness/colour. Strip night-light
        # members from the main set; a separate ``_turn_on_night_lights``
        # dispatch below handles them when ``nl_should_on``.
        _night_set = set(night_lights or [])
        actual_lights = [
            e for e in entry_set
            if e.startswith("light.") and e not in _night_set
        ]
        switches_as_lights = [
            e for e in entry_set
            if e.startswith("switch.") and e not in _night_set
        ]
        lights = entry_set

        # Slice E D5: resolve the current time-of-day slot (day / evening
        # / sleep). Sleep is handled above; this branch is day-or-evening.
        # D6: if a scene is configured for this slot, activate it instead
        # of computing per-light brightness/colour.
        from .lighting.resolver import resolve_slot
        slot = resolve_slot(is_sleep_hours=False, is_dark=is_dark)
        if await self._maybe_activate_slot_scene(slot, entry_set, arrival_override=True):
            self.coordinator.set_last_action(
                "turn_on",
                f"Activated {slot} scene",
                entry_set,
            )
            return

        has_on_entry = bool(self.config.get(CONF_LIGHTS_ON_ENTRY))
        if has_on_entry:
            # Slice C D2: a light a person turned OFF while occupied stays
            # off for its cooldown.
            actual_lights = self.light_hold_allowed(actual_lights, "on")
            switches_as_lights = self.light_hold_allowed(switches_as_lights, "on")
            # Operator has an explicit on-entry list. Turn on exactly
            # that resolver-computed set (dark-only carve-out applied
            # inside the resolver). Domain-split so light.* and switch.*
            # go to their respective services.
            if actual_lights:
                svc_data = {
                    "entity_id": actual_lights,
                    "transition": self.config.get(CONF_LIGHT_TRANSITION_ON, 1),
                }
                capability = self.config.get(CONF_LIGHT_CAPABILITIES, LIGHT_CAPABILITY_BASIC)
                # Slice E D5: evening slot may override brightness / colour.
                from .lighting.resolver import slot_regular_light_overrides
                overrides = slot_regular_light_overrides(self.config, slot)
                if capability in [LIGHT_CAPABILITY_BRIGHTNESS, LIGHT_CAPABILITY_FULL]:
                    svc_data["brightness_pct"] = overrides.get(
                        "brightness_pct",
                        self.config.get(CONF_LIGHT_BRIGHTNESS_PCT, 100),
                    )
                if capability == LIGHT_CAPABILITY_FULL and "color_kelvin" in overrides:
                    svc_data["color_temp_kelvin"] = overrides["color_kelvin"]
                await self._safe_service_call("light", SERVICE_TURN_ON, svc_data, blocking=False)
            if switches_as_lights:
                await self._safe_service_call(
                    "switch", SERVICE_TURN_ON,
                    {"entity_id": switches_as_lights}, blocking=False,
                )
            # R3-M1: night-light members in the on_entry picker are
            # driven by the night rule, not the picker. Fire them only
            # when nl_should_on.
            if nl_should_on:
                await self._turn_on_night_lights(
                    mode=("evening" if slot == LIGHT_SLOT_EVENING else "day"),
                )
        else:
            # Turn on regular lights. Slot picks brightness/colour.
            # Day/Evening only here (sleep handled above).
            await self._turn_on_regular_lights(slot=slot, is_dark=is_dark)
            # NIGHT-LIGHT-ACTION-SELECTOR-1 (REV 3, R3-H1): night
            # lights ride the main path ONLY when ``nl_should_on``
            # (dusk / dark OR by-day opt-in). The former unconditional
            # ``if night_lights:`` call turned night lights on by day
            # when the main path fired — the leak this cycle closes.
            if nl_should_on:
                await self._turn_on_night_lights(
                    mode=("evening" if slot == LIGHT_SLOT_EVENING else "day"),
                )
        _LOGGER.info(
            "Room entry automation: Turned on %d light(s) and %d switch(es)",
            len(actual_lights), len(switches_as_lights)
        )
        self.coordinator.set_last_action(
            "turn_on",
            f"Turned on {len(actual_lights)} light(s) and {len(switches_as_lights)} switch(es)",
            lights
        )

    async def _control_lights_exit(self, state_data: dict[str, Any]) -> None:
        """Control lights on exit."""
        action = self.config.get(CONF_EXIT_LIGHT_ACTION, LIGHT_ACTION_TURN_OFF)

        # NIGHT-LIGHT-NO-OFF-PATH-1 (Rev 3, D1): UNCONDITIONAL union.
        # Night lights behave like any occupancy light — OFF on vacancy
        # ALWAYS, including under sleep (operator correction 2026-09-01).
        # The reconciler sleep branch is made occupancy-aware in D2b so no
        # sleep gate is needed here; both sides agree OFF-when-vacant.
        # Bug Class #4: the widened set still passes through the domain
        # split below so light.* and switch.* are batched separately.
        # Slice B' (v5.103.28): route through effective_exit_set so
        # CONF_LIGHTS_LEAVE_ON_WHEN_EMPTY is honoured. ABSENT ⇒ today's
        # unconditional union.
        #
        # v5.103.42 post-deploy fix (Living Room 02:37/02:50 CDT 2026-10-09
        # regression): when the room's MAIN ``exit_light_action`` is
        # ``leave_on`` the main-light exit branch rightly skips, but the
        # night-light rule still turned the night lights on at entry. The
        # night lights the rule asserted MUST turn off when the room empties
        # regardless of the main action, unless the entity is in
        # ``CONF_LIGHTS_LEAVE_ON_WHEN_EMPTY``. ``effective_exit_set``
        # already carves that leave-on list out, so the night-light subset
        # of ``off_set`` is the correct target when the main action is not
        # ``turn_off``.
        from .lighting.resolver import effective_exit_set
        off_set = effective_exit_set(self.config)
        if action != LIGHT_ACTION_TURN_OFF:
            night_lights = self.config.get(CONF_NIGHT_LIGHTS, []) or []
            _night_set = set(night_lights)
            off_set = [e for e in off_set if e in _night_set]
            if not off_set:
                return
        lights = off_set
        if not lights:
            return

        # v3.2.0.8: Separate light.* entities from switch.* entities
        actual_lights = []
        switches_as_lights = []

        for entity_id in lights:
            if entity_id.startswith("light."):
                actual_lights.append(entity_id)
            elif entity_id.startswith("switch."):
                switches_as_lights.append(entity_id)
            else:
                actual_lights.append(entity_id)  # Assume light if unknown

        # Turn off actual light.* entities with 3s transition
        if actual_lights:
            await self._safe_service_call(
                "light",
                SERVICE_TURN_OFF,
                {
                    "entity_id": actual_lights,
                    "transition": self.config.get(CONF_LIGHT_TRANSITION_OFF, 3),
                },
                blocking=False,
            )
            _LOGGER.debug("Turned off %d light(s): %s", len(actual_lights), actual_lights)

        # Turn off switch.* entities instantly (no transition)
        if switches_as_lights:
            await self._safe_service_call(
                "switch",
                SERVICE_TURN_OFF,
                {"entity_id": switches_as_lights},
                blocking=False,
            )
            _LOGGER.debug("Turned off %d switch(es) as lights: %s", len(switches_as_lights), switches_as_lights)

        # Track action with INFO log
        _LOGGER.info(
            "Room exit automation: Turned off %d light(s) and %d switch(es)",
            len(actual_lights), len(switches_as_lights)
        )
        self.coordinator.set_last_action(
            "turn_off",
            f"Turned off {len(actual_lights)} light(s) and {len(switches_as_lights)} switch(es)",
            lights
        )

    # === v3.2.2.5: NIGHT LIGHT HELPER METHODS ===
    
    async def _maybe_activate_slot_scene(
        self, slot: str, entry_set: list[str], *, arrival_override: bool = False,
    ) -> bool:
        """Slice E D6: if the current slot has a scene, activate it.

        Returns True when a scene was dispatched (caller must skip the
        per-light brightness/colour path). Returns False when no scene is
        configured for this slot, when the scene entity is missing /
        unavailable, or on any failure — the caller then runs today's
        per-light path.

        The URA context on the ``scene.turn_on`` call propagates to the
        scene's inner light.* / switch.* writes (verified against installed
        HA 2026.2.3, see ``ura_context.URA_LIGHT_WRITE_DOMAINS``), so the
        D2 manual-hold listener already ignores them.
        """
        try:
            from .lighting.resolver import slot_scene

            # Arc step 8 (§5.5): the day / evening caller asks the music
            # engine for a per-person welcome scene first; None (no engine,
            # no eligible owner, or D3 not built) = the slot scene as before.
            welcome = self._arrival_scene_override() if arrival_override else None
            scene_id = welcome or slot_scene(self.config, slot)
            if not scene_id:
                return False
            # NIGHT-LIGHT-QUIET-HOURS-1 D1b: strip quiet-suppressed night
            # lights from the scene's hold-check set so the scene still fires
            # for the main lights. Nothing left (a night-lights-only set) ⇒
            # no scene; the caller's per-light path (itself filtered) runs.
            entry_set = list(entry_set or [])
            if entry_set and self.night_light_quiet_active():
                _nset = set(self.config.get(CONF_NIGHT_LIGHTS) or [])
                entry_set = [e for e in entry_set if e not in _nset]
                if not entry_set:
                    return False
            result = await self._activate_scene_checked(slot, scene_id, entry_set)
            if welcome:
                if result in (ARRIVAL_SCENE_RESULT_UNAVAILABLE, ARRIVAL_SCENE_RESULT_ERROR):
                    # D3 review B2: a broken welcome scene never drops a room
                    # with a working slot scene to per-light lighting. Retry
                    # the slot scene ONCE through the same guard.
                    slot_id = slot_scene(self.config, slot)
                    retry = (await self._activate_scene_checked(slot, slot_id, entry_set)
                             if slot_id and slot_id != welcome else None)
                    applied = retry == ARRIVAL_SCENE_RESULT_APPLIED
                    self._note_arrival_scene_result(
                        ARRIVAL_SCENE_RESULT_FALLBACK_APPLIED if applied
                        else ARRIVAL_SCENE_RESULT_FALLBACK_FAILED)
                    return applied
                self._note_arrival_scene_result(result)
            return result == ARRIVAL_SCENE_RESULT_APPLIED
        except Exception:  # noqa: BLE001
            _LOGGER.exception(
                "Slice E scene branch failed for slot=%s; falling back to per-light path",
                slot,
            )
            return False

    def _arrival_engine(self):
        try:
            return self.hass.data.get(DOMAIN, {}).get("music_following")
        except Exception:  # noqa: BLE001
            return None

    def _arrival_scene_override(self) -> str | None:
        """Arc step 8: the engine's welcome scene for this room, or None.

        Room key = this room's config entry_id. Any failure reads None so
        the slot scene path is never blocked by the override.
        """
        engine = self._arrival_engine()
        if engine is None:
            return None
        try:
            scene = engine.arrival_scene_for(self._config_entry.entry_id)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("arrival_scene_for failed", exc_info=True)
            return None
        return scene if isinstance(scene, str) and scene.startswith("scene.") else None

    def _note_arrival_scene_result(self, result: str) -> None:
        """Tell the engine how its welcome scene ended (§5.5): one of
        ``ARRIVAL_SCENE_RESULT_*`` (applied / hold / unavailable / error), so
        it can record scene_applied vs scene_skipped_hold vs
        scene_skipped_unavailable."""
        engine = self._arrival_engine()
        if engine is None:
            return
        try:
            engine.note_arrival_scene_result(self._config_entry.entry_id, result)
        except Exception:  # noqa: BLE001
            _LOGGER.debug("note_arrival_scene_result failed", exc_info=True)

    async def _activate_scene_checked(
        self, slot: str, scene_id: str, entry_set: list[str],
    ) -> str:
        """Hold check, state guard, one URA-context scene.turn_on.

        Returns the outcome as an ``ARRIVAL_SCENE_RESULT_*`` value; the
        caller treats only ``applied`` as "scene ran".
        """
        try:
            # Review D HIGH (INV-2): a scene must not override a person's
            # manual hold/cooldown on any of the room's entry lights. If any
            # is held, fall back to the per-light path, which respects holds.
            try:
                allowed = self.light_hold_allowed(list(entry_set or []), "on")
                if len(allowed) != len(list(entry_set or [])):
                    _LOGGER.debug(
                        "Slot %s scene %s skipped: a room light is under a manual hold",
                        slot, scene_id,
                    )
                    return ARRIVAL_SCENE_RESULT_HOLD
            except Exception:  # noqa: BLE001 — fail-open to the scene
                pass
            # Guard: scene must exist and be reachable. A missing / unavailable
            # scene falls back to the per-light path (fail-open).
            try:
                st = self.hass.states.get(scene_id)
                if st is None or getattr(st, "state", None) in (
                    "unavailable", "unknown",
                ):
                    _LOGGER.debug(
                        "Slot %s scene %s not usable (state=%s); falling back",
                        slot, scene_id,
                        getattr(st, "state", None) if st else None,
                    )
                    return ARRIVAL_SCENE_RESULT_UNAVAILABLE
            except Exception:  # noqa: BLE001
                # Fail-open: HA state read blew up ⇒ try the scene anyway
                # (scene.turn_on will simply no-op if the entity is gone).
                pass
            _LOGGER.info(
                "Room entry [%s]: activating slot=%s scene=%s (skipping per-light path); entry_set had %d entities",
                self.config.get("room_name", "unknown"), slot, scene_id, len(entry_set),
            )
            await self._safe_service_call(
                "scene", SERVICE_TURN_ON,
                {"entity_id": scene_id}, blocking=False,
            )
            return ARRIVAL_SCENE_RESULT_APPLIED
        except Exception:  # noqa: BLE001
            _LOGGER.exception(
                "Slice E scene branch failed for slot=%s; falling back to per-light path",
                slot,
            )
            return ARRIVAL_SCENE_RESULT_ERROR

    async def _turn_on_regular_lights(
        self, slot: str = LIGHT_SLOT_DAY, is_dark: bool | None = None,
    ) -> None:
        """Turn on regular lights (non-night lights) with standard settings.

        Slice E (v5.103.29): ``slot`` is the current time-of-day slot.
        The Evening slot may override brightness / colour via
        ``slot_regular_light_overrides``; Day is byte-identical to today's
        path (empty overrides ⇒ ``CONF_LIGHT_BRIGHTNESS_PCT`` + no colour).
        """
        lights = self.config.get(CONF_LIGHTS, [])
        night_lights = self.config.get(CONF_NIGHT_LIGHTS, [])
        
        # Get lights that are NOT night lights
        regular_lights = [light for light in lights if light not in night_lights]
        # Review A MEDIUM: the "only when dark" subset applies on this
        # default path too (the reconciler already honours it).
        if is_dark is False:
            dark_only = set(self.config.get("lights_on_entry_dark_only", []) or [])
            if dark_only:
                regular_lights = [e for e in regular_lights if e not in dark_only]
        # Slice C D2: skip lights a person turned OFF (cooldown).
        regular_lights = self.light_hold_allowed(regular_lights, "on")

        if not regular_lights:
            return
            
        # Separate light.* from switch.*
        actual_lights = [e for e in regular_lights if e.startswith("light.")]
        switches_as_lights = [e for e in regular_lights if e.startswith("switch.")]
        
        # Turn on light.* entities with transition and brightness
        if actual_lights:
            service_data = {
                "entity_id": actual_lights,
                "transition": self.config.get(CONF_LIGHT_TRANSITION_ON, 1),
            }
            
            # Add brightness if supported
            capability = self.config.get(CONF_LIGHT_CAPABILITIES, LIGHT_CAPABILITY_BASIC)
            # Slice E D5: slot overrides brightness / colour when set.
            from .lighting.resolver import slot_regular_light_overrides
            overrides = slot_regular_light_overrides(self.config, slot)
            if capability in [LIGHT_CAPABILITY_BRIGHTNESS, LIGHT_CAPABILITY_FULL]:
                service_data["brightness_pct"] = overrides.get(
                    "brightness_pct",
                    self.config.get(CONF_LIGHT_BRIGHTNESS_PCT, 100),
                )
            if capability == LIGHT_CAPABILITY_FULL and "color_kelvin" in overrides:
                service_data["color_temp_kelvin"] = overrides["color_kelvin"]

            await self._safe_service_call(
                "light", SERVICE_TURN_ON, service_data, blocking=False
            )
            _LOGGER.debug("Turned on %d regular light(s) (slot=%s)", len(actual_lights), slot)

        # Turn on switch.* entities
        if switches_as_lights:
            await self._safe_service_call(
                "switch", SERVICE_TURN_ON,
                {"entity_id": switches_as_lights}, blocking=False
            )
            _LOGGER.debug("Turned on %d regular switch(es)", len(switches_as_lights))
    
    async def _sleep_gate_turn_off_night_lights(self) -> None:
        """Night-light-only OFF emitted when the sleep-protection gate blocks
        a vacancy transition. Mirrors ``_control_lights_exit`` narrowing to
        the ``CONF_NIGHT_LIGHTS`` subset of ``effective_exit_set`` so
        ``CONF_LIGHTS_LEAVE_ON_WHEN_EMPTY`` is honoured; main lights,
        covers, fans are never touched by this path.
        """
        from .lighting.resolver import effective_exit_set
        night_set = set(self.config.get(CONF_NIGHT_LIGHTS, []) or [])
        if not night_set:
            return
        off_set = [e for e in effective_exit_set(self.config) if e in night_set]
        if not off_set:
            return
        actual_lights = [e for e in off_set if not e.startswith("switch.")]
        switches_as_lights = [e for e in off_set if e.startswith("switch.")]
        if actual_lights:
            await self._safe_service_call(
                "light",
                SERVICE_TURN_OFF,
                {
                    "entity_id": actual_lights,
                    "transition": self.config.get(CONF_LIGHT_TRANSITION_OFF, 3),
                },
                blocking=False,
            )
        if switches_as_lights:
            await self._safe_service_call(
                "switch",
                SERVICE_TURN_OFF,
                {"entity_id": switches_as_lights},
                blocking=False,
            )
        _LOGGER.info(
            "Sleep-gate [%s]: vacancy OFF for %d night-light(s)",
            self.config.get("room_name", "Unknown"), len(off_set),
        )

    async def _turn_on_night_lights(self, mode: str = "sleep") -> list:
        """Turn on night lights with mode-specific settings.

        Args:
            mode: "sleep" for dim/warm settings, "day" for bright/cool
                settings, or "evening" for Slice E D5 evening overrides
                (falls back to day defaults for keys the operator did not
                set — absent evening keys ⇒ day behaviour).
        """
        night_lights = self.config.get(CONF_NIGHT_LIGHTS, [])
        # Slice C D2: skip night lights a person turned OFF (cooldown).
        night_lights = self.light_hold_allowed(night_lights, "on")

        if not night_lights:
            return []

        # NIGHTLIGHT-RED-RECONCILE-PARITY-1: the shared resolver owns the
        # ENTIRE night-light param decision — brightness / colour /
        # transition / capability default AND the red-hue override at
        # sleep (fed the bulb's live ``supported_color_modes``). The
        # reconciler calls the same helper with the same modes so both
        # controllers assert identical params on an occupied-at-sleep
        # bulb reconnect. White-only lights (no colour-capable mode)
        # still receive ``color_temp_kelvin`` — kelvin cannot make red.

        # Separate light.* from switch.*
        actual_lights = [e for e in night_lights if e.startswith("light.")]
        switches_as_lights = [e for e in night_lights if e.startswith("switch.")]

        # Turn on light.* entities with brightness/color based on capability.
        # Per-entity call so each bulb's own supported_color_modes picks
        # between red (colour-capable) and kelvin (white-only). Batching
        # by identical param payload is a size optimisation only — a
        # single turn_on per bulb would be byte-equivalent.
        if actual_lights:
            # Resolve params for each light. ``_group_key`` lets us
            # collapse bulbs with identical params into one service call
            # (preserves today's one-call-for-the-batch log cadence).
            per_entity: dict[tuple, list[str]] = {}
            for eid in actual_lights:
                try:
                    st = self.hass.states.get(eid)
                    modes = (st.attributes.get("supported_color_modes") or []) if st else []
                except Exception:  # noqa: BLE001
                    modes = []
                params = _nl_params(
                    self.config, mode,
                    include_transition=True,
                    supported_color_modes=modes,
                )
                # Dict order is stable in CPython 3.7+; sorted tuple key
                # keeps grouping deterministic across insertions.
                key = tuple(sorted(
                    (k, tuple(v) if isinstance(v, list) else v)
                    for k, v in params.items()
                ))
                per_entity.setdefault(key, []).append(eid)

            # Preserve today's summary line: brightness / kelvin from the
            # cfg-default (what a BRIGHTNESS-only or white-only bulb would
            # get). Red-hue batches are logged by the service call itself.
            default_params = _nl_params(
                self.config, mode, include_transition=True,
            )
            brightness = default_params.get("brightness_pct")
            color_temp = default_params.get("color_temp_kelvin")

            for key, eids in per_entity.items():
                service_data = {"entity_id": eids, **dict(key)}
                # Re-expand any tuple'd list values (e.g. rgb_color).
                for k, v in list(service_data.items()):
                    if isinstance(v, tuple):
                        service_data[k] = list(v)
                await self._safe_service_call(
                    "light", SERVICE_TURN_ON, service_data, blocking=False
                )
            _LOGGER.info(
                "Turned on %d night light(s) in %s mode (brightness=%s%%, color=%sK)",
                len(actual_lights), mode, brightness, color_temp
            )

        # Turn on switch.* entities (no brightness/color support)
        if switches_as_lights:
            await self._safe_service_call(
                "switch", SERVICE_TURN_ON,
                {"entity_id": switches_as_lights}, blocking=False
            )
            _LOGGER.debug("Turned on %d night switch(es)", len(switches_as_lights))
        return list(night_lights)

    async def _turn_off_non_night_lights(self) -> None:
        """Turn off all lights that are NOT night lights."""
        lights = self.config.get(CONF_LIGHTS, [])
        night_lights = self.config.get(CONF_NIGHT_LIGHTS, [])
        
        # Get lights to turn off (not in night_lights list)
        lights_to_turn_off = [light for light in lights if light not in night_lights]
        # Slice C D2: a light a person turned ON while occupied stays on.
        lights_to_turn_off = self.light_hold_allowed(lights_to_turn_off, "off")

        if not lights_to_turn_off:
            return
        
        # Separate light.* from switch.*
        actual_lights = [e for e in lights_to_turn_off if e.startswith("light.")]
        switches_as_lights = [e for e in lights_to_turn_off if e.startswith("switch.")]
        
        # Turn off light.* entities with transition
        if actual_lights:
            await self._safe_service_call(
                "light", SERVICE_TURN_OFF,
                {
                    "entity_id": actual_lights,
                    "transition": self.config.get(CONF_LIGHT_TRANSITION_OFF, 3),
                },
                blocking=False
            )
            _LOGGER.debug("Turned off %d non-night light(s)", len(actual_lights))

        # Turn off switch.* entities
        if switches_as_lights:
            await self._safe_service_call(
                "switch", SERVICE_TURN_OFF,
                {"entity_id": switches_as_lights}, blocking=False
            )
            _LOGGER.debug("Turned off %d non-night switch(es)", len(switches_as_lights))

    def _actuatable_ids(self, ids: list[str]) -> list[str]:
        """ROOM-CREATE-AREA-PREFILL-DETRITUS-1 (D3) runtime guard.

        Return the subset of ``ids`` safe to actuate against the LIVE
        entity registry. Rejects:

        * rule_id ``ura_domain`` — ``entry.platform == DOMAIN`` (URA's
          own entities; a room must never toggle URA switches).
        * rule_id ``config_category`` — ``entry.entity_category`` is
          CONFIG or DIAGNOSTIC (firmware auto-update, panel sound,
          etc. — device-settings knobs masquerading as switches).
        * rule_id ``name_backstop`` — object_id matches
          ``AUTODETECT_NAME_DENYLIST_PREFILL`` as a whole `_`-token
          (sonoff ``detach``, Z2M ``anti_interference``, etc.).

        Deliberately does NOT apply the prefill-only rules 3
        (hidden/disabled) and 4 (helper platforms): the operator may
        legitimately automate `input_boolean` / template / group /
        hidden plain relays via these configs (see docstring of
        ``_control_auto_switches``). A `disabled_by` call is already
        a HA no-op.

        Dedup-logs rejections at WARNING with grep-anchor
        ``URA-PREFILL-DETRITUS-GUARD`` per (entry_id, entity_id,
        rule_id). Guards all external reads with try/except — a
        registry hiccup must never block actuation.
        """
        if not ids:
            return []
        try:
            from homeassistant.helpers import entity_registry as er
            ent_reg = er.async_get(self.hass)
        except Exception:  # noqa: BLE001 — never block actuation
            _LOGGER.debug(
                "URA-PREFILL-DETRITUS-GUARD registry read failed; "
                "passing %d ids through unfiltered", len(ids),
                exc_info=True,
            )
            return list(ids)

        entry_id = getattr(self._config_entry, "entry_id", "<unknown>")
        room_name = self.config.get(CONF_ROOM_NAME, "Unknown")
        out: list[str] = []
        for eid in ids:
            if not isinstance(eid, str) or "." not in eid:
                out.append(eid)
                continue
            try:
                reg = ent_reg.async_get(eid)
            except Exception:  # noqa: BLE001
                reg = None
            rule_id = _classify_detritus_id(
                reg, eid, _PREFILL_DETRITUS_TOKEN_RE, DOMAIN,
            )
            if rule_id is None:
                out.append(eid)
                continue
            key = (entry_id, eid, rule_id)
            if key not in self._prefill_detritus_logged:
                self._prefill_detritus_logged.add(key)
                _LOGGER.warning(
                    "URA-PREFILL-DETRITUS-GUARD room=%s entity_id=%s "
                    "rule_id=%s — rejected at runtime; remove from room "
                    "config (bulk-create detritus or stale pick)",
                    room_name, eid, rule_id,
                )
        return out

    async def _control_auto_switches(self, turn_on: bool) -> None:
        """Control auto devices (switches, lights, fans, input_booleans).

        v3.2.8.2: Supports multiple domains via homeassistant.turn_on/off
        Backward compatible: CONF_AUTO_SWITCHES still works
        """
        # Get devices from both old and new config keys
        devices = self.config.get(CONF_AUTO_DEVICES, [])
        legacy_switches = self.config.get(CONF_AUTO_SWITCHES, [])

        # Combine both lists (legacy + new)
        if legacy_switches:
            if isinstance(legacy_switches, str):
                legacy_switches = [legacy_switches]
            devices = list(set(devices + legacy_switches))

        # ROOM-CREATE-AREA-PREFILL-DETRITUS-1 (D3 site 1): runtime guard
        # over the merged list before dispatch.
        devices = self._actuatable_ids(devices)

        if not devices:
            return

        service = SERVICE_TURN_ON if turn_on else SERVICE_TURN_OFF

        # Use homeassistant domain for multi-domain support
        await self._safe_service_call(
            "homeassistant",
            service,
            {"entity_id": devices},
            blocking=False,
        )
        _LOGGER.debug("%s auto devices: %s", service, devices)

    async def _control_manual_switches_off(self) -> None:
        """Turn off manual devices on exit (switches, lights, fans, input_booleans).
        
        v3.2.8.2: Supports multiple domains via homeassistant.turn_off
        Backward compatible: CONF_MANUAL_SWITCHES still works
        """
        # Get devices from both old and new config keys
        devices = self.config.get(CONF_MANUAL_DEVICES, [])
        legacy_switches = self.config.get(CONF_MANUAL_SWITCHES, [])
        
        # Combine both lists (legacy + new)
        if legacy_switches:
            if isinstance(legacy_switches, str):
                legacy_switches = [legacy_switches]
            devices = list(set(devices + legacy_switches))

        # ROOM-CREATE-AREA-PREFILL-DETRITUS-1 (D3 site 2): runtime guard.
        devices = self._actuatable_ids(devices)

        if not devices:
            return

        # Use homeassistant domain for multi-domain support
        await self._safe_service_call(
            "homeassistant",
            SERVICE_TURN_OFF,
            {"entity_id": devices},
            blocking=False,
        )
        _LOGGER.debug("Turned off manual devices: %s", devices)

    # =========================================================================
    # v3.6.39: Cover open/close helpers
    # =========================================================================

    # v3.20.0: Valid cover open modes for validation
    _VALID_OPEN_MODES = {
        COVER_OPEN_NONE, COVER_OPEN_ON_ENTRY, COVER_OPEN_AT_TIME,
        COVER_OPEN_ON_ENTRY_AFTER_TIME, COVER_OPEN_AT_TIME_OR_ON_ENTRY,
    }

    def _get_cover_open_mode(self) -> str:
        """Resolve cover open mode (new config with legacy fallback)."""
        mode = self.config.get(CONF_COVER_OPEN_MODE)
        if mode is not None:
            # v3.20.0 Fix 3: Validate against known modes
            if mode in self._VALID_OPEN_MODES:
                return mode
            room_name = self.config.get("room_name", "Unknown")
            _LOGGER.error(
                "Room %s: Invalid cover open mode '%s' — falling back to legacy",
                room_name, mode,
            )
        # Legacy fallback for pre-v3.6.39 entries that still have the
        # legacy CONF_ENTRY_COVER_ACTION key in entry.data. The room form
        # has not collected this CONF since v3.6.39 (the new 5-mode
        # system in CONF_COVER_OPEN_MODE replaced it). Mapping is the
        # one documented in README_v3.6.40 and verified in v4.5.4 audit:
        #   COVER_ACTION_NONE   → COVER_OPEN_NONE
        #   COVER_ACTION_ALWAYS → COVER_OPEN_ON_ENTRY (no time gate)
        #   COVER_ACTION_SMART  → COVER_OPEN_ON_ENTRY_AFTER_TIME
        action = self.config.get(CONF_ENTRY_COVER_ACTION, COVER_ACTION_NONE)
        if action == COVER_ACTION_NONE:
            return COVER_OPEN_NONE
        if action == COVER_ACTION_ALWAYS:
            return COVER_OPEN_ON_ENTRY
        return COVER_OPEN_ON_ENTRY_AFTER_TIME

    def is_cover_currently_intended_open(self, now: datetime | None = None) -> bool:
        """v4.5.9: Per-room intent predicate for HVAC cover management.

        Returns True if the room's CONF_COVER_OPEN_MODE policy says the
        room's covers SHOULD be in the open state at this moment. HVAC's
        solar-gain controller consults this before deciding whether it's
        legitimate to close a cover for solar-gain (don't close what the
        room never intended to be open) or reopen one after the solar
        window (don't open what the room intends closed).

        Mapping by mode:
          - COVER_OPEN_NONE             → False (manual-only; HVAC must not touch)
          - COVER_OPEN_ON_ENTRY         → False (occupancy-driven; HVAC can't predict
                                            future occupancy, so be conservative)
          - COVER_OPEN_AT_TIME          → True iff in time window
          - COVER_OPEN_ON_ENTRY_AFTER_TIME → True iff in time window
          - COVER_OPEN_AT_TIME_OR_ON_ENTRY → True iff in time window
        """
        if now is None:
            now = dt_util.now()
        mode = self._get_cover_open_mode()
        if mode == COVER_OPEN_NONE:
            return False
        if mode == COVER_OPEN_ON_ENTRY:
            # Room only opens on occupancy — HVAC can't second-guess that.
            return False
        # The three time-bearing modes: open during open-time, closed after.
        if mode in (
            COVER_OPEN_AT_TIME,
            COVER_OPEN_ON_ENTRY_AFTER_TIME,
            COVER_OPEN_AT_TIME_OR_ON_ENTRY,
        ):
            try:
                in_open_window = self._is_cover_open_time(now)
                past_close = self._is_cover_close_time(now)
            except Exception:
                # Defensive — if either check throws (config drift, missing
                # location for sunset calc, etc.), fall back to "not intended
                # open" so HVAC doesn't act.
                return False
            return in_open_window and not past_close
        # Unknown mode — defensive default
        return False

    def _is_cover_open_time(self, now: datetime | None = None) -> bool:
        """Check if the configured open time has been reached.

        Uses new config (CONF_COVER_OPEN_TIME_SOURCE) with legacy fallback
        to CONF_OPEN_TIMING_MODE.
        """
        if now is None:
            now = dt_util.now()
        source = self.config.get(CONF_COVER_OPEN_TIME_SOURCE)
        if source is not None:
            if source == TIME_SOURCE_SUNRISE:
                return self._is_after_sunrise(now)
            return now.hour >= int(self.config.get(
                CONF_COVER_OPEN_HOUR, DEFAULT_COVER_OPEN_HOUR
            ))

        # Legacy: use CONF_OPEN_TIMING_MODE
        timing_mode = self.config.get(CONF_OPEN_TIMING_MODE, TIMING_MODE_SUN)
        after_sunrise = self._is_after_sunrise(now)
        in_time_range = self._is_in_open_time_range(now)
        if timing_mode == TIMING_MODE_SUN:
            return after_sunrise
        if timing_mode == TIMING_MODE_TIME:
            return in_time_range
        if timing_mode == TIMING_MODE_BOTH_LATEST:
            return after_sunrise and in_time_range
        if timing_mode == TIMING_MODE_BOTH_EARLIEST:
            return after_sunrise or in_time_range
        return True

    def _is_after_sunrise(self, now: datetime) -> bool:
        """Check if current time is after sunrise + offset."""
        sunrise_offset = self.config.get(CONF_SUNRISE_OFFSET, 0)
        sunrise_time = sun.get_astral_event_date(
            self.hass, "sunrise", dt_util.start_of_local_day()
        )
        if sunrise_time is None:
            # v3.20.0 Fix 4: Default to NOT opening when location unknown (safer)
            room_name = self.config.get("room_name", "Unknown")
            _LOGGER.warning(
                "Room %s: Cannot determine sunrise (location not configured) — deferring cover open",
                room_name,
            )
            return False
        adjusted = sunrise_time + timedelta(minutes=sunrise_offset)
        return now >= adjusted

    def _is_in_open_time_range(self, now: datetime) -> bool:
        """Check if current time is within the configured open time range (legacy)."""
        start_hour = self.config.get(CONF_OPEN_TIME_START, 7)
        end_hour = self.config.get(CONF_OPEN_TIME_END, 20)
        return start_hour <= now.hour < end_hour

    def _are_covers_already_open(self) -> bool:
        """Check if all available covers are already open.

        Review fix: filter unavailable covers so they don't cause
        false negatives (unavailable != "open" would block the check).

        v4.5.6: cover_type-aware. For tilt blinds (venetians) the entity
        `state` reflects position only — slats wide open with the blind
        fully lowered still report state="closed". The gate must compare
        on `current_tilt_position` so a tilt blind with slats genuinely
        open isn't mis-detected as already-open. Thresholds match
        `_cover_at_target` (≥95 = open, ≤5 = closed) so what one helper
        calls "open" the other agrees with. Same bug class as v4.5.0.4
        (CONF_COVER_TYPE was honored by `_send_covers_with_verify` and
        `_cover_at_target` but the gate helpers were missed —
        QUALITY_CONTEXT.md Bug Class #33).
        """
        from .const import CONF_COVER_TYPE, COVER_TYPE_SHADE, COVER_TYPE_TILT
        available = self._get_available_covers()
        if not available:
            return True
        cover_type = self.config.get(CONF_COVER_TYPE, COVER_TYPE_SHADE)
        for cover_id in available:
            state = self.hass.states.get(cover_id)
            if state is None:
                return False
            if cover_type == COVER_TYPE_TILT:
                tilt = state.attributes.get("current_tilt_position")
                if tilt is None:
                    # Integration doesn't expose tilt — fall back to state.
                    if state.state != "open":
                        return False
                    continue
                try:
                    if float(tilt) < 95.0:
                        return False
                except (TypeError, ValueError):
                    if state.state != "open":
                        return False
            else:
                if state.state != "open":
                    return False
        return True

    def _are_covers_already_closed(self) -> bool:
        """Check if all available covers are already closed.

        Review fix: filter unavailable covers so they don't cause
        repeated close commands to already-closed available covers.

        v4.5.6: cover_type-aware. See _are_covers_already_open for
        rationale. Tilt blinds with slats open at tilt=97 used to be
        mis-detected as "already closed" because position=0 made
        state="closed", silently skipping timed/exit close runners.
        """
        from .const import CONF_COVER_TYPE, COVER_TYPE_SHADE, COVER_TYPE_TILT
        available = self._get_available_covers()
        if not available:
            return True
        cover_type = self.config.get(CONF_COVER_TYPE, COVER_TYPE_SHADE)
        for cover_id in available:
            state = self.hass.states.get(cover_id)
            if state is None:
                return False
            if cover_type == COVER_TYPE_TILT:
                tilt = state.attributes.get("current_tilt_position")
                if tilt is None:
                    if state.state != "closed":
                        return False
                    continue
                try:
                    if float(tilt) > 5.0:
                        return False
                except (TypeError, ValueError):
                    if state.state != "closed":
                        return False
            else:
                if state.state != "closed":
                    return False
        return True

    def _get_available_covers(self) -> list[str]:
        """v3.20.0 Fix 1: Filter covers to only available entities.

        ROOM-COVERS-NO-GARAGE-DOOR-GUARD-1: also filter out any cover
        whose device_class is 'garage' or 'gate'. Security owns those
        (see security.py + cover_ownership.py); the room tier must
        never open/close them at entry, exit, timed-open, timed-close,
        or sleep-block. INFO-logged once per (room, cover_id) so a
        misconfigured room surfaces in the logs but does not spam.
        """
        covers = self.config.get(CONF_COVERS, [])
        if not covers:
            return []
        room_name = self.config.get("room_name", "Unknown")
        available = []
        unavailable = []
        garage_skip_logged = getattr(self, "_garage_skip_logged", None)
        if garage_skip_logged is None:
            garage_skip_logged = set()
            self._garage_skip_logged = garage_skip_logged
        _cfg_garages = configured_security_garages(self.hass)
        for cover_id in covers:
            # Guard FIRST — a garage/gate cover currently 'unavailable'
            # must still be excluded (not routed to the unavailable-log
            # path either, which would misattribute the skip).
            # GARAGE-ARRIVE-DEPART-AUTO-1 D1: configured-first variant.
            if is_security_owned_or_configured_cover(
                self.hass, cover_id, _cfg_garages
            ):
                if cover_id not in garage_skip_logged:
                    garage_skip_logged.add(cover_id)
                    _LOGGER.info(
                        "Room %s: skipping Security-owned cover %s "
                        "(device_class garage/gate); Security keeps sole control.",
                        room_name, cover_id,
                    )
                continue
            state = self.hass.states.get(cover_id)
            if state is None or state.state in ("unavailable", "unknown"):
                unavailable.append(cover_id)
            else:
                available.append(cover_id)
        if unavailable:
            # Log-rate fix: `_get_available_covers` is called on every cover
            # op (entry/timed/HVAC), so a down integration (e.g. PowerView
            # gateway offline) flooded the log with this warning ~every
            # 1-2s. Warn only when the unavailable SET changes (goes down or
            # partially recovers), not on every call. Lazy per-instance
            # tracker — no __init__ change needed.
            unavailable_key = frozenset(unavailable)
            if getattr(self, "_last_unavailable_covers_logged", None) != unavailable_key:
                self._last_unavailable_covers_logged = unavailable_key
                room_name = self.config.get("room_name", "Unknown")
                _LOGGER.warning(
                    "Room %s: Skipping %d unavailable cover(s): %s",
                    room_name, len(unavailable), unavailable,
                )
        elif getattr(self, "_last_unavailable_covers_logged", None) is not None:
            # All covers recovered — reset so a future outage warns once again.
            self._last_unavailable_covers_logged = None
        return available

    async def _control_covers_entry(self, state_data: dict[str, Any]) -> None:
        """Control covers on occupancy entry.

        Handles modes: on_entry, on_entry_after_time, at_time_or_on_entry.
        Mode at_time is handled by check_timed_cover_open (periodic).
        """
        if self.is_sleep_mode_active() and self.config.get(CONF_SLEEP_BLOCK_COVERS, True):
            return

        mode = self._get_cover_open_mode()
        if mode == COVER_OPEN_NONE or mode == COVER_OPEN_AT_TIME:
            return

        covers = self.config.get(CONF_COVERS, [])
        if not covers:
            return

        if mode == COVER_OPEN_ON_ENTRY:
            # Open on entry regardless of time
            pass
        elif mode == COVER_OPEN_ON_ENTRY_AFTER_TIME:
            if not self._is_cover_open_time():
                return
        elif mode == COVER_OPEN_AT_TIME_OR_ON_ENTRY:
            # On entry path: always open (the at_time part is periodic)
            pass
        else:
            return

        if self._are_covers_already_open():
            return

        # v3.20.0 Fix 1: Validate cover entities before command
        available = self._get_available_covers()
        if not available:
            return

        if self._cover_op_in_flight:
            return  # a runner is still verifying a previous batch
        self._cover_op_in_flight = True

        room_name = self.config.get("room_name", "Unknown")
        _LOGGER.info("Cover open [%s]: mode=%s, opening %d cover(s)",
                      room_name, mode, len(available))
        activity_logger = self.hass.data.get(DOMAIN, {}).get("activity_logger")

        async def _runner() -> None:
            try:
                success, failed = await self._send_covers_with_verify(
                    available, "open_cover",
                )
                if activity_logger:
                    # Review fix M5: log the actual outcome, not just "opened N".
                    n_ok = len(available) - len(failed)
                    desc = (
                        f"Opened {n_ok}/{len(available)} cover(s) "
                        f"(entry, mode={mode})"
                    )
                    if not success:
                        desc += f" — {len(failed)} straggler(s): {failed}"
                    self.hass.async_create_task(activity_logger.log(
                        coordinator="room",
                        action="cover_open",
                        description=desc,
                        room=room_name,
                        entity_id=available[0] if available else None,
                    ))
            finally:
                self._cover_op_in_flight = False

        self._schedule_cover_runner(_runner(), room_name, "entry_open")

    async def check_timed_cover_open(self) -> None:
        """Open covers at sunrise/configured time regardless of occupancy.

        Handles modes: at_time, at_time_or_on_entry.
        Called by coordinator on each update cycle (periodic task).
        Only triggers once per day per room.

        v4.2.22: Schedules a verify-and-retry runner as a background task so
        the coordinator update cycle isn't blocked by settle delays. Dedup
        date is set only on confirmed success (state-verified, not service-
        call-acceptance). _cover_op_in_flight prevents double-scheduling.
        """
        mode = self._get_cover_open_mode()
        if mode not in (COVER_OPEN_AT_TIME, COVER_OPEN_AT_TIME_OR_ON_ENTRY):
            return

        if self.is_sleep_mode_active() and self.config.get(CONF_SLEEP_BLOCK_COVERS, True):
            return

        covers = self.config.get(CONF_COVERS, [])
        if not covers:
            return

        now = dt_util.now()
        today = now.strftime("%Y-%m-%d")
        if self._last_timed_open_date == today:
            return

        if not self._is_cover_open_time(now):
            return

        # v4.5.6: removed `_are_covers_already_open()` early-return. Timed
        # open is a deterministic schedule — fire it whether or not the
        # blinds *look* open. The verify path resolves a no-op open in
        # zero retries (cover.open_cover_tilt on already-open slats is
        # idempotent), so the cost is one extra service call per day.
        # Removing the gate also closes a Bug Class #33 hole where a
        # tilt blind with slats already open at tilt=97 would block the
        # daily open from running.

        # v3.20.0 Fix 1: Validate cover entities
        available = self._get_available_covers()
        if not available:
            return

        if self._cover_op_in_flight:
            return  # a runner is still verifying a previous batch
        self._cover_op_in_flight = True

        room_name = self.config.get("room_name", "Unknown")
        _LOGGER.info(
            "Timed cover open [%s]: opening %d cover(s) (mode=%s)",
            room_name, len(available), mode,
        )

        async def _runner() -> None:
            try:
                # Review fix M4: re-check sleep mode just before issuing
                # commands; the runner runs ~10s+ after the periodic check.
                if (
                    self.is_sleep_mode_active()
                    and self.config.get(CONF_SLEEP_BLOCK_COVERS, True)
                ):
                    return
                # v4.2.23 hotfix: set dedup BEFORE the helper runs.
                # Internal retries (3 attempts) are the daily budget; if they
                # fail (e.g. group-cover entity flaps state during async sub-
                # blind settling) we must NOT loop on the next coordinator
                # cycle. v4.2.22 set dedup only on verified success and
                # produced a 2200-event RF storm on cover.living_blinds (an
                # HA group of 10 sub-blinds). Single shot per day; failures
                # surface via _cover_failures_today on the health sensor.
                self._last_timed_open_date = today
                success, _failed = await self._send_covers_with_verify(
                    available, "open_cover",
                )
                if not success:
                    _LOGGER.warning(
                        "Timed cover open [%s]: stragglers persisted "
                        "after internal retries — not re-firing today",
                        room_name,
                    )
            finally:
                self._cover_op_in_flight = False

        self._schedule_cover_runner(_runner(), room_name, "timed_open")

    async def _control_covers_exit(self, state_data: dict[str, Any]) -> None:
        """Control covers on exit (vacancy)."""
        action = self.config.get(CONF_EXIT_COVER_ACTION, COVER_ACTION_NONE)
        if action == COVER_ACTION_NONE:
            return

        covers = self.config.get(CONF_COVERS, [])
        if not covers:
            return

        # Check if after sunset for after_sunset action
        if action == COVER_ACTION_AFTER_SUNSET:
            if not self._is_after_sunset(dt_util.now()):
                return

        # Respect manual override: skip if already closed
        if self._are_covers_already_closed():
            return

        # v3.20.0 Fix 1: Validate cover entities
        available = self._get_available_covers()
        if not available:
            return

        if self._cover_op_in_flight:
            return  # a runner is still verifying a previous batch
        self._cover_op_in_flight = True

        room_name = self.config.get("room_name", "Unknown")
        _LOGGER.info("Cover close on exit [%s]: closing %d cover(s)", room_name, len(available))
        activity_logger = self.hass.data.get(DOMAIN, {}).get("activity_logger")

        async def _runner() -> None:
            try:
                success, failed = await self._send_covers_with_verify(
                    available, "close_cover",
                )
                if activity_logger:
                    n_ok = len(available) - len(failed)
                    desc = f"Closed {n_ok}/{len(available)} cover(s) (exit)"
                    if not success:
                        desc += f" — {len(failed)} straggler(s): {failed}"
                    self.hass.async_create_task(activity_logger.log(
                        coordinator="room",
                        action="cover_close",
                        description=desc,
                        room=room_name,
                        entity_id=available[0] if available else None,
                    ))
            finally:
                self._cover_op_in_flight = False

        self._schedule_cover_runner(_runner(), room_name, "exit_close")

    async def check_timed_cover_close(self) -> None:
        """Close covers at sunset/configured time.

        Called by coordinator on each update cycle (periodic task).
        Only triggers once per day per room.
        """
        if not self.config.get(CONF_TIMED_CLOSE_ENABLED, False):
            return

        covers = self.config.get(CONF_COVERS, [])
        if not covers:
            return

        now = dt_util.now()
        today = now.strftime("%Y-%m-%d")

        if self._last_timed_close_date == today:
            return

        if not self._is_cover_close_time(now):
            return

        # v4.5.6: removed `_are_covers_already_closed()` early-return.
        # Timed close is a deterministic schedule — fire it whether or
        # not the blinds *look* closed. Reproducer: tilt blinds with
        # position=0 + tilt=97 (blind down, slats wide open) reported
        # state="closed" so the gate kept skipping the close all day.
        # Same bug class as v4.5.0.4's CONF_COVER_TYPE (#33) but in a
        # different helper. The verify path resolves a no-op close on
        # already-closed slats in zero retries; cost is one extra
        # service call per day per room.

        # v3.20.0 Fix 1: Validate cover entities
        available = self._get_available_covers()
        if not available:
            return

        if self._cover_op_in_flight:
            return  # a runner is still verifying a previous batch
        self._cover_op_in_flight = True

        room_name = self.config.get("room_name", "Unknown")
        _LOGGER.info(
            "Timed cover close [%s]: closing %d cover(s)",
            room_name, len(available),
        )

        async def _runner() -> None:
            try:
                # Review fix M4: re-check sleep mode (runner runs ~10s+ later).
                if (
                    self.is_sleep_mode_active()
                    and self.config.get(CONF_SLEEP_BLOCK_COVERS, True)
                ):
                    return
                # v4.2.23 hotfix: set dedup BEFORE the helper runs.
                # Internal retries (3 attempts) are the daily budget; if they
                # fail, we must NOT loop. v4.2.22 set dedup only on verified
                # success and produced a 2200-event RF storm on
                # cover.living_blinds (HA group of 10 sub-blinds whose group
                # state flaps "open"<->"closing" during async sub-blind
                # settling). Single shot per day; failures surface via
                # _cover_failures_today on the health sensor.
                self._last_timed_close_date = today
                success, _failed = await self._send_covers_with_verify(
                    available, "close_cover",
                )
                if not success:
                    _LOGGER.warning(
                        "Timed cover close [%s]: stragglers persisted "
                        "after internal retries — not re-firing today",
                        room_name,
                    )
            finally:
                self._cover_op_in_flight = False

        self._schedule_cover_runner(_runner(), room_name, "timed_close")

    def _is_cover_close_time(self, now: datetime) -> bool:
        """Check if the configured close time has been reached.

        Uses new config (CONF_COVER_CLOSE_TIME_SOURCE) with legacy fallback
        to CONF_CLOSE_TIMING_MODE.
        """
        source = self.config.get(CONF_COVER_CLOSE_TIME_SOURCE)
        if source is not None:
            if source == TIME_SOURCE_SUNSET:
                return self._is_after_sunset(now)
            return now.hour >= int(self.config.get(
                CONF_COVER_CLOSE_HOUR, DEFAULT_COVER_CLOSE_HOUR
            ))

        # Legacy: use CONF_CLOSE_TIMING_MODE
        timing_mode = self.config.get(CONF_CLOSE_TIMING_MODE, TIMING_MODE_SUN)
        after_sunset = self._is_after_sunset(now)
        after_close_time = self._is_after_close_time(now)
        if timing_mode == TIMING_MODE_SUN:
            return after_sunset
        if timing_mode == TIMING_MODE_TIME:
            return after_close_time
        if timing_mode == TIMING_MODE_BOTH_LATEST:
            return after_sunset and after_close_time
        if timing_mode == TIMING_MODE_BOTH_EARLIEST:
            return after_sunset or after_close_time
        return False

    def _is_after_sunset(self, now: datetime) -> bool:
        """Check if current time is after sunset + offset."""
        sunset_offset = self.config.get(CONF_SUNSET_OFFSET, 0)
        sunset_time = sun.get_astral_event_date(
            self.hass, "sunset", dt_util.start_of_local_day()
        )
        if sunset_time is None:
            return False
        adjusted = sunset_time + timedelta(minutes=sunset_offset)
        return now >= adjusted

    def _is_after_close_time(self, now: datetime) -> bool:
        """Check if current time is at or after the configured close hour (legacy)."""
        close_hour = int(self.config.get(CONF_CLOSE_TIME, 20))
        return now.hour >= close_hour

    async def handle_temperature_based_fan_control(
        self, temperature: float | None, occupied: bool
    ) -> None:
        """Control fans/switches based on temperature.
        
        v3.2.9: Added support for switch domain (fans on smart outlets/switches).
        """
        # HVAC Batch D (v5.103.24): the shared ownership rule
        # (const.fan_owner). None = person-owned (Fan Mode "Off") — the
        # room tier writes nothing. "hvac" = the HVAC tier owns
        # the fans; the room tier stands down while HVAC is actually running
        # the room (below) and keeps the pre-existing fallback otherwise.
        _owner = fan_owner(self.config)
        if _owner is None:
            return

        fans = self.config.get(CONF_FANS, [])
        if not fans or temperature is None:
            return

        # v3.18.1: Defer to HVAC coordinator if it's managing this room's fans
        hvac_manages = (
            _owner == FAN_OWNER_HVAC and self._is_hvac_managing_fans()
        )
        if hvac_manages:
            return

        # feature/sleep-fans-and-flash: room-tier sleep-onset activation.
        # Only reachable when HVAC is NOT managing this room's fans (the
        # HVAC-tier hook in hvac_fans.py::_sleep_onset_activation covers
        # HVAC-owned rooms). Same shared predicate as the HVAC-tier site
        # via sleep_onset_fan_target — single source of truth for the
        # eligibility + speed decision. One-shot latch is per-instance;
        # reset when the house leaves FAN_TRUST_STATES.
        # FAN-MANUAL-1: reset the URA-issued-ON marker BEFORE sleep-onset
        # can run. Sleep-onset dispatches turn_on directly, and must be
        # able to mark the transient so the ON-detector below does not
        # misread its own write as an external ON.
        self._fan_on_issued_this_tick = False
        try:
            await self._maybe_sleep_onset_activate(fans, temperature, occupied)
        except Exception as exc:  # noqa: BLE001 — never break temp path
            _LOGGER.debug(
                "Room %s: sleep-onset activation errored (%s)",
                self.config.get(CONF_ROOM_NAME, "Unknown"), exc,
            )

        # FIX C D2: silent-mismatch diagnostic. Room believes it should be
        # HVAC-managed (hvac_coordination_enabled=True with a
        # climate_entity), but HVAC's fan_controller._room_fans doesn't
        # include this room — most commonly because the Zone Manager
        # entry's zone_rooms list doesn't reference this room's entry_id
        # (or the zone lacks a thermostat). Emit ONCE per HA restart so
        # the config gap is discoverable without spamming the log.
        if not self._fan_hvac_mismatch_warned:
            # HVAC Batch D: this is also the ONE warning for a stored
            # "Follow thermostat" that is no longer possible (room not in an
            # HVAC zone) — the room tier runs it as "Room temperature".
            if _owner == FAN_OWNER_HVAC and fans:
                _LOGGER.warning(
                    "Room %s Fan Mode is 'Follow thermostat' "
                    "(climate_entity=%s) but the room is not HVAC-managed "
                    "(not in an HVAC zone, or the HVAC coordinator is off) — "
                    "running it as 'Room temperature'. Check Zone Manager "
                    "zone_rooms wiring.",
                    self.config.get("room_name", "Unknown"),
                    self.config.get(CONF_CLIMATE_ENTITY),
                )
                self._fan_hvac_mismatch_warned = True

        # FIX C D1: room-tier manual-off cooldown.
        # Symmetric to hvac_fans.py:207-217. Detect an external actor
        # turning fans off (previously any-on, now all-off, and we did
        # NOT issue an off-call this tick) and open a cooldown window.
        # While the window is live, do NOT re-arm — an operator that
        # manually killed a fan expects it to stay killed.
        # Kill switch: DEFAULT_FAN_MANUAL_OFF_COOLDOWN_S == 0 disables.
        cooldown_s = DEFAULT_FAN_MANUAL_OFF_COOLDOWN_S
        self._fan_off_issued_this_tick = False
        any_fan_on_now = any(
            (s := self.hass.states.get(f)) is not None and s.state == STATE_ON
            for f in fans
        )
        # HVAC Batch D fix-up 1 (B-M1): the fan recheck owns the fan while it
        # is paused (note_recheck_pause). Skip the external-change detection
        # and every fan write; keep the baseline current. Discharge:
        # note_recheck_restore; backstop: the recheck's suppress-until.
        _rp_until = getattr(self, "_recheck_pause_until", None)
        if _rp_until is not None:
            if dt_util.now() < _rp_until:
                self._last_seen_any_fan_on = any_fan_on_now
                return
            self._recheck_pause_until = None
        if cooldown_s > 0:
            if (
                self._last_seen_any_fan_on
                and not any_fan_on_now
                and self._fan_manual_off_until is None
            ):
                self._fan_manual_off_until = (
                    dt_util.now() + timedelta(seconds=cooldown_s)
                )
                # A-M1 fix-up: clear any live vacancy-hold anchor when the
                # cooldown OPENS. Without this, a fan-on+vacant+grace-stamped
                # room whose fan is then killed externally (cooldown opens)
                # keeps the stale start; a subsequent external-ON reversal
                # would inherit that stamp and skip the fresh grace window.
                self._fan_vacancy_start = None
                # FAN-MANUAL-1 discharge (b): a fresh external OFF is a
                # newer human instruction than any live ON hold. Clear
                # the hold; the OFF cooldown opened above now governs.
                self._fan_manual_on_until = None
                _LOGGER.info(
                    "Room %s: fan turned off externally — "
                    "room-tier cooldown until %s (FIX C)",
                    self.config.get("room_name", "Unknown"),
                    self._fan_manual_off_until.isoformat(),
                )
            elif (
                self._fan_manual_off_until is not None
                and any_fan_on_now
            ):
                # Manual-on reversal — operator changed their mind.
                # A-M1 fix-up (symmetry): also clear any residual
                # vacancy-hold anchor so the reversal starts a FRESH
                # grace window on the next vacant tick instead of an
                # immediate off from a pre-cooldown stamp.
                _LOGGER.info(
                    "Room %s: fan back on during cooldown — "
                    "room-tier cooldown cleared (FIX C)",
                    self.config.get("room_name", "Unknown"),
                )
                self._fan_manual_off_until = None
                self._fan_vacancy_start = None
                # FAN-MANUAL-1: the reversal IS a fresh manual-ON. Open
                # the ON hold so the symmetric protection applies (the
                # operator changed their mind; honor the newest intent).
                hold_s = self._resolve_fan_manual_on_hold_s()
                if hold_s > 0:
                    self._fan_manual_on_until = (
                        dt_util.now() + timedelta(seconds=hold_s)
                    )
                    _LOGGER.info(
                        "Room %s: fan back on during cooldown — "
                        "manual-ON hold until %s (FAN-MANUAL-1)",
                        self.config.get("room_name", "Unknown"),
                        self._fan_manual_on_until.isoformat(),
                    )
            elif (
                self._fan_manual_off_until is not None
                and dt_util.now() >= self._fan_manual_off_until
            ):
                # Window expired — clear.
                self._fan_manual_off_until = None

            # If cooldown live, skip activation. We must NOT block
            # turn-OFF paths (an in-cooldown room whose temp drops
            # below threshold should still get an off-call emitted;
            # any_fan_on_now is False in that case, so the off path
            # inside the temp branch is a no-op anyway).
            if self._fan_manual_off_until is not None:
                # Baseline update happens at end via last_seen tracking.
                self._last_seen_any_fan_on = any_fan_on_now
                return

        # FAN-MANUAL-1: symmetric manual-ON detection + hold enforcement.
        # Mirrors the OFF-cooldown mechanism above using the exact
        # `_last_seen_any_fan_on` baseline plus a `_fan_on_issued_this_tick`
        # marker (set by URA-owned turn_on paths — sleep-onset, temp-branch
        # ON below, humidity fans are managed separately and out of scope).
        # Discharge: (a) expiry, (b) external OFF cleared the hold in the
        # OFF-cooldown-open branch above, (c) allowlisted URA OFF via
        # trigger_path (HVAC/recheck sites), (d) safety events, (e)
        # `fan_control_enabled` toggle-off (upstream — see hvac_fans
        # `turn_off_all_managed`). Kill switch: hold_s == 0 disables.
        hold_s = self._resolve_fan_manual_on_hold_s()
        # Boot-edge policy (Review A-HIGH-1 fix-up, 2026-08-10):
        # No tick-1 swallow. If tick-1 observes fan ON without our own
        # dispatch marker, OPEN the hold — including boot-lit / reload
        # cases. URA-issued ON is exempted via `_fan_on_issued_this_tick`
        # (set before this block by sleep-onset; between-tick ON dispatches
        # from the reconciler set both the tick marker AND
        # `_last_seen_any_fan_on` via ``mark_fan_on_issued``).
        if hold_s > 0:
            if (
                not self._last_seen_any_fan_on
                and any_fan_on_now
                and not self._fan_on_issued_this_tick
                and self._fan_manual_on_until is None
            ):
                self._fan_manual_on_until = (
                    dt_util.now() + timedelta(seconds=hold_s)
                )
                # Symmetric to OFF-open: clear vacancy anchor so the
                # fresh manual intent starts a clean grace window on
                # any subsequent vacant tick.
                self._fan_vacancy_start = None
                _LOGGER.info(
                    "Room %s: fan turned on externally — "
                    "manual-ON hold until %s (FAN-MANUAL-1)",
                    self.config.get("room_name", "Unknown"),
                    self._fan_manual_on_until.isoformat(),
                )
            elif (
                self._fan_manual_on_until is not None
                and dt_util.now() >= self._fan_manual_on_until
            ):
                _LOGGER.info(
                    "Room %s: manual-ON hold expired (FAN-MANUAL-1)",
                    self.config.get("room_name", "Unknown"),
                )
                self._fan_manual_on_until = None
        # Legacy: retained no-op; the seed guard is no longer consulted
        # (see revised boot-edge policy above). Kept for back-compat
        # with any external readers.
        self._fan_on_detector_seeded = True

        # v3.18.1: Fan sleep policy — reduce speed or turn off during sleep
        sleep_speed_cap = None
        if self.is_sleep_mode_active():
            policy = self.config.get(CONF_FAN_SLEEP_POLICY, DEFAULT_FAN_SLEEP_POLICY)
            if policy == FAN_SLEEP_OFF:
                # FAN-MANUAL-1 ruling 1 (freshest wins): a live manual-ON
                # hold survives FAN_SLEEP_OFF. Symmetric to the manual-off
                # cooldown blocking sleep-onset activation at
                # `_maybe_sleep_onset_activate` — a fresh manual instruction
                # outranks standing sleep policy for the duration of the
                # hold window (bounded by DEFAULT_FAN_MANUAL_ON_HOLD_S).
                if self.is_fan_in_manual_on_hold():
                    _LOGGER.info(
                        "Room %s: FAN_SLEEP_OFF skipped — "
                        "manual-ON hold active (FAN-MANUAL-1)",
                        self.config.get("room_name", "Unknown"),
                    )
                    self._last_seen_any_fan_on = any_fan_on_now
                    return
                # FAN-LAYER-2 D2 W2 wrap: per-room lock around consult + emit
                # (INV-FLA-T critical section). Oracle DEFER/VETO preserves
                # baseline (mirrors the pre-existing is_fan_in_manual_on_hold
                # short-circuit above). Fallback: oracle absent OR wrap raised
                # → direct emit (byte-identical to pre-wrap behavior).
                from .const import FAN_TRIGGER_SLEEP_OFF  # noqa: PLC0415
                oracle = _get_fan_oracle(getattr(self, "hass", None))
                emitted = False
                if oracle is not None:
                    key = self._fan_ledger_key()
                    snap = self._build_fan_snapshot_room(fans, any_fan_on_now)
                    try:
                        async with oracle.actuate(
                            key, FAN_TRIGGER_SLEEP_OFF, snap, "off",
                        ) as verdict:
                            if verdict.is_allow:
                                await self._safe_service_call(
                                    "homeassistant", SERVICE_TURN_OFF,
                                    {"entity_id": fans}, blocking=False,
                                )
                                emitted = True
                    except Exception:  # noqa: BLE001
                        _LOGGER.warning(
                            "W2 oracle wrap failed for %s — direct emit fallback",
                            self.config.get("room_name", "Unknown"),
                            exc_info=True,
                        )
                        await self._safe_service_call(
                            "homeassistant", SERVICE_TURN_OFF,
                            {"entity_id": fans}, blocking=False,
                        )
                        emitted = True
                else:
                    await self._safe_service_call(
                        "homeassistant", SERVICE_TURN_OFF, {"entity_id": fans},
                        blocking=False,
                    )
                    emitted = True
                if not emitted:
                    # DEFER/VETO: preserve baseline (fan is still on).
                    self._last_seen_any_fan_on = any_fan_on_now
                    return
                # FIX C: we owned this off. Baseline reflects our intent
                # (state read may not have propagated on blocking=False).
                self._last_seen_any_fan_on = False
                return
            elif policy == FAN_SLEEP_REDUCE:
                sleep_speed_cap = 33  # Cap at low speed during sleep

        # v3.18.0: Fan vacancy hold — don't turn off fans immediately on occupancy timeout
        # BUG 1 fix (2026-08-01 Study A, Phase 1 D0): the vacancy-hold
        # override (`occupied = True` during grace) applies ONLY when a
        # fan is already running (`any_fan_on_now`, computed above at
        # the FIX C cooldown site). The documented intent was "don't
        # turn OFF running fans immediately on timeout"; without the
        # any_fan_on_now gate, the override also ARMS turn-ONs
        # post-restart in hot vacant rooms — on boot the RAM
        # `_fan_vacancy_start` is None, the first vacant tick re-stamps
        # it, and for the next `fan_vacancy_hold` seconds this branch
        # flipped `occupied=True` so the downstream temperature branch
        # emitted a spurious fan.turn_on in an unoccupied room.
        fan_vacancy_hold = self.config.get(CONF_FAN_VACANCY_HOLD, DEFAULT_FAN_VACANCY_HOLD)
        if not occupied:
            if any_fan_on_now:
                if self._fan_vacancy_start is None:
                    self._fan_vacancy_start = dt_util.now()
                vacancy_elapsed = (dt_util.now() - self._fan_vacancy_start).total_seconds()
                if vacancy_elapsed < fan_vacancy_hold:
                    occupied = True  # Override: hold RUNNING fans during grace period
            else:
                # No fan to hold — clear any stale stamp so a later
                # externally-lit fan doesn't inherit a phantom grace window.
                self._fan_vacancy_start = None
        else:
            self._fan_vacancy_start = None  # Reset on re-occupation

        threshold = self.config.get(CONF_FAN_TEMP_THRESHOLD, 80)
        hysteresis = 2.0  # degrees dead band to prevent rapid cycling
        # Check if fans are currently on
        any_fan_on = any(
            (s := self.hass.states.get(f)) is not None and s.state == STATE_ON
            for f in fans
        )
        # Use lower threshold for turn-off to prevent cycling
        effective_threshold = (threshold - hysteresis) if any_fan_on else threshold
        # Sleep-state occupied fan trust — companion to hvac_fans
        # _evaluate_temp_fan sleep-occupied short-circuit. FAN_SLEEP_OFF
        # (explicit user opt-out) already returned at line 1517 above.
        # FAN_SLEEP_REDUCE speed cap still applies via sleep_speed_cap.
        # Suppresses the temperature off-path while sleeping with occupant
        # present IN A BEDROOM — gate prevents spurious mid-night presence
        # in common areas (kitchen, living room, hallways) from holding
        # fans on. Rooms without an explicit room_type default to
        # ROOM_TYPE_GENERIC and safely fall through to existing behavior.
        #
        # D-AUT (2026-06-11 fan-trust state extension): this site uses the
        # per-room is_sleep_mode_active() TIME-WINDOW
        # (sleep_start_hour..sleep_end_hour), NOT the house_state machine.
        # Deliberately distinct from hvac_fans FAN_TRUST_STATES — mixing
        # the two semantics (per-room schedule vs. house aggregate) would
        # over-extend non-bedroom common-area rooms whose schedule
        # disagrees with the house state. The time-window already covers
        # the realistic bed-time hours; the hvac_fans + hvac sibling
        # cycle picks up home_night/waking for the bedroom-fan path.
        room_type = self.config.get(CONF_ROOM_TYPE, ROOM_TYPE_GENERIC)
        sleep_occupied_hold = (
            self.is_sleep_mode_active()
            and occupied
            and room_type == ROOM_TYPE_BEDROOM
        )
        if (temperature < effective_threshold or not occupied) and not sleep_occupied_hold:
            # FAN-MANUAL-1 INV-FMH: while the manual-ON hold is live, do
            # NOT emit the temperature/vacancy revert against a fan the
            # operator just turned on. This is the primary bug site
            # (Living Room complaint). The hold is bounded by
            # `_resolve_fan_manual_on_hold_s`; on expiry the next tick
            # will emit the revert normally.
            if self.is_fan_in_manual_on_hold():
                _LOGGER.debug(
                    "Room %s: fan OFF (below-threshold/vacant) suppressed "
                    "— manual-ON hold active (FAN-MANUAL-1)",
                    self.config.get("room_name", "Unknown"),
                )
                # Preserve baseline so the fan-still-on state does not
                # look like an external ON on the next tick.
                self._last_seen_any_fan_on = any_fan_on_now
                return
            # Turn off fans/switches if below threshold or room vacant
            # v3.2.9: Use homeassistant domain for multi-domain support
            # FAN-LAYER-2 D2 W1 wrap: per-room lock around consult + emit
            # (INV-FLA-T critical section). DEFER/VETO preserves baseline
            # (matches the manual-ON hold short-circuit above). Fallback:
            # oracle absent OR wrap raised → direct emit (byte-identical).
            from .const import FAN_TRIGGER_TEMP_ROOM  # noqa: PLC0415
            oracle = _get_fan_oracle(getattr(self, "hass", None))
            emitted = False
            if oracle is not None:
                key = self._fan_ledger_key()
                snap = self._build_fan_snapshot_room(fans, any_fan_on_now)
                try:
                    async with oracle.actuate(
                        key, FAN_TRIGGER_TEMP_ROOM, snap, "off",
                    ) as verdict:
                        if verdict.is_allow:
                            await self._safe_service_call(
                                "homeassistant", SERVICE_TURN_OFF,
                                {"entity_id": fans}, blocking=False,
                            )
                            emitted = True
                except Exception:  # noqa: BLE001
                    _LOGGER.warning(
                        "W1 oracle wrap failed for %s — direct emit fallback",
                        self.config.get("room_name", "Unknown"),
                        exc_info=True,
                    )
                    await self._safe_service_call(
                        "homeassistant", SERVICE_TURN_OFF,
                        {"entity_id": fans}, blocking=False,
                    )
                    emitted = True
            else:
                await self._safe_service_call(
                    "homeassistant",
                    SERVICE_TURN_OFF,
                    {"entity_id": fans},
                    blocking=False,
                )
                emitted = True
            if not emitted:
                # DEFER/VETO from oracle — preserve baseline (fan still on).
                self._last_seen_any_fan_on = any_fan_on_now
                return
            # Activity log: fan off (only if fans were actually on)
            if any_fan_on:
                activity_logger = self.hass.data.get(DOMAIN, {}).get("activity_logger")
                if activity_logger:
                    room_name = self.config.get("room_name", "Unknown")
                    reason = "below threshold" if temperature < effective_threshold else "vacant"
                    self.hass.async_create_task(activity_logger.log(
                        coordinator="room",
                        action="fan_off",
                        description=f"Fans off ({reason}, {temperature:.0f}°F)",
                        room=room_name,
                        entity_id=fans[0] if fans else None,
                    ))
            # FIX C: we owned this off — update baseline before returning
            # so next tick doesn't mis-detect our own off as external.
            self._last_seen_any_fan_on = False
            return

        # Determine fan speed based on temperature
        low_temp = self.config.get(CONF_FAN_SPEED_LOW_TEMP, 69)
        med_temp = self.config.get(CONF_FAN_SPEED_MED_TEMP, 72)
        high_temp = self.config.get(CONF_FAN_SPEED_HIGH_TEMP, 75)

        if temperature >= high_temp:
            speed_pct = 100
        elif temperature >= med_temp:
            speed_pct = 66
        elif temperature >= low_temp:
            speed_pct = 33
        else:
            speed_pct = 0

        # v3.18.1: Apply sleep speed cap if active
        if sleep_speed_cap is not None:
            speed_pct = min(speed_pct, sleep_speed_cap)

        if speed_pct > 0:
            # Comfort-fan house-AWAY veto (mmwave-corroboration Tier-3, D3).
            # Routes through the shared fan_veto.should_veto_comfort_fan
            # predicate — Bug-Class-#53 mitigation: every comfort-fan
            # turn_on site MUST consult the same helper. Explicitly NOT
            # applied to turn-off (line ~1742 above), humidity path
            # (handle_humidity_based_fan_control), sleep-off short-circuit
            # (line ~1683), or safety paths.
            if should_veto_comfort_fan(
                self.hass,
                self.config.get(CONF_ROOM_NAME, ""),
                self.config,
            ):
                # Baseline update mirrors the "no action" branch below.
                self._last_seen_any_fan_on = any_fan_on_now
                return
            # FAN-MANUAL-1 (A-MED-4 fix-up 2026-08-10): single source of
            # truth — route through the shared `mark_fan_on_issued`
            # helper so temp-branch, sleep-onset, and reconciler all
            # emit the same "URA-owned ON" contract (tick marker AND
            # baseline bridge).
            # FAN-LAYER-2 D2 W3-temp wrap: per-room lock around consult +
            # emit. VETO/DEFER (e.g. an active manual-OFF cooldown) leaves
            # the fans off; baseline follows observed state.
            from .const import FAN_TRIGGER_TEMP_ROOM_ON  # noqa: PLC0415
            oracle = _get_fan_oracle(getattr(self, "hass", None))

            async def _emit_temp_on() -> None:
                self.mark_fan_on_issued()
                # v3.2.9: Try to set speed (works for fan domain)
                # If it fails (e.g., switch domain), just turn on
                for fan_entity in fans:
                    if fan_entity.startswith("fan."):
                        # Real fan - set speed
                        await self._safe_service_call(
                            "fan",
                            SERVICE_TURN_ON,
                            {"entity_id": fan_entity, "percentage": speed_pct},
                            blocking=False,
                        )
                    else:
                        # Switch - just turn on (no speed control)
                        await self._safe_service_call(
                            "homeassistant",
                            SERVICE_TURN_ON,
                            {"entity_id": fan_entity},
                            blocking=False,
                        )
                _LOGGER.debug("Set fan speed to %d%% for temp %.1f°F", speed_pct, temperature)

            emitted_on = False
            try:
                if oracle is not None:
                    key = self._fan_ledger_key()
                    snap = self._build_fan_snapshot_room(fans, any_fan_on)
                    try:
                        async with oracle.actuate(
                            key, FAN_TRIGGER_TEMP_ROOM_ON, snap, "on",
                        ) as verdict:
                            if verdict.is_allow:
                                await _emit_temp_on()
                                emitted_on = True
                    except Exception:  # noqa: BLE001
                        _LOGGER.warning(
                            "W3-temp oracle wrap failed for %s — direct emit fallback",
                            self.config.get("room_name", "Unknown"),
                            exc_info=True,
                        )
                        await _emit_temp_on()
                        emitted_on = True
                else:
                    await _emit_temp_on()
                    emitted_on = True
                # Activity log: fan on (only if fans were not already on)
                if not any_fan_on:
                    activity_logger = self.hass.data.get(DOMAIN, {}).get("activity_logger")
                    if activity_logger:
                        room_name = self.config.get("room_name", "Unknown")
                        self.hass.async_create_task(activity_logger.log(
                            coordinator="room",
                            action="fan_on",
                            description=f"Fans on at {speed_pct}% ({temperature:.0f}°F)",
                            room=room_name,
                            entity_id=fans[0] if fans else None,
                        ))
            except Exception as e:
                _LOGGER.error("Error controlling fans: %s", e)
            # FIX C: baseline reflects our intent when we actually emitted.
            # If the W3-temp oracle wrap DEFERred/VETOed (e.g. active manual-
            # OFF cooldown), we did NOT turn fans on — preserve the observed
            # baseline so the next tick doesn't misread the state.
            if emitted_on:
                self._last_seen_any_fan_on = True
            else:
                self._last_seen_any_fan_on = any_fan_on_now
        else:
            # No action this tick — baseline follows observed state.
            self._last_seen_any_fan_on = any_fan_on_now

    def _register_humidity_fan_manual_off_listeners(self, fans: list[str]) -> None:
        """Register state_change listeners on each humidity-fan entity.

        Bathroom-exhaust D2 Rev 2 finding #5. Mirrors FAN-MANUAL-1 oracle
        (``hvac_fans.py:343, 686``): on an observed ``on → off`` state
        transition whose context was NOT minted by URA, arm the manual-
        OFF respect window. ``on → unavailable`` is explicitly excluded
        (it's a relay drop; the re-assert path handles it).
        """
        try:
            from homeassistant.helpers.event import async_track_state_change_event  # noqa: PLC0415
        except Exception:  # noqa: BLE001
            return
        for ent_id in fans:
            try:
                unsub = async_track_state_change_event(
                    self.hass, [ent_id], self._on_humidity_fan_state_change,
                )
                self._humidity_fan_unsub_listeners.append(unsub)
            except Exception as exc:  # noqa: BLE001
                _LOGGER.debug(
                    "humidity_fan_listener_register_failed: %s (%s)", ent_id, exc,
                )

    def _unregister_humidity_fan_listeners(self) -> None:
        """Teardown hook — called from config-entry unload paths."""
        for unsub in self._humidity_fan_unsub_listeners:
            try:
                unsub()
            except Exception:  # noqa: BLE001
                pass
        self._humidity_fan_unsub_listeners = []

    @callback
    def _on_humidity_fan_state_change(self, event) -> None:
        """Fire on humidity-fan state transitions.

        FIX (Review A/B HIGH): decorated ``@callback`` so HA classifies this
        as ``HassJobType.Callback`` and runs it on the event loop. Without
        the decorator, HA ran it in an executor thread which raced the
        handler's own writes to ``_humidity_fan_triggered_time`` etc. The
        window data this writes is **in-memory only** — a restart drops
        both the manual-OFF window and the dwell anchor. That's acceptable
        (worst case = fan may re-trigger shortly after a restart; the
        safety cap still bounds total runtime).

        D2 Rev 2 finding #5: an observed ``on → off`` transition whose
        context was not URA-minted is treated as a human / external OFF
        — arm the manual-OFF respect window and clear anchors. Any
        other transition (including ``on → unavailable``, ``off → on``,
        or a URA-marked ``on → off``) is ignored.
        """
        try:
            new_state = event.data.get("new_state") if hasattr(event, "data") else None
            old_state = event.data.get("old_state") if hasattr(event, "data") else None
            if new_state is None or old_state is None:
                return
            if getattr(old_state, "state", None) != STATE_ON:
                return
            if getattr(new_state, "state", None) != STATE_OFF:
                # on → unavailable is a relay drop; re-assert path handles it.
                return
            ctx = getattr(event, "context", None) or getattr(new_state, "context", None)
            if _humidity_fan_ctx_is_ura(ctx):
                return  # our own write — ignore
            if self._humidity_fan_triggered_time is None and self._humidity_dwell_fan_on_at is None:
                # Fan already off from URA's point of view; nothing to arm.
                return
            now = dt_util.now()
            self._humidity_fan_manual_off_until = (
                now + timedelta(seconds=HUMIDITY_FAN_MANUAL_OFF_RESPECT_S)
            )
            _LOGGER.info(
                "humidity_fan_manual_off_detected: %s external OFF — respecting %d s",
                getattr(new_state, "entity_id", "?"),
                HUMIDITY_FAN_MANUAL_OFF_RESPECT_S,
            )
            self._humidity_fan_triggered_time = None
            self._humidity_on_since = None
            self._humidity_fan_last_asserted_at = None
            self._humidity_dwell_fan_on_at = None
            self._humidity_presence_runtime_until = None
            self._humidity_dwell_vacant_at = None
            self._humidity_spike_was_trigger = False
        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug("humidity_fan_state_change_handler errored: %s", exc)

    def _fan_is_actually_on(self, fans: list[str]) -> bool:
        """Return True if any entity in fans reports state 'on'.

        Uses hass.states.get — synchronous in-memory lookup, safe from any context.
        Called at the top of handle_humidity_based_fan_control to detect a fan that
        was already running when the coordinator woke (post-reload or post-restart).
        """
        for entity_id in fans:
            try:
                state = self.hass.states.get(entity_id)
                if state is not None and state.state == STATE_ON:
                    return True
            except Exception:  # noqa: BLE001
                pass
        return False

    async def handle_humidity_based_fan_control(
        self,
        humidity: float | None,
        room_occupied: bool | None = None,
        automation_enabled: bool = True,
    ) -> None:
        """Control humidity fans/switches based on humidity level.

        Bathroom-exhaust intelligence cycle (D1-D4): humidity/exhaust fans are
        ALWAYS room-owned — independent of CONF_HVAC_COORDINATION_ENABLED and
        CONF_FAN_CONTROL_ENABLED. The HVAC-coord humidity path in hvac_fans.py
        has been removed. The room-tier path is now the SOLE controller (I1),
        gated only by toggle #3 (CONF_HUMIDITY_FAN_CONTROL_ENABLED) + per-knob
        enables. The orphan-fan state (toggle #1 ON + toggle #2 OFF leaving a
        humidity fan unmanaged) is eliminated by this consolidation.

        Pre-existing semantics preserved:
          v3.2.8.2 — supports both fan.* and switch.* domains.
          v4.6.2.1 — max-runtime cap, hysteresis, post-cap suppression.
          v4.6.2.3 — reload-mid-cycle anchor seeding (now also the upgrade
            migration mechanism for fans physically ON in previously-HVAC-
            managed rooms — see I1 acceptance test).

        New (this cycle):
          D2 — EMA-baseline spike detection (current >= baseline + Δ), warm-up
            fallback to the absolute threshold, baseline-relative OFF.
          D3 — presence/usage-proportional post-vacancy runtime: keeps the
            exhaust running for min(BASE + PER_MIN*occupancy_min, CAP) seconds
            after vacancy, modeled on guest_toilet_automation2.
          D4 — wet-room (CONF_WET_ROOM) gates D2/D3 default-on and exempts
            wet-room exhausts from FAN_SLEEP_OFF.
        """
        # ROOM-CONFIG-SAVE-FULL-RELOAD-STALL-1 A-H1 fix-up (2026-09-19):
        # this handler runs at ``coordinator.py:5034`` OUTSIDE all three
        # automation-enabled branches. On the manual-mode else-path
        # (:4995) the only refresh is the COVER-GATED :5013 (guarded by
        # ``_is_cover_automation_enabled()``). So when both
        # ``_is_automation_enabled()`` AND ``_is_cover_automation_enabled()``
        # are False, ``self.config`` is never refreshed for this tick,
        # yet the safety-cap / spike / presence-runtime paths below all
        # read ``self.config``. Refresh at the top of the handler,
        # mirroring ``handle_occupancy_change`` (automation.py:922).
        # This makes the ~12 humidity-fan CONF keys admitted to
        # ``_ROOM_SUPPRESS_KEYS`` by the D1 allowlist expansion safe on
        # every reachable tick, not just the master-on path.
        self._refresh_config()
        humidity_fans = self.config.get(CONF_HUMIDITY_FANS, [])
        # D2 (bathroom-exhaust occupancy-and-resend, 2026-10-14): lazily
        # register the manual-OFF state-change listeners on first tick, and
        # re-register when the fan list changes (CONF_HUMIDITY_FANS can be
        # applied without a room reload). Teardown is registered once on the
        # room entry's async_on_unload: HA does NOT drop state listeners on
        # entry unload by itself.
        _fans_key = tuple(sorted(humidity_fans or []))
        if _fans_key != getattr(self, "_humidity_fan_listened", ()):
            self._unregister_humidity_fan_listeners()
            if _fans_key:
                self._register_humidity_fan_manual_off_listeners(list(_fans_key))
            self._humidity_fan_listened = _fans_key
            if not getattr(self, "_humidity_fan_unload_hooked", False):
                try:
                    self.coordinator.entry.async_on_unload(
                        self._unregister_humidity_fan_listeners
                    )
                    self._humidity_fan_unload_hooked = True
                except Exception:  # noqa: BLE001 — test doubles without an entry
                    pass
        # D3 (bathroom-exhaust occupancy-and-resend): dwell + cap paths
        # must run even when humidity is None (no-humidity-sensor rooms
        # like Master Bath Toilet). Humidity-driven comparisons below
        # are guarded individually (Rev 2 finding #7).
        if not humidity_fans:
            return

        toggle3_on = bool(self.config.get(
            CONF_HUMIDITY_FAN_CONTROL_ENABLED, DEFAULT_HUMIDITY_FAN_CONTROL_ENABLED,
        ))

        # FIX B (second fix-up — D-HIGH-2): reload-seed MUST run ABOVE the
        # cap-only early-return. Previously the seed lived below it
        # (v4.6.2.3 site, automation.py:1831-ish), so on a restart with
        # toggle #3 OFF (or master-automation OFF) and the fan physically
        # ON, the anchor never got seeded and the safety cap could never
        # fire — the fan ran indefinitely. Seed first; cap-only branch
        # second.
        now_seed = dt_util.now()
        if (
            self._humidity_on_since is None
            and self._fan_is_actually_on(humidity_fans)
        ):
            _LOGGER.info(
                "humidity_fan_reload_seeding: fan already on at startup — seeding anchor"
            )
            self._humidity_on_since = now_seed
            self._humidity_fan_triggered_time = now_seed

        # D1 (bathroom-exhaust occupancy-and-resend cycle, 2026-10-14):
        # humidity venting is DECOUPLED from the room master-automation
        # switch. Toggle #3 (CONF_HUMIDITY_FAN_CONTROL_ENABLED) is the
        # sole venting gate; the max-runtime cap continues to fire
        # universally. The ``automation_enabled`` kw now carries the
        # skip-first-tick inverse only (humidity_venting_enabled); see
        # coordinator.py:5420.
        if not toggle3_on:
            if self._humidity_on_since is not None:
                max_runtime_cap = self.config.get(
                    CONF_HUMIDITY_FAN_MAX_RUNTIME,
                    DEFAULT_HUMIDITY_FAN_MAX_RUNTIME,
                )
                now_cap = dt_util.now()
                elapsed_cap = (now_cap - self._humidity_on_since).total_seconds()
                if elapsed_cap >= max_runtime_cap:
                    _LOGGER.info(
                        "humidity_fan_max_runtime_exceeded (cap-only safety, "
                        "toggle3=%s automation=%s): forcing off after %.0f s "
                        "(cap %.0f s)",
                        toggle3_on, automation_enabled,
                        elapsed_cap, max_runtime_cap,
                    )
                    if self._fan_is_actually_on(humidity_fans) or self._humidity_fan_triggered_time is not None:
                        await self._safe_service_call(
                            "homeassistant", SERVICE_TURN_OFF,
                            {"entity_id": humidity_fans},
                            blocking=False,
                            context=_humidity_fan_ctx(),
                        )
                    self._humidity_on_since = None
                    self._humidity_fan_triggered_time = None
                    self._humidity_cap_suppressed = True
                    self._humidity_spike_was_trigger = False
                    self._humidity_presence_runtime_until = None
                    self._humidity_fan_last_asserted_at = None
                    self._humidity_dwell_fan_on_at = None
                    self._humidity_fan_manual_off_until = None
                    self._humidity_dwell_vacant_at = None
                    self._humidity_cap_awaits_vacancy = True
                    self._humidity_reset_baseline()
            return

        wet_room = bool(self.config.get(CONF_WET_ROOM, False))

        # D1 (bathroom-exhaust occupancy-and-resend, 2026-10-14): the
        # ``automation_enabled`` kw now carries only the skip-first gate.
        # Sleep-off / venting / dwell paths all require skip_first=False.
        skip_first = not bool(automation_enabled)

        now = dt_util.now()

        # v3.18.1: Fan sleep policy — turn off humidity fans during sleep if
        # policy=off, EXCEPT wet-room exhausts (D4 sleep-exemption: a 3am
        # bathroom exhaust must not be blocked by sleep policy; max-runtime
        # cap still bounds total runtime). D2 Rev 2 finding #6 — transition-
        # gate the OFF emission so repeated sleep ticks don't spam ``turn_off``
        # on an already-off fan.
        if (
            not skip_first
            and self.is_sleep_mode_active()
            and not wet_room
        ):
            policy = self.config.get(CONF_FAN_SLEEP_POLICY, DEFAULT_FAN_SLEEP_POLICY)
            if policy == FAN_SLEEP_OFF:
                # Fix-up (Review B MED): sleep-off must only turn off a fan
                # URA itself turned on. If the room-master automation switch
                # is OFF, D1 still lets this branch run — if we fought the
                # fan via ``_fan_is_actually_on`` we'd turn off a fan a
                # person deliberately switched on by hand. Anchor-only is
                # the narrower choice (URA-owned fans only).
                fan_believed_on_sleep = (
                    self._humidity_fan_triggered_time is not None
                    or self._humidity_dwell_fan_on_at is not None
                )
                if fan_believed_on_sleep:
                    await self._safe_service_call(
                        "homeassistant", SERVICE_TURN_OFF,
                        {"entity_id": humidity_fans},
                        blocking=False,
                        context=_humidity_fan_ctx(),
                    )
                    _LOGGER.info(
                        "humidity_fan_sleep_off: forcing off (policy=%s wet=%s)",
                        policy, wet_room,
                    )
                self._humidity_fan_triggered_time = None
                self._humidity_on_since = None
                self._humidity_dwell_fan_on_at = None
                self._humidity_fan_last_asserted_at = None
                # D3: clear presence-runtime extension on forced sleep-off.
                self._humidity_presence_runtime_until = None
                # Max-runtime safety path never respects the manual-OFF
                # window; sleep-off aligns with the safety-cap posture and
                # clears it (operator decision §C).
                self._humidity_fan_manual_off_until = None
                self._humidity_dwell_vacant_at = None
                # v4.6.4 P3a: do NOT clear `_humidity_cap_suppressed` here.
                return

        threshold = self.config.get(CONF_HUMIDITY_FAN_THRESHOLD, DEFAULT_HUMIDITY_THRESHOLD)
        timeout = self.config.get(CONF_HUMIDITY_FAN_TIMEOUT, DEFAULT_HUMIDITY_FAN_TIMEOUT)
        max_runtime = self.config.get(CONF_HUMIDITY_FAN_MAX_RUNTIME, DEFAULT_HUMIDITY_FAN_MAX_RUNTIME)
        off_threshold = threshold - DEFAULT_HUMIDITY_FAN_HYSTERESIS

        # D2 — EMA spike detection state update (before the cap check so a
        # spike-armed fan still sees a fresh sample on the tick the cap fires).
        spike_enabled = bool(self.config.get(CONF_HUMIDITY_FAN_SPIKE_ENABLED, False))
        spike_delta = float(
            self.config.get(
                CONF_HUMIDITY_FAN_SPIKE_DELTA_PCT,
                DEFAULT_HUMIDITY_FAN_SPIKE_DELTA_PCT,
            )
        )
        spike_alpha_s = float(
            self.config.get(
                CONF_HUMIDITY_FAN_SPIKE_EMA_ALPHA_S,
                DEFAULT_HUMIDITY_FAN_SPIKE_EMA_ALPHA_S,
            )
        )
        spike_mode = self.config.get(
            CONF_HUMIDITY_FAN_SPIKE_BASELINE_MODE,
            DEFAULT_HUMIDITY_FAN_SPIKE_BASELINE_MODE,
        )
        spike_fired = False
        # Rev 2 finding #7 — spike baseline / fire-check both reference
        # `humidity`; skip the whole block when humidity is None.
        if humidity is not None and spike_enabled and spike_alpha_s > 0:
            try:
                self._humidity_update_baseline(humidity, now, spike_alpha_s, spike_mode)
                spike_fired = self._humidity_spike_should_fire(
                    humidity, now, spike_alpha_s, spike_delta, spike_mode,
                )
            except Exception as exc:  # noqa: BLE001 — never let analytics break actuation
                _LOGGER.debug("humidity_fan_spike: baseline/spike eval errored: %s", exc)
                spike_fired = False

        # v4.6.2.3 reload-mid-cycle anchor seeding moved ABOVE the cap-only
        # branch (FIX B, second fix-up) so the cap is reachable when toggle
        # #3 or master-automation is OFF. Do NOT re-seed here.

        # v4.6.2.1: Max-runtime cap — check before normal logic. Rev 2
        # finding #6 — transition-gate the OFF emission; also clear the
        # new D2/D3 state anchors on cap-fire.
        if (
            self._humidity_on_since is not None
            and (now - self._humidity_on_since).total_seconds() >= max_runtime
        ):
            _LOGGER.info(
                "humidity_fan_max_runtime_exceeded: forcing off after %.0f s (cap %.0f s)",
                (now - self._humidity_on_since).total_seconds(),
                max_runtime,
            )
            if self._fan_is_actually_on(humidity_fans) or self._humidity_fan_triggered_time is not None:
                await self._safe_service_call(
                    "homeassistant", SERVICE_TURN_OFF, {"entity_id": humidity_fans},
                    blocking=False,
                    context=_humidity_fan_ctx(),
                )
            # v4.6.4 P3c: clear anchors on cap-fire.
            self._humidity_on_since = None
            self._humidity_fan_triggered_time = None
            self._humidity_cap_suppressed = True
            self._humidity_spike_was_trigger = False
            self._humidity_presence_runtime_until = None
            self._humidity_fan_last_asserted_at = None
            self._humidity_dwell_fan_on_at = None
            # Max-runtime cap is a universal backstop (safety > comfort);
            # clear the manual-OFF respect window alongside anchors.
            self._humidity_fan_manual_off_until = None
            self._humidity_dwell_vacant_at = None
            self._humidity_cap_awaits_vacancy = True
            # D2 — clear EMA state on fan-off so the next ON event seeds a
            # fresh baseline (no stale shower humidity bleeding into the
            # post-cap quiet period).
            self._humidity_reset_baseline()
            return

        # Skip-first-tick: everything below is venting (requires
        # ``_skip_first_this_tick=False``). D1 (bathroom-exhaust).
        if skip_first:
            return

        # v4.6.2.1: Clear suppression once humidity drops below OFF threshold.
        # Rev 2 finding #7 — when humidity is None (no sensor), clear the
        # suppression latch so the dwell path isn't blocked forever by a
        # stale latch from the prior wet-room cap fire.
        # Fix-up (Review A MED): clear the cap-awaits-vacancy latch as soon
        # as ANY configured raw occupancy / motion sensor reports OFF — only
        # then does the suppression block below release in a no-humidity
        # room. Short, cheap scan; safe when sensors list is empty.
        if self._humidity_cap_awaits_vacancy:
            _raw_ids = (
                list(self.config.get(CONF_OCCUPANCY_SENSORS, []) or [])
                + list(self.config.get(CONF_MOTION_SENSORS, []) or [])
            )
            for _rid in _raw_ids:
                try:
                    _rs = self.hass.states.get(_rid)
                except Exception:  # noqa: BLE001
                    _rs = None
                if _rs is not None and getattr(_rs, "state", None) == STATE_OFF:
                    self._humidity_cap_awaits_vacancy = False
                    break

        if self._humidity_cap_suppressed:
            if humidity is None:
                # Fix-up (Review A MED): a no-humidity room has nothing to
                # compare against off_threshold. Clearing on the very next
                # tick lets a stuck-ON occupancy sensor re-fire dwell
                # immediately after a cap-fire. Hold suppression until the
                # room has been raw-sensor VACANT at least once — the
                # dwell-loop below clears ``_humidity_cap_awaits_vacancy``
                # when it observes any configured raw sensor in STATE_OFF.
                if not self._humidity_cap_awaits_vacancy:
                    self._humidity_cap_suppressed = False
                else:
                    return
            elif humidity <= off_threshold:
                self._humidity_cap_suppressed = False
            else:
                # Still suppressed — do not re-trigger (spike does NOT bypass
                # suppression — operator-settled, Q-review.)
                return

        # v4.6.2.1: Hysteresis — fan_is_on derived from anchor.
        fan_is_on = self._humidity_fan_triggered_time is not None

        # D3 — presence/usage-proportional post-vacancy runtime book-keeping.
        # Update the vacancy edge + window timer BEFORE the OFF branch so the
        # window keeps the fan ON when humidity is already below off_threshold.
        #
        # FIX 2 (bathroom-exhaust intelligence): only ARM the window when the
        # fan is actually on. Without this, a no-shower vacancy edge armed a
        # latent window that a later unrelated fan-on cycle would inherit and
        # silently extend. Update last_room_occupied tracking ALWAYS so we
        # don't miss an edge, but only ARM when fan_is_on.
        # D3 (Rev 2 finding #3): presence-runtime window must ARM
        # regardless of ``wet_room`` so the no-humidity-sensor dwell
        # path has an OFF obligation. Edge-tracking runs on every tick.
        presence_runtime_enabled = bool(
            self.config.get(CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_ENABLED, False)
        )
        if presence_runtime_enabled and room_occupied is not None:
            if fan_is_on or self._humidity_dwell_fan_on_at is not None:
                self._humidity_update_presence_runtime(now, room_occupied)
            else:
                # Keep edge-tracking current so a future fan-on cycle's
                # vacate edge fires correctly; do NOT arm the window.
                self._humidity_last_room_occupied = room_occupied

        # D3 — occupancy-dwell "number-2" trigger. Dwell times the raw
        # occupancy / motion sensor's continuous ON-run (Rev 2 finding #4),
        # NOT URA's room-occupied timer (which carries occupancy_timeout
        # and would inflate every visit past dwell).
        # Fix-up (Review A MED #6): runtime default must match the plan
        # (on iff wet_room) so existing wet rooms get dwell without a
        # re-save. config_flow/options_flow default to the same value.
        dwell_enabled = bool(
            self.config.get(CONF_HUMIDITY_FAN_OCCUPANCY_DWELL_ENABLED, wet_room)
        )
        dwell_s = int(
            self.config.get(
                CONF_HUMIDITY_FAN_OCCUPANCY_DWELL_S,
                DEFAULT_HUMIDITY_FAN_OCCUPANCY_DWELL_S,
            )
        )
        dwell_elapsed = 0.0
        raw_sensor_live = False
        if dwell_enabled:
            raw_sensors = (
                list(self.config.get(CONF_OCCUPANCY_SENSORS, []) or [])
                + list(self.config.get(CONF_MOTION_SENSORS, []) or [])
            )
            # HUMIDITY-FAN-STUCK-DWELL-LOOP-1 (2026-12-13): honour the
            # room's stuck-sensor exclusions (P22 continuous-on, D2 duty
            # cycle, chatter). Master Bathroom 12-13: P22 excluded the
            # invisoutlet PIR + radar at 04:09 but dwell kept reading the
            # raw state until 15:48. Populated earlier in the same
            # coordinator update (coordinator.py reset_tick -> promote,
            # then the humidity call). Fail-open to raw behaviour.
            _excl = getattr(self.coordinator, "_exclusion_set", None)
            for raw_id in raw_sensors:
                try:
                    if _excl is not None and _excl.is_excluded(raw_id) is True:
                        continue
                except Exception:  # noqa: BLE001
                    pass
                try:
                    rs = self.hass.states.get(raw_id)
                except Exception:  # noqa: BLE001
                    rs = None
                if rs is None:
                    continue
                if rs.state in ("unknown", "unavailable", None):
                    continue
                raw_sensor_live = True
                if rs.state == STATE_ON:
                    try:
                        elapsed = (now - rs.last_changed).total_seconds()
                    except Exception:  # noqa: BLE001
                        elapsed = 0.0
                    if elapsed > dwell_elapsed:
                        dwell_elapsed = elapsed
        dwell_satisfied = (
            dwell_enabled
            and raw_sensor_live
            and dwell_elapsed >= dwell_s
            and not self._humidity_cap_suppressed
            # HUMIDITY-FAN-STUCK-DWELL-LOOP-1 (2026-12-13): in a room WITH a
            # humidity sensor, cap suppression releases as soon as humidity
            # <= off_threshold, so a raw sensor stuck ON re-fired dwell ~30 s
            # after every cap (Master Bathroom PIR stuck ON 15.6 h -> fan
            # cycled hourly all night). Dwell after a cap now waits for one
            # raw-sensor OFF, the same latch no-humidity rooms already use.
            # Humidity triggers (absolute / spike) are unaffected.
            and not self._humidity_cap_awaits_vacancy
        )
        dwell_fire_edge = (
            dwell_satisfied
            and not fan_is_on
            and self._humidity_dwell_fan_on_at is None
        )

        # D2 — compose the ON trigger: absolute threshold OR spike OR
        # D3 dwell. Humidity-driven triggers skipped on None (finding #7).
        if humidity is not None:
            absolute_triggered = humidity >= threshold
        else:
            absolute_triggered = False
        on_trigger = absolute_triggered or spike_fired or dwell_satisfied

        if on_trigger:
            # D2 Rev 2 finding #5: respect operator manual-OFF window.
            # Safety cap bypasses it (handled above).
            if (
                self._humidity_fan_manual_off_until is not None
                and now < self._humidity_fan_manual_off_until
            ):
                return
            fan_actually_on = self._fan_is_actually_on(humidity_fans)
            is_transition = not fan_is_on
            due_for_reassert = (
                fan_is_on
                and not fan_actually_on
                and (
                    self._humidity_fan_last_asserted_at is None
                    or (now - self._humidity_fan_last_asserted_at).total_seconds()
                    >= HUMIDITY_FAN_REASSERT_INTERVAL_S
                )
            )
            if not (is_transition or due_for_reassert):
                return  # D2 Rev 2 finding #6 (ON side): no untransitioned re-emit
            if is_transition:
                self._humidity_fan_triggered_time = now
                self._humidity_on_since = now
                self._humidity_spike_was_trigger = (
                    spike_fired and not absolute_triggered and not dwell_fire_edge
                )
                if dwell_fire_edge:
                    self._humidity_dwell_fan_on_at = now
                    _LOGGER.info(
                        "humidity_fan_dwell_triggered: raw-sensor ON %.0f s >= dwell %ds",
                        dwell_elapsed, dwell_s,
                    )
                    # Rev 2 finding #3 — arm presence-runtime window
                    # regardless of wet_room so dwell has an OFF obligation.
                    if presence_runtime_enabled and room_occupied is not None:
                        self._humidity_last_room_occupied = True
                elif self._humidity_spike_was_trigger:
                    _LOGGER.info(
                        "humidity_fan_spike_triggered: baseline ≈ %s, "
                        "current %.1f%% (mode=%s)",
                        ("%.1f" % self._humidity_ema) if self._humidity_ema is not None else "n/a",
                        humidity, spike_mode,
                    )
            await self._safe_service_call(
                "homeassistant",
                SERVICE_TURN_ON,
                {"entity_id": humidity_fans},
                blocking=False,
                context=_humidity_fan_ctx(),
            )
            self._humidity_fan_last_asserted_at = now
            _LOGGER.debug(
                "humidity_fan_turn_on: transition=%s reassert=%s (humidity=%s dwell_s=%d dwell_elapsed=%.0f)",
                is_transition, due_for_reassert,
                "%.1f" % humidity if humidity is not None else "None",
                dwell_s, dwell_elapsed,
            )
            return

        # D3 — keep the fan on during the post-vacancy window even when humidity
        # has dropped below OFF threshold. Window does NOT extend through the
        # max-runtime cap (the cap-branch above clears the window).
        if (
            fan_is_on
            and self._humidity_presence_runtime_until is not None
            and now < self._humidity_presence_runtime_until
        ):
            return  # presence-runtime hold

        # Rev 2 finding #2 — dwell HOLDS the fan on while the room is
        # still occupied. Block the humidity-OFF branch so it cannot race
        # dwell at the ``timeout`` edge. Fix-up (LOW #7): unknown occupancy
        # (``room_occupied is None``) must HOLD state, not release the
        # dwell hold — compare explicitly against ``False``.
        if (
            self._humidity_dwell_fan_on_at is not None
            and room_occupied is not False
        ):
            return

        # Fix-up (Review A/B MED #4): stamp the dwell-vacant edge so the
        # dwell-OFF fallback below has a timestamp when presence-runtime is
        # disabled or the window never armed. Only stamp on True→False
        # transition while the dwell anchor is live.
        if (
            self._humidity_dwell_fan_on_at is not None
            and room_occupied is False
            and self._humidity_dwell_vacant_at is None
        ):
            self._humidity_dwell_vacant_at = now

        # OFF branch — humidity at/below off_threshold OR (spike-was-trigger and
        # baseline-relative OFF condition met). Rev 2 findings #1/#6/#7:
        # transition-gate the OFF emission; dwell-OFF branch handles the
        # humidity-None case.
        if fan_is_on and humidity is not None:
            spike_off_ok = False
            if self._humidity_spike_was_trigger and self._humidity_ema is not None:
                delta_off = max(spike_delta / 2.0, 1.0)  # Δ_off ≈ Δ/2
                spike_off_ok = humidity <= self._humidity_ema + delta_off

            ready_to_off = humidity <= off_threshold or spike_off_ok
            if ready_to_off:
                elapsed = (now - self._humidity_fan_triggered_time).total_seconds()
                if elapsed >= timeout:
                    # Fix-up (LOW #7): already inside the ``fan_is_on``
                    # branch (anchor set) — transition is implicit. The
                    # dead ``or True`` wrapper is removed.
                    await self._safe_service_call(
                            "homeassistant",
                            SERVICE_TURN_OFF,
                            {"entity_id": humidity_fans},
                            blocking=False,
                            context=_humidity_fan_ctx(),
                        )
                    _LOGGER.debug(
                        "humidity_fan_turn_off: humidity %.1f%% (spike_off=%s), ran %.0f s",
                        humidity, spike_off_ok, elapsed,
                    )
                    self._humidity_fan_triggered_time = None
                    self._humidity_on_since = None
                    self._humidity_spike_was_trigger = False
                    self._humidity_presence_runtime_until = None
                    self._humidity_fan_last_asserted_at = None
                    self._humidity_dwell_fan_on_at = None
                    self._humidity_dwell_vacant_at = None
                    # D2: clear baseline state on fan-off for re-arming.
                    self._humidity_reset_baseline()
                    return

        # D3 Rev 2 finding #1 — dwell-OFF branch for no-humidity rooms:
        # fan-on by dwell, vacant, and the OFF-window has elapsed.
        #
        # Fix-up (Review A/B MED #4): the OFF obligation must not depend on
        # ``CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_ENABLED`` nor on a
        # ``_became_occupied_time`` stamp. Use the presence-runtime window
        # when available; otherwise fall back to
        # ``DEFAULT_HUMIDITY_FAN_PRESENCE_RUNTIME_BASE_S`` seconds past the
        # vacancy edge captured in ``_humidity_dwell_vacant_at``. Unknown
        # occupancy (``room_occupied is None``) must HOLD state (LOW #7).
        dwell_off_ready = False
        if (
            humidity is None
            and self._humidity_dwell_fan_on_at is not None
            and room_occupied is False
            and (fan_is_on or self._fan_is_actually_on(humidity_fans))
        ):
            if (
                self._humidity_presence_runtime_until is not None
                and now >= self._humidity_presence_runtime_until
            ):
                dwell_off_ready = True
            elif self._humidity_presence_runtime_until is None:
                # Fallback: presence-runtime disabled OR window never armed.
                fallback_base_s = int(self.config.get(
                    CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_BASE_S,
                    DEFAULT_HUMIDITY_FAN_PRESENCE_RUNTIME_BASE_S,
                ))
                vacant_at = self._humidity_dwell_vacant_at or now
                if (now - vacant_at).total_seconds() >= fallback_base_s:
                    dwell_off_ready = True

        if dwell_off_ready:
            await self._safe_service_call(
                "homeassistant", SERVICE_TURN_OFF, {"entity_id": humidity_fans},
                blocking=False,
                context=_humidity_fan_ctx(),
            )
            _LOGGER.info("humidity_fan_dwell_off: dwell-OFF window elapsed, fan off")
            self._humidity_fan_triggered_time = None
            self._humidity_on_since = None
            self._humidity_dwell_fan_on_at = None
            self._humidity_fan_last_asserted_at = None
            self._humidity_presence_runtime_until = None
            self._humidity_dwell_vacant_at = None
            return

        if not fan_is_on:
            # FIX 2 (bathroom-exhaust intelligence): no-fan, no-trigger path.
            # If a stale presence-runtime window is hanging around from a
            # prior cycle, clear it so it cannot bleed into a future fan-on
            # cycle. Tie the window's lifetime strictly to fan-on cycles.
            if (
                self._humidity_presence_runtime_until is not None
                and self._humidity_dwell_fan_on_at is None
            ):
                self._humidity_presence_runtime_until = None

    # ------------------------------------------------------------------
    # D2/D3 helpers — humidity baseline + presence-runtime window
    # ------------------------------------------------------------------

    def _humidity_reset_baseline(self) -> None:
        """Clear EMA + window state — called on fan-off and cap-fire."""
        self._humidity_ema = None
        self._humidity_ema_samples = 0
        self._humidity_ema_warmup_seen_at = None
        self._humidity_ema_last_sample_ts = None
        self._humidity_window.clear()

    def _humidity_update_baseline(
        self,
        humidity: float,
        now: datetime,
        alpha_s: float,
        mode: str,
    ) -> None:
        """Update EMA or window-min baseline with the latest humidity sample."""
        if mode == HUMIDITY_FAN_SPIKE_MODE_WINDOW_MIN:
            self._humidity_window.append((now, humidity))
            cutoff = now - timedelta(seconds=alpha_s)
            while self._humidity_window and self._humidity_window[0][0] < cutoff:
                self._humidity_window.popleft()
            if self._humidity_ema_warmup_seen_at is None:
                self._humidity_ema_warmup_seen_at = now
            self._humidity_ema_samples += 1
            return

        # EMA mode (default).
        if self._humidity_ema is None:
            self._humidity_ema = humidity
            self._humidity_ema_warmup_seen_at = now
            self._humidity_ema_last_sample_ts = now
            self._humidity_ema_samples = 1
            return
        dt_s = max(
            (now - self._humidity_ema_last_sample_ts).total_seconds()
            if self._humidity_ema_last_sample_ts is not None
            else 0.0,
            0.0,
        )
        alpha_per_sample = 1.0 - math.exp(-dt_s / max(alpha_s, 1.0))
        alpha_per_sample = max(0.0, min(1.0, alpha_per_sample))
        self._humidity_ema = (
            alpha_per_sample * humidity
            + (1.0 - alpha_per_sample) * self._humidity_ema
        )
        self._humidity_ema_last_sample_ts = now
        self._humidity_ema_samples += 1

    def _humidity_spike_should_fire(
        self,
        humidity: float,
        now: datetime,
        alpha_s: float,
        delta_pct: float,
        mode: str,
    ) -> bool:
        """Return True iff the spike trigger should fire post-warm-up."""
        if self._humidity_ema_warmup_seen_at is None:
            return False
        warmup_required_s = max(alpha_s / 2.0, 1.0)
        elapsed = (now - self._humidity_ema_warmup_seen_at).total_seconds()
        if elapsed < warmup_required_s:
            return False
        if mode == HUMIDITY_FAN_SPIKE_MODE_WINDOW_MIN:
            if not self._humidity_window:
                return False
            baseline = min(h for _, h in self._humidity_window)
        else:
            if self._humidity_ema is None:
                return False
            baseline = self._humidity_ema
        return humidity >= baseline + delta_pct

    def _humidity_update_presence_runtime(
        self, now: datetime, room_occupied: bool,
    ) -> None:
        """Track occupied→vacant edge and arm presence-runtime window.

        Reads `_became_occupied_time` from the room coordinator (sole source of
        truth for occupancy duration; coordinator.py:152). Fires only on the
        true edge from occupied→vacant; ignores re-vacate when window already
        armed at a longer occupancy.
        """
        last = self._humidity_last_room_occupied
        self._humidity_last_room_occupied = room_occupied
        if last is None or last == room_occupied:
            return
        if not room_occupied:
            # FIX 1 (bathroom-exhaust intelligence): the coordinator clears
            # `_became_occupied_time` to None earlier in the SAME tick that we
            # observe the occupied→vacant edge (see coordinator.py:1548/1554/
            # 2148-style clears). Reading the live attr here always returned
            # None and the post-vacancy window never armed. Prefer the
            # snapshot the coordinator stashes JUST BEFORE its clear; fall
            # back to the live attr only if the snapshot is missing (e.g.
            # tests that drive the handler directly).
            became = getattr(
                self.coordinator, "_last_occupied_since_for_handler", None,
            )
            if not isinstance(became, datetime):
                became = getattr(self.coordinator, "_became_occupied_time", None)
            if not isinstance(became, datetime):
                return
            # FIX C (second fix-up): consume-and-clear the snapshot so a
            # stale prior-session anchor cannot arm an inflated window
            # on a later, unrelated vacate edge (e.g. after a
            # fan-recheck-release path that left the snapshot populated).
            try:
                self.coordinator._last_occupied_since_for_handler = None
            except Exception:  # noqa: BLE001
                pass
            occupied_seconds = max((now - became).total_seconds(), 0.0)
            base_s = int(self.config.get(
                CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_BASE_S,
                DEFAULT_HUMIDITY_FAN_PRESENCE_RUNTIME_BASE_S,
            ))
            per_min_s = int(self.config.get(
                CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_PER_MIN_S,
                DEFAULT_HUMIDITY_FAN_PRESENCE_RUNTIME_PER_MIN_S,
            ))
            cap_s = int(self.config.get(
                CONF_HUMIDITY_FAN_PRESENCE_RUNTIME_CAP_S,
                DEFAULT_HUMIDITY_FAN_PRESENCE_RUNTIME_CAP_S,
            ))
            occupancy_min = occupied_seconds / 60.0
            post_run_s = min(base_s + per_min_s * occupancy_min, cap_s)
            self._humidity_presence_runtime_until = now + timedelta(seconds=post_run_s)
            _LOGGER.info(
                "humidity_fan_presence_runtime: occupancy=%.1f min -> post-run %ds",
                occupancy_min, int(post_run_s),
            )

    # D8 step 1 — `should_coordinate_with_hvac` was zero-caller dead code
    # (graphify + grep confirmed). Removed in the bathroom-exhaust intelligence
    # cycle alongside the humidity-fan path consolidation. Its sole caller
    # surface (CONF_CLIMATE_ENTITY climate-state polling for "actively
    # heating/cooling") is not reused anywhere; the live `_is_hvac_managing_fans`
    # helper below remains the comfort-fan handshake.

    def _is_hvac_managing_fans(self) -> bool:
        """Check if HVAC coordinator is managing this room's fans.

        v3.18.1: When HVAC coordinator has discovered this room's fans,
        room-level fan control defers to avoid dual-control fighting.

        HVAC Batch D: derives from the shared rule — only a room whose Fan
        Mode is "Follow thermostat" (``const.fan_owner`` == "hvac") can be
        HVAC-managed; the HVAC coordinator must also be on and have
        registered the room (it sits in an HVAC zone).
        """
        if fan_owner(self.config) != FAN_OWNER_HVAC:
            return False
        mgr = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
        if not mgr:
            return False
        hvac = getattr(mgr, 'coordinators', {}).get("hvac")
        if not hvac or not getattr(hvac, 'enabled', False):
            return False
        fan_ctrl = getattr(hvac, 'fan_controller', None)
        if not fan_ctrl:
            return False
        room = self.config.get(CONF_ROOM_NAME, "")
        return room in getattr(fan_ctrl, '_room_fans', {})

    # =========================================================================
    # feature/sleep-fans-and-flash — room-tier sleep-onset fan activation
    # =========================================================================

    def _build_fan_snapshot_room(
        self,
        entities: list[str],
        observed_any_on: bool,
    ):
        """FAN-LAYER-2 D2 (§5.7): room-tier FanDecisionSnapshot builder.

        Room-tier sleep semantics use the per-room ``is_sleep_mode_active``
        time-window (NOT the house-state machine — see the D-AUT comment at
        the temp-fan site), so ``sleep_axis="room_window"``. Built entirely
        from state the caller already read; no new I/O.
        """
        from .domain_coordinators.fan_policy_oracle import (  # noqa: PLC0415
            FanDecisionSnapshot,
        )
        try:
            sleep_state = "sleep" if self.is_sleep_mode_active() else "awake"
        except Exception:  # noqa: BLE001
            sleep_state = "unknown"
        return FanDecisionSnapshot(
            now=dt_util.now(),
            sleep_state=sleep_state,
            sleep_axis="room_window",
            house_state=self._read_current_house_state() or "unknown",
            is_hvac_managing=False,
            entities=tuple(entities or ()),
            observed_any_on=bool(observed_any_on),
        )

    def _read_current_house_state(self) -> str:
        """Return the current house_state string, or "" on any failure.

        Reads through the CoordinatorManager (canonical HouseStateMachine
        source) to stay consistent with the HVAC-tier read in
        hvac.py:_handle_house_state_changed / boot-seed at
        hvac.py:695. Never raises.
        """
        try:
            mgr = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
            if mgr is not None:
                hs = getattr(mgr, "house_state", None)
                if hs:
                    return str(hs)
        except Exception:  # noqa: BLE001
            pass
        return ""

    def _resolve_sleep_fan_on_temp_f(self) -> float:
        """Live-read CONF_SLEEP_FAN_ON_TEMP_F from the CM entry options.

        Mirrors hvac_fans.FanController._resolve_sleep_fan_on_temp_f so
        both call sites read the same knob. 0 = disabled; default =
        72.0°F (feature enabled by default for bedroom-family rooms).
        """
        try:
            for entry in self.hass.config_entries.async_entries(DOMAIN):
                if entry.data.get(CONF_ENTRY_TYPE) != ENTRY_TYPE_COORDINATOR_MANAGER:
                    continue
                merged = {**entry.data, **entry.options}
                return float(
                    merged.get(
                        CONF_SLEEP_FAN_ON_TEMP_F, DEFAULT_SLEEP_FAN_ON_TEMP_F,
                    ),
                )
        except Exception:  # noqa: BLE001
            pass
        return DEFAULT_SLEEP_FAN_ON_TEMP_F

    async def _maybe_sleep_onset_activate(
        self, fans: list[str], temperature: float | None, occupied: bool,
    ) -> None:
        """Room-tier sleep-onset one-shot: activate on non-sleep -> sleep edge.

        Preconditions upstream (caller):
          - CONF_FAN_CONTROL_ENABLED is True
          - `fans` non-empty
          - `_is_hvac_managing_fans()` returned False (room-tier owns)
        Local gates (via shared sleep_onset_fan_target predicate):
          - room_type == ROOM_TYPE_BEDROOM
          - occupied True
          - temperature >= CONF_SLEEP_FAN_ON_TEMP_F (>0)
          - policy != FAN_SLEEP_OFF
        Latch semantics: fires ONCE per non-sleep -> sleep edge; the
        latch resets when the house leaves FAN_TRUST_STATES so a fresh
        sleep entry re-arms the shot.
        """
        # Local import — mirrors the deferred-import pattern used at
        # automation.py:1832-ish for other veto sites; keeps module
        # load graph unchanged.
        from .fan_veto import sleep_onset_fan_target

        # FAN_TRUST_STATES is the canonical night-window trio; kept local
        # to avoid a top-level import of hvac_const from automation.
        _FAN_TRUST_STATES = ("home_night", "sleep", "waking")

        house_state = self._read_current_house_state()
        prior = self._last_seen_house_state
        self._last_seen_house_state = house_state
        if house_state not in _FAN_TRUST_STATES:
            # Genuinely out of the night window — re-arm the one-shot.
            self._sleep_onset_fired = False
            return
        if house_state != "sleep":
            # In home_night or waking — no activation, latch untouched
            # (latch persists across flank states so we don't re-fire on
            # a waking->sleep back-transition mid-window).
            return
        if prior == "sleep":
            # No edge — still in sleep from a prior tick.
            return
        if prior == "":
            # Boot-edge guard (Review A-HIGH-1 fix-up): empty prior means
            # this is the first observation since construction. Treat as
            # pure seeding of _last_seen_house_state (assigned above) and
            # skip activation — even if the house is already in sleep. The
            # next genuine non-sleep -> sleep edge fires normally.
            return
        if self._sleep_onset_fired:
            return
        # Re-arm guard: dawn-class flap protection. 0 disables.
        if (
            SLEEP_FAN_ON_REARM_S > 0
            and self._sleep_onset_last_fire_at is not None
        ):
            elapsed = (
                dt_util.now() - self._sleep_onset_last_fire_at
            ).total_seconds()
            if elapsed < SLEEP_FAN_ON_REARM_S:
                _LOGGER.info(
                    "Room %s: sleep-onset skipped — within re-arm window "
                    "(%.0fs < %ds)",
                    self.config.get(CONF_ROOM_NAME, "Unknown"),
                    elapsed, SLEEP_FAN_ON_REARM_S,
                )
                self._sleep_onset_fired = True
                return
        # Manual-off cooldown respect (scar: THE incident — the wife's
        # manual intent was being fought). Someone who turned their fan
        # OFF before bed made a choice; sleep-onset must not override.
        if self.is_fan_in_manual_cooldown():
            _LOGGER.info(
                "Room %s: sleep-onset skipped — manual-off cooldown active",
                self.config.get(CONF_ROOM_NAME, "Unknown"),
            )
            self._sleep_onset_fired = True
            return
        # Running-fans-untouchable contract: skip if the physical fan is
        # already on (radar-adaptation preserved).
        if any(
            (s := self.hass.states.get(f)) is not None and s.state == STATE_ON
            for f in fans
        ):
            self._sleep_onset_fired = True
            return

        threshold = self._resolve_sleep_fan_on_temp_f()
        policy = str(
            self.config.get(CONF_FAN_SLEEP_POLICY, DEFAULT_FAN_SLEEP_POLICY),
        )
        speed = sleep_onset_fan_target(
            room_config=self.config,
            occupied=occupied,
            room_temp=temperature,
            threshold=threshold,
            policy=policy,
        )
        if speed is None or speed <= 0:
            # Ineligible this edge; still latch so we don't retry every
            # tick within the same sleep session (matches HVAC-tier
            # one-shot semantics — the operator will retry on the next
            # sleep entry).
            self._sleep_onset_fired = True
            return

        room_name = self.config.get(CONF_ROOM_NAME, "Unknown")
        # Split fan.* vs switch.*/other to mirror the standard actuation
        # split used elsewhere in this file (see _shared_space_turn_off_all).
        fan_entities = [f for f in fans if f.startswith("fan.")]
        switch_entities = [f for f in fans if not f.startswith("fan.")]
        # FAN-MANUAL-1 (A-MED-4 fix-up 2026-08-10): single source of
        # truth via the shared `mark_fan_on_issued` helper — sets both
        # the tick marker and the baseline bridge in one call.
        # FAN-LAYER-2 D2 W3-onset wrap: per-room lock around consult +
        # emit. Sleep-axis is room_window (per-room is_sleep_mode_active
        # drives this path — see D-AUT comment at temp-fan site). A VETO
        # (e.g. axis mismatch) or DEFER still latches _sleep_onset_fired
        # so we don't retry every tick within the same sleep session
        # (matches existing one-shot semantics from the None-speed branch
        # at ~:2905).
        from .const import FAN_TRIGGER_SLEEP_ONSET_ON  # noqa: PLC0415
        oracle = _get_fan_oracle(getattr(self, "hass", None))

        async def _emit_onset() -> None:
            self.mark_fan_on_issued()
            if fan_entities:
                await self._safe_service_call(
                    "fan", "turn_on",
                    {"entity_id": fan_entities, "percentage": speed},
                    blocking=False,
                )
            if switch_entities:
                await self._safe_service_call(
                    "homeassistant", "turn_on",
                    {"entity_id": switch_entities},
                    blocking=False,
                )

        emitted_onset = False
        try:
            if oracle is not None:
                key = self._fan_ledger_key()
                snap = self._build_fan_snapshot_room(fans, False)
                try:
                    async with oracle.actuate(
                        key, FAN_TRIGGER_SLEEP_ONSET_ON, snap, "on",
                    ) as verdict:
                        if verdict.is_allow:
                            await _emit_onset()
                            emitted_onset = True
                except Exception:  # noqa: BLE001
                    _LOGGER.warning(
                        "W3-onset oracle wrap failed for %s — direct emit fallback",
                        self.config.get(CONF_ROOM_NAME, "Unknown"),
                        exc_info=True,
                    )
                    await _emit_onset()
                    emitted_onset = True
            else:
                await _emit_onset()
                emitted_onset = True
            if emitted_onset:
                self._last_seen_any_fan_on = True
            self._sleep_onset_fired = True
            self._sleep_onset_last_fire_at = dt_util.now()
            _LOGGER.info(
                "Room %s: sleep-onset fan activation (temp=%.1f>=%.1f, "
                "policy=%s, speed=%d%%, trigger=sleep_onset)",
                room_name, float(temperature or 0.0), threshold, policy, speed,
            )
            # Activity-log row (scar: invisible actuations cost hours).
            activity_logger = self.hass.data.get(DOMAIN, {}).get("activity_logger")
            if activity_logger is not None:
                try:
                    self.hass.async_create_task(activity_logger.log(
                        coordinator="room",
                        action="fan_on",
                        description=(
                            f"Sleep-onset fan on "
                            f"({float(temperature):.1f}°F >= {threshold:.1f}°F, "
                            f"policy={policy}, speed={speed}%, "
                            f"trigger=sleep_onset)"
                        ),
                        room=room_name,
                        entity_id=fans[0] if fans else None,
                    ))
                except Exception as exc:  # noqa: BLE001
                    _LOGGER.debug(
                        "Room %s: activity-log write failed (%s)", room_name, exc,
                    )
        except Exception as exc:  # noqa: BLE001
            _LOGGER.error(
                "Room %s: sleep-onset actuation failed (%s)", room_name, exc,
            )

    # =========================================================================
    # v3.1.0: SHARED SPACE SCHEDULED AUTO-OFF
    # =========================================================================

    def is_shared_space(self) -> bool:
        """Check if this room is configured as a shared space."""
        return self.config.get(CONF_SHARED_SPACE, False)

    def get_auto_off_hour(self) -> int:
        """Get the hour for scheduled auto-off (0-23)."""
        return int(self.config.get(CONF_SHARED_SPACE_AUTO_OFF_HOUR, DEFAULT_SHARED_SPACE_AUTO_OFF_HOUR))

    def get_auto_off_cutoff_hour(self) -> int:
        """Hour (0-23) the night failsafe gives up (exclusive end of window)."""
        return int(self.config.get(
            CONF_SHARED_SPACE_AUTO_OFF_CUTOFF_HOUR,
            DEFAULT_SHARED_SPACE_AUTO_OFF_CUTOFF_HOUR,
        ))

    @staticmethod
    def _auto_off_night_key(now: datetime, start: int, cutoff: int) -> str | None:
        """Night key for the shared-space failsafe window, or None outside it.

        S = start (auto-off hour), C = cutoff, h = local hour:
          * S == C: window is h == S only (the pre-failsafe one-hour rule).
          * S <  C: S <= h < C.
          * S >  C: wraps midnight, h >= S or h < C.
        The key is the date the window OPENED: in the wrap case with h < C it
        is yesterday's date, so one night never fires twice across midnight.
        """
        h = now.hour
        if start == cutoff:
            in_window, wraps = h == start, False
        elif start < cutoff:
            in_window, wraps = start <= h < cutoff, False
        else:
            in_window, wraps = (h >= start or h < cutoff), True
        if not in_window:
            return None
        day = now.date()
        if wraps and h < cutoff:
            day = day - timedelta(days=1)
        return day.isoformat()

    def _failsafe_boot_settle_done(self) -> bool:
        """Boot-settle gate for the night failsafe ONLY — fails CLOSED.

        Unlike ``_away_boot_settle_done`` (fail-open), a presence coordinator
        that is not registered yet means settle is unknown, so the sweep is
        skipped this tick and retried on the next one (review B-LOW-1).
        """
        try:
            mgr = self.hass.data.get(DOMAIN, {}).get("coordinator_manager")
            presence = (
                getattr(mgr, "coordinators", {}).get("presence")
                if mgr is not None else None
            )
            if presence is None:
                return False
            return bool(getattr(presence, "_boot_settle_done", False))
        except Exception:  # noqa: BLE001 — fail-closed
            return False

    async def check_scheduled_auto_off(self, occupied: bool) -> None:
        """Shared-space night failsafe (SHARED-SPACE-AUTO-OFF-FAILSAFE-1).

        From the auto-off hour until the cutoff hour, the first tick that sees
        the room VACANT turns off everything in it (leave-on lights included;
        manual-on holds still respected). Fires at most once per night. An
        occupied tick never sweeps; a room occupied all night is not swept.

        ``occupied`` is the coordinator tick's ``data[STATE_OCCUPIED]``.
        Skipped while the presence boot-settle window is open, so a restart
        inside the window cannot sweep a room whose sensors are settling.
        Called by the coordinator on each update cycle.
        """
        if not self.is_shared_space():
            return

        now = dt_util.now()
        night_key = self._auto_off_night_key(
            now, self.get_auto_off_hour(), self.get_auto_off_cutoff_hour(),
        )
        if night_key is None:
            return
        if self._last_auto_off_date == night_key:
            return
        if occupied:
            return
        if not self._failsafe_boot_settle_done():
            return

        fired_at = now.strftime("%H:%M")
        _LOGGER.info(
            "Shared space night failsafe auto-off fired at %s (room vacant)",
            fired_at,
        )
        await self._shared_space_turn_off_all()
        self._last_auto_off_date = night_key
        # feature/sleep-fans-and-flash: observability write for the
        # scheduled auto-off. Mirror of the room-tier fan_off activity write.
        activity_logger = self.hass.data.get(DOMAIN, {}).get("activity_logger")
        if activity_logger is not None:
            room_name = self.config.get(CONF_ROOM_NAME, "Unknown")
            self.hass.async_create_task(activity_logger.log(
                coordinator="room",
                action="shared_space_auto_off",
                description=(
                    f"Shared space night failsafe auto-off at {fired_at} "
                    f"(room vacant)"
                ),
                room=room_name,
            ))

    # SHARED-SPACE-AUTO-OFF-FAILSAFE-1 D4: the T-5 warning flash
    # (check_auto_off_warning) is REMOVED — the sweep now fires only on a
    # vacant room, so a flash would warn of nothing. ``_warning_flash`` below
    # is retired (no production caller) — available if a "failsafe armed"
    # cue is ever revisited.
    async def _warning_flash(self) -> None:
        """Flash lights briefly to warn of upcoming auto-off.

        feature/sleep-fans-and-flash: switch.* entries in CONF_LIGHTS are
        lighting relays by definition of that config field (live config:
        Kitchen, Game Room). The prior implementation flashed light.*
        only and silently no-op'd for switch-only rooms — extend to
        flash switches via off/on cycling (2 cycles, 400ms off) while
        keeping the existing dim-restore path for light.* entries.
        Rooms with NO entries still no-op (nothing to flash).
        """
        # NIGHT-LIGHT-NO-OFF-PATH-1 (Rev 3, D3b flash): unconditional union
        # for the "any lights to flash?" check. A2-gate: exclude
        # switch-domain night-only entities from the ON-cycle (they would
        # get flashed at full mains brightness, potentially jarring in
        # low-light hours). They ARE still turned OFF by D3a.
        _regular = self.config.get(CONF_LIGHTS, []) or []
        _night = self.config.get(CONF_NIGHT_LIGHTS, []) or []
        lights = list(_regular) + [e for e in _night if e not in _regular]
        if not lights:
            return

        # A2-gate (B-M1 fix): night-only entries are excluded from the
        # warning-flash ON-cycle IN BOTH DOMAINS. A light-domain night
        # entity currently at sleep brightness (e.g. 15) would otherwise be
        # blasted to hard-coded `brightness: 255` for the pre-auto-off
        # warning — same UX problem as the switch-domain mains-blast. The
        # night-only set is still turned OFF at auto-off time by D3a
        # (`_shared_space_turn_off_all`); only the flash actuation
        # excludes them. Regular-list entries (light.* or switch.*)
        # continue to flash as pre-cycle.
        _night_only = {e for e in _night if e not in _regular}
        flash_targets = [e for e in lights if e not in _night_only]

        actual_lights = [e for e in flash_targets if e.startswith("light.")]
        switches_as_lights = [e for e in flash_targets if e.startswith("switch.")]
        if not actual_lights and not switches_as_lights:
            return

        try:
            # Two-flash cycle. For light.* entities: dim-then-restore
            # (preserves brightness capability). For switch.* entities:
            # off then on (the only way to signal on a binary relay).
            # Both paths execute in the same loop so a mixed-domain
            # CONF_LIGHTS list still flashes coherently.
            for _ in range(2):
                if actual_lights:
                    await self._safe_service_call(
                        "light",
                        SERVICE_TURN_ON,
                        {"entity_id": actual_lights, "brightness": 50},
                        blocking=True,
                    )
                if switches_as_lights:
                    await self._safe_service_call(
                        "switch",
                        SERVICE_TURN_OFF,
                        {"entity_id": switches_as_lights},
                        blocking=True,
                    )
                await asyncio.sleep(0.4)
                if actual_lights:
                    await self._safe_service_call(
                        "light",
                        SERVICE_TURN_ON,
                        {"entity_id": actual_lights, "brightness": 255},
                        blocking=True,
                    )
                if switches_as_lights:
                    await self._safe_service_call(
                        "switch",
                        SERVICE_TURN_ON,
                        {"entity_id": switches_as_lights},
                        blocking=True,
                    )
                await asyncio.sleep(0.3)
        except Exception as e:
            _LOGGER.error("Error during warning flash: %s", e)

    def _fan_hvac_owned_elsewhere(self, fan_entity: str) -> bool:
        """HVAC Batch D fix-up 1 (B-M2, operator-pending): True when ANOTHER
        room lists ``fan_entity`` among its comfort fans with Fan Mode
        "Follow thermostat" (the HVAC tier owns that shared fan). Never
        raises (False on error)."""
        try:
            own = self.config.get(CONF_ROOM_NAME)
            for entry in self.hass.config_entries.async_entries(DOMAIN):
                if entry.data.get("entry_type") != "room":
                    continue
                if entry.data.get(CONF_ROOM_NAME) == own:
                    continue
                merged = {**entry.data, **entry.options}
                if fan_entity not in (merged.get(CONF_FANS) or []):
                    continue
                if fan_owner(merged) == FAN_OWNER_HVAC:
                    return True
        except Exception:  # noqa: BLE001
            return False
        return False

    async def _shared_space_turn_off_all(self) -> None:
        """Turn off all devices in shared space."""
        # Turn off lights — Bug Class #4 fix: separate domains
        # NIGHT-LIGHT-NO-OFF-PATH-1 (Rev 3, D3a): unconditional union —
        # night lights OFF on vacancy always, matching D1.
        regular = self.config.get(CONF_LIGHTS, []) or []
        night_ = self.config.get(CONF_NIGHT_LIGHTS, []) or []
        lights = list(regular) + [e for e in night_ if e not in regular]
        # SHARED-SPACE-AUTO-OFF-FAILSAFE-1 D2: this is the night failsafe —
        # leave-on lights are NOT exempt here (sole production caller is
        # check_scheduled_auto_off, which only fires on a vacant room). The
        # vacancy exit, reconciler, resolver and zone sweep still honour
        # leave-on independently.
        # Slice C D2: the scheduled auto-off does not undo a person's ON
        # hold. A real vacancy transition releases ON holds first, so in
        # practice this only bites if a hold is live on the sweep tick.
        lights = self.light_hold_allowed(lights, "off")
        if lights:
            actual_lights = [e for e in lights if e.startswith("light.")]
            switches_as_lights = [e for e in lights if e.startswith("switch.")]
            if actual_lights:
                await self._safe_service_call(
                    "light", SERVICE_TURN_OFF,
                    {
                        "entity_id": actual_lights,
                        "transition": _light_transition(self.config, on=False),
                    },
                    blocking=False,
                )
            if switches_as_lights:
                await self._safe_service_call(
                    "switch", SERVICE_TURN_OFF,
                    {"entity_id": switches_as_lights}, blocking=False,
                )
            _LOGGER.debug("Shared space: turned off %d light(s), %d switch(es)",
                          len(actual_lights), len(switches_as_lights))

        # Turn off fans — Bug Class #4 fix: use homeassistant domain for mixed lists
        fans = self.config.get(CONF_FANS, [])
        # HVAC Batch D fix-up 1 (B-M2 / A8 — OPERATOR-PENDING, separate
        # commit so it can be dropped): the scheduled shared-space auto-off
        # follows the Fan Mode too.
        #   * Fan Mode "Off" (person-owned): the room's comfort fans are
        #     left alone.
        #   * a fan another room drives under "Follow thermostat" (e.g. the
        #     Breakfast Nook / Kitchen shared fan) is never turned off here —
        #     the HVAC tier owns it.
        if fans and fan_owner(self.config) is None:
            _LOGGER.debug(
                "Shared space: fans left alone — Fan Mode is Off (%s)",
                self.config.get(CONF_ROOM_NAME, "Unknown"),
            )
            fans = []
        if fans:
            fans = [f for f in fans if not self._fan_hvac_owned_elsewhere(f)]
        if fans:
            await self._safe_service_call(
                "homeassistant",
                SERVICE_TURN_OFF,
                {"entity_id": fans},
                blocking=False,
            )
            _LOGGER.debug("Shared space: turned off fans")

        # Turn off auto switches
        # ROOM-CREATE-AREA-PREFILL-DETRITUS-1 (D3 site 3): shared-space.
        auto_switches = self._actuatable_ids(
            self.config.get(CONF_AUTO_SWITCHES, []) or []
        )
        if auto_switches:
            await self._safe_service_call(
                "switch",
                SERVICE_TURN_OFF,
                {"entity_id": auto_switches},
                blocking=False,
            )
            _LOGGER.debug("Shared space: turned off switches")

        # Turn off manual switches too
        # ROOM-CREATE-AREA-PREFILL-DETRITUS-1 (D3 site 4): shared-space.
        manual_switches = self._actuatable_ids(
            self.config.get(CONF_MANUAL_SWITCHES, []) or []
        )
        if manual_switches:
            await self._safe_service_call(
                "switch",
                SERVICE_TURN_OFF,
                {"entity_id": manual_switches},
                blocking=False,
            )

    # =========================================================================
    # v3.1.0: ALERT LIGHT TRIGGERING
    # =========================================================================

    async def trigger_alert_lights(self, alert_type: str = "warning") -> None:
        """Trigger alert lights with configured color.
        
        Args:
            alert_type: Type of alert - 'warning', 'critical', 'info', 'clear'
        """
        alert_lights = self.config.get(CONF_ALERT_LIGHTS, [])
        if not alert_lights:
            return

        if alert_type == "clear":
            await self._restore_alert_lights()
            return

        # Store original states before changing
        if not self._alert_lights_active:
            await self._store_alert_light_states(alert_lights)

        # Get configured color
        color_name = self.config.get(CONF_ALERT_LIGHT_COLOR, ALERT_COLOR_AMBER)
        rgb_color = ALERT_COLOR_RGB.get(color_name, ALERT_COLOR_RGB[ALERT_COLOR_AMBER])

        # Turn on lights with alert color
        await self._safe_service_call(
            "light",
            SERVICE_TURN_ON,
            {
                "entity_id": alert_lights,
                "rgb_color": rgb_color,
                "brightness": 255,  # Full brightness for alerts
            },
            blocking=False,
        )
        self._alert_lights_active = True
        _LOGGER.debug("Alert lights triggered with color %s", color_name)

    async def flash_alert_lights(self, flash_count: int = 3, flash_interval: float = 0.5) -> None:
        """Flash alert lights to draw attention.
        
        Args:
            flash_count: Number of times to flash
            flash_interval: Seconds between flashes
        """
        alert_lights = self.config.get(CONF_ALERT_LIGHTS, [])
        if not alert_lights:
            return

        # Store original states
        if not self._alert_lights_active:
            await self._store_alert_light_states(alert_lights)

        color_name = self.config.get(CONF_ALERT_LIGHT_COLOR, ALERT_COLOR_AMBER)
        rgb_color = ALERT_COLOR_RGB.get(color_name, ALERT_COLOR_RGB[ALERT_COLOR_AMBER])

        try:
            for _ in range(flash_count):
                # Turn on with color
                await self._safe_service_call(
                    "light",
                    SERVICE_TURN_ON,
                    {
                        "entity_id": alert_lights,
                        "rgb_color": rgb_color,
                        "brightness": 255,
                    },
                    blocking=True,
                )
                await asyncio.sleep(flash_interval)

                # Turn off briefly
                await self._safe_service_call(
                    "light",
                    SERVICE_TURN_OFF,
                    {"entity_id": alert_lights},
                    blocking=True,
                )
                await asyncio.sleep(flash_interval)

            # Restore original state after flashing
            await self._restore_alert_lights()
            _LOGGER.debug("Alert light flash complete")
        except Exception as e:
            _LOGGER.error("Error flashing alert lights: %s", e)

    async def _store_alert_light_states(self, lights: list[str]) -> None:
        """Store current state of alert lights before modifying them."""
        self._alert_light_original_states = {}
        
        for light_id in lights:
            state = self.hass.states.get(light_id)
            if state:
                self._alert_light_original_states[light_id] = {
                    "state": state.state,
                    "brightness": state.attributes.get("brightness"),
                    "rgb_color": state.attributes.get("rgb_color"),
                    "color_temp_kelvin": state.attributes.get("color_temp_kelvin"),
                }
        
        _LOGGER.debug("Stored original states for %d alert lights", len(self._alert_light_original_states))

    async def _restore_alert_lights(self) -> None:
        """Restore alert lights to their original state."""
        if not self._alert_light_original_states:
            self._alert_lights_active = False
            return

        for light_id, original in self._alert_light_original_states.items():
            if original["state"] == STATE_OFF:
                await self._safe_service_call(
                    "light",
                    SERVICE_TURN_OFF,
                    {"entity_id": light_id},
                    blocking=False,
                )
            else:
                # Restore original color/brightness
                service_data = {"entity_id": light_id}
                if original.get("brightness"):
                    service_data["brightness"] = original["brightness"]
                if original.get("rgb_color"):
                    service_data["rgb_color"] = original["rgb_color"]
                elif original.get("color_temp_kelvin"):
                    service_data["color_temp_kelvin"] = original["color_temp_kelvin"]

                await self._safe_service_call(
                    "light",
                    SERVICE_TURN_ON,
                    service_data,
                    blocking=False,
                )

        self._alert_light_original_states = {}
        self._alert_lights_active = False
        _LOGGER.debug("Alert lights restored to original state")

    async def handle_safety_alert(self, alert_active: bool, alert_details: dict = None) -> None:
        """Handle safety alert by triggering alert lights.
        
        Args:
            alert_active: Whether an alert is currently active
            alert_details: Details about the alert (type, room, etc.)
        """
        if alert_active:
            _LOGGER.warning("Safety alert triggered: %s", alert_details)
            await self.flash_alert_lights(flash_count=5, flash_interval=0.3)
            await self.trigger_alert_lights(alert_type="critical")
        else:
            await self.trigger_alert_lights(alert_type="clear")

    async def handle_security_alert(self, alert_active: bool, alert_details: dict = None) -> None:
        """Handle security alert by triggering alert lights.
        
        Args:
            alert_active: Whether an alert is currently active
            alert_details: Details about the alert (doors/windows open, etc.)
        """
        if alert_active:
            _LOGGER.warning("Security alert triggered: %s", alert_details)
            await self.trigger_alert_lights(alert_type="warning")
        else:
            await self.trigger_alert_lights(alert_type="clear")
