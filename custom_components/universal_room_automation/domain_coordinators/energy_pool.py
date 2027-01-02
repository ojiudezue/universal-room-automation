"""Pool optimizer, EV charger controller, and smart plug manager for Energy Coordinator.

Sub-Cycle E2: Pool VSF speed reduction during peak, EV charging pause/resume,
additional controllable loads.
"""

from __future__ import annotations

import logging
import math
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant

import time as _time

# EC-DEGRADED-DATA-POLICY-1 D2a — the refusal clock (module seam so tests
# can drive elapsed time without patching the global `time` module).
_arb_release_clock = _time.monotonic

from .energy_const import (
    EVSE_CHARGING_POWER_THRESHOLD,
    EVSE_ESTIMATED_POWER_W,
    EV_BATTERY_DRAIN_COOLDOWN_SECONDS,
    EV_PAUSE_DISPATCH_GRACE_SECONDS,
    DEFAULT_FILL_PRIORITY_SAFETY_MARGIN_KWH,
    DEFAULT_L1_CIRCUIT_BASE_W,
    DEFAULT_L1_DRAW_THRESHOLD_W,
    L1_CIRCUIT_UNAVAILABLE_PAGE_S,
    L1_ESTIMATED_POWER_W,
)
# Owner-set registry (phase-2 refactor). Declares the 12 EV + 5 plug
# owner surfaces; the five enumeration sites below (prune, peer-holds,
# save/restore list-keys, classifier) derive from these declarations.
# See `energy_pool_owners.py` for the declaration table + design notes.
from .energy_pool_owners import EV_REGISTRY, PLUG_REGISTRY
# EV-FILL-PRIORITY-SOC-CHATTER-1: module object (not a bound name) so the
# re-pause band is read at CALL time via attribute access.
from . import energy_const as _energy_const

_LOGGER = logging.getLogger(__name__)

# ============================================================================
# Pool Optimizer
# ============================================================================

# Default Pentair entities (confirmed via HA)
# EC-HOUSE-ENTITY-DEFAULTS-1 (Rev 5): house-specific defaults removed. Names
# preserved; values None so a 2nd install doesn't silently target Phalanx's
# Pentair entities. Phalanx is unaffected via options-pin migration.
DEFAULT_POOL_VSF_SPEED_ENTITY = None
DEFAULT_SPA_VSF_SPEED_ENTITY = None
DEFAULT_POOL_PUMP_POWER_ENTITY = None

# Pentair circuit switches for load shedding (stubbed)
DEFAULT_POOL_INFINITY_EDGE_ENTITY = None
DEFAULT_POOL_HEATER_ENTITY = None

# evse-charge-onset Rev 6 — bounded hold window. See
# `ONSET_MAX_HOLD_H` in energy_const.py for the semantics + rationale.
# Imported here so the helper below and the release-gate call sites can
# reference a single module-level default (tests + mutation drills can
# monkeypatch this at the module level to prove the load-bearing site).
from .energy_const import ONSET_MAX_HOLD_H as _DEFAULT_ONSET_MAX_HOLD_H

# Historical Rev-5 alias — used only if anyone imports the old name.
# The Rev-6 gate uses `ONSET_MAX_HOLD_H` (a HOLD window, not a lookback).
# Kept as a numeric no-op so existing imports do not crash on upgrade
# (there are none in-tree; safe to remove in a follow-up cleanup).
ONSET_SESSION_LOOKBACK_H = 0  # RETIRED (Rev 6) — semantics moved to ONSET_MAX_HOLD_H


def _dt_util_now_or_none():
    """Return `dt_util.now()` or None if HA import fails.

    Used in the drain gate as a fallback when the caller did not pass
    `now=` (test paths always pass `now`; production caller wires it).
    """
    try:
        from homeassistant.util import dt as dt_util
        return dt_util.now()
    except Exception:  # noqa: BLE001
        return None


def _parse_hhmm(value: str) -> tuple[int, int] | None:
    """Parse "HH:MM" or "HH:MM:SS" into (hh, mm), else None.

    Rev-6 A-HIGH-1 / C-HIGH-3 fix: HA's `selector.TimeSelector` emits
    the value as a 3-part "HH:MM:SS" string verbatim (Home Assistant
    core `homeassistant/helpers/selector.py::TimeSelector` returns
    `time.isoformat()` which always includes seconds). The pre-fix
    parser rejected any string with a seconds component, silently
    disabling the feature the moment an operator saved the config-flow
    form. Seconds are DROPPED (drain releases are minute-precision).
    Accepts "H:MM", "HH:MM", "HH:MM:SS". Rejects anything else.
    """
    if not isinstance(value, str):
        return None
    parts = value.strip().split(":")
    if len(parts) not in (2, 3):
        return None
    try:
        hh = int(parts[0])
        mm = int(parts[1])
        # Seconds component (if present) is validated for range but dropped.
        if len(parts) == 3:
            ss = int(parts[2])
            if not (0 <= ss <= 59):
                return None
    except (TypeError, ValueError):
        return None
    if not (0 <= hh <= 23 and 0 <= mm <= 59):
        return None
    return hh, mm


def _evaluate_onset_gate(
    now,
    enabled: bool,
    onset_str: str | None,
    max_hold_h: float,
    must_start_by_min: int | None,
) -> tuple[bool, bool]:
    """Rev-6 bounded-window onset gate + must-start-by backstop.

    Shared free function; called from BOTH `EVChargerController` and
    `SmartPlugController` release sites so the two paths cannot drift.
    Returns `(onset_permits, must_start_by_reached)`.

    Semantics:
      * `enabled=False`         → `onset_permits=True` (feature off,
                                   byte-identical baseline). `must_start_by`
                                   is inert.
      * `onset_str` malformed   → `onset_permits=True` (permissive: never
                                   silently strand a charger on bad config).
      * `now is None`           → `onset_permits=True` (fail-OPEN; a caller
                                   without a wall-clock cannot compute a
                                   time-of-day gate — do not hold).

    Otherwise compute:
      * `onset_instant = next_occurrence_of_hhmm(now, hh, mm)`
        (STRICTLY-after: at now==HH:MM the resolver returns tomorrow →
        `delta = 24h > max_hold_h` → NOT held, releases exactly at the
        boundary).
      * `in_hold_window = 0 < (onset_instant - now) <= max_hold_h`.
      * `onset_permits = not in_hold_window`.
      * `must_start_by_reached` — if `must_start_by_min` is not None and
        we're currently inside the hold window, compute
        `ms_ref = max(now - max_hold_h, onset_instant - max_hold_h)`
        (v3 CLAMPED to the hold-window floor — un-clamped `now - max_hold_h`
        resolved to a wall-time in the past every daytime tick and
        defeated the hold). Then
        `ms_instant = next_occurrence_of_hhmm(ms_ref, ms_hh, ms_mm)` and
        return `now >= ms_instant`. Gives the plug-tier L1 charger a
        hard 03:00 release even though it has NO DP participation.

    All time comparisons use `now`'s tzinfo (caller passes tz-aware `now`).
    """
    if not enabled:
        return True, False
    parsed = _parse_hhmm(onset_str) if onset_str else None
    if parsed is None or now is None:
        return True, False
    oh, om = parsed
    from datetime import timedelta as _td
    from .energy_drain_precedence import next_occurrence_of_hhmm
    onset_instant = next_occurrence_of_hhmm(now, oh, om)
    delta_h = (onset_instant - now).total_seconds() / 3600.0
    in_hold_window = 0 < delta_h <= float(max_hold_h)
    onset_permits = not in_hold_window
    must_start_by_reached = False
    if in_hold_window and must_start_by_min is not None:
        ms_hh, ms_mm = divmod(int(must_start_by_min), 60)
        # v3 (funnel) B4 CLAMP: back-shift the search origin, but never
        # earlier than window_start = onset_instant - max_hold_h. The
        # un-clamped Rev-6 form (`now - max_hold_h`) resolved ms_instant
        # to a wall-time in the PAST at every daytime tick, so the
        # `now >= ms_instant` compare fired True on every tick and the
        # hold was defeated (B4 finding). Clamping keeps ms_ref inside
        # the current hold window so the resolver returns today's HH:MM
        # only when it's actually reachable within the window.
        window_start = onset_instant - _td(hours=float(max_hold_h))
        ms_ref = max(now - _td(hours=float(max_hold_h)), window_start)
        ms_instant = next_occurrence_of_hhmm(ms_ref, ms_hh, ms_mm)
        must_start_by_reached = now >= ms_instant
    return onset_permits, must_start_by_reached



# ---------------------------------------------------------------------------
# ENERGY-POOL-ACTUATION-NOT-IN-ACTIVITY-LOG-1 (diagnostic telemetry)
# Edge-triggered activity-log helpers. Diagnostics ONLY — must never raise
# into the control path (full try/except) and must never flood the write
# queue (per-charger last-state cache; log ONLY on transition).
# ---------------------------------------------------------------------------
def _pool_activity_log(hass, action: str, description: str, entity_id: str) -> None:
    """Fire-and-forget activity-log row. Never raises."""
    try:
        from ..const import DOMAIN as _DOMAIN_LOCAL
        activity_logger = hass.data.get(_DOMAIN_LOCAL, {}).get("activity_logger")
        if not activity_logger:
            return
        hass.async_create_task(
            activity_logger.log(
                coordinator="energy_pool",
                action=action,
                description=description,
                room=None,
                entity_id=entity_id,
            )
        )
    except Exception:  # noqa: BLE001 — telemetry must never break control
        _LOGGER.debug("energy_pool activity_logger.log failed", exc_info=True)


def _maybe_log_onset_edge(
    controller,
    hass,
    entity_id: str,
    kind: str,           # "ev" | "plug"
    leg: str,            # "ensure_on" | "drain_release"
    new_state: str,      # "hold" | "permit"
    reason: str,
    onset_str: str | None,
    now,
) -> None:
    """Edge-triggered onset gate telemetry. One row per state transition
    per (entity_id, leg) — NOT per tick. Cache lives on the controller
    (`_onset_log_state`) so restart clears it (first tick after restart
    logs the current state, which is desired — post-restart diagnosis)."""
    try:
        cache = getattr(controller, "_onset_log_state", None)
        if cache is None:
            cache = {}
            controller._onset_log_state = cache
        key = (entity_id, leg)
        prev = cache.get(key)
        if prev == new_state:
            return
        cache[key] = new_state
        remaining = ""
        try:
            if now is not None and onset_str:
                parsed = _parse_hhmm(onset_str)
                if parsed is not None:
                    from .energy_drain_precedence import next_occurrence_of_hhmm
                    oh, om = parsed
                    inst = next_occurrence_of_hhmm(now, oh, om)
                    mins = int((inst - now).total_seconds() // 60)
                    remaining = f", remaining_to_onset={mins}m"
        except Exception:
            pass
        action = "onset_hold" if new_state == "hold" else "onset_release"
        desc = (
            f"kind={kind} leg={leg} onset={onset_str}{remaining} "
            f"reason={reason}"
        )
        _pool_activity_log(hass, action, desc, entity_id)
    except Exception:  # noqa: BLE001
        _LOGGER.debug("onset edge log failed", exc_info=True)


def _soc_untrusted_start_refused(
    controller, entity_id: str, kind: str, path: str,
    soc_untrusted: bool | None = None,
) -> bool:
    """EC degraded-data p1 (operator ruling 2026-10-04): True when an EV /
    L1-plug turn-on must be REFUSED because THIS tick's SOC verdict is
    untrusted and ``EV_UNTRUSTED_SOC_START_REFUSAL_SCOPE == "all"``.

    Reads ONLY the verdict the coordinator stamped on the controller
    (``_ev_start_soc_untrusted``) right after determine_mode, before the
    tick's first await — never re-reads the battery tier. A non-bool /
    absent stamp reads as trusted (legacy stubs keep today's behaviour).
    Callers keep their pause membership on refusal (sticky) so the start
    re-fires once trust returns. Edge-logged: one activity row per
    (entity, path) hold episode.

    Paths in ``EV_UNTRUSTED_SOC_EXEMPT_PATHS`` (off-peak ensure-on,
    should-start-by) are never refused; logged once per episode as
    ``ev_start_allowed_soc_untrusted_exempt``. ``soc_untrusted`` overrides
    the controller stamp (the must-start-by timer fires off-tick)."""
    refused = False
    exempt = False
    if soc_untrusted is None:
        untrusted = getattr(controller, "_ev_start_soc_untrusted", False) is True
    else:
        untrusted = soc_untrusted is True
    if untrusted:
        from . import energy_const as _ec
        if getattr(
            _ec, "EV_UNTRUSTED_SOC_START_REFUSAL_SCOPE", "arbitrage_release",
        ) == "all":
            # Operator ruling 2026-10-04 (option 1): exempt paths proceed.
            if path in getattr(_ec, "EV_UNTRUSTED_SOC_EXEMPT_PATHS", ()):
                exempt = True
            else:
                refused = True
    try:
        cache = getattr(controller, "_soc_refusal_log_state", None)
        if cache is None:
            cache = {}
            controller._soc_refusal_log_state = cache
        key = (entity_id, path)
        if exempt and not cache.get(key):
            cache[key] = True
            _LOGGER.info(
                "EV start allowed under untrusted battery SOC (exempt "
                "path): %s %s path=%s", kind, entity_id, path,
            )
            _pool_activity_log(
                controller.hass, "ev_start_allowed_soc_untrusted_exempt",
                f"kind={kind} path={path}", entity_id,
            )
        elif refused and not cache.get(key):
            cache[key] = True
            _LOGGER.info(
                "EV start refused (battery SOC untrusted): %s %s path=%s",
                kind, entity_id, path,
            )
            _pool_activity_log(
                controller.hass, "ev_start_refused_soc_untrusted",
                f"kind={kind} path={path}", entity_id,
            )
        elif not (refused or exempt) and cache.get(key):
            cache.pop(key, None)
    except Exception:  # noqa: BLE001 — telemetry must never break control
        _LOGGER.debug("soc-untrusted refusal log failed", exc_info=True)
    return refused


# Pool speed settings (GPM)
POOL_NORMAL_SPEED = 75
POOL_REDUCED_SPEED = 30
POOL_MIN_SPEED = 15

# Pool optimization states
POOL_STATE_NORMAL = "normal"
POOL_STATE_REDUCED = "reduced"
POOL_STATE_SHED = "shed"
POOL_STATE_OFF = "off"


def power_state_watts(state: Any) -> float | None:
    """A power entity's state in WATTS, or None when unreadable.

    Same normalisation as the EVSE charging read in
    `EVChargerController._get_evse_state` (v4.5.0 unit-consistency,
    Bug Class #30): the value is multiplied by 1000 when the entity's
    `unit_of_measurement` is kW, else taken as W. Shared so the EC action
    log does not report a kW sensor's 7.2 as "7W" (WIGTON-EVSE-EVIQO-1).
    """
    if state is None or getattr(state, "state", None) in (
        "unknown", "unavailable", None,
    ):
        return None
    try:
        value = float(state.state)
    except (TypeError, ValueError):
        return None
    try:
        uom = (state.attributes or {}).get("unit_of_measurement", "") or ""
    except Exception:  # noqa: BLE001
        uom = ""
    if uom in ("kW", "kw"):
        value *= 1000.0
    return value


class PoolOptimizer:
    """Manages pool pump VSF speed based on TOU period.

    Tier 1: Reduce VSF speed during peak (75→30 GPM, ~94% power savings)
    Tier 2: Shed infinity edge during peak (stubbed, off by default)
    Tier 3: Full shutdown (stubbed, off by default)
    """

    # WIGTON-EVSE-EVIQO-1 D2: pushed by EnergyCoordinator._apply_charger_only_profile.
    # False = rate plan `none` (or `rate_file` with no usable file): this
    # owner emits no rate-driven command. Class defaults = pre-cycle behaviour.
    _actuation_permitted: bool = True

    def __init__(
        self,
        hass: HomeAssistant,
        pool_speed_entity: str | None = None,
        pool_power_entity: str | None = None,
        load_shedding_enabled: bool = False,
    ) -> None:
        """Initialize pool optimizer."""
        self.hass = hass
        self._speed_entity = pool_speed_entity or DEFAULT_POOL_VSF_SPEED_ENTITY
        self._power_entity = pool_power_entity or DEFAULT_POOL_PUMP_POWER_ENTITY
        self._load_shedding_enabled = load_shedding_enabled
        self._state = POOL_STATE_NORMAL
        self._original_speed: float | None = None

    @property
    def state(self) -> str:
        """Current pool optimization state."""
        return self._state

    @property
    def current_speed(self) -> float | None:
        """Current VSF pump speed."""
        # EC-HOUSE-ENTITY-DEFAULTS-1 (Rev 5): None-safe for 2nd install.
        if not self._speed_entity:
            return None
        state = self.hass.states.get(self._speed_entity)
        if state is None or state.state in ("unknown", "unavailable"):
            return None
        try:
            return float(state.state)
        except (ValueError, TypeError):
            return None

    @property
    def current_power(self) -> float | None:
        """Current pump power consumption in watts."""
        if not self._power_entity:
            return None
        state = self.hass.states.get(self._power_entity)
        if state is None or state.state in ("unknown", "unavailable"):
            return None
        try:
            return float(state.state)
        except (ValueError, TypeError):
            return None

    def determine_actions(self, tou_period: str) -> list[dict[str, Any]]:
        """Determine pool actions based on TOU period.

        Returns list of service call specs.
        """
        # WIGTON-EVSE-EVIQO-1 (Table B per-owner gate): no rate plan → this
        # owner emits nothing and books no pause/claim it never made.
        if getattr(self, "_actuation_permitted", True) is False:
            return []
        actions: list[dict[str, Any]] = []
        current = self.current_speed

        if tou_period == "peak":
            # Tier 1: Reduce speed
            if current is not None and current > POOL_REDUCED_SPEED:
                if self._original_speed is None:
                    self._original_speed = current
                actions.append({
                    "service": "number.set_value",
                    "target": self._speed_entity,
                    "data": {"value": POOL_REDUCED_SPEED},
                })
                self._state = POOL_STATE_REDUCED
                _LOGGER.info(
                    "Pool: reducing speed %d → %d GPM (peak TOU)",
                    int(current), POOL_REDUCED_SPEED,
                )
        else:
            # Restore normal speed on off-peak/mid-peak
            if self._state != POOL_STATE_NORMAL and self._original_speed is not None:
                restore_speed = self._original_speed
                if current is None:
                    # Entity temporarily unavailable — keep state, retry next cycle
                    _LOGGER.debug("Pool: speed entity unavailable, deferring restore")
                else:
                    actions.append({
                        "service": "number.set_value",
                        "target": self._speed_entity,
                        "data": {"value": restore_speed},
                    })
                    _LOGGER.info(
                        "Pool: restoring speed %d → %d GPM (off-peak)",
                        int(current), int(restore_speed),
                    )
                    self._original_speed = None
                    self._state = POOL_STATE_NORMAL

        return actions

    def get_status(self) -> dict[str, Any]:
        """Return pool optimizer status for sensor."""
        return {
            "state": self._state,
            "current_speed": self.current_speed,
            "current_power": self.current_power,
            "original_speed": self._original_speed,
        }


# ============================================================================
# EV Charger Controller
# ============================================================================

# EC-HOUSE-ENTITY-DEFAULTS-1 fix-up: the house-specific per-charger entity
# literals moved to role-keyed CM options (CONF_ENERGY_EVSE_{A,B}_*; pinned
# on this house by the one-shot migration via EC_ROLE_KEY_DEFAULTS). Name
# preserved for importers; an unconfigured install manages no chargers.
DEFAULT_EVSE_ENTITIES: dict[str, dict[str, str]] = {}


class EVChargerController:
    """Controls EV chargers based on TOU period.

    Pauses charging during peak/mid-peak, resumes on off-peak.
    Tracks which chargers we paused so we only resume our own pauses.
    """

    # WIGTON-EVSE-EVIQO-1 D2: pushed by EnergyCoordinator._apply_charger_only_profile.
    # False = rate plan `none` (or `rate_file` with no usable file): this
    # owner emits no rate-driven command. Class defaults = pre-cycle behaviour.
    _actuation_permitted: bool = True
    _battery_configured: bool = True

    def __init__(
        self,
        hass: HomeAssistant,
        evse_config: dict[str, dict[str, str]] | None = None,
    ) -> None:
        """Initialize EV charger controller."""
        self.hass = hass
        self._evse = evse_config or {}
        self._paused_by_us: set[str] = set()
        self._excess_solar_active: set[str] = set()
        self._paused_by_grid_cap: set[str] = set()
        self._paused_by_battery_drain: set[str] = set()
        # evse-charge-onset Rev 6 — the session anchor + KV persistence
        # from Rev 5 are RETIRED (D-B: the bounded-window predicate
        # computes hold state from `now` + onset alone; no anchor
        # needed). This removes the B-HIGH-1 / C-HIGH-1 restart-crash
        # surface entirely. HH:MM string and enable bool are written
        # by the coord setters (`set_ev_charge_onset_time`,
        # `set_ev_charge_onset_enabled`), both routed via
        # `_EC_SETTER_DISPATCH`. Both fanned out to plug controller too.
        self._ev_charge_onset_time: str | None = None
        self._ev_charge_onset_enabled: bool = False  # v3 ship dormant
        # v3 (funnel) — per-controller set of evse_id currently DEFERRED
        # by the onset funnel `_charge_on_or_defer`. Reset at the top of
        # each off_peak branch AND on the is_on path so the set cannot
        # latch ON after the charger starts. Pruned in
        # `_prune_removed_evses`. Consumed (as a UNION with the plug
        # controller's set) by `binary_sensor.ura_ev_charge_onset_active`.
        self._onset_deferred: set[str] = set()
        # EVSE drain-precedence (Session B2b-i): dedicated pause-owner set,
        # peer of `_paused_by_battery_drain` / `_paused_by_arbitrage` /
        # `_paused_by_load_shed`. Mirrors the v5.3.9 pattern of one set per
        # owner (Bug Class #46 — collision-by-set-overload). Populated by
        # `EnergyCoordinator._apply_dp_transition` when the drain-precedence
        # state machine enters TRANSITIONED and requires an EVSE pause; the
        # carry-over guard in `determine_actions` (~:558) treats it as a
        # peer of the existing battery-protection owners (never pre-empted
        # by TOU ensure-on). Owner tag "dp" is claimed via
        # `_claim_pause_dispatch_owner` at the actuation entry-point. Pruned
        # in `_prune_removed_evses` alongside sibling sets.
        self._paused_by_dp: set[str] = set()
        # v4.5.0 D4: compound-load protection — pause EVSEs while arbitrage
        # is grid-charging. Solo battery 20 kW (~83A) is within main breaker;
        # battery + EV (7.4 kW) + house base (~5 kW) ≈ 134A is the panel-
        # stress scenario. This pattern (`_paused_by_<reason>` set with
        # precedence rules) is what v4.7.x B5 will extend to appliances.
        self._paused_by_arbitrage: set[str] = set()
        # load-shedding-correctness D1: dedicated pause-owner for the load-
        # shed EV tier (Bug Class #46 — collision-by-set-overload, see
        # `project_load_shedding_audit_backlog.md`). Previously the load-
        # shed cascade mutated `_paused_by_us` (shared with TOU), so during
        # peak/mid_peak the activate guard was a no-op (TOU already claimed
        # it) and de-escalation could spuriously discard TOU's pause →
        # blast-on into mid_peak. Mirrors the v5.3.9 arbitrage pattern of
        # giving each owner its own set. No side-map (only one shed intent).
        self._paused_by_load_shed: set[str] = set()
        # load-shedding-correctness fix-up C-HIGH-1: per-EVSE "was on at
        # shed-claim time" map. Release only turns the EVSE back on when
        # `was_on_at_shed=True` AND no other owner claims. A device that
        # was already off when load-shed proactively claimed it (operator
        # had it off, or manual-off during shed) must NOT be turned on
        # at release. Persisted in the bundle so it survives restart.
        self._load_shed_was_on_at_shed: dict[str, bool] = {}
        # arbitrage_solar_attainability_ladder D2: rung-label side-map.
        # Keyed by evse_id, values ∈ {"redirect", "breaker"}. Single source
        # of truth for pause membership remains `_paused_by_arbitrage`; this
        # map is *resume-policy metadata*. "redirect" = rung-1 (solar-redirect
        # pause, no grid charge commanded, fast resume when rung-0 recovers).
        # "breaker" = rung-2 (grid charge commanded, mandatory pause for
        # compound-load protection, sticky until phase exits CHARGE).
        self._arbitrage_pause_reason: dict[str, str] = {}
        # EC-DEGRADED-DATA-POLICY-1 D2a — per-EVSE monotonic stamp of the
        # FIRST arbitrage-release refusal on an untrusted SOC tier. Cleared
        # on any trusted call and on release. RAM-only: after a restart the
        # clock restarts (= more holding, fail-safe).
        self._arb_release_refused_since: dict[str, float] = {}
        self._battery_drain_cooldown: dict[str, float] = {}  # evse_id → monotonic expiry
        # v4.2.19: Track power sensor unavailability for alerting
        self._power_sensor_unavail_count: dict[str, int] = {}  # evse_id → consecutive misses
        self._power_sensor_alerted: set[str] = set()  # evse_ids already alerted
        self._power_sensor_unavail_since: dict[str, str] = {}  # evse_id → ISO timestamp
        # v4.7.x D3: URA-side admin override — open 30-min force-charge window.
        # Non-None when override is active; UTC-aware datetime at which it expires.
        # Only settable via EVSEForceChargeButton; never from HA UI directly.
        self._force_charge_until: datetime | None = None

        # v<next> WS2 D1.3: proactive off-peak hold set.
        # When the off-peak branch of determine_actions decides to ensure-on
        # an EVSE, the EVSE ID is added here. This is intent-state: it does
        # NOT re-derive on restart (unlike grid_cap / drain which re-evaluate
        # from their inputs every tick), so it MUST be persisted (D1.3 KV
        # save in `_save_evse_state`, restore in `_restore_evse_state`).
        # The set is pruned in `_prune_removed_evses` alongside the other
        # six tracking sets, and discarded on transition out of off-peak
        # (peak branch + excess-solar peak-clear).
        self._proactive_offpeak_holds: set[str] = set()

        # v4.7.6 D1: Hybrid manual-override detection state.
        # _pause_dispatch_ts[evse_id] = monotonic() at the moment URA dispatched
        # switch.turn_off. _observed_off_since_pause[evse_id] flips False → True
        # the first decision tick after dispatch where URA reads is_on=False.
        # Both reset on EVPool init (no DB persistence — Bug Class #7 mitigation
        # explicitly documented; monotonic resets on HA restart anyway).
        self._pause_dispatch_ts: dict[str, float] = {}
        self._observed_off_since_pause: dict[str, bool] = {}
        # v4.7.6 fix-up A-H2 / A-H3: reference-counted dispatch ownership.
        # When drain pauses, "battery_drain" is added; when fill-priority
        # pauses, "fill_priority" is added. Both rules share the same
        # _pause_dispatch_ts / _observed_off_since_pause entry — only when
        # ALL owners release do we wipe the tracking. Prevents handoff
        # clobber that broke manual-override detection on cross-rule
        # transitions (Review A findings A-H2 / A-H3).
        self._dispatch_owners: dict[str, set[str]] = {}

        # v4.7.6 D2: Fill-priority pause set — symmetric to drain.
        # When SOC < fill_priority_soc AND solar forecast healthy, URA pauses
        # EVSEs so the home battery fills first. Resume on SOC recovery or
        # forecast decay below safety margin.
        self._paused_by_fill_priority: set[str] = set()
        # EV-FILL-PRIORITY-SOC-CHATTER-1: re-pause latch. Set ONLY on a
        # SOC-reached terminal resume; while an id is latched fill-priority
        # does not re-pause it (the below-floor sweep pops it once SOC <
        # fill_priority_soc - band). Value = the fill_priority_soc it was
        # set under (a threshold change discharges it — review D-L1);
        # membership is the gate. RAM-only, NOT persisted, NOT an owner
        # declaration (never a peer hold, never in the classifier).
        self._recently_released_by_fill_priority: dict[str, float] = {}

        # v4.7.6 D4: Cache last computed fill-priority forecast-health flag,
        # surfaced as `fill_priority_solar_ok` on the EV status sensor.
        self._fill_priority_solar_ok: bool = False

        # EV-ARBITRAGE-RELEASE-IGNORES-FILL-PRIORITY-1: last fill-priority
        # evaluation's "battery-first hold wanted" verdict (not inert, SOC
        # below the fill target, forecast healthy, no force-charge). The
        # arbitrage release runs BEFORE fill-priority in the decision tick,
        # and fill-priority only claims chargers that are ON, so a car the
        # arbitrage hold kept OFF is never in `_paused_by_fill_priority`.
        # The release reads this to hand the car to fill-priority instead of
        # turning it on for one tick. Reset by the inert path and by
        # `release_all_fill_priority` (toggle OFF) so it cannot go stale.
        self._fill_priority_would_hold: bool = False

        # ==============================================================
        # Blind-window EVSE guard (see PLANNING_ec_blind_window_evse_guard.md)
        # --------------------------------------------------------------
        # Pause-owner set for EVSEs held OFF while the reserve write path
        # is unverifiable (Envoy blind + WV inconclusive). Peer of the
        # other battery-protection owners; participates in
        # `_stronger_peer_holds`, `_prune_removed_evses`, and the
        # `_save_evse_state` persistence blob.
        #
        # `_blind_window_entry_first_at`: monotonic() timestamp of the
        # first tick the entry predicate held; consumed by the debounce
        # (CONF_BLIND_WINDOW_ENTRY_DEBOUNCE_S). None when the predicate
        # is currently false.
        #
        # `_blind_window_epoch_started_at`: wall-clock of the current
        # epoch (a single epoch spans one contiguous outage). Reset to
        # None when the guard clears. Consumed by the max-defer bound
        # (CONF_BLIND_WINDOW_MAX_DEFER_MIN) so we hand off to
        # must-start-by when an outage exceeds the cap.
        #
        # `_blind_window_defers_this_epoch`: integer count for the
        # `blind_window_defers_this_epoch` observability attribute.
        # ==============================================================
        self._paused_by_blind_window: set[str] = set()
        self._blind_window_entry_first_at: float | None = None
        self._blind_window_epoch_started_at: datetime | None = None
        self._blind_window_defers_this_epoch: int = 0
        # Fix-up D-CRIT-2 (Batch 1) — pre-engaged restore flag. Set by
        # `mark_pre_engaged_from_restore()` when the restart handler
        # rehydrates a non-empty `_paused_by_blind_window` set with a
        # non-None restored epoch. Consumed by `_blind_window_guard_engaged`
        # to bypass the debounce on the first post-restart tick: the
        # outage was already debounced pre-restart (the set only got
        # persisted BECAUSE the guard had engaged), and re-arming the
        # debounce would cause the else-branch to drain membership,
        # producing a blind ensure-on flap.
        self._blind_window_pre_engaged: bool = False
        # Fix-up D-HIGH-3 (Batch 6) + D-F1/D-F2 (micro-batch 7) —
        # per-epoch liveness-ride authority.
        # When the DP must-start-by fire (or any other pressure release
        # path) grants a liveness release, the released EVSE MUST NOT be
        # re-captured by the pause leg on the very next tick. Prior to
        # this latch, the sequence was:
        #   t=0  must-start release: `_paused_by_blind_window.discard()`
        #         intended to fire but was missing, and even had it
        #         fired, the pause leg on t+1 would see is_on=True +
        #         envelope-deny + no ride authority → turn_off, and the
        #         DP must-start-by timer had already been cancelled →
        #         no retry → car stranded (D-HIGH-3).
        # This set is consumed by the pause leg's `will_pause` gate:
        # if `evse_id` is in this latch, the guard NEVER pauses this
        # EVSE within the current epoch, regardless of envelope state.
        # The excess-solar DROP leg (D-F1, micro-batch 7) also honors
        # the latch — a granted EVSE in `_excess_solar_active` is
        # SKIPPED during a DROP so it is neither turned off nor
        # re-added to `_paused_by_blind_window`.
        #
        # Accepted semantic (documented for future reviewers):
        #   * NEVER-PAUSE-THIS-EPOCH — once a pressure release grants
        #     ride authority for an evse_id, the guard treats that
        #     grant as absolute for the remainder of the current epoch.
        #     Envelope re-tightening within the epoch does NOT revoke
        #     it. The DP timer that WOULD have retried was cancelled
        #     by the release; overriding the grant mid-epoch would
        #     re-open the strand shape D-HIGH-3 closed.
        #
        # D-F2 accept-with-note (STALE LATCH CROSS-EPOCH, SELF-HEALS):
        #   * A restart that rehydrates the latch from KV then never
        #     re-engages the guard (Envoy stays healthy) leaves stale
        #     `_blind_window_liveness_ride` membership in RAM. This is
        #     ACCEPTED: without an active epoch there is no code path
        #     that consults the latch (the pause leg + excess-solar
        #     DROP only run when the guard is engaged), so a stale
        #     entry is inert. The FIRST time the guard engages after
        #     restart, the epoch-close path (raw predicate False in
        #     `_blind_window_guard_engaged`) clears the latch on the
        #     transition out of that new epoch — self-heal. Adding an
        #     eager clear on restart would risk stranding a car whose
        #     restart happened MID-outage (the latch is legitimate);
        #     the accepted path chose the safer default.
        # Cleared on epoch close (raw predicate False path in
        # `_blind_window_guard_engaged`). Persisted via `_save_evse_state`
        # so a mid-epoch restart carries the authority forward.
        self._blind_window_liveness_ride: set[str] = set()

        # v4.7.6 D1 #9: Prune stale entries on init (idempotent on cold boot).
        self._prune_removed_evses()

    def _stronger_peer_holds(self, evse_id: str) -> bool:
        """C-b8 (fix-up): shared strong-peer guard.

        Returns True iff `evse_id` is currently held by ANY of the five
        battery-protection / safety / arbitrage peer owners:
        `_paused_by_battery_drain`, `_paused_by_fill_priority`,
        `_paused_by_grid_cap`, `_paused_by_arbitrage`,
        `_paused_by_load_shed`. These outrank BOTH the TOU ensure-on
        proactive-turn-on path AND the excess-solar claim path (safer
        long-term than dual mutation tests — one helper, one truth).

        NOTE: `_paused_by_dp` is INTENTIONALLY excluded here. The two
        callers have different DP semantics:
          - TOU ensure-on adds `or evse_id in self._paused_by_dp` inline
            (DP always outranks proactive off-peak turn-on).
          - Excess-solar treats `_paused_by_dp` as *conditionally*
            yieldable (INV-YIELD-1 HOLD_ONLY-only claim); the DP check
            lives at that site.
        """
        # Phase-2 refactor: enumeration derived from EV_REGISTRY. The
        # OR-loop below is byte-equivalent to the pre-refactor inline
        # check (planning §1a peer_holds column: battery_drain, grid_cap,
        # arbitrage, load_shed, fill_priority, blind_window). `dp` and
        # intent-state owners are excluded via `peer_holds_member=False`
        # on their declarations — the two-site consultation semantics
        # documented above remain inline at those call sites.
        for decl in EV_REGISTRY.iter_peer_holds():
            if evse_id in getattr(self, decl.attr):
                return True
        return False

    # ------------------------------------------------------------------
    # Blind-window EVSE guard predicate + debounce + max-defer bound
    # (see PLANNING_ec_blind_window_evse_guard.md D1 + PROBE gates)
    # ------------------------------------------------------------------
    def _blind_window_entry_predicate(self, coord: Any) -> bool:
        """Raw entry predicate BEFORE debounce.

        Q3 ruling: use BOTH `envoy_available` (fast local) AND write-verify
        staleness on the reserve surface. False means the guard SHOULD NOT
        engage this tick (either Envoy is live OR the reserve write path is
        proveably verifiable).

        Fix-up B7 (Batch 5) — single per-tick truth via
        `blind_hold_active_snapshot()` on the coord. During a DP tick the
        snapshot is authoritative (guard sees the same value the DP tick
        acted on); outside a tick, the snapshot method falls back to the
        `blind_hold_active` property. Older coord stubs (test fixtures)
        without the snapshot method fall back to `blind_hold_active`
        directly. Backward-compatible: `_make_coord_stub` in the test
        file only exposes `blind_hold_active`, and getattr'ing the
        snapshot method with a fallback keeps those tests passing.
        """
        try:
            snapshot_reader = getattr(
                coord, "blind_hold_active_snapshot", None,
            )
            if callable(snapshot_reader):
                blind = snapshot_reader()
            else:
                blind = coord.blind_hold_active
            if not blind:
                return False
        except Exception:  # noqa: BLE001
            return False
        try:
            return not coord.reserve_write_verifiable()
        except Exception:  # noqa: BLE001
            # Fail-safe: verifier failure is not proof of a good write.
            return True

    def _blind_window_guard_engaged(self, coord: Any) -> bool:
        """Debounced entry predicate.

        Returns True only after `CONF_BLIND_WINDOW_ENTRY_DEBOUNCE_S`
        seconds of continuous raw-predicate truth (per D3 probe: 66% of
        Envoy outages are <2min; without a debounce the fail-safe pause
        leg would flap on 90-second blips). Also stamps the epoch
        start-time on first engagement so the max-defer bound is anchored
        to the outage's actual start.
        """
        from .energy_const import CONF_BLIND_WINDOW_ENTRY_DEBOUNCE_S
        import time
        raw = self._blind_window_entry_predicate(coord)
        if not raw:
            # Clear debounce + epoch. Any pre-existing pause set membership
            # is drained by caller (release path in determine_actions) —
            # the caller consults `_blind_window_entry_predicate` directly
            # to distinguish "raw=False (envoy back)" from "raw=True but
            # debounce pending" (fix-up D-CRIT-2 else-branch narrowing).
            self._blind_window_entry_first_at = None
            if self._blind_window_epoch_started_at is not None:
                _LOGGER.info(
                    "blind-window guard: cleared (defers this epoch=%d)",
                    self._blind_window_defers_this_epoch,
                )
                # Fix-up B5 (Batch 4) — clear the coord's per-(evse,
                # epoch) dedup set so the next real outage emits a fresh
                # row per EVSE. Called ONLY on the epoch-close path
                # (not on debounce-pending) so a transient blip does
                # not reset in-flight dedup state.
                _co = coord if coord is not None else getattr(
                    self, "_energy_coord", None,
                )
                if _co is not None:
                    try:
                        _co._reset_blind_window_defer_dedup()  # noqa: SLF001
                    except Exception:  # noqa: BLE001
                        _LOGGER.debug(
                            "reset defer dedup failed (swallowed)",
                            exc_info=True,
                        )
            self._blind_window_epoch_started_at = None
            self._blind_window_defers_this_epoch = 0
            # Fix-up D-CRIT-2: clear pre-engaged so the next real outage
            # debounces normally (only a restart-restored non-empty set
            # gets the debounce bypass).
            self._blind_window_pre_engaged = False
            # Fix-up D-HIGH-3 (Batch 6) — epoch close clears the ride
            # latch. A liveness-ride grant is scoped to ONE epoch; the
            # next epoch must debounce + evaluate afresh.
            if self._blind_window_liveness_ride:
                _LOGGER.info(
                    "blind-window guard: epoch clear — dropping ride "
                    "authority for %s",
                    sorted(self._blind_window_liveness_ride),
                )
                self._blind_window_liveness_ride.clear()
            return False
        # Fix-up D-CRIT-2 (Batch 1) — pre-engaged restore bypass. When the
        # restart handler rehydrated a non-empty pause set with a non-None
        # epoch, the outage was already debounced BEFORE the restart. The
        # persisted set is our proof; skip the fresh debounce so the very
        # first post-restart tick sees the guard as engaged and the
        # else-branch does NOT drain membership.
        if self._blind_window_pre_engaged:
            # One-shot: consume the flag. Subsequent ticks fall through to
            # the normal debounce-satisfied branch (epoch is already
            # populated from restore, so no re-stamp).
            self._blind_window_pre_engaged = False
            # Seed entry_first_at so subsequent ticks satisfy the debounce
            # elapsed check without another wait.
            if self._blind_window_entry_first_at is None:
                self._blind_window_entry_first_at = (
                    time.monotonic()
                    - float(CONF_BLIND_WINDOW_ENTRY_DEBOUNCE_S)
                    - 1.0
                )
            _LOGGER.info(
                "blind-window guard: engaged from restart-restore "
                "(pause set carried over, debounce bypassed)",
            )
            return True
        now_mono = time.monotonic()
        if self._blind_window_entry_first_at is None:
            self._blind_window_entry_first_at = now_mono
        elapsed = now_mono - self._blind_window_entry_first_at
        if elapsed < float(CONF_BLIND_WINDOW_ENTRY_DEBOUNCE_S):
            # Debounce still counting; do not engage.
            return False
        # Debounce satisfied — stamp epoch start-time if unset.
        if self._blind_window_epoch_started_at is None:
            try:
                from homeassistant.util import dt as dt_util
                self._blind_window_epoch_started_at = dt_util.utcnow()
            except Exception:  # noqa: BLE001
                self._blind_window_epoch_started_at = None
            _LOGGER.info(
                "blind-window guard: engaged (Envoy blind, reserve write "
                "unverifiable, debounce %ds satisfied)",
                int(CONF_BLIND_WINDOW_ENTRY_DEBOUNCE_S),
            )
        return True

    def grant_liveness_ride_authority(self, evse_id: str) -> None:
        """Fix-up D-HIGH-3 (Batch 6) — grant a per-epoch ride authority.

        Called by `EnergyCoordinator._apply_dp_must_start_release` (and
        any future pressure-release site routing through the liveness
        helper) IMMEDIATELY after the helper returns `release=True`.
        Semantics:
          * Membership in `_blind_window_liveness_ride` short-circuits
            the pause leg's `will_pause` gate to False for this evse_id
            for the remainder of the current epoch.
          * Also drops any existing `_paused_by_blind_window` membership
            so ownership matches the ride grant.
          * Cleared on epoch close.
        Idempotent + defensive.
        """
        self._blind_window_liveness_ride.add(evse_id)
        self._paused_by_blind_window.discard(evse_id)

    def mark_pre_engaged_from_restore(
        self, epoch_started_at: "datetime | None" = None,
    ) -> None:
        """Fix-up D-CRIT-2 (Batch 1) — mark the guard pre-engaged.

        Called from `EnergyCoordinator._restore_evse_state` immediately
        after rehydrating a non-empty `_paused_by_blind_window` set. Wires
        the persisted `_blind_window_epoch_started_at` (so the max-defer
        bound remains anchored to the outage's ACTUAL start, not the
        post-restart wall-clock — this also closes D-LOW-1) and flips the
        one-shot bypass flag consumed by `_blind_window_guard_engaged`.

        Idempotent: subsequent invocations without a fresh epoch will
        overwrite with None (defensive; caller should never do this).
        """
        self._blind_window_epoch_started_at = epoch_started_at
        self._blind_window_pre_engaged = True

    # ------------------------------------------------------------------
    # evse-charge-onset Rev 6 — onset knob + enable toggle + gate helper.
    # Rev-5 session-anchor machinery is REMOVED (D-B bounded window
    # computes hold state from `now` + onset alone). The `set_*` methods
    # are fanned out by `EnergyCoordinator.set_ev_charge_onset_*` to
    # BOTH EVChargerController and SmartPlugController so the two
    # release sites cannot drift.
    # ------------------------------------------------------------------
    def set_ev_charge_onset_enabled(self, value: bool) -> None:
        """Set the master enable for the overnight charge-onset gate.

        Rev-6 D-A: replaces the Rev-5 "blank onset = off" kill (the
        HA TimeSelector + `TimeEntity.set_value` both REJECT blank
        input, so that path was unreachable). When False, the gate
        collapses to byte-identical baseline
        (`overnight_release = battery_out_of_capacity`, no onset term).
        Persisted via the `EVChargeOnsetEnabledSwitch` (RestoreEntity)
        and via `entry.options[CONF_ENERGY_EVSE_CHARGE_ONSET_ENABLED]`
        (config-flow default). Fan-out point:
        `EnergyCoordinator.set_ev_charge_onset_enabled`.
        """
        old = self._ev_charge_onset_enabled
        self._ev_charge_onset_enabled = bool(value)
        if old != self._ev_charge_onset_enabled:
            _LOGGER.info(
                "EV charge-onset enable set to %s (was %s)",
                self._ev_charge_onset_enabled, old,
            )

    def set_ev_charge_onset_time(self, value: str | None) -> None:
        """Set the overnight charge-onset gate HH:MM.

        `value` = "HH:MM" ⇒ gate active; None/""/malformed ⇒ gate disabled
        (baseline byte-identical behavior: overnight
        `battery_out_of_capacity` releases immediately). Routed by
        `EnergyCoordinator.set_ev_charge_onset_time` (which fans out to
        both EV + plug controllers).
        """
        old = self._ev_charge_onset_time
        if not value:
            self._ev_charge_onset_time = None
        else:
            parsed = _parse_hhmm(value)
            self._ev_charge_onset_time = value if parsed is not None else None
        if old != self._ev_charge_onset_time:
            _LOGGER.info(
                "EV charge-onset time set to %r (was %r)",
                self._ev_charge_onset_time, old,
            )

    def _charge_on_or_defer(
        self,
        evse_id: str,
        switch_entity: str,
        now,
        enabled: bool,
        onset_str: str | None,
        must_start_by_min: int | None,
        *,
        bypass_onset: bool = False,
        proactive_log: bool = False,
    ) -> list[dict[str, Any]]:
        """v3 (funnel) — gated turn-on emission for a single EVSE.

        Returns [turn_on action] when the onset gate PERMITS (or bypass),
        else [] and marks `evse_id` onset-deferred. `now` is a tz-aware
        LOCAL `dt_util.now()` (HH:MM is wall-clock; None => fail-OPEN).
        `must_start_by_min` is threaded from the coord's
        `_dp_must_start_by_min` (int minutes-past-midnight, or None).

        `bypass_onset=True` — used by callers that route the "escape"
        emissions (must-start-by, force-charge, excess-solar). Those
        MUST NOT be held by the onset gate.

        `proactive_log=True` — plan D2 requires the "proactive off-peak
        turn-on" log to move INTO the funnel so a refused turn-on does
        not mislog. When True we emit either a PERMIT or a DEFER info
        line with distinct strings.

        Load-bearing invariant: an OFF, enabled charger inside the hold
        window with must_start_by not reached is left OFF and added to
        `_onset_deferred`. Union of the two controllers' sets is
        published by `binary_sensor.ura_ev_charge_onset_active`.
        """
        if not bypass_onset:
            onset_permits, must_start_by_reached = _evaluate_onset_gate(
                now, enabled, onset_str, _DEFAULT_ONSET_MAX_HOLD_H,
                must_start_by_min,
            )
            if not (onset_permits or must_start_by_reached):
                if not hasattr(self, "_onset_deferred"):
                    self._onset_deferred = set()
                self._onset_deferred.add(evse_id)
                if proactive_log:
                    _LOGGER.info(
                        "charge-onset: deferring proactive off-peak "
                        "turn-on for %s until onset %s",
                        evse_id, onset_str,
                    )
                else:
                    _LOGGER.info(
                        "charge-onset: deferring turn-on for %s until "
                        "onset %s",
                        evse_id, onset_str,
                    )
                _maybe_log_onset_edge(
                    self, self.hass, evse_id, "ev", "ensure_on",
                    "hold", "gate_refused", onset_str, now,
                )
                return []
        _od = getattr(self, "_onset_deferred", None)
        if _od is not None:
            _od.discard(evse_id)
        if proactive_log:
            _LOGGER.info(
                "EV: proactive off-peak turn-on for %s (onset permits)",
                evse_id,
            )
        # H2 fix: suppress ensure_on permit-edge log when bypass_onset=True.
        # Bypass callers (drain-release, force-charge, excess-solar) carry
        # no onset-gate information here (reason would literally be
        # "bypass_onset") AND those callers already emit their OWN drain_
        # release edge row. Logging both flips the (entity_id, "ensure_on")
        # cache back-and-forth every tick when a gated tick and a bypass
        # tick interleave — 2-3 rows/tick forever. Suppress here.
        if not bypass_onset:
            _release_reason = (
                "must_start_by"
                if locals().get('must_start_by_reached')
                else "onset_permits"
            )
            _maybe_log_onset_edge(
                self, self.hass, evse_id, "ev", "ensure_on",
                "permit", _release_reason, onset_str, now,
            )
        return [{
            "service": "switch.turn_on",
            "target": switch_entity,
            "data": {},
        }]

    def _blind_window_max_defer_exceeded(self) -> bool:
        """True when the current epoch has exceeded the max-defer bound.

        Per D3 probe: ~2-3 outages >30min per day; an unbounded defer would
        strand overnight EVSE charging. When exceeded, the guard yields to
        the DP must-start-by machinery (ensure-on paths proceed normally;
        the fail-safe pause leg still holds mid-charge unless the envelope
        proves SOC is safe).
        """
        from .energy_const import CONF_BLIND_WINDOW_MAX_DEFER_MIN
        cap = int(CONF_BLIND_WINDOW_MAX_DEFER_MIN)
        if cap <= 0:
            # Kill-switch: value 0 disables the defer (guard is a no-op).
            return True
        if self._blind_window_epoch_started_at is None:
            return False
        try:
            from homeassistant.util import dt as dt_util
            elapsed_min = (
                dt_util.utcnow() - self._blind_window_epoch_started_at
            ).total_seconds() / 60.0
        except Exception:  # noqa: BLE001
            return False
        return elapsed_min >= cap

    def _blind_window_envelope_permits_ride(
        self, coord: Any, drain_target_soc: int | None,
    ) -> bool:
        """Q1/Q4: mid-charge ride permission via the LKG envelope.

        Returns True iff the envelope's lower bound is >= the drain
        threshold — a bounded-uncertainty proof that SOC has not fallen
        below the guard's protection floor, so an already-on EVSE may
        legitimately ride. Also permits ride if D4 mains-export shows
        active grid export (battery-not-discharging from a non-Envoy
        source). Returns False when neither proof is available
        (default fail-safe: pause).
        """
        # D4 non-Envoy witness (Q1 branch a).
        try:
            exp = coord.mains_export_active()
        except Exception:  # noqa: BLE001
            exp = None
        if exp is True:
            return True
        # LKG envelope lower bound >= threshold (Q1 branch b / Q4).
        if drain_target_soc is None:
            return False
        try:
            env = coord.soc_envelope()
        except Exception:  # noqa: BLE001
            env = None
        if env is None:
            return False
        lower, _upper = env
        return lower >= float(drain_target_soc)

    def _get_evse_state(self, evse_id: str) -> dict[str, Any]:
        """Get current state of an EVSE.

        v4.2.19: Falls back to switch status attribute when power sensor
        is unavailable, so EV control remains functional.
        """
        config = self._evse.get(evse_id, {})
        switch_entity = config.get("switch", "")
        power_entity = config.get("power", "")

        switch_state = self.hass.states.get(switch_entity)
        power_state = self.hass.states.get(power_entity)

        is_on = switch_state.state == "on" if switch_state else False
        power = 0.0
        power_source = "unavailable"
        power_sensor_ok = (
            power_state is not None
            and power_state.state not in ("unknown", "unavailable")
        )
        if power_sensor_ok:
            power_source = "sensor"  # sensor responsive, even if non-numeric
            try:
                power = float(power_state.state)
                # v4.5.0 unit-consistency: EVSE_CHARGING_POWER_THRESHOLD is
                # in watts (100). Emporia reports W; Tesla Wall Connector
                # via some integrations reports kW. Normalize via the
                # entity's unit_of_measurement attribute. Same bug class
                # as v4.3.4 battery_power_w fix (Bug Class #30).
                uom = power_state.attributes.get("unit_of_measurement", "")
                if uom in ("kW", "kw"):
                    power *= 1000.0
            except (ValueError, TypeError):
                pass

        # Check charging status from switch attributes
        status = "unknown"
        if switch_state and switch_state.attributes:
            status = switch_state.attributes.get("status", "unknown")

        # Determine charging: prefer power sensor, fall back to switch status
        if power_source == "sensor":
            charging = power > EVSE_CHARGING_POWER_THRESHOLD
        elif is_on and status.lower() in ("charging",):
            # v4.2.19: Power sensor unavailable — use switch status as fallback
            charging = True
            power = float(EVSE_ESTIMATED_POWER_W)  # estimated draw for accounting
            power_source = "switch_status"
        else:
            charging = False

        return {
            "is_on": is_on,
            "power": power,
            "status": status,
            "charging": charging,
            "power_source": power_source,
        }

    # ------------------------------------------------------------------
    # v4.7.6 D1 — Per-EVSE config + lifecycle helpers
    # ------------------------------------------------------------------

    def _self_modulates_for(self, evse_id: str) -> bool:
        """Return True when this EVSE is marked self-modulating (Option A).

        When True, URA is the sole authority — manual-override detection is
        skipped and URA re-pauses every decision tick that conditions hold.
        Default False (Option B / smart manual-override detection).
        """
        cfg = self._evse.get(evse_id, {})
        try:
            return bool(cfg.get("self_modulates", False))
        except Exception:  # pragma: no cover — defensive
            return False

    def _clear_pause_dispatch_state(self, evse_id: str) -> None:
        """Drop the per-EVSE dispatch-tracking entries on resume/cooldown.

        Called whenever the EVSE leaves _paused_by_battery_drain or
        _paused_by_fill_priority. Idempotent.

        v4.7.6 fix-up A-H2 / A-H3: this unconditional wipe is the legacy
        callsite — kept for cooldown engagement and terminal-resume paths
        where the rule definitively no longer needs the tracking AND no
        other rule owns it. Use `_release_pause_dispatch_owner()` instead
        on cross-rule handoff branches to preserve the OTHER rule's
        dispatch state.
        """
        self._pause_dispatch_ts.pop(evse_id, None)
        self._observed_off_since_pause.pop(evse_id, None)
        self._dispatch_owners.pop(evse_id, None)

    def _claim_pause_dispatch_owner(self, evse_id: str, owner: str) -> None:
        """Mark `owner` as holding the dispatch tracking for `evse_id`.

        Idempotent: re-claims don't duplicate. Use at every pause-dispatch
        site so the owner-set accurately reflects which rules still need
        the shared `_pause_dispatch_ts` / `_observed_off_since_pause`.
        """
        owners = self._dispatch_owners.setdefault(evse_id, set())
        owners.add(owner)

    def _release_pause_dispatch_owner(self, evse_id: str, owner: str) -> None:
        """Release `owner`'s claim. Wipe tracking only when no owners remain.

        v4.7.6 fix-up A-H2 / A-H3 + A-M4 (peak-clear leak): if other rules
        still own the dispatch tracking, leave `_pause_dispatch_ts` and
        `_observed_off_since_pause` intact so their manual-override
        detection keeps working.
        """
        owners = self._dispatch_owners.get(evse_id)
        if owners is None:
            # Legacy / never-claimed path — fall back to full wipe.
            self._pause_dispatch_ts.pop(evse_id, None)
            self._observed_off_since_pause.pop(evse_id, None)
            return
        owners.discard(owner)
        if not owners:
            self._dispatch_owners.pop(evse_id, None)
            self._pause_dispatch_ts.pop(evse_id, None)
            self._observed_off_since_pause.pop(evse_id, None)

    def _prune_removed_evses(self) -> None:
        """Purge per-EVSE state for entries no longer configured.

        Without this, config-flow edits that remove an EVSE leak entries in
        _paused_by_*, _battery_drain_cooldown, _pause_dispatch_ts, etc.
        Called from __init__ (update_evse_config was removed; options edits rebuild via async_setup_entry).
        """
        known = set(self._evse.keys())
        # Phase-2 refactor: two-pass shape (sets, then dicts) preserved
        # verbatim (anomaly #2 in the phase-1 report). Enumeration
        # derived from EV_REGISTRY. Tier-1 follow-up cycle
        # ("load_shed prune fix + arbitrage reason-map invariant")
        # RETIRED the load-shed EV set + `_load_shed_was_on_at_shed`
        # companion-dict quirks — all three now participate in prune.
        for decl in EV_REGISTRY.iter_prune_sets():
            tracking_set: set = getattr(self, decl.attr)
            for evse_id in list(tracking_set):
                if evse_id not in known:
                    tracking_set.discard(evse_id)
        for decl in EV_REGISTRY.iter_prune_dicts():
            tracking_dict: dict = getattr(self, decl.attr)
            for evse_id in list(tracking_dict.keys()):
                if evse_id not in known:
                    tracking_dict.pop(evse_id, None)
        # EV-FILL-PRIORITY-SOC-CHATTER-1: prune the re-pause latch (not an
        # owner surface — kept inline). Defensive getattr for __new__ paths.
        _fp_latch = getattr(self, "_recently_released_by_fill_priority", None)
        if _fp_latch is not None:
            for evse_id in list(_fp_latch):
                if evse_id not in known:
                    _fp_latch.pop(evse_id, None)
        # Non-owner tracking set — kept inline (not an owner-set surface).
        for evse_id in list(self._power_sensor_alerted):
            if evse_id not in known:
                self._power_sensor_alerted.discard(evse_id)
        # v3 (funnel) — prune the onset-deferred set too. Defensive
        # getattr for test paths that bypass __init__ via __new__.
        _od = getattr(self, "_onset_deferred", None)
        if _od is not None:
            for evse_id in list(_od):
                if evse_id not in known:
                    _od.discard(evse_id)
        # Tier-1 follow-up cycle — arbitrage reason-map invariant:
        # `_arbitrage_pause_reason.keys() ⊆ _paused_by_arbitrage`.
        # Cheap defensive sweep so a future mismatched discard of the
        # set can never leave an orphaned reason key behind. Also
        # cleans reason keys the dict-prune pass above dropped from
        # `_paused_by_arbitrage` (belt-and-braces, no-op in the
        # steady state).
        self._enforce_arbitrage_reason_invariant()

    def _enforce_arbitrage_reason_invariant(self) -> None:
        """Ensure `_arbitrage_pause_reason.keys() ⊆ _paused_by_arbitrage`.

        Registry danger-spot #4: the reason map is a side channel to
        the pause set. Every legitimate write pairs them (see
        `determine_arbitrage_actions` add-side ~L2286 and release-side
        ~L2331), but a mismatched discard elsewhere would leak an
        orphaned reason. This sweep reconciles the invariant at construction (init-only prune cadence; runtime orphans persist until next restart and are diagnostically inert — sole consumer iterates the set, not the map).
        """
        orphans = [
            eid for eid in list(self._arbitrage_pause_reason.keys())
            if eid not in self._paused_by_arbitrage
        ]
        for eid in orphans:
            self._arbitrage_pause_reason.pop(eid, None)
            _LOGGER.debug(
                "arbitrage_pause_reason invariant: cleaned orphan key %s "
                "(not in _paused_by_arbitrage)", eid,
            )

    # v4.7.6 fix-up B-H1 / C-M1: `update_evse_config` was dead code — no
    # production caller. The canonical config-update path is HA's options-flow
    # reload (`hass.config_entries.async_reload`) which rebuilds EVPool from
    # scratch via `async_setup_entry`. Removed in v4.7.6 review fix-up to
    # avoid a footgun for future contributors. `_prune_removed_evses()` runs
    # in `__init__` and handles the equivalent state cleanup.

    def attach_coord(self, coord: Any) -> None:
        """Wire the owning EnergyCoordinator so the blind-window guard
        may consult its blind_hold_active / reserve_write_verifiable /
        soc_envelope / mains_export_active predicates without
        altering the `determine_actions(...)` public signature (which
        many production sibling controllers + test spies rely on).
        """
        self._energy_coord = coord

    def determine_actions(
        self,
        tou_period: str,
        grid_charge_on: bool = False,
        coord: Any = None,
    ) -> list[dict[str, Any]]:
        """Determine EV charger actions based on TOU period.

        v4.7.x D1: Strict TOU enforcement — the `_paused_by_us` short-circuit
        is removed so URA re-pauses idempotently each decision tick even if
        the user manually re-enabled the EVSE in HA.  Manual HA-side overrides
        are reversed within ≤5 min (one decision interval).  The excess-solar
        exception (already handled above this path) is unchanged.

        v4.7.x D3: `_force_charge_until` opens a timed admin-bypass window set
        exclusively via `EVSEForceChargeButton`.  When the window is active and
        unexpired, TOU pause is skipped for all EVSEs.  Auto-expires: once the
        current UTC time passes the stored timestamp, normal pausing resumes on
        the next tick.

        Fix-up B-CRIT-1 / B-HIGH-1 (breaker-safety resume-side guard):
        ``grid_charge_on`` — True when EITHER this tick's battery decision
        commands ``charge_from_grid=True`` OR the live grid switch is ON
        (hardware-derived, e.g. mid-charge reboot). When True, the off-peak
        ensure-on branch SKIPS the `switch.turn_on` AND claims the EVSE
        for ``_paused_by_arbitrage`` with the "breaker" label so the next
        breaker-pause chokepoint tick already finds the EV correctly
        owned. This is the second leg of the bidirectional breaker
        invariant: NO EV may be commanded ON while ``charge_from_grid``
        is commanded or ON.
        """
        # WIGTON-EVSE-EVIQO-1 (Table B per-owner gate): no rate plan → this
        # owner emits nothing and books no pause/claim it never made.
        if getattr(self, "_actuation_permitted", True) is False:
            return []
        from homeassistant.util import dt as dt_util

        actions: list[dict[str, Any]] = []

        # v4.7.x D3: check force-charge override (UTC-safe, Bug Class #11/#21)
        force_charge_active = False
        if self._force_charge_until is not None:
            now_utc = dt_util.utcnow()
            if now_utc < self._force_charge_until:
                force_charge_active = True
            else:
                _LOGGER.info("EV: force-charge override expired — resuming strict TOU")
                self._force_charge_until = None

        # EC leftovers D4: rank the PASSED period against the season's bottom
        # rate (literal peak/mid_peak fallback when it cannot be ranked).
        from .energy_tou import above_bottom_rate, season_at
        _tou_c = coord if coord is not None else getattr(
            self, "_energy_coord", None,
        )
        _tou = getattr(_tou_c, "_tou", None)
        _above_bottom = above_bottom_rate(
            _tou, season_at(_tou, _dt_util_now_or_none()), tou_period,
        )

        for evse_id, config in self._evse.items():
            switch_entity = config.get("switch", "")
            if not switch_entity:
                continue

            state = self._get_evse_state(evse_id)

            if _above_bottom:
                # B-MED-2 fix-up: clear stale proactive-hold bookkeeping FIRST,
                # before any `continue` short-circuit, so the hold-set can't
                # leak when excess_solar or force_charge wins the iteration.
                # Safe because no peak-period path wants the EVSE in the
                # hold set — the set is off-peak-intent only.
                self._proactive_offpeak_holds.discard(evse_id)
                # Skip if excess solar is actively charging this EVSE
                if evse_id in self._excess_solar_active:
                    continue
                # v4.7.x D3: Skip pause if admin force-charge override is active
                if force_charge_active:
                    _LOGGER.debug(
                        "EV: %s TOU pause bypassed — admin force-charge override active",
                        evse_id,
                    )
                    continue
                # v4.7.x D1: Re-pause idempotently — no `_paused_by_us` guard.
                # URA turns the switch off on every tick while peak/mid_peak is
                # active.  This defeats manual HA-side re-enables within one
                # decision cycle.
                if state["is_on"]:
                    actions.append({
                        "service": "switch.turn_off",
                        "target": switch_entity,
                        "data": {},
                    })
                    self._paused_by_us.add(evse_id)
                    _LOGGER.info("EV: pausing %s (%s TOU)", evse_id, tou_period)
            elif tou_period == "off_peak":
                # =====================================================
                # Row 2.5 — Blind-Window EVSE Guard
                # (see PLANNING_ec_blind_window_evse_guard.md D1 + INV-BW1)
                # -----------------------------------------------------
                # BEFORE any of the existing row-2..N chains: while SOC is
                # unresolved AND the reserve write path is unverifiable,
                # DEFER turn-on and PAUSE any already-on EVSE (fail-safe
                # leg — Q1). Row 2 force-charge preempts (INV-BW1 escape).
                # Debounce prevents flapping on sub-2-min Envoy blips
                # (66% of outages per D3 probe). Max-defer bound hands
                # off to must-start-by on long outages (~2-3/day > 30min).
                # =====================================================
                _bw_coord = coord if coord is not None else getattr(
                    self, "_energy_coord", None,
                )
                if _bw_coord is not None and not force_charge_active:
                    coord = _bw_coord  # for the block below
                    engaged = self._blind_window_guard_engaged(coord)
                    max_defer_exceeded = self._blind_window_max_defer_exceeded()
                    if engaged and not max_defer_exceeded:
                        # Fail-safe pause leg (Q1): pause mid-charge UNLESS
                        # the LKG envelope lower bound >= drain threshold
                        # OR mains-export active (battery not discharging).
                        # EC-SOC-LADDER-XVALIDATE-1 D2: route through the
                        # safe accessor so a live Number inversion cannot
                        # push the drain target below reserve_soc for the
                        # blind-window ride check.
                        drain_target = None
                        try:
                            _l_getter = getattr(
                                coord, "safely_ordered_ladder", None,
                            )
                            _l = _l_getter() if callable(_l_getter) else {}
                            _v = _l.get("ev_battery_drain_soc")
                            if _v is None:
                                _v = getattr(coord, "_ev_battery_drain_soc", None)
                            drain_target = int(_v or 0) or None
                        except Exception:  # noqa: BLE001
                            drain_target = None
                        ride_ok = self._blind_window_envelope_permits_ride(
                            coord, drain_target,
                        )
                        # Fix-up D-LOW-2 (Batch 5) — OWNERSHIP HONESTY.
                        # An EVSE that is ON with `ride_ok=True` is NOT
                        # being paused by the guard — it is being ridden.
                        # Adding it to `_paused_by_blind_window` was a lie
                        # about ownership that (a) confused the enumeration
                        # audit (a "paused-by" set with unpaused members),
                        # (b) leaked persistence rows (`_save_evse_state`
                        # writes the set verbatim; restart would restore a
                        # bogus pause for an EVSE the operator was actively
                        # allowing to ride), and (c) triggered dedup-defer
                        # log rows that don't reflect real defers.
                        # Only claim membership when we're actually pausing.
                        will_pause = (state["is_on"] and not ride_ok) or (
                            not state["is_on"]
                        )
                        # Fix-up D-HIGH-3 (Batch 6) — LIVENESS RIDE AUTHORITY.
                        # If a pressure release path has granted a
                        # per-epoch ride authority for this EVSE, the
                        # guard MUST NOT pause it — regardless of
                        # envelope state — for the remainder of the
                        # epoch. The DP must-start-by fire (or a future
                        # pressure-release site) had legitimate car-
                        # charge liveness authority to override the
                        # guard; re-capturing on the very next tick
                        # would strand the car (the DP timer is already
                        # cancelled by the release, so no retry driver
                        # would re-force the ON state).
                        if evse_id in self._blind_window_liveness_ride:
                            will_pause = False
                        if will_pause and evse_id not in self._paused_by_blind_window:
                            self._paused_by_blind_window.add(evse_id)
                            self._proactive_offpeak_holds.discard(evse_id)
                        elif not will_pause and evse_id in self._paused_by_blind_window:
                            # A prior tick paused this EVSE; ride_ok now
                            # permits ride. Drop the stale claim so the
                            # ownership set matches reality.
                            self._paused_by_blind_window.discard(evse_id)
                        # Fix-up B5 (Batch 4) + D-LOW-2 gating — INV-BW1
                        # defer log only fires when we're actually
                        # deferring (pausing or refusing ensure-on).
                        # Ownership honesty: a riding EVSE is not being
                        # deferred, so it does not produce a defer row.
                        if will_pause:
                            try:
                                first_this_epoch = (
                                    coord.maybe_log_blind_window_defer(evse_id)
                                )
                            except Exception:  # noqa: BLE001
                                first_this_epoch = False
                            if first_this_epoch:
                                self._blind_window_defers_this_epoch += 1
                        if state["is_on"] and not ride_ok and will_pause:
                            # Fix-up D-HIGH-3 (Batch 6) — gate the actual
                            # turn_off on `will_pause` so a ride-authority
                            # grant fully suppresses the pause action
                            # (not just the peer-set claim). Without this
                            # extra clause, the just-released EVSE would
                            # get turn_off dispatched on the very next
                            # tick and the D-HIGH-3 sequence would fail.
                            actions.append({
                                "service": "switch.turn_off",
                                "target": switch_entity,
                                "data": {},
                            })
                            _LOGGER.info(
                                "blind-window guard: pausing %s "
                                "(Envoy blind, reserve write unverifiable)",
                                evse_id,
                            )
                        elif not state["is_on"]:
                            _LOGGER.info(
                                "blind-window guard: deferring ensure-on for %s",
                                evse_id,
                            )
                        # B5 dedup: the counter was incremented above ONLY
                        # on the first-defer-this-epoch path. Do NOT
                        # increment again here (previous unconditional
                        # increment removed).
                        continue
                    elif engaged and max_defer_exceeded:
                        # Fix-up D-MED-2 (Batch 6) — cap<=0 short-circuit.
                        # `CONF_BLIND_WINDOW_MAX_DEFER_MIN <= 0` is the
                        # documented kill-switch: the guard's defer/pause
                        # is disabled entirely, meaning the liveness helper
                        # should NOT be consulted (there is no "yield"
                        # to record — the guard was never armed for this
                        # tick's defer decision). Skip the helper, drop
                        # membership, and fall through to normal off-peak
                        # ensure-on semantics.
                        from .energy_const import CONF_BLIND_WINDOW_MAX_DEFER_MIN
                        _cap_disabled = int(CONF_BLIND_WINDOW_MAX_DEFER_MIN) <= 0
                        # Fix-up D-HIGH-2 + D-MED-2 (Batch 4) — route
                        # max-defer expiry through the explicit liveness-
                        # release helper. `has_pressure=False`: max-defer
                        # is a TIME-based yield, not a car-charge liveness
                        # deadline. The helper consults the envelope and
                        # writes a decision_log row for both outcomes,
                        # so the release is never silent.
                        release_ok = True
                        _bw_coord_ref = coord if coord is not None else getattr(
                            self, "_energy_coord", None,
                        )
                        if not _cap_disabled and _bw_coord_ref is not None:
                            try:
                                release_ok = _bw_coord_ref.blind_window_liveness_release(
                                    evse_id, reason="max_defer_exceeded",
                                    has_pressure=False,
                                )
                            except Exception:  # noqa: BLE001
                                # Fail-safe: if the helper raises, prefer
                                # HOLDING pause (silent ensure-on = the
                                # exact bug D-HIGH-2 closed).
                                release_ok = False
                        # cap<=0 => release_ok stays True, helper skipped.
                        if not release_ok:
                            # Envelope proved SOC is below drain threshold
                            # AND we have no must-start-by pressure. Keep
                            # the pause; the DP machinery's own timer will
                            # ultimately fire (which routes through the
                            # helper with pressure=True). Log with the
                            # dedup path so we don't spam per-tick.
                            _LOGGER.info(
                                "blind-window guard: max-defer exceeded "
                                "for %s but envelope refuses release — "
                                "holding pause (waiting on must-start-by)",
                                evse_id,
                            )
                            continue
                        # Fix-up D-HIGH-3 (Batch 6) — max-defer expiry
                        # also grants a per-epoch ride authority (only
                        # when the helper was actually consulted and
                        # returned True; the cap<=0 short-circuit does
                        # NOT grant since the guard was never armed for
                        # this tick). Without the authority, the very
                        # next tick's pause leg would re-capture the
                        # EVSE (envelope may still deny) even though we
                        # just legitimately yielded.
                        if not _cap_disabled:
                            self._blind_window_liveness_ride.add(evse_id)
                        if evse_id in self._paused_by_blind_window:
                            self._paused_by_blind_window.discard(evse_id)
                            _LOGGER.info(
                                "blind-window guard: max-defer bound "
                                "exceeded for %s — yielding to must-start-by "
                                "(liveness helper permitted release, "
                                "ride authority granted)",
                                evse_id,
                            )
                    else:
                        # Fix-up D-CRIT-2 (Batch 1) — narrow drain gate.
                        # `_blind_window_guard_engaged` returning False has
                        # TWO causes:
                        #   (i) raw entry predicate is False (envoy back /
                        #       reserve write verifiable — the real "outage
                        #       ended" case), OR
                        #   (ii) raw is True but the debounce is still
                        #        counting (transient blip that may extend
                        #        into a real outage), OR the pre-engaged
                        #        one-shot was consumed on a prior tick and
                        #        state is briefly ambiguous.
                        # Only case (i) permits draining `_paused_by_blind_window`.
                        # Draining under (ii) would produce the blind
                        # ensure-on flap D-CRIT-2 called out: on the very
                        # next tick the guard re-engages (or force-charge
                        # gate reaches ensure-on) with a car we already
                        # explicitly paused.
                        raw_false = not self._blind_window_entry_predicate(coord)
                        if raw_false and evse_id in self._paused_by_blind_window:
                            self._paused_by_blind_window.discard(evse_id)

                # v<next> WS2 D2.1: off-peak ensure-on with guard precedence.
                #
                # Replaces the legacy resume-only rule (which only un-paused
                # URA's own _paused_by_us entries) with an *ensure-on with
                # precedence pre-check*. Why: a fresh plug-in overnight, or
                # the post-sunset hand-off from excess-solar, both leave the
                # EVSE in NO pause-set — and the legacy branch silently
                # no-op'd, so the car never charged by morning.
                #
                # Carry-over guards always win — battery protections must
                # not be pre-empted by TOU intent. If a guard fires NEWLY
                # this tick (so we turn ON here, then it fires AFTER us and
                # turns OFF), the user sees a single-tick on→off flap. This
                # is acceptable; the analogous excess-solar path
                # (`determine_excess_solar_actions` + downstream guards)
                # already permits the same flap shape today. Documenting
                # this here so a future reviewer doesn't mistake it for a
                # bug — actual no-flap protection on this tick comes from
                # the prior-tick carry-over check below.
                #
                # Force-charge is its own escape hatch (D2.3): when active
                # we skip the proactive-on claim so `_proactive_offpeak_holds`
                # doesn't gain membership for a charge that was authorized
                # for a different reason.

                # Fix-up B3 (Batch 2) — force-charge preempt drain.
                # `_stronger_peer_holds` now INCLUDES `_paused_by_blind_window`,
                # which means an EVSE the guard paused pre-force-charge
                # would still trigger the 2a peer-guard `continue` below
                # and force-charge could not preempt. Per INV-BW1 escape
                # hatch (row 2 force-charge is the sole authoritative
                # override), drain blind-window membership FIRST so row 2
                # authority actually reaches the ensure-on dispatch.
                # Force-charge does NOT drain other peer sets (drain /
                # fill-priority / grid-cap / arbitrage / load-shed) —
                # those retain their existing precedence. This is the
                # narrowest possible mutation to close the deadlock.
                if force_charge_active and evse_id in self._paused_by_blind_window:
                    self._paused_by_blind_window.discard(evse_id)
                    _LOGGER.info(
                        "blind-window guard: releasing %s to force-charge "
                        "(INV-BW1 escape hatch)",
                        evse_id,
                    )

                # 2a: carry-over guards (battery protections) win — don't
                # pre-empt the downstream rules; drop legacy _paused_by_us
                # bookkeeping and clear any stale proactive-hold claim so
                # the guard rule keeps the EVSE off.
                if (
                    # C-b8 (fix-up): shared five-peer guard extracted to
                    # `_stronger_peer_holds`; the DP check stays inline
                    # (proactive TOU turn-on ALWAYS defers to DP).
                    self._stronger_peer_holds(evse_id)
                    # EVSE drain-precedence (B2b-i): peer battery-protection
                    # owner. Force-charge is the sole authoritative override
                    # per plan §127 (interaction matrix row 1); TOU ensure-on
                    # must NEVER release a DP pause.
                    or evse_id in self._paused_by_dp
                ):
                    # load-shedding-correctness D1: load-shed is now a
                    # peer pause-owner — its carry-over wins over TOU
                    # ensure-on, exactly like arbitrage/drain/fill-priority.
                    self._paused_by_us.discard(evse_id)
                    self._proactive_offpeak_holds.discard(evse_id)
                    continue

                # Fix-up B-CRIT-1 / B-HIGH-1 (breaker-safety resume-side
                # guard). When the battery is currently commanding (or
                # the live switch shows) ``charge_from_grid=True``, do
                # NOT ensure-on. Force-claim the EVSE for arbitrage
                # under the "breaker" label so the resume-policy
                # (carry-over guard above on subsequent ticks) keeps it
                # off until grid charge ends. This is the post-restart
                # mid-charge recovery path: even with an empty
                # ``_paused_by_arbitrage`` set, ensure-on cannot turn
                # the EV on while hardware shows grid charging.
                if grid_charge_on:
                    self._paused_by_arbitrage.add(evse_id)
                    self._arbitrage_pause_reason[evse_id] = "breaker"
                    self._paused_by_us.discard(evse_id)
                    self._proactive_offpeak_holds.discard(evse_id)
                    # If the switch is currently ON (e.g. user manually
                    # enabled OR pre-restart state), command it OFF —
                    # the grid is already pulling 20 kW; an EV ON now
                    # is the compound-load breaker condition.
                    if state["is_on"]:
                        actions.append({
                            "service": "switch.turn_off",
                            "target": switch_entity,
                            "data": {},
                        })
                        _LOGGER.info(
                            "EV %s paused (breaker-safety: grid charge active)",
                            evse_id,
                        )
                    continue

                # 2b: force-charge already authorizes turn-on via its own
                # path (D3). Skip the proactive-on claim so the hold-set
                # cleanly reflects only TOU-driven holds.
                # B-LOW-4 fix-up: also clear any prior-tick hold (mirrors
                # the 2a carry-over-guard cleanup) so a stale hold doesn't
                # survive the force-charge window.
                if force_charge_active:
                    self._proactive_offpeak_holds.discard(evse_id)
                    continue

                # 2c: ensure-on. Re-issue turn_on idempotently each tick
                # (Bug Class #43 — intent-state, not a "we already did
                # this" short-circuit). If the user manually disables the
                # switch mid-off-peak, the next tick re-enforces.
                # v3 (funnel P0-#1) — routed through `_charge_on_or_defer`
                # so the onset gate can withhold the turn_on while the
                # hold window is open. `_onset_deferred` is reset on
                # both paths (is_on OR permit); the funnel adds only on
                # DEFER. Keeps `_proactive_offpeak_holds` bookkeeping
                # unchanged (funnel never reads switch state).
                if state["is_on"]:
                    # Reset the deferral if the charger is already on.
                    _od = getattr(self, "_onset_deferred", None)
                    if _od is not None:
                        _od.discard(evse_id)
                elif _soc_untrusted_start_refused(
                    self, evse_id, "ev", "offpeak_ensure_on",
                ):
                    # Untrusted SOC: no ensure-on this tick (re-issued
                    # idempotently every off-peak tick once trusted).
                    pass
                else:
                    coord = getattr(self, "_energy_coord", None)
                    ms_min = getattr(coord, "_dp_must_start_by_min", None)
                    _now_local = _dt_util_now_or_none()
                    actions.extend(self._charge_on_or_defer(
                        evse_id,
                        switch_entity,
                        _now_local,
                        getattr(self, "_ev_charge_onset_enabled", False),
                        getattr(self, "_ev_charge_onset_time", None),
                        ms_min,
                        proactive_log=True,
                    ))

                # 2d: claim the hold; drop legacy TOU bookkeeping (matches
                # the v4.7.x semantics where _paused_by_us tracks "we paused
                # it", and an off-peak proactive-on is the inverse intent).
                # B-LOW-3 fix-up: dual membership with `_excess_solar_active`
                # is intentional — both can be true off-peak. `_classify_evse`
                # resolves the human reason: excess_solar wins ("excess solar
                # (charging)") over proactive-on ("off-peak proactive
                # turn-on"); see precedence ordering in `_classify_evse`.
                self._proactive_offpeak_holds.add(evse_id)
                self._paused_by_us.discard(evse_id)
            else:
                # B-LOW-2 fix-up: unknown/empty TOU period — explicit safe
                # no-op (do not proactively turn-on or pause). The legacy
                # bare-`else` would have triggered proactive turn-on for
                # any unexpected period string. The supported values are
                # enforced by `EnergyTOUEngine._VALID_PERIODS` in
                # `energy_tou.py:37` ({"peak", "mid_peak", "off_peak"}),
                # so reaching this branch means upstream contract drift.
                continue

        return actions

    # -------------------------------------------------------------------------
    # v4.7.x D3: Admin force-charge override API
    # -------------------------------------------------------------------------

    @property
    def force_charge_until(self) -> datetime | None:
        """Return the UTC expiry of the current force-charge window, or None."""
        return self._force_charge_until

    def _is_force_charge_active(self) -> bool:
        """Return True when the admin force-charge window is currently active.

        v4.7.6 fix-up A-H1: precedence rule — Force-Charge > all URA pause
        rules (drain, fill-priority, grid-cap, arbitrage, TOU). When this is
        True, every pause method early-returns AND releases any current set
        membership so the EVSE can charge.

        Auto-expires: clears `_force_charge_until` on first expired check.
        """
        if self._force_charge_until is None:
            return False
        try:
            from homeassistant.util import dt as dt_util
            now_utc = dt_util.utcnow()
        except Exception:  # pragma: no cover — defensive
            return False
        if now_utc < self._force_charge_until:
            return True
        # Expired — clear so subsequent calls don't re-check.
        self._force_charge_until = None
        return False

    def set_force_charge_override(self, until: datetime) -> None:
        """Open (or extend) the force-charge window to `until` (UTC-aware).

        Idempotent: re-pressing the button replaces (not stacks) the window.
        The caller is responsible for supplying a UTC-aware datetime.
        """
        self._force_charge_until = until
        _LOGGER.info(
            "EV: force-charge override set until %s", until.isoformat()
        )

    def determine_excess_solar_actions(
        self,
        soc: float | None,
        remaining_forecast_kwh: float | None,
        tou_period: str,
        soc_threshold: int = 95,
        kwh_threshold: float = 5.0,
        dp_carrier_state: str | None = None,
        coord: Any = None,
    ) -> list[dict[str, Any]]:
        """Determine whether to turn on EVSEs for excess solar charging.

        Only during off-peak or mid-peak (never peak — battery needed).
        Conditions to activate: SOC >= threshold AND remaining forecast >= kwh threshold.

        `dp_carrier_state` is the value of `EnergyCoordinator._dp_carrier.state`
        (a `DPState` StrEnum value, so its `.value` matches the strings
        "hold_only" / "transitioned" / "must_start_forced" / etc.). The
        caller passes it as a plain string to keep this module free of a
        DP-module import (mirrors how `tou_period` / `soc` / `remaining`
        are already threaded in from the energy coordinator, NOT read
        via cross-module attribute).

        Sticky-DP yield (INV-YIELD-1 / INV-YIELD-2 — see
        docs/planning/PLANNING_dp_sticky_yields_to_excess_solar.md):
        an EVSE in `_paused_by_dp` is claimable by excess-solar IFF
        `dp_carrier_state == "hold_only"` (deferred-reversion orphan,
        no active BAEC transition). TRANSITIONED / MUST_START_FORCED /
        HOLD_PRE_EVAL / EVAL_TRANSITION never yield: an active drain
        transition MUST NOT be short-circuited by a mid-drain solar
        spike (would collapse the reserve the drain was engineered to
        build). When `dp_carrier_state is None` we conservatively refuse
        the yield (treat as not-HOLD_ONLY).
        """
        # WIGTON-EVSE-EVIQO-1 (Table B per-owner gate): no rate plan → this
        # owner emits nothing and books no pause/claim it never made.
        if getattr(self, "_actuation_permitted", True) is False:
            return []
        actions: list[dict[str, Any]] = []

        # Never during peak
        if tou_period == "peak":
            # Turn off any we activated
            for evse_id in list(self._excess_solar_active):
                config = self._evse.get(evse_id, {})
                switch_entity = config.get("switch", "")
                if switch_entity:
                    state = self._get_evse_state(evse_id)
                    if state["is_on"]:
                        actions.append({
                            "service": "switch.turn_off",
                            "target": switch_entity,
                            "data": {},
                        })
                        _LOGGER.info("Excess solar: turning off %s (peak period)", evse_id)
                self._excess_solar_active.discard(evse_id)
                # v<next> WS2 D2.2: also clear any proactive off-peak hold
                # claim — excess-solar peak-clear is a transition out of
                # off-peak intent.
                self._proactive_offpeak_holds.discard(evse_id)
            return actions

        # Blind-window guard for the excess-solar path (row 2.5 sibling).
        # When Envoy is blind + reserve write unverifiable, the caller
        # cannot trust `soc`. D4 fallback: if operator wired
        # `CONF_ENERGY_MAINS_EXPORT_ENTITY`, use export>threshold as the
        # Envoy-independent excess-solar signal; else defer.
        if coord is None:
            coord = getattr(self, "_energy_coord", None)
        if coord is not None:
            engaged = self._blind_window_guard_engaged(coord)
            max_defer_exceeded = self._blind_window_max_defer_exceeded()
            # Fix-up B4 (Batch 2) — guard-not-engaged drain (symmetric to
            # the off_peak else-branch narrowing D-CRIT-2 (c)). When the
            # RAW predicate is confirmed False (envoy back, reserve write
            # verifiable), drain any stale membership so a daytime recovery
            # allows the excess-solar claim path to proceed. Draining only
            # on raw-false (not on `not engaged`) preserves the debounce-
            # pending semantics: a transient blip must not drop membership.
            if not self._blind_window_entry_predicate(coord):
                # raw False => outage has ended (or never engaged).
                for _eid in list(self._paused_by_blind_window):
                    self._paused_by_blind_window.discard(_eid)
            if engaged and not max_defer_exceeded:
                # Fix-up C-HIGH-2 + D-MED-1 (Batch 3) — CONTINUE-permission
                # semantics for D4 witness.
                #
                # Previously the witness-True branch fell through to the
                # normal claim path. That leg was LIVE-UNREACHABLE (SOC is
                # None while blind → `conditions_met` False → no new
                # claims), and a test could only exercise it by feeding
                # impossible state (SOC + blind at once). The correct
                # semantic is narrower and testable:
                #
                #   * Guard engaged AND witness True AND envelope permits
                #     ride → an ALREADY-ACTIVE excess-solar EVSE may
                #     CONTINUE (we do NOT turn it off, we do NOT drain the
                #     claim, and we do NOT gain `_paused_by_blind_window`
                #     membership). New claims (EVSE not already in
                #     `_excess_solar_active`) remain refused — we return
                #     early so the normal claim path below cannot fire.
                #
                #   * Any other combination (witness None/False OR
                #     envelope denies) → fail-safe DROP leg: turn off any
                #     active excess-solar EVSE, drain the claim set, and
                #     add to `_paused_by_blind_window` so the guard's
                #     other precedence gates keep it off.
                try:
                    exp = coord.mains_export_active()
                except Exception:  # noqa: BLE001
                    exp = None
                # Envelope check for CONTINUE-permission — INDEPENDENT of
                # the witness (both conditions required per C-HIGH-2
                # ruling). We do NOT reuse `_blind_window_envelope_permits_ride`
                # here because that helper short-circuits True on witness
                # alone (a legitimate optimization for the off_peak
                # fail-safe ride leg where either signal suffices, but
                # wrong for CONTINUE-permission which requires BOTH).
                # EC-SOC-LADDER-XVALIDATE-1 D2: safe-accessor read; same
                # rationale as the fail-safe leg above.
                drain_target_for_ride = None
                try:
                    _l_getter2 = getattr(
                        coord, "safely_ordered_ladder", None,
                    )
                    _l2 = _l_getter2() if callable(_l_getter2) else {}
                    _v2 = _l2.get("ev_battery_drain_soc")
                    if _v2 is None:
                        _v2 = getattr(coord, "_ev_battery_drain_soc", None)
                    drain_target_for_ride = int(_v2 or 0) or None
                except Exception:  # noqa: BLE001
                    drain_target_for_ride = None
                envelope_ride_ok = False
                if drain_target_for_ride is not None:
                    try:
                        env_bounds = coord.soc_envelope()
                    except Exception:  # noqa: BLE001
                        env_bounds = None
                    if env_bounds is not None:
                        _lower, _upper = env_bounds
                        envelope_ride_ok = (
                            _lower >= float(drain_target_for_ride)
                        )
                # LKG wave 1 D2 — solar-envelope admit path for CONTINUE.
                # New decision path (behavior-adding). When the operator
                # HAS wired the mains-export entity, `exp` is True/False
                # and the pre-D2 gate stands (single source of truth). When
                # `exp is None` (entity unwired OR entity unavailable), we
                # previously always fell through to DROP — the CONTINUE
                # leg required a positive witness we didn't have.
                #
                # With D2 the bounded solar upper envelope (nameplate-
                # capped, LKG-anchored, tier-gated) can act as a fallback
                # witness: if the envelope UPPER bound at tier ≥
                # `lkg_bounded` is at least the drain target's equivalent
                # power (drain_target_pp × BATTERY_MAX_CHARGE_KW * 10 W/pp
                # is not quite right — instead use a conservative absolute
                # floor: 500 W. This is well below the ~3-4 kW an EVSE
                # draws while still proving "solar is producing enough to
                # meaningfully offset something"). Envelope tier `lkg_stale`
                # is deliberately EXCLUDED here — a stale envelope has
                # widened to full nameplate, giving no discriminating
                # power. Envelope None (expired / no LKG / live-present)
                # falls back to the pre-D2 exp-required semantics.
                #
                # Sites that MUST stay raw per plan §1.2:
                #   * attain/arbitrage ladder (bound_to_solar_horizon —
                #     Solcast-driven, not Envoy-blind);
                #   * observability attr emitters (must show raw None on
                #     stale so operator can distinguish live from projected).
                solar_env_admits = False
                if exp is None:
                    try:
                        s_env = coord.solar_production_w_envelope()
                    except Exception:  # noqa: BLE001
                        s_env = None
                    if s_env is not None:
                        # Fix-up A-HIGH-1: envelope now returns a 4-tuple
                        # (lo, hi, tier, stamped). The admit MUST gate on
                        # the STAMPED LKG value (real last production),
                        # NOT `hi` — `hi` widens toward nameplate with age
                        # regardless of what the array actually did, and
                        # would admit even off a stamped 0 W dusk reading.
                        # Envelope tier still gates freshness (fresh /
                        # lkg_bounded only; lkg_stale = no signal).
                        _slo, _shi, _stier, _sstamped = s_env
                        from .energy_const import (
                            SOLAR_ENVELOPE_ADMIT_FLOOR_W,
                        )
                        if (
                            _stier in ("fresh", "lkg_bounded")
                            and _sstamped >= float(
                                SOLAR_ENVELOPE_ADMIT_FLOOR_W
                            )
                        ):
                            solar_env_admits = True
                            _LOGGER.info(
                                "excess_solar CONTINUE admitted under "
                                "solar envelope tier=%s stamped=%.0f W "
                                "hi=%.0f W (mains-export witness "
                                "unavailable; SOC envelope gate still "
                                "enforced)",
                                _stier, _sstamped, _shi,
                            )
                continue_permission = (
                    (exp is True) or solar_env_admits
                ) and envelope_ride_ok
                if continue_permission:
                    # Active EVSEs continue; NEW claims still refused.
                    # Emit dedup-anchored defer row for each active EVSE
                    # (bounded per epoch by `maybe_log_blind_window_defer`).
                    for _active in self._excess_solar_active:
                        try:
                            _first = coord.maybe_log_blind_window_defer(_active)
                        except Exception:  # noqa: BLE001
                            _first = False
                        if _first:
                            self._blind_window_defers_this_epoch += 1
                        _LOGGER.debug(
                            "blind-window guard: permitting excess-solar "
                            "CONTINUE for %s (witness + envelope both ok)",
                            _active,
                        )
                    return actions
                # DROP leg — fail-safe pause.
                for evse_id in list(self._excess_solar_active):
                    # Fix-up D-F1 (micro-batch 7) — DROP leg MUST honor
                    # the per-epoch liveness ride latch. Restart-epoch-loss
                    # repro: mid-outage restart rehydrates
                    # `_blind_window_liveness_ride` from KV but the excess-
                    # solar DROP leg would still turn_off the granted EVSE
                    # AND re-add it to `_paused_by_blind_window`,
                    # stranding the car (mirror of the D-HIGH-3 shape on
                    # the excess-solar path). Skip granted EVSEs entirely.
                    if evse_id in self._blind_window_liveness_ride:
                        _LOGGER.debug(
                            "blind-window guard: DROP leg skipping %s "
                            "(ride authority granted this epoch)",
                            evse_id,
                        )
                        continue
                    config = self._evse.get(evse_id, {})
                    switch_entity = config.get("switch", "")
                    if switch_entity:
                        st = self._get_evse_state(evse_id)
                        if st["is_on"]:
                            actions.append({
                                "service": "switch.turn_off",
                                "target": switch_entity,
                                "data": {},
                            })
                            _LOGGER.info(
                                "blind-window guard: dropping excess-solar "
                                "claim on %s (Envoy blind, witness=%r, "
                                "envelope_ok=%s)",
                                evse_id, exp, envelope_ride_ok,
                            )
                    self._excess_solar_active.discard(evse_id)
                    self._paused_by_blind_window.add(evse_id)
                    try:
                        _first = coord.maybe_log_blind_window_defer(evse_id)
                    except Exception:  # noqa: BLE001
                        _first = False
                    if _first:
                        self._blind_window_defers_this_epoch += 1
                return actions

        conditions_met = (
            soc is not None
            and soc >= soc_threshold
            and remaining_forecast_kwh is not None
            and remaining_forecast_kwh >= kwh_threshold
        )

        if conditions_met:
            _LOGGER.debug(
                "Excess solar conditions met: SOC=%.0f%% >= %d, remaining=%.1f kWh >= %.1f",
                soc or 0, soc_threshold,
                remaining_forecast_kwh or 0, kwh_threshold,
            )
            # Turn on EVSEs — override TOU pause when battery is full + solar surplus
            for evse_id, config in self._evse.items():
                switch_entity = config.get("switch", "")
                if not switch_entity:
                    continue
                if evse_id in self._excess_solar_active:
                    continue  # Already on by us
                # v4.7.6 fix-up A-M1: defense-in-depth — excess-solar turn-on
                # must NOT re-enable an EVSE held by a stronger pause reason
                # (drain, fill-priority, grid-cap, arbitrage). TOU/`_paused_by_us`
                # is the only pause set that excess-solar legitimately claims
                # against (battery-full + solar-surplus is the design override).
                if self._stronger_peer_holds(evse_id):
                    # C-b8 (fix-up): shared five-peer guard. The DP
                    # sticky-yield check (INV-YIELD-1/2) lives BELOW —
                    # it is not a "stronger peer", it is a conditional
                    # yield target.
                    _LOGGER.debug(
                        "Excess solar: %s held by stronger pause reason — skipping",
                        evse_id,
                    )
                    continue
                # Session B2b-ii peer-skip, refined by the sticky-DP
                # yield (INV-YIELD-1/2). `_paused_by_dp` retains membership
                # under the sticky-defer branch of `_apply_dp_reversion`
                # even after the DP carrier collapses to HOLD_ONLY (no
                # active transition, waiting on non-off_peak TOU). In
                # that deferred-orphan case, excess-solar legitimately
                # claims the EVSE. TRANSITIONED / MUST_START_FORCED (and
                # the transitional HOLD_PRE_EVAL / EVAL_TRANSITION) remain
                # strictly protected — draining the house battery to the
                # drain target so night charging runs off-peak MUST NOT
                # be short-circuited by a mid-drain solar spike. See
                # docs/planning/PLANNING_dp_sticky_yields_to_excess_solar.md.
                _dp_yield_ok = (
                    evse_id in self._paused_by_dp
                    and dp_carrier_state == "hold_only"
                )
                if evse_id in self._paused_by_dp and not _dp_yield_ok:
                    _LOGGER.debug(
                        "Excess solar: %s held by stronger pause reason — skipping "
                        "(dp_carrier=%s)",
                        evse_id, dp_carrier_state,
                    )
                    continue
                # Untrusted SOC: no excess-solar claim/start (no membership
                # mutated; re-evaluated next tick).
                if _soc_untrusted_start_refused(
                    self, evse_id, "ev", "excess_solar",
                ):
                    continue
                # Claim EVSE from TOU pause if needed
                was_tou_paused = evse_id in self._paused_by_us
                if was_tou_paused:
                    self._paused_by_us.discard(evse_id)
                # INV-YIELD-1 atomic ownership handoff: mirror the
                # `_paused_by_us` claim above but drop the "dp" owner
                # instead. Runs BEFORE the dispatch append so there is
                # no ownerless gap — the four mutations (discard set,
                # release "dp" owner, add to _excess_solar_active,
                # append turn_on) happen synchronously (no await) so
                # no concurrent tick observes the EVSE with neither
                # owner nor claim. Persists on the next _save_evse_state
                # tick alongside the rest of the ownership blob.
                _yielded_from_dp = _dp_yield_ok
                if _yielded_from_dp:
                    self._paused_by_dp.discard(evse_id)
                    self._release_pause_dispatch_owner(evse_id, "dp")
                state = self._get_evse_state(evse_id)
                if not state["is_on"]:
                    actions.append({
                        "service": "switch.turn_on",
                        "target": switch_entity,
                        "data": {},
                    })
                    self._excess_solar_active.add(evse_id)
                    if _yielded_from_dp:
                        _LOGGER.info(
                            "excess solar: claimed %s from deferred DP hold "
                            "(dp_carrier=HOLD_ONLY, SOC=%.0f, remaining=%.1f kWh)",
                            evse_id, soc, remaining_forecast_kwh,
                        )
                    else:
                        _LOGGER.info(
                            "Excess solar: turning on %s (SOC=%.0f%%, remaining=%.1f kWh%s)",
                            evse_id, soc, remaining_forecast_kwh,
                            ", overriding TOU pause" if was_tou_paused else "",
                        )
                elif was_tou_paused:
                    # EVSE already on — just claim it
                    self._excess_solar_active.add(evse_id)
                    _LOGGER.info(
                        "Excess solar: claiming %s from TOU pause (already on)", evse_id,
                    )
                elif _yielded_from_dp:
                    # EVSE already on but we just took ownership from DP —
                    # complete the handoff by claiming into excess_solar
                    # so the ownership blob isn't left owner-less.
                    self._excess_solar_active.add(evse_id)
                    _LOGGER.info(
                        "excess solar: claimed %s from deferred DP hold "
                        "(already on, dp_carrier=HOLD_ONLY)",
                        evse_id,
                    )
        else:
            # Conditions no longer met — turn off only what we turned on
            for evse_id in list(self._excess_solar_active):
                config = self._evse.get(evse_id, {})
                switch_entity = config.get("switch", "")
                if switch_entity:
                    state = self._get_evse_state(evse_id)
                    if state["is_on"]:
                        actions.append({
                            "service": "switch.turn_off",
                            "target": switch_entity,
                            "data": {},
                        })
                        _LOGGER.info("Excess solar: turning off %s (conditions no longer met)", evse_id)
                self._excess_solar_active.discard(evse_id)

        return actions

    def determine_grid_cap_actions(
        self,
        net_power_kw: float,
        grid_cap_kw: float,
        hysteresis_kw: float = 1.0,
    ) -> list[dict[str, Any]]:
        """Pause/resume EVSEs based on grid import cap.

        Pauses charging EVSEs when net_power > grid_cap.
        Resumes when net_power < (grid_cap - hysteresis).
        Separate from TOU pausing — tracked independently.
        """
        # WIGTON-EVSE-EVIQO-1 (Table B per-owner gate): no rate plan → this
        # owner emits nothing and books no pause/claim it never made.
        if getattr(self, "_actuation_permitted", True) is False:
            return []
        actions: list[dict[str, Any]] = []

        for evse_id, config in self._evse.items():
            switch_entity = config.get("switch", "")
            if not switch_entity:
                continue
            state = self._get_evse_state(evse_id)

            if net_power_kw > grid_cap_kw:
                # Over cap — pause any charging EVSE not already capped
                if state["charging"] and evse_id not in self._paused_by_grid_cap:
                    actions.append({
                        "service": "switch.turn_off",
                        "target": switch_entity,
                        "data": {},
                    })
                    self._paused_by_grid_cap.add(evse_id)
                    _LOGGER.info(
                        "EV grid cap: pausing %s (grid=%.1f kW > cap=%.1f kW)",
                        evse_id, net_power_kw, grid_cap_kw,
                    )
            elif evse_id in self._paused_by_grid_cap:
                # Below cap minus hysteresis — resume
                if net_power_kw < (grid_cap_kw - hysteresis_kw):
                    # v4.2.17: Battery drain takes priority
                    # load-shedding-correctness fix-up A-HIGH-2:
                    # also defer to load_shed / fill_priority / arbitrage /
                    # us so grid-cap resume can't blast an EVSE on that
                    # any other owner still claims.
                    if (
                        evse_id in self._paused_by_battery_drain
                        or evse_id in self._paused_by_load_shed
                        or evse_id in self._paused_by_fill_priority
                        or evse_id in self._paused_by_arbitrage
                        or evse_id in self._paused_by_us
                        # D-HIGH-1 (Batch 2): blind-window guard is a peer
                        # battery-protection owner; grid-cap resume must
                        # NOT turn the EVSE on while the guard still
                        # claims it (blind ensure-on = D-CRIT-2 flap).
                        or evse_id in self._paused_by_blind_window
                    ):
                        self._paused_by_grid_cap.discard(evse_id)
                        _LOGGER.info(
                            "EV grid cap: clearing for %s (other pause owner active)",
                            evse_id,
                        )
                        continue
                    if not state["is_on"] and _soc_untrusted_start_refused(
                        self, evse_id, "ev", "grid_cap_release",
                    ):
                        continue  # untrusted SOC: keep grid-cap claim
                    if not state["is_on"]:
                        actions.append({
                            "service": "switch.turn_on",
                            "target": switch_entity,
                            "data": {},
                        })
                        _LOGGER.info(
                            "EV grid cap: resuming %s (grid=%.1f kW < %.1f kW)",
                            evse_id, net_power_kw, grid_cap_kw - hysteresis_kw,
                        )
                    self._paused_by_grid_cap.discard(evse_id)

        return actions

    def determine_battery_drain_actions(
        self,
        battery_power_w: float | None,
        battery_soc: float | None,
        soc_threshold: int,
        reserve_soc: int | None = None,
        solar_replenishing: bool = False,
        is_offpeak: bool = False,
        dp_forcing: bool = False,
        now_local: "datetime | None" = None,
        must_start_by_min: int | None = None,
        battery_power_unknown: bool = False,
    ) -> list[dict[str, Any]]:
        """Pause EVSEs draining the home battery. Resume on recovery.

        ENVOY-PRODUCTION-STALE-1 D4-D (clean-core fix-up 3):
        `battery_power_unknown` (default False, fresh-path byte-identical).
        When True, the CT read was rejected as stale — the LOAD-BEARING
        gate lives on `battery_ok` (used by `battery_out_of_capacity` and
        thus by `overnight_release`). Under a blind CT, `battery_ok=False`
        → `battery_out_of_capacity=False` → the reserve-floor release
        path does NOT drop an existing drain pause on a mis-read. The
        `daytime_release = soc_recovered` leg is intentionally
        battery-CT-independent (solar + SOC) and continues to fire under
        unknown. `dp_forcing` and `must_start_by_reached` (the onset
        gate's built-in 03:00 backstop) also continue to override the
        overnight-release gate — but they only fire when
        `battery_out_of_capacity` is True, which under unknown is False,
        so the drain pause is HELD across the stale window. The arming
        gap (a fresh pause cannot be armed under unknown) is accepted;
        real backstops are the hardware reserve (Enphase enforces the
        SOC floor) and CT recovery. Carded ENVOY-DRAIN-ARM-STALE-CT-1.

        Pauses when: EVSE is charging AND battery is discharging AND SOC < threshold.

        EV dead-band fix-up (Fix 2): `is_offpeak` gates the F substitution
        and the release-side sticky. When False (peak/mid_peak) the release
        semantics are pre-fix (release at static reserve+2) and the sticky
        is disabled — the drain pause must remain a hard backstop against
        deep discharge during expensive-grid windows.

        EV charge-start dead-band fix: the `reserve_soc` kwarg is repurposed
        as the **effective release floor** F = max(static reserve_soc,
        current_offpeak_drain_target()). Threaded by the caller from
        `BatteryStrategy` so the release gate reconciles with the
        drain-target the battery emitter is actually parking at. Before
        this fix, the release used the static reserve (10) while the
        battery parked at the higher drain target (e.g. 40 for
        `tomorrow=unknown`) → SOC never dropped low enough to trigger
        `battery_out_of_capacity` → EV silently starved overnight.
        Excellent solar (drain_target=10=reserve) is byte-identical.

        Release-side sticky (Operator D4 Option 1): once SOC is at/below the
        effective release floor F (within ±2% hysteresis), the pause gate
        does NOT re-engage even if the EV briefly discharges the battery
        (Enphase hold has ~5-15min lag). Prevents 1-tick oscillation at
        the floor where the drain rule has nothing left to protect.

        v4.7.6 D1: Refined resume gate.
          - `battery_out_of_capacity = battery_ok AND soc <= reserve_soc + 2`
            (we're at the reserve floor; capacity is exhausted — resume).
          - `soc_recovered = soc >= soc_threshold + 5` (solar recharge clear).
          - Replaces the old `battery_ok OR soc_recovered` which let a
            transient equilibrium (caused by URA's own pause) wrongly resume.
          - When `reserve_soc is None` (test paths, missing Enpower), only
            `soc_recovered` permits resume — safer than the legacy behavior.

        v4.7.6 D1: Hybrid `self_modulates` manual-override detection.
          - When `self_modulates=True` (Option A — smart EVSE with native
            solar/schedule mode): URA is sole authority. Re-pause every tick
            conditions hold. Cooldown branch skipped entirely.
          - When `self_modulates=False` (default / Option B): the manual-
            override branch fires ONLY when ALL hold:
              * evse_id in _paused_by_battery_drain
              * state.is_on=True
              * _observed_off_since_pause[evse_id] is True (we saw it off)
              * monotonic() - _pause_dispatch_ts[evse_id] > 30s grace
            Otherwise it's a stale state-cache read or an instant auto-resume
            and URA re-pauses idempotently.

        v4.7.6 D1: Idempotent re-pause — the `if not in _paused_by_battery_drain`
        short-circuit is dropped; URA re-dispatches `switch.turn_off` every
        tick the conditions are met. Mirrors the TOU pattern at lines 319-323.
        """
        # WIGTON-EVSE-EVIQO-1 (Table B per-owner gate): a battery owner —
        # needs a battery AND a rate plan; else no command, no bookkeeping.
        if (
            getattr(self, "_actuation_permitted", True) is False
            or getattr(self, "_battery_configured", True) is False
        ):
            return []
        actions: list[dict[str, Any]] = []
        now = _time.monotonic()

        # v4.7.6 fix-up A-H1: Force-Charge precedence. When the admin override
        # is active, drain MUST skip pause AND release any current ownership
        # so the EVSE can charge. Per Force-Charge contract: this is the
        # single authoritative override across all URA pause rules.
        force_charge_active = self._is_force_charge_active()

        for evse_id, config in self._evse.items():
            switch_entity = config.get("switch", "")
            if not switch_entity:
                continue
            # v4.7.6 fix-up A-H1: Force-Charge bypasses drain entirely.
            if force_charge_active:
                if evse_id in self._paused_by_battery_drain:
                    self._paused_by_battery_drain.discard(evse_id)
                    self._release_pause_dispatch_owner(evse_id, "battery_drain")
                    _LOGGER.info(
                        "EV battery drain: %s cleared — force-charge override active",
                        evse_id,
                    )
                continue
            state = self._get_evse_state(evse_id)

            # State-update on every tick: once we read is_on=False after
            # dispatch, mark observed_off so the manual-override branch can
            # legitimately fire later (Option B / self_modulates=False).
            if (
                evse_id in self._paused_by_battery_drain
                and state["is_on"] is False
                and self._observed_off_since_pause.get(evse_id) is False
            ):
                self._observed_off_since_pause[evse_id] = True

            self_modulates = self._self_modulates_for(evse_id)

            # Check cooldown (manual override protection) — Option B only.
            # Smart-EVSE (Option A) never engages cooldown because we never
            # interpret an external state change as a manual override.
            cooldown_expiry = self._battery_drain_cooldown.get(evse_id)
            if cooldown_expiry is not None:
                if now < cooldown_expiry:
                    continue  # In cooldown — don't re-pause
                self._battery_drain_cooldown.pop(evse_id, None)

            # v4.7.6 D1 hybrid manual-override branch (Option B only).
            # ALL of: paused-by-us, is_on=True, observed_off=True, grace expired.
            if not self_modulates and evse_id in self._paused_by_battery_drain and state["is_on"]:
                dispatch_ts = self._pause_dispatch_ts.get(evse_id)
                observed_off = self._observed_off_since_pause.get(evse_id, False)
                grace_expired = (
                    dispatch_ts is not None
                    and (now - dispatch_ts) > EV_PAUSE_DISPATCH_GRACE_SECONDS
                )
                if observed_off and grace_expired:
                    self._paused_by_battery_drain.discard(evse_id)
                    self._battery_drain_cooldown[evse_id] = now + EV_BATTERY_DRAIN_COOLDOWN_SECONDS
                    # v4.7.6 fix-up A-H2: release drain's claim only — if
                    # fill_priority still owns the dispatch tracking it stays.
                    self._release_pause_dispatch_owner(evse_id, "battery_drain")
                    _LOGGER.info(
                        "EV battery drain: %s turned on manually — cooldown %ds",
                        evse_id, EV_BATTERY_DRAIN_COOLDOWN_SECONDS,
                    )
                    continue
                # Else: dispatch lag OR instant auto-resume — fall through
                # to the pause-conditions check; URA may re-pause this tick.
                _LOGGER.debug(
                    "EV battery drain: %s is_on=True while paused — "
                    "observed_off=%s grace_expired=%s — falling through to re-pause check",
                    evse_id, observed_off, grace_expired,
                )

            battery_discharging = (
                battery_power_w is not None and battery_power_w < -100  # >100W discharge
            )
            soc_low = (
                battery_soc is not None and battery_soc < soc_threshold
            )
            # EV dead-band fix-up (Fix 3): BAND the sticky as F−2 ≤ SOC ≤ F+2
            # (the plan's ±2 hysteresis, not one-sided). Below F−2 the pause
            # MUST re-arm — if Enphase reserve-hold ever fails to catch, the
            # EV could otherwise drain the battery to 0. Fix 2: sticky only
            # active during off_peak (elsewhere the drain pause is a
            # hard backstop and must not be suppressed).
            in_sticky_band = (
                is_offpeak
                and battery_soc is not None
                and reserve_soc is not None
                and (reserve_soc - 2) <= battery_soc <= (reserve_soc + 2)
            )
            if (
                in_sticky_band
                and state["charging"]
                and battery_discharging
                and soc_low
                and not getattr(self, "_deadband_sticky_logged", False)
            ):
                # Fix 4: once-per-process INFO for band collapse observability.
                _LOGGER.info(
                    "EV drain sticky: suppressing re-pause of %s at floor "
                    "(SOC=%.0f%%, F=%d%%, band=F±2, is_offpeak=True) — "
                    "reserve hold will land within 5-15 min",
                    evse_id, battery_soc, reserve_soc,
                )
                self._deadband_sticky_logged = True

            if (
                state["charging"]
                and battery_discharging
                and soc_low
                and not in_sticky_band
            ):
                # v4.7.6 D1: Idempotent re-pause — re-dispatch every tick.
                # Mirrors the TOU pattern at lines 319-323.
                actions.append({
                    "service": "switch.turn_off",
                    "target": switch_entity,
                    "data": {},
                })
                self._paused_by_battery_drain.add(evse_id)
                # evse-charge-onset Rev 6 — no session-anchor stamp. The
                # bounded-window gate (`_evaluate_onset_gate`) computes
                # hold state from `now` + onset alone.
                # Re-stamp dispatch ts and reset observed_off on every
                # dispatch so the grace window is honored cycle-to-cycle.
                self._pause_dispatch_ts[evse_id] = now
                self._observed_off_since_pause[evse_id] = False
                # v4.7.6 fix-up A-H2: claim drain ownership of the shared
                # dispatch tracking. Released only via the handoff branches
                # below or `_release_pause_dispatch_owner` on terminal resume.
                self._claim_pause_dispatch_owner(evse_id, "battery_drain")
                _LOGGER.info(
                    "EV battery drain: pausing %s (battery=%.0fW, SOC=%.0f%% < %d%%)",
                    evse_id, battery_power_w, battery_soc, soc_threshold,
                )
            elif evse_id in self._paused_by_battery_drain:
                # v4.7.6 D1: Refined resume conditions.
                # 1. battery_out_of_capacity: battery_ok AND SOC <= reserve_soc + 2
                #    — we're at the reserve floor; can't reasonably wait longer.
                # 2. soc_recovered: SOC >= soc_threshold + 5% (solar recharge).
                # The legacy OR clause (`battery_ok or soc_recovered`) let a
                # transient equilibrium caused by URA's own pause resume the EV
                # mid-day; the refined gate prevents that flap.
                # ENVOY-PRODUCTION-STALE-1 D4-D LOAD-BEARING GATE. Under a
                # blind CT (`battery_power_w = None → battery_discharging = False`),
                # the pre-fix `battery_ok = not battery_discharging` returned
                # True → `battery_out_of_capacity` fired at reserve+2 →
                # existing drain pause DROPPED → real still-discharging
                # battery got drained further via EV load. Fix: `battery_ok`
                # is False under unknown → HOLD the pause. `daytime_release`
                # (soc_recovered, no CT dependency) still evaluates.
                battery_ok = (not battery_discharging) and not battery_power_unknown
                battery_out_of_capacity = (
                    battery_ok
                    and battery_soc is not None
                    and reserve_soc is not None
                    and battery_soc <= reserve_soc + 2
                )
                # evse-offpeak-fill-release D2: solar-gate the high-SOC release.
                # `soc_recovered = SOC >= soc_threshold+5` is a DAYTIME-solar
                # assumption ("solar refilled the battery, the EV can share").
                # At night (no solar) it wrongly lets the EV drain a high-SOC
                # battery (~85→79) — high L2-rate battery wear and NOT
                # guaranteed-grid. Gate it on solar ACTIVELY replenishing
                # (TIME-windowed `_expected_solar_surplus_pct` and/or live
                # `battery_power > +100W`, computed by the caller — NEVER raw
                # `solcast_remaining`, which is high all night and is the
                # original bug). At night the ONLY release is
                # `battery_out_of_capacity` (reserve) → overnight EV charge is
                # reserve-gated → guaranteed grid, sparing battery wear.
                soc_recovered = (
                    solar_replenishing
                    and battery_soc is not None
                    and battery_soc >= soc_threshold + 5
                )

                # evse-charge-onset Rev 6 — structural split preserved.
                # Daytime vs overnight are named LEGS with a SINGLE shared
                # body. Onset only gates `overnight_release`;
                # `daytime_release = soc_recovered` is byte-identical to
                # baseline. Do NOT distribute the AND across both legs.
                # Overnight gate = bounded HOLD WINDOW (see
                # `_evaluate_onset_gate` docstring): held only when
                # 0 < (next onset_instant - now) <= ONSET_MAX_HOLD_H.
                # `dp_forcing` (EV DP MUST_START_FORCED) and
                # `must_start_by_reached` (self-contained 03:00 backstop
                # for both tiers) each override the hold. Reason log
                # below is distinct so operators can tell apart onset
                # vs must-start-by vs dp_forcing vs soc_recovered.
                _now_local = now_local if now_local is not None else _dt_util_now_or_none()
                onset_permits, must_start_by_reached = _evaluate_onset_gate(
                    _now_local,
                    self._ev_charge_onset_enabled,
                    self._ev_charge_onset_time,
                    _DEFAULT_ONSET_MAX_HOLD_H,
                    must_start_by_min,
                )
                daytime_release = soc_recovered
                overnight_release = battery_out_of_capacity and (
                    onset_permits or dp_forcing or must_start_by_reached
                )
                # v3 fix-up D-MED-2 — when the OVERNIGHT leg is held by
                # onset (battery_out_of_capacity True but gate refused)
                # AND the daytime leg is not firing, mark the deferral
                # so `binary_sensor.ura_ev_charge_onset_active` reflects
                # the drain-site hold too. Daytime leg is INTENTIONALLY
                # ungated (baseline preservation); do not gate it.
                if (battery_out_of_capacity
                        and not overnight_release
                        and not daytime_release):
                    if not hasattr(self, "_onset_deferred"):
                        self._onset_deferred = set()
                    self._onset_deferred.add(evse_id)
                    _maybe_log_onset_edge(
                        self, self.hass, evse_id, "ev", "drain_release",
                        "hold", "gate_refused",
                        self._ev_charge_onset_time, _now_local,
                    )
                elif overnight_release or daytime_release:
                    _rel = ("must_start_by" if must_start_by_reached
                            else ("dp_forcing" if dp_forcing
                                  else ("onset_permits" if onset_permits
                                        else "soc_recovered")))
                    _maybe_log_onset_edge(
                        self, self.hass, evse_id, "ev", "drain_release",
                        "permit", _rel,
                        self._ev_charge_onset_time, _now_local,
                    )
                if daytime_release or overnight_release:
                    if not state["is_on"]:
                        # Don't resume if another pause reason is active.
                        # v4.7.6 fix-up A-H2: release drain's claim only —
                        # the receiving rule (fill_priority/us/...) may still
                        # own the dispatch tracking.
                        if (
                            evse_id in self._paused_by_grid_cap
                            or evse_id in self._paused_by_us
                            or evse_id in self._paused_by_arbitrage
                            or evse_id in self._paused_by_fill_priority
                            # D-HIGH-1 (Batch 2): blind-window guard peer.
                            or evse_id in self._paused_by_blind_window
                        ):
                            self._paused_by_battery_drain.discard(evse_id)
                            self._release_pause_dispatch_owner(
                                evse_id, "battery_drain",
                            )
                            _LOGGER.info(
                                "EV battery drain: clearing for %s (other pause active)",
                                evse_id,
                            )
                            continue
                        # Should-start-by deadline start (overnight leg
                        # forced by must-start-by / DP forcing) is EXEMPT
                        # from the untrusted-SOC refusal (ruling 10-04).
                        _sr_path = (
                            "should_start_by"
                            if (overnight_release
                                and (must_start_by_reached or dp_forcing))
                            else "drain_release"
                        )
                        if _soc_untrusted_start_refused(
                            self, evse_id, "ev", _sr_path,
                        ):
                            continue  # untrusted SOC: keep drain claim
                        # v3 (funnel P0-#4) — route through the funnel
                        # for one gate path. The onset check already ran
                        # inline above (drives `daytime_release` /
                        # `overnight_release` + the reason log), so we
                        # pass `bypass_onset=True` here — the funnel
                        # emits the turn_on and clears `_onset_deferred`.
                        actions.extend(self._charge_on_or_defer(
                            evse_id, switch_entity, _now_local,
                            self._ev_charge_onset_enabled,
                            self._ev_charge_onset_time,
                            must_start_by_min,
                            bypass_onset=True,
                        ))
                        # Rev 6 distinct reason log (A-LOW fix).
                        if daytime_release:
                            reason = "SOC recovered (daytime solar)"
                        elif dp_forcing:
                            reason = "DP MUST_START_FORCED"
                        elif must_start_by_reached:
                            reason = "must-start-by backstop"
                        elif onset_permits:
                            reason = "onset window permits (overnight)"
                        else:
                            reason = "battery out of capacity"  # unreachable
                        _LOGGER.info(
                            "EV battery drain: resuming %s (%s)", evse_id, reason,
                        )
                    self._paused_by_battery_drain.discard(evse_id)
                    # Terminal resume — drain is done. Release its claim;
                    # if no other owner remains, dispatch tracking is wiped.
                    self._release_pause_dispatch_owner(evse_id, "battery_drain")

        # evse-charge-onset Rev 6 — session close bookkeeping REMOVED.
        # No anchor state to clear.
        return actions

    # ------------------------------------------------------------------
    # v4.7.6 D2 — Fill-priority pause (primary rule)
    # ------------------------------------------------------------------

    def determine_fill_priority_actions(
        self,
        soc: float | None,
        remaining_forecast_kwh: float | None,
        tou_period: str,
        soc_threshold: int,
        excess_solar_kwh_threshold: float,
        safety_margin_kwh: float = DEFAULT_FILL_PRIORITY_SAFETY_MARGIN_KWH,
        peak_ahead: bool | None = None,
        is_daylight: bool | None = None,
        repause_band_pct: float | None = None,
    ) -> list[dict[str, Any]]:
        """Pause EVSEs so the home battery fills first when solar is healthy.

        Symmetric to drain-protection but BEFORE the battery actually drains:
        when SOC is below `soc_threshold` (default 80%) and the day's remaining
        solar forecast >= `excess_solar_kwh_threshold`, pause EV charging so
        the battery climbs to the fill threshold first.

        Resume when EITHER:
          - SOC >= soc_threshold (battery filled to target), OR
          - remaining_forecast_kwh < (excess_solar_kwh_threshold - safety_margin)
            (forecast no longer healthy enough to keep EV paused).

        evse-offpeak-fill-release D1: day/night-aware release (mirrors the
        battery strategy at energy_battery.py:2240/2883). Fill-priority is a
        DAYTIME-pre-peak battery-fill protection only; it must go inert in the
        cheap-grid night window so the EVs actually charge. The PHASE is
        TIME-anchored, never inferred from instantaneous PV:
          - `peak`    → release (TOU pause is canonical there). Unchanged.
          - `off_peak`→ release (NEW): the fixed cheap-grid window. Clear the
            hold and do NOT re-hold; the off_peak ensure-on then charges. This
            is cloud-proof (off_peak is a fixed TOU window, not a solar read).
          - `mid_peak`→ hold ONLY IF `peak_ahead` (a real peak is still ahead
            before the next off_peak — the pre-peak fill window). Post-peak
            mid_peak (no peak ahead) → release. `peak_ahead` is computed by the
            caller via `EnergyTOU.peak_ahead_before_offpeak(now)` — TIME only.
            When `peak_ahead is None` (no TOU engine wired / legacy harness),
            preserve the prior always-hold behavior so non-arbitrage setups
            are unaffected.

        Mirrors D1's hybrid `self_modulates` and idempotent re-pause patterns.
        Shares `_pause_dispatch_ts` / `_observed_off_since_pause` with drain —
        only one URA dispatch is pending at a time per EVSE.
        """
        # WIGTON-EVSE-EVIQO-1 (Table B per-owner gate): a battery owner —
        # needs a battery AND a rate plan; else no command, no bookkeeping.
        if (
            getattr(self, "_actuation_permitted", True) is False
            or getattr(self, "_battery_configured", True) is False
        ):
            return []
        actions: list[dict[str, Any]] = []
        now = _time.monotonic()

        # v4.7.6 fix-up A-H1: Force-Charge precedence.
        force_charge_active = self._is_force_charge_active()

        # Compute forecast-health flag and cache it for the EV charging sensor.
        forecast_healthy = (
            remaining_forecast_kwh is not None
            and remaining_forecast_kwh >= excess_solar_kwh_threshold
        )
        # v4.7.6 fix-up A-L4: include the boundary (`<=`) so the SOC-between-
        # threshold and forecast-at-exactly-margin edge does not strand the
        # EVSE in `_paused_by_fill_priority` for an extra tick.
        forecast_decayed = (
            remaining_forecast_kwh is not None
            and remaining_forecast_kwh <= (
                excess_solar_kwh_threshold - safety_margin_kwh
            )
        )
        self._fill_priority_solar_ok = bool(forecast_healthy)

        # evse-offpeak-fill-release D1 + fill-priority-daylight-restoration D1:
        # inert = release-and-don't-rehold. TIME-anchored (never PV):
        #   - peak: always inert (TOU pause canonical).
        #   - off_peak AND night (is_daylight is False): inert. Preserves the
        #     v5.5.5 cross-midnight off_peak-release fix (cars charge overnight
        #     on the cheap-grid window). `is_daylight is None` (helper raised /
        #     legacy harness with no kwarg) → preserve v5.5.5 always-inert-in-
        #     off_peak. NOTE: a sun.sun outage does NOT produce None here —
        #     `_daylight_bounds` substitutes the 07:00/19:00 fallback envelope
        #     and returns True/False; None only escapes on a genuine exception.
        #   - off_peak AND daylight (is_daylight is True): NOT inert. Restores
        #     pre-v5.5.5 daytime "battery-first" behavior for the summer
        #     morning off_peak slice (~07:00-14:00) where the previous proxy
        #     silently surrendered fill-priority.
        #   - mid_peak: inert when no peak is ahead before off_peak (post-peak).
        #     `peak_ahead is None` (legacy / no TOU engine) → NOT inert (hold).
        off_peak_inert = tou_period == "off_peak" and (is_daylight is not True)
        fill_priority_inert = (
            tou_period == "peak"
            or off_peak_inert
            or (tou_period == "mid_peak" and peak_ahead is False)
        )
        if fill_priority_inert:
            # Release every held EVSE and do NOT dispatch a re-hold. Let the
            # off_peak ensure-on / TOU / drain rules control the charger.
            # v4.7.6 fix-up A-M4: also release fill_priority's dispatch
            # ownership so a stale dispatch entry doesn't linger on the sensor
            # surface for an EVSE no rule still owns.
            self._fill_priority_would_hold = False
            for evse_id in list(self._paused_by_fill_priority):
                self._paused_by_fill_priority.discard(evse_id)
                self._release_pause_dispatch_owner(evse_id, "fill_priority")
            # EV-FILL-PRIORITY-SOC-CHATTER-1 D1: the inert window (peak /
            # off_peak-night / post-peak mid_peak) runs daily — it is the
            # daily discharge of the re-pause latch so the next fill
            # window's first pause is the legacy edge.
            for evse_id in list(self._recently_released_by_fill_priority):
                self._recently_released_by_fill_priority.pop(evse_id, None)
            return actions

        # EV-FILL-PRIORITY-SOC-CHATTER-1 D5: below-floor sweep — the SOLE
        # authority that releases a latch on SOC drop. Runs for every latched
        # id (ON or OFF) BEFORE the would-hold publish. Band read at CALL
        # time from the module attribute unless the kwarg overrides it.
        # band >= threshold floors at 0; a negative band puts the floor
        # above the threshold, which pops every latch whenever SOC <
        # threshold — i.e. legacy behaviour (plan §7).
        _band = (
            _energy_const.DEFAULT_FILL_PRIORITY_REPAUSE_HYSTERESIS_PCT
            if repause_band_pct is None else repause_band_pct
        )
        effective_floor = max(0, soc_threshold - _band)
        for evse_id in list(self._recently_released_by_fill_priority):
            if soc is not None and soc < effective_floor:
                self._recently_released_by_fill_priority.pop(evse_id, None)
            # Review D-L1: the latch value is the threshold it was set
            # under — an operator threshold change discharges it so the new
            # threshold's first pause is the legacy edge.
            elif (self._recently_released_by_fill_priority.get(evse_id)
                  != soc_threshold):
                self._recently_released_by_fill_priority.pop(evse_id, None)

        pause_conditions_global = (
            soc is not None
            and soc < soc_threshold
            and forecast_healthy
        )
        resume_soc_met = soc is not None and soc >= soc_threshold
        # EV-ARBITRAGE-RELEASE-IGNORES-FILL-PRIORITY-1: publish the verdict
        # for the (earlier-in-tick) arbitrage release to consult next tick.
        self._fill_priority_would_hold = bool(
            pause_conditions_global and not force_charge_active
        )

        for evse_id, config in self._evse.items():
            # EV-FILL-PRIORITY-SOC-CHATTER-1 D2: a peer-owner steal starts a
            # new session — drop the latch, then process normally.
            if evse_id in self._recently_released_by_fill_priority and (
                evse_id in self._paused_by_grid_cap
                or evse_id in self._paused_by_battery_drain
                or evse_id in self._paused_by_us
                or evse_id in self._paused_by_arbitrage
                or evse_id in self._paused_by_load_shed
                or evse_id in self._paused_by_blind_window
                or evse_id in self._paused_by_dp
                # Review A-HIGH-1: `_proactive_offpeak_holds` is NOT a peer
                # here — it is URA's own idempotent off-peak ensure-on claim
                # (re-made every off_peak tick), not a session steal.
            ):
                self._recently_released_by_fill_priority.pop(evse_id, None)
            switch_entity = config.get("switch", "")
            if not switch_entity:
                continue
            # v4.7.6 fix-up A-H1: Force-Charge bypasses fill-priority entirely.
            if force_charge_active:
                # EV-FILL-PRIORITY-SOC-CHATTER-1 D3: unconditional latch
                # reset (outside the FP-membership guard).
                self._recently_released_by_fill_priority.pop(evse_id, None)
                if evse_id in self._paused_by_fill_priority:
                    self._paused_by_fill_priority.discard(evse_id)
                    self._release_pause_dispatch_owner(evse_id, "fill_priority")
                    _LOGGER.info(
                        "EV fill-priority: %s cleared — force-charge override active",
                        evse_id,
                    )
                continue
            state = self._get_evse_state(evse_id)

            # Mirror D1 state-update for shared dispatch tracking.
            if (
                evse_id in self._paused_by_fill_priority
                and state["is_on"] is False
                and self._observed_off_since_pause.get(evse_id) is False
            ):
                self._observed_off_since_pause[evse_id] = True

            self_modulates = self._self_modulates_for(evse_id)

            # v4.7.6 D2 hybrid manual-override branch (Option B only).
            # No cooldown engagement here — fill-priority is informational/
            # opportunistic; drain protection retains the 1-h cooldown for
            # safety. We simply release the EVSE from the set on a real
            # manual override so it can re-charge if user insists.
            if not self_modulates and evse_id in self._paused_by_fill_priority and state["is_on"]:
                dispatch_ts = self._pause_dispatch_ts.get(evse_id)
                observed_off = self._observed_off_since_pause.get(evse_id, False)
                grace_expired = (
                    dispatch_ts is not None
                    and (now - dispatch_ts) > EV_PAUSE_DISPATCH_GRACE_SECONDS
                )
                if observed_off and grace_expired:
                    self._paused_by_fill_priority.discard(evse_id)
                    # v4.7.6 fix-up A-H3: release FP's claim only — if drain
                    # still owns the dispatch tracking it stays intact.
                    self._release_pause_dispatch_owner(evse_id, "fill_priority")
                    _LOGGER.info(
                        "EV fill-priority: %s turned on manually — releasing",
                        evse_id,
                    )
                    continue
                _LOGGER.debug(
                    "EV fill-priority: %s is_on=True while paused — "
                    "observed_off=%s grace_expired=%s — falling through",
                    evse_id, observed_off, grace_expired,
                )

            # Excess-solar-active interaction: belt-and-suspenders deferral.
            # If excess solar is firing (SOC≥excess_solar_soc≥95), pause_
            # conditions_global is already False (soc not < 80), but log it.
            if evse_id in self._excess_solar_active and pause_conditions_global:
                _LOGGER.debug(
                    "EV fill-priority: %s in excess_solar_active — deferring",
                    evse_id,
                )
                continue

            # EV-FILL-PRIORITY-SOC-CHATTER-1: pause gate ONLY — a latched id
            # is not re-paused (D5 owns the floor). The deferral above and
            # the would-hold publish keep the global verdict.
            if evse_id in self._recently_released_by_fill_priority:
                pause_this_tick = False
            else:
                pause_this_tick = pause_conditions_global
            if pause_this_tick and state["is_on"]:
                # v4.7.6 D2: idempotent re-pause every tick.
                actions.append({
                    "service": "switch.turn_off",
                    "target": switch_entity,
                    "data": {},
                })
                self._paused_by_fill_priority.add(evse_id)
                self._pause_dispatch_ts[evse_id] = now
                self._observed_off_since_pause[evse_id] = False
                # v4.7.6 fix-up A-H3: claim FP ownership of shared tracking.
                self._claim_pause_dispatch_owner(evse_id, "fill_priority")
                _LOGGER.info(
                    "EV fill-priority: pausing %s "
                    "(SOC=%.0f%% < %d%%, remaining=%.1f kWh >= %.1f)",
                    evse_id,
                    soc if soc is not None else -1,
                    soc_threshold,
                    remaining_forecast_kwh if remaining_forecast_kwh is not None else -1,
                    excess_solar_kwh_threshold,
                )
            elif evse_id in self._paused_by_fill_priority:
                if resume_soc_met or forecast_decayed:
                    # Don't resume if a stronger pause reason holds (mirrors
                    # the existing pattern at lines 595-600 in drain rule).
                    # v4.7.6 fix-up A-H3: release FP's claim only — drain's
                    # dispatch tracking remains intact.
                    if (
                        evse_id in self._paused_by_grid_cap
                        or evse_id in self._paused_by_battery_drain
                        or evse_id in self._paused_by_us
                        or evse_id in self._paused_by_arbitrage
                        or evse_id in self._paused_by_load_shed
                        # D-HIGH-1 (Batch 2): blind-window guard peer.
                        or evse_id in self._paused_by_blind_window
                    ):
                        self._paused_by_fill_priority.discard(evse_id)
                        self._release_pause_dispatch_owner(
                            evse_id, "fill_priority",
                        )
                        _LOGGER.info(
                            "EV fill-priority: clearing for %s (other pause active)",
                            evse_id,
                        )
                        continue
                    if not state["is_on"] and _soc_untrusted_start_refused(
                        self, evse_id, "ev", "fill_priority_release",
                    ):
                        continue  # untrusted SOC: keep FP claim
                    if not state["is_on"]:
                        # v3 fix-up D-HIGH-2 — route the FP resume turn-on
                        # (incl. the forecast_decayed dusk-grid leg) through
                        # the onset funnel. Same pattern as the ensure-on
                        # sites; surrounding FP logic unchanged.
                        coord = getattr(self, "_energy_coord", None)
                        ms_min = getattr(coord, "_dp_must_start_by_min", None)
                        _now_local = _dt_util_now_or_none()
                        actions.extend(self._charge_on_or_defer(
                            evse_id,
                            switch_entity,
                            _now_local,
                            getattr(self, "_ev_charge_onset_enabled", False),
                            getattr(self, "_ev_charge_onset_time", None),
                            ms_min,
                        ))
                        reason = (
                            "SOC reached fill target"
                            if resume_soc_met else "forecast decayed"
                        )
                        _LOGGER.info(
                            "EV fill-priority: resuming %s (%s)", evse_id, reason,
                        )
                    # EV-FILL-PRIORITY-SOC-CHATTER-1 producer: latch ONLY on
                    # the SOC-reached resume (forecast decay has its own band).
                    if resume_soc_met:
                        # Value = threshold latched under (Review D-L1).
                        self._recently_released_by_fill_priority[evse_id] = (
                            soc_threshold
                        )
                    self._paused_by_fill_priority.discard(evse_id)
                    # Terminal resume — release FP's claim. If no other owner
                    # remains, dispatch tracking is wiped.
                    self._release_pause_dispatch_owner(evse_id, "fill_priority")

        return actions

    def current_charging_load_w(self) -> float:
        """Sum the live `power` reads across all EVSEs currently `charging=True`.

        arbitrage_solar_attainability_ladder D1: used by BatteryStrategy's
        rung classifier to (a) decide whether rung-1 (solar redirect) is
        meaningful (no EV load → skip to rung-2), and (b) compute the
        counterfactual rate when an EV pause is contemplated/active.

        Returns watts. None per-EVSE reads degrade gracefully through the
        existing `_get_evse_state` fallback (sensor unavailable → estimated
        power if switch reports charging, else 0). A purely unavailable
        rail therefore reads 0, which causes rung-1 to be skipped — the
        SAFE behavior (we can't subtract a load we can't measure).
        """
        total_w = 0.0
        for evse_id in self._evse:
            try:
                state = self._get_evse_state(evse_id)
            except Exception:  # noqa: BLE001 — defensive: per-EVSE blip
                continue
            if state.get("charging"):
                p = state.get("power") or 0.0
                try:
                    total_w += float(p)
                except (TypeError, ValueError):
                    continue
        return total_w

    def determine_arbitrage_actions(
        self,
        arbitrage_charging: bool,
        tou_period: str,
        pause_reason: str | None = None,
        grid_charge_on: bool = False,
        soc_untrusted: bool = False,
        cfg_provably_off: bool = False,
    ) -> list[dict[str, Any]]:
        """v4.5.0 D4: pause/resume EVSEs based on arbitrage CHARGE phase.

        EC-DEGRADED-DATA-POLICY-1 D2a — ``soc_untrusted`` (captured by the
        coordinator right after ``determine_mode``, before the first await,
        and threaded here like ``grid_charge_on``): on an untrusted SOC
        tier the release loop KEEPS every arbitrage claim (I-1: no release
        on missing data). Discharge: after
        ``DEFAULT_ARB_RELEASE_UNTRUSTED_MAX_DEFER_MIN`` of continuous
        refusal, release is allowed ONLY when ``cfg_provably_off`` (write-
        leg CFG reads exactly ``off`` and the command ledger is not True —
        computed by the coordinator) AND ``grid_charge_on`` is False.
        Defaults keep legacy callers on today's behaviour.

        When arbitrage is grid-charging the battery (20 kW), running an
        EVSE concurrently can take a normal residential panel to ~134A
        on the main breaker (battery 20 kW + EV 7.4 kW + base ~5 kW).
        Solo battery is well within breaker capacity (~83A).

        Pause logic:
            arbitrage_charging=True →
                - For every EVSE that is ON and not already in
                  _paused_by_arbitrage: turn off + add to set.

        Resume logic (arbitrage_charging=False, i.e., phase exits CHARGE
        — typically into HOLD or DISCHARGE):
            - For every EVSE in _paused_by_arbitrage:
                * Remove from set.
                * Resume only if:
                  - TOU still allows EV charging (off_peak), AND
                  - No other pause reason holds (grid_cap / battery_drain /
                    paused_by_us / excess_solar isn't claiming).

        Mirrors the pattern that v4.7.x B5 will copy onto appliance controllers.
        """
        # WIGTON-EVSE-EVIQO-1 (Table B per-owner gate): a battery owner —
        # needs a battery AND a rate plan; else no command, no bookkeeping.
        if (
            getattr(self, "_actuation_permitted", True) is False
            or getattr(self, "_battery_configured", True) is False
        ):
            return []
        actions: list[dict[str, Any]] = []

        # D2a — the refusal clock measures CONTINUOUS untrusted refusal:
        # any call on a trusted tier resets it.
        if not soc_untrusted:
            self._arb_release_refused_since.clear()

        if arbitrage_charging:
            # arbitrage_solar_attainability_ladder D2 breaker-safety invariant:
            # whenever ANY arbitrage pause is requested (rung-1 redirect OR
            # rung-2 breaker), an explicit rung label MUST end up on the
            # side-map so the resume policy reads the correct semantics each
            # tick. Back-compat: legacy callers that pass arbitrage_charging
            # without a pause_reason are presumed to be on the rung-2 (CHARGE
            # phase) path — fail CLOSED to "breaker" so the EVs are paused
            # for compound-load protection, and so the breaker-safety
            # invariant is upheld even when the caller hasn't migrated to
            # the rung-aware API.
            if pause_reason is None:
                pause_reason = "breaker"
                _LOGGER.warning(
                    "determine_arbitrage_actions: pause_reason omitted; "
                    "defaulting to 'breaker' (fail-closed). Caller should "
                    "thread BatteryStrategy._arbitrage_intent.",
                )
            elif pause_reason not in ("redirect", "breaker"):
                raise AssertionError(
                    "determine_arbitrage_actions: pause_reason must be one "
                    f"of ('redirect', 'breaker'); got {pause_reason!r}"
                )
            for evse_id, config in self._evse.items():
                switch_entity = config.get("switch", "")
                if not switch_entity:
                    continue
                # Label is recorded each tick from the CURRENT rung intent.
                # Mid-CHARGE redirect→breaker flips are a silent label
                # update — no churn dispatch (already in the set short-
                # circuits below).
                self._arbitrage_pause_reason[evse_id] = pause_reason
                if evse_id in self._paused_by_arbitrage:
                    continue  # already paused
                state = self._get_evse_state(evse_id)
                if state["is_on"]:
                    actions.append({
                        "service": "switch.turn_off",
                        "target": switch_entity,
                        "data": {},
                    })
                    self._paused_by_arbitrage.add(evse_id)
                    _LOGGER.info(
                        "EV %s paused for arbitrage (%s)",
                        evse_id, pause_reason,
                    )
                else:
                    # Proactive claim: EVSE is currently off but gets
                    # added to the set so it can't auto-resume mid-cycle.
                    self._paused_by_arbitrage.add(evse_id)
                    _LOGGER.debug(
                        "EV %s claimed by arbitrage pause (%s, was already off)",
                        evse_id, pause_reason,
                    )
            return actions

        # arbitrage_charging=False — release any we held. The release fires
        # uniformly for both rung labels: at this point the caller has
        # decided NO arbitrage pause is wanted on this tick (rung-0 fired,
        # OR rung-2 phase exited CHARGE). The label is dropped together with
        # set membership.
        for evse_id in list(self._paused_by_arbitrage):
            # Fix-up B-CRIT-1 (resume-side guard). If hardware still
            # shows charge_from_grid ON, REFUSE to release / resume —
            # re-claim the EVSE under "breaker" and keep it paused.
            # Without this, a stale decision (e.g. mid-tick latch
            # release while the grid switch hasn't responded yet) could
            # turn the EV on under an active grid pull.
            if grid_charge_on:
                self._arbitrage_pause_reason[evse_id] = "breaker"
                _LOGGER.info(
                    "EV %s arbitrage release refused: grid charge still ON "
                    "(re-claimed as 'breaker')",
                    evse_id,
                )
                continue
            # EC-DEGRADED-DATA-POLICY-1 D2a — never release a protective
            # pause on missing data. Keep membership AND label; no debounce
            # (refusing to loosen takes effect on the first untrusted tick).
            if soc_untrusted:
                from .energy_const import (
                    DEFAULT_ARB_RELEASE_UNTRUSTED_MAX_DEFER_MIN,
                )
                _cap_min = int(DEFAULT_ARB_RELEASE_UNTRUSTED_MAX_DEFER_MIN)
                if _cap_min > 0:
                    _now_m = _arb_release_clock()
                    _since = self._arb_release_refused_since.get(evse_id)
                    if _since is None:
                        _since = _now_m
                        self._arb_release_refused_since[evse_id] = _now_m
                        _LOGGER.warning(
                            "EV %s arbitrage release REFUSED: battery level "
                            "untrusted (label=%s) — holding",
                            evse_id,
                            self._arbitrage_pause_reason.get(evse_id),
                        )
                    _elapsed_min = (_now_m - _since) / 60.0
                    if not (_elapsed_min >= _cap_min and cfg_provably_off):
                        continue
                    _LOGGER.warning(
                        "EV %s arbitrage release after %.0f min untrusted: "
                        "grid charge provably off — releasing",
                        evse_id, _elapsed_min,
                    )
            self._arb_release_refused_since.pop(evse_id, None)
            prior_label = self._arbitrage_pause_reason.pop(evse_id, None)
            self._paused_by_arbitrage.discard(evse_id)
            config = self._evse.get(evse_id, {})
            switch_entity = config.get("switch", "")
            if not switch_entity:
                continue
            # Resume only if TOU + other pause-reasons permit
            if tou_period != "off_peak":
                _LOGGER.info(
                    "EV %s arbitrage release (%s): TOU=%s — leaving paused",
                    evse_id, prior_label or "unknown", tou_period,
                )
                continue
            if (
                evse_id in self._paused_by_grid_cap
                or evse_id in self._paused_by_battery_drain
                or evse_id in self._paused_by_us
                or evse_id in self._paused_by_load_shed
                # D-HIGH-1 (Batch 2): blind-window guard peer.
                or evse_id in self._paused_by_blind_window
                # v3 fix-up D-HIGH-1 (arbitrage-vs-onset): if the charger
                # is onset-deferred (proactive off-peak hold set is the
                # membership marker for the ensure-on funnel's held
                # tick), arbitrage release MUST NOT turn it on inside
                # the onset hold window. Precedence-preserving one-line
                # peer add — no arbitrage decision changed.
                or evse_id in self._proactive_offpeak_holds
                # EV-ARBITRAGE-RELEASE-IGNORES-FILL-PRIORITY-1: fill-priority
                # peer (mirrors ensure-on's `_stronger_peer_holds`).
                or evse_id in self._paused_by_fill_priority
            ):
                _LOGGER.info(
                    "EV %s arbitrage release (%s): another pause reason holds — leaving paused",
                    evse_id, prior_label or "unknown",
                )
                continue
            state = self._get_evse_state(evse_id)
            # EV-ARBITRAGE-RELEASE-IGNORES-FILL-PRIORITY-1: grid charging
            # ended with the battery still below the fill target in a
            # fill-priority window. Fill-priority only claims chargers that
            # are ON, so it never claimed this one while arbitrage kept it
            # OFF. Hand the charger to fill-priority instead of turning it
            # on (which fill-priority would undo a moment later, and which
            # ensure-on would repeat next tick if nobody owned it).
            # Fill-priority's own resume turns it on at the fill target.
            if (
                not state["is_on"]
                and self._fill_priority_would_hold
                and not self._is_force_charge_active()
                # EV-FILL-PRIORITY-SOC-CHATTER-1: per-id latch peer term —
                # a latched charger is not handed off (siblings unaffected).
                and evse_id not in self._recently_released_by_fill_priority
            ):
                self._paused_by_fill_priority.add(evse_id)
                # Mirror the fill-priority pause bookkeeping so its manual-
                # override detection works (charger already observed OFF).
                self._pause_dispatch_ts[evse_id] = _time.monotonic()
                self._observed_off_since_pause[evse_id] = True
                self._claim_pause_dispatch_owner(evse_id, "fill_priority")
                _LOGGER.info(
                    "EV %s arbitrage release (%s): battery still below fill "
                    "target — handed to fill-priority, leaving paused",
                    evse_id, prior_label or "unknown",
                )
                continue
            if not state["is_on"]:
                actions.append({
                    "service": "switch.turn_on",
                    "target": switch_entity,
                    "data": {},
                })
                _LOGGER.info(
                    "EV %s resumed (arbitrage released, prior=%s)",
                    evse_id, prior_label or "unknown",
                )
        return actions

    def check_power_sensor_health(self) -> list[dict[str, str]]:
        """Check EVSE power sensor availability. Returns alerts to send.

        Called each decision cycle (~5 min). After 3 consecutive unavailable
        readings (~15 min), returns an alert dict for the coordinator to send
        via NM. Clears alert when sensor recovers.
        """
        from homeassistant.util import dt as dt_util
        alerts: list[dict[str, str]] = []
        for evse_id, config in self._evse.items():
            state = self._get_evse_state(evse_id)
            if state["power_source"] == "unavailable":
                count = self._power_sensor_unavail_count.get(evse_id, 0) + 1
                self._power_sensor_unavail_count[evse_id] = count
                # Record when unavailability started
                if evse_id not in self._power_sensor_unavail_since:
                    self._power_sensor_unavail_since[evse_id] = dt_util.utcnow().isoformat()
                if count == 3 and evse_id not in self._power_sensor_alerted:
                    power_entity = config.get("power", "unknown")
                    since = self._power_sensor_unavail_since.get(evse_id, "unknown")
                    alerts.append({
                        "evse_id": evse_id,
                        "power_entity": power_entity,
                        "message": (
                            f"EVSE {evse_id} power sensor ({power_entity}) has been "
                            f"unavailable since {since}. EV control using switch status "
                            f"fallback — charging detection is degraded."
                        ),
                    })
                    self._power_sensor_alerted.add(evse_id)
                    _LOGGER.warning(
                        "EVSE %s power sensor unavailable since %s (%d cycles) — using fallback",
                        evse_id, since, count,
                    )
            else:
                if evse_id in self._power_sensor_alerted:
                    since = self._power_sensor_unavail_since.get(evse_id, "unknown")
                    _LOGGER.info("EVSE %s power sensor recovered (was down since %s)", evse_id, since)
                    self._power_sensor_alerted.discard(evse_id)
                self._power_sensor_unavail_count[evse_id] = 0
                self._power_sensor_unavail_since.pop(evse_id, None)
        return alerts

    def get_status(
        self,
        fill_priority_target_soc: int | None = None,
        plug_status: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Return EV charging status for sensor.

        v4.7.6 D4: surfaces 7 new attrs — `paused_by_fill_priority`,
        `pause_reason_human`, `cooldowns`, `fill_priority_target_soc`,
        `fill_priority_solar_ok`, `evse_config`, `pause_dispatch_state`.

        v4.7.6 D6.3: when `plug_status` is passed (from EnergyCoordinator
        bridging SmartPlugController), L1 plug entries are merged as
        peer keys alongside EVSEs and included in ALL D4 attrs.
        """
        from homeassistant.util import dt as dt_util
        force_until_iso: str | None = None
        if self._force_charge_until is not None:
            now_utc = dt_util.utcnow()
            if now_utc < self._force_charge_until:
                force_until_iso = self._force_charge_until.isoformat()

        # Combined sets including L1 plug peers (D6.3). When plug_status is
        # provided, its `paused_by_*` lists are merged into the surfaced
        # totals so dashboards see a single keyspace.
        plug_status = plug_status or {}
        plug_paused_drain: list[str] = list(plug_status.get("paused_by_battery_drain", []))
        plug_paused_fp: list[str] = list(plug_status.get("paused_by_fill_priority", []))
        plug_paused_tou: list[str] = list(plug_status.get("paused_by_energy", []))

        status: dict[str, Any] = {
            "paused_by_energy": list(self._paused_by_us) + plug_paused_tou,
            "paused_by_grid_cap": list(self._paused_by_grid_cap),
            "paused_by_battery_drain": list(self._paused_by_battery_drain) + plug_paused_drain,
            # v4.5.0 D4: arbitrage compound-load mutual-exclusion set
            "paused_by_arbitrage": list(self._paused_by_arbitrage),
            # arbitrage_solar_attainability_ladder D2: per-EVSE rung-label
            # discriminator. {"<evse_id>": "redirect"|"breaker"}. Diagnostic
            # only — set membership above remains the canonical "is this
            # EVSE arbitrage-paused?" check.
            "paused_by_arbitrage_reasons": {
                evse_id: self._arbitrage_pause_reason.get(evse_id)
                for evse_id in self._paused_by_arbitrage
            },
            # v4.7.6 D4.1
            "paused_by_fill_priority": list(self._paused_by_fill_priority) + plug_paused_fp,
            "excess_solar_active": bool(self._excess_solar_active),
            "excess_solar_evses": list(self._excess_solar_active),
            # v4.7.x D3: admin override window (None = not active)
            "force_charge_until_iso": force_until_iso,
            # v4.7.6 D4.4 / D4.5
            "fill_priority_target_soc": (
                int(fill_priority_target_soc)
                if fill_priority_target_soc is not None else None
            ),
            "fill_priority_solar_ok": bool(self._fill_priority_solar_ok),
            # v<next> WS2 D3: proactive off-peak hold set — surfaces which
            # EVSEs URA is currently keeping on during off-peak. MUST be a
            # JSON-serializable list (HA serializes attrs to JSON over the
            # WebSocket; a `set` would raise TypeError).
            "proactive_offpeak_holds": list(self._proactive_offpeak_holds),
        }

        # v4.7.6 D4.3: cooldowns — surface _battery_drain_cooldown with
        # local-timezone formatted expiry (Bug Class #11). monotonic ts is
        # converted to wall-clock via now() + (expiry - monotonic_now).
        cooldowns: dict[str, dict[str, str]] = {}
        now_mono = _time.monotonic()
        now_local = dt_util.now()
        for evse_id, expiry_mono in self._battery_drain_cooldown.items():
            if expiry_mono > now_mono:
                delta = expiry_mono - now_mono
                expires_local = now_local + timedelta(seconds=delta)
                # v4.7.6 fix-up B-M2: use `%z` (numeric offset) instead of
                # `%Z` (timezone name) — `%Z` may render empty on HAOS where
                # tzdata abbreviations aren't populated. `%z` is always
                # populated for tz-aware datetimes.
                cooldowns[evse_id] = {
                    "expires": expires_local.strftime("%H:%M %z").strip(),
                    "reason": "manual_override_detected",
                }
        status["cooldowns"] = cooldowns

        # v4.7.6 D4.6: evse_config — surface configured self_modulates flag
        # plus the source (explicit vs default) so a user can see why URA
        # is or isn't honoring a manual switch flip.
        evse_config: dict[str, dict[str, Any]] = {}
        for evse_id, cfg in self._evse.items():
            explicit = "self_modulates" in (cfg or {})
            evse_config[evse_id] = {
                "self_modulates": self._self_modulates_for(evse_id),
                "source": "explicit" if explicit else "default",
            }
        # Merge L1 plug entries (D6.3 / D3.4 per-plug semantics).
        for plug_id, plug_cfg in plug_status.get("evse_config", {}).items():
            evse_config[plug_id] = plug_cfg
        status["evse_config"] = evse_config

        # v4.7.6 D4.7: pause_dispatch_state — last_dispatch + observed_off
        # + grace_expires. Only present for EVSEs with a recorded dispatch.
        pause_dispatch_state: dict[str, dict[str, Any]] = {}
        for evse_id, ts_mono in self._pause_dispatch_ts.items():
            delta = ts_mono - now_mono  # negative; dispatch in past
            last_dispatch_local = now_local + timedelta(seconds=delta)
            grace_expiry_local = (
                last_dispatch_local
                + timedelta(seconds=EV_PAUSE_DISPATCH_GRACE_SECONDS)
            )
            pause_dispatch_state[evse_id] = {
                "last_dispatch": last_dispatch_local.strftime("%H:%M:%S"),
                "observed_off": bool(self._observed_off_since_pause.get(evse_id, False)),
                "grace_expires": grace_expiry_local.strftime("%H:%M:%S"),
            }
        # Merge plug dispatch state if provided.
        for plug_id, dispatch_info in plug_status.get("pause_dispatch_state", {}).items():
            pause_dispatch_state[plug_id] = dispatch_info
        status["pause_dispatch_state"] = pause_dispatch_state

        # v4.7.6 fix-up A-M2: unified precedence helper for both
        # `energy_status` and `pause_reason_human`. The canonical order is
        # fill_priority > drain > grid_cap > arbitrage > TOU > excess_solar
        # > charging > idle > off. Returns a (status_token, human_message)
        # tuple so both sensor attrs are derived from one source of truth.
        target_pct = (
            int(fill_priority_target_soc)
            if fill_priority_target_soc is not None else None
        )
        # v4.7.6 fix-up C-H1: fall back to "configured" when target SOC kwarg
        # was not supplied, instead of rendering "target None%".
        target_str = f"{target_pct}%" if target_pct is not None else "configured target"
        fp_msg = f"holding for battery fill (target {target_str}, solar healthy)"

        # Phase-2 refactor: classifier precedence derived from
        # EV_REGISTRY.iter_classifier() (ordered by classifier_priority
        # 1..8). Fallback branches (charging/idle/off) preserved inline
        # — they are not owner surfaces. Order is byte-identical to the
        # pre-refactor cascade documented above.
        _classifier_decls = tuple(EV_REGISTRY.iter_classifier())

        def _classify_evse(evse_id: str, ent: dict[str, Any]) -> tuple[str, str]:
            for _decl in _classifier_decls:
                if evse_id in getattr(self, _decl.attr):
                    if _decl.dynamic_reason is not None:
                        return (
                            _decl.reason_token,
                            _decl.dynamic_reason({"fp_msg": fp_msg}),
                        )
                    return (_decl.reason_token, _decl.reason_human)
            if ent.get("charging"):
                return ("charging", "charging")
            if ent.get("is_on"):
                return ("idle", "idle")
            return ("off", "off")

        # Per-EVSE entries
        pause_reason_human: dict[str, str] = {}
        for evse_id in self._evse:
            evse_state = self._get_evse_state(evse_id)
            status_token, human_msg = _classify_evse(evse_id, evse_state)
            evse_state["energy_status"] = status_token
            pause_reason_human[evse_id] = human_msg
            # v4.2.19: Surface unavailability timestamp
            unavail_since = self._power_sensor_unavail_since.get(evse_id)
            if unavail_since:
                evse_state["power_sensor_unavail_since"] = unavail_since
            status[evse_id] = evse_state

        # Merge L1 plug peer entries (D6.3)
        for plug_id, plug_entry in plug_status.get("plug_entries", {}).items():
            status[plug_id] = plug_entry

        # EV-L1-CHARGING-STATUS-1 D1 merge (plan Rev 2 HIGH-1): carry the
        # L1 circuit block to sensor.ura_ev_charging_status.
        if "l1_circuit" in plug_status:
            status["l1_circuit"] = plug_status["l1_circuit"]

        # Merge plug pause reasons if provided (plug uses same precedence
        # in its own classifier — see SmartPlugController.get_status).
        for plug_id, reason in plug_status.get("pause_reason_human", {}).items():
            pause_reason_human[plug_id] = reason
        status["pause_reason_human"] = pause_reason_human
        # DP-OBSERVABILITY-1 fix-up B-H1: EVENT-anchored, not per-poll.
        # Recorder writes a row for every attribute change on every sensor
        # poll (~30s → 2880 rows/day/sensor if this stamp moved each read).
        # We compute a signature of the reasons dict + all pause-set
        # membership and only advance `reasons_last_changed_at` when it
        # actually CHANGES. The reasons dict is derived from the pause
        # sets, so a sig over both catches every legitimate transition
        # while leaving the stamp stable through quiescent polls.
        sig = (
            tuple(sorted(pause_reason_human.items())),
            tuple(sorted(status.get("paused_by_energy", []))),
            tuple(sorted(status.get("paused_by_grid_cap", []))),
            tuple(sorted(status.get("paused_by_battery_drain", []))),
            tuple(sorted(status.get("paused_by_arbitrage", []))),
            tuple(sorted(status.get("paused_by_fill_priority", []))),
        )
        last_sig = getattr(self, "_pause_reasons_sig", None)
        if sig != last_sig:
            self._pause_reasons_sig = sig
            self._pause_reasons_last_changed_at = now_local.isoformat()
        status["reasons_last_changed_at"] = getattr(
            self, "_pause_reasons_last_changed_at", now_local.isoformat(),
        )

        return status

    # ------------------------------------------------------------------
    # D1 — release-only paths (run unconditionally each tick when the
    # owning feature toggle is OFF, so no device gets stranded in a
    # pause-owner set after its toggle flips off). Mirror of the
    # release-side logic inside the main decision paths, but with the
    # "should still be paused?" predicate inverted to "toggle is off,
    # always drain the set". See PLANNING_energy_pause_release_hygiene.md
    # D1 (INV-D1-RELEASE).
    # ------------------------------------------------------------------

    def release_all_tou(self) -> list[dict[str, Any]]:
        """Drain `_paused_by_us` when the EV TOU toggle is OFF.

        For each EVSE currently in `_paused_by_us`: drop membership,
        clear proactive-offpeak-hold intent bookkeeping, and issue
        `switch.turn_on` if no other stronger pause-owner (drain,
        fill-priority, grid-cap, arbitrage, load-shed) holds the device.
        Cross-owner deferral matches `determine_actions` off-peak branch
        (energy_pool.py carry-over guards).
        """
        actions: list[dict[str, Any]] = []
        for evse_id in list(self._paused_by_us):
            self._paused_by_us.discard(evse_id)
            self._proactive_offpeak_holds.discard(evse_id)
            # Cross-owner deferral — a stronger pause holds it.
            if (
                evse_id in self._paused_by_battery_drain
                or evse_id in self._paused_by_fill_priority
                or evse_id in self._paused_by_grid_cap
                or evse_id in self._paused_by_arbitrage
                or evse_id in self._paused_by_load_shed
                # D-HIGH-1 (Batch 2): blind-window guard peer.
                or evse_id in self._paused_by_blind_window
            ):
                _LOGGER.debug(
                    "EV release_all_tou: %s dropped TOU membership; "
                    "another owner still holds device",
                    evse_id,
                )
                continue
            config = self._evse.get(evse_id, {})
            switch_entity = config.get("switch", "")
            if not switch_entity:
                continue
            state = self._get_evse_state(evse_id)
            if not state["is_on"] and _soc_untrusted_start_refused(
                self, evse_id, "ev", "release_all_tou",
            ):
                self._paused_by_us.add(evse_id)  # untrusted SOC: keep claim
                continue
            if not state["is_on"]:
                actions.append({
                    "service": "switch.turn_on",
                    "target": switch_entity,
                    "data": {},
                })
                _LOGGER.info(
                    "EV release_all_tou: releasing %s (TOU toggle OFF)",
                    evse_id,
                )
        # Fix 6e (A-LOW-2): with TOU toggle OFF, no proactive off-peak
        # claim is valid — drop membership for ALL current holds, not
        # just those that also lived in `_paused_by_us`. Idempotent.
        self._proactive_offpeak_holds.clear()
        return actions

    def release_all_fill_priority(self) -> list[dict[str, Any]]:
        """Drain `_paused_by_fill_priority` when the excess-solar toggle is OFF."""
        actions: list[dict[str, Any]] = []
        # EV-FILL-PRIORITY-SOC-CHATTER-1 D4: FP stops running while the
        # toggle is OFF — the latch must not survive into the next ON window.
        self._recently_released_by_fill_priority.clear()
        # Fill-priority is not running → it cannot want a hold.
        self._fill_priority_would_hold = False
        for evse_id in list(self._paused_by_fill_priority):
            self._paused_by_fill_priority.discard(evse_id)
            if (
                evse_id in self._paused_by_battery_drain
                or evse_id in self._paused_by_grid_cap
                or evse_id in self._paused_by_arbitrage
                or evse_id in self._paused_by_load_shed
                # Fix 4 (A-MED-1): a TOU-paused device must NOT be
                # turned_on when fill-priority toggle flips OFF during
                # peak — `_paused_by_us` still legitimately holds it.
                or evse_id in self._paused_by_us
                # D-HIGH-1 (Batch 2): blind-window guard peer.
                or evse_id in self._paused_by_blind_window
            ):
                _LOGGER.debug(
                    "EV release_all_fill_priority: %s dropped fill-priority "
                    "membership; another owner still holds device",
                    evse_id,
                )
                continue
            config = self._evse.get(evse_id, {})
            switch_entity = config.get("switch", "")
            if not switch_entity:
                continue
            state = self._get_evse_state(evse_id)
            if not state["is_on"] and _soc_untrusted_start_refused(
                self, evse_id, "ev", "release_all_fill_priority",
            ):
                # untrusted SOC: keep claim
                self._paused_by_fill_priority.add(evse_id)
                continue
            if not state["is_on"]:
                actions.append({
                    "service": "switch.turn_on",
                    "target": switch_entity,
                    "data": {},
                })
                _LOGGER.info(
                    "EV release_all_fill_priority: releasing %s "
                    "(excess-solar toggle OFF)",
                    evse_id,
                )
        return actions

    def release_all_grid_cap(self) -> list[dict[str, Any]]:
        """Drain `_paused_by_grid_cap` when the grid-import-cap toggle is OFF."""
        actions: list[dict[str, Any]] = []
        for evse_id in list(self._paused_by_grid_cap):
            self._paused_by_grid_cap.discard(evse_id)
            if (
                evse_id in self._paused_by_battery_drain
                or evse_id in self._paused_by_fill_priority
                or evse_id in self._paused_by_arbitrage
                or evse_id in self._paused_by_load_shed
                # Fix 4 (A-MED-1): TOU-owner defers grid-cap release too.
                or evse_id in self._paused_by_us
                # D-HIGH-1 (Batch 2): blind-window guard peer.
                or evse_id in self._paused_by_blind_window
            ):
                _LOGGER.debug(
                    "EV release_all_grid_cap: %s dropped grid-cap "
                    "membership; another owner still holds device",
                    evse_id,
                )
                continue
            config = self._evse.get(evse_id, {})
            switch_entity = config.get("switch", "")
            if not switch_entity:
                continue
            state = self._get_evse_state(evse_id)
            if not state["is_on"] and _soc_untrusted_start_refused(
                self, evse_id, "ev", "release_all_grid_cap",
            ):
                self._paused_by_grid_cap.add(evse_id)  # untrusted SOC: keep claim
                continue
            if not state["is_on"]:
                actions.append({
                    "service": "switch.turn_on",
                    "target": switch_entity,
                    "data": {},
                })
                _LOGGER.info(
                    "EV release_all_grid_cap: releasing %s "
                    "(grid-cap toggle OFF)",
                    evse_id,
                )
        return actions


# ============================================================================
# Smart Plug Controller
# ============================================================================


def _read_circuit_w(state: Any) -> float | None:
    """EV-L1-CHARGING-STATUS-1: finite circuit watts (kW-aware), else None."""
    val = power_state_watts(state)
    if val is None or not math.isfinite(val):
        return None
    return val


class SmartPlugController:
    """Controls additional smart plug loads (L1 chargers) based on TOU and battery state.

    Configured via options flow as a list of entity IDs.
    v4.2.21: Pauses during peak AND mid_peak. Battery drain protection.

    v4.7.6 D6: L1 plugs are treated as peer "small EVSE" devices —
    EVSE TOU gate (D6.1), per-plug self_modulates flag (D3.4), drain
    hardening (D1 mirror), and fill-priority pause (D2 mirror).
    """

    # WIGTON-EVSE-EVIQO-1 D2: pushed by EnergyCoordinator._apply_charger_only_profile.
    # False = rate plan `none` (or `rate_file` with no usable file): this
    # owner emits no rate-driven command. Class defaults = pre-cycle behaviour.
    _actuation_permitted: bool = True
    _battery_configured: bool = True

    def __init__(
        self,
        hass: HomeAssistant,
        plug_entities: list[str] | None = None,
        plug_config: dict[str, dict[str, Any]] | None = None,
        l1_circuit_entity: str | None = None,
        l1_draw_threshold_w: float | None = None,
        l1_circuit_base_w: float | None = None,
    ) -> None:
        """Initialize smart plug controller.

        v4.7.6: `plug_config` carries per-plug settings (currently just
        `self_modulates`). Falls back to defaults when missing.
        """
        self.hass = hass
        self._plugs = plug_entities or []
        self._plug_config: dict[str, dict[str, Any]] = plug_config or {}
        # EV-L1-CHARGING-STATUS-1: operator-configured circuit power entity
        # (never derived from a name). None = legacy behaviour.
        self._l1_circuit_entity: str | None = l1_circuit_entity or None
        self._l1_draw_threshold_w: float = float(
            l1_draw_threshold_w if l1_draw_threshold_w is not None
            else DEFAULT_L1_DRAW_THRESHOLD_W
        )
        self._l1_circuit_base_w: float = float(
            l1_circuit_base_w if l1_circuit_base_w is not None
            else DEFAULT_L1_CIRCUIT_BASE_W
        )
        # D3 self-check stamps. Written ONLY by note_l1_circuit_state (the
        # state-change listener); get_status just reads them.
        self._l1_was_drawing: bool | None = None
        self._l1_last_drawing_at: datetime | None = None
        self._l1_unavailable_since: datetime | None = None
        self._l1_unavailable_paged: bool = False
        self._l1_transitions: int = 0
        self._l1_transitions_day: Any = None
        self._paused_by_us: set[str] = set()
        self._paused_by_battery_drain: set[str] = set()
        # evse-charge-onset Rev 6 mirror of EVChargerController (state
        # only; the shared free helper `_evaluate_onset_gate` is what
        # both sites call). L1 plug tier has NO DP participation — the
        # `must_start_by` backstop inside the helper is what gives the
        # operator's L1 charger a hard 03:00 safety release. See EV
        # docstring above for the retired-anchor rationale.
        self._ev_charge_onset_time: str | None = None
        self._ev_charge_onset_enabled: bool = False  # v3 ship dormant
        # v3 (funnel) plug mirror — see EV controller docstring.
        self._onset_deferred: set[str] = set()

        # v4.7.6 D1 mirror: hybrid manual-override detection state.
        self._pause_dispatch_ts: dict[str, float] = {}
        self._observed_off_since_pause: dict[str, bool] = {}
        # v4.7.6 fix-up A-H2 / A-H3 mirror: reference-counted dispatch ownership.
        self._dispatch_owners: dict[str, set[str]] = {}
        # v4.7.6 D2 mirror
        self._paused_by_fill_priority: set[str] = set()
        # EV-FILL-PRIORITY-SOC-CHATTER-1 mirror: per-plug re-pause latch
        # (see EVChargerController). RAM-only, not an owner declaration.
        self._recently_released_by_fill_priority: dict[str, float] = {}
        # load-shedding-correctness D1 mirror: dedicated pause-owner for the
        # load-shed smart-plug tier. Same collision shape as the EV side —
        # the load-shed cascade previously mutated `_paused_by_us` (shared
        # with TOU). Mirrors v5.3.9 arbitrage pattern.
        self._paused_by_load_shed: set[str] = set()
        # load-shedding-correctness fix-up C-HIGH-1: per-plug "was on at
        # shed-claim time" map. Mirrors EV side; controls whether release
        # restores the plug.
        self._load_shed_was_on_at_shed: dict[str, bool] = {}
        # v4.7.6 D1 mirror: cooldown after detected manual override
        self._battery_drain_cooldown: dict[str, float] = {}
        # v4.7.6 D4 cache
        self._fill_priority_solar_ok: bool = False
        # D4 (post-plan operator addition, 2026-07-13): proactive off-peak
        # hold intent-state for L1 plugs. Mirrors EVPool's
        # `_proactive_offpeak_holds` (see energy_pool.py:249). L1 plugs are
        # peer "small EVSE" devices per v4.7.6 D6 — same TOU treatment.
        # Enables `determine_actions` to ensure-on during off_peak so a
        # plug that was off at boot / manually turned off / plugged in
        # late does not sit idle through the cheap window (2026-07-13
        # live incident: socket_2 flipped manually at 01:04).
        self._proactive_offpeak_holds: set[str] = set()

        # Fix 5 (A-MED-3 / C-LOW-1): mirror EVPool.__init__ pattern which
        # calls `_prune_removed_evses()` here (energy_pool.py:279). Without
        # this call, `prune_removed_plugs` was dead code and the plug
        # owner-sets could carry membership for entity_ids no longer in
        # `_plugs` after an options-flow reload. Options-reload rebuilds
        # SmartPlugController from scratch via `async_setup_entry`, so
        # this is defense-in-depth for any future in-place reconfig path.
        self.prune_removed_plugs()

    # ------------------------------------------------------------------
    # evse-charge-onset Rev 6 mirror — plug-tier setters. The gate itself
    # is the SHARED free function `_evaluate_onset_gate` (module top);
    # duplicating the enable/onset setters keeps per-controller state
    # encapsulated + gives a clean coord fan-out surface.
    # ------------------------------------------------------------------
    def set_ev_charge_onset_enabled(self, value: bool) -> None:
        """Master enable for the L1 plug-tier onset gate.

        Rev-6 D-A mirror. False → gate collapses to byte-identical
        baseline. Fanned out by
        `EnergyCoordinator.set_ev_charge_onset_enabled`.
        """
        old = self._ev_charge_onset_enabled
        self._ev_charge_onset_enabled = bool(value)
        if old != self._ev_charge_onset_enabled:
            _LOGGER.info(
                "Smart plug charge-onset enable set to %s (was %s)",
                self._ev_charge_onset_enabled, old,
            )

    def set_ev_charge_onset_time(self, value: str | None) -> None:
        old = self._ev_charge_onset_time
        if not value:
            self._ev_charge_onset_time = None
        else:
            parsed = _parse_hhmm(value)
            self._ev_charge_onset_time = value if parsed is not None else None
        if old != self._ev_charge_onset_time:
            _LOGGER.info(
                "Smart plug charge-onset time set to %r (was %r)",
                self._ev_charge_onset_time, old,
            )

    def _charge_on_or_defer(
        self,
        entity_id: str,
        switch_entity: str,
        now,
        enabled: bool,
        onset_str: str | None,
        must_start_by_min: int | None,
        *,
        bypass_onset: bool = False,
        proactive_log: bool = False,
    ) -> list[dict[str, Any]]:
        """v3 (funnel) plug mirror of EVSE `_charge_on_or_defer`.

        Same semantics, per-plug `_onset_deferred` set. See EV
        controller docstring above for the invariant.
        """
        if not bypass_onset:
            onset_permits, must_start_by_reached = _evaluate_onset_gate(
                now, enabled, onset_str, _DEFAULT_ONSET_MAX_HOLD_H,
                must_start_by_min,
            )
            if not (onset_permits or must_start_by_reached):
                if not hasattr(self, "_onset_deferred"):
                    self._onset_deferred = set()
                self._onset_deferred.add(entity_id)
                if proactive_log:
                    _LOGGER.info(
                        "charge-onset: deferring plug proactive off-peak "
                        "turn-on for %s until onset %s",
                        entity_id, onset_str,
                    )
                else:
                    _LOGGER.info(
                        "charge-onset: deferring plug turn-on for %s "
                        "until onset %s",
                        entity_id, onset_str,
                    )
                _maybe_log_onset_edge(
                    self, self.hass, entity_id, "plug", "ensure_on",
                    "hold", "gate_refused", onset_str, now,
                )
                return []
        _od = getattr(self, "_onset_deferred", None)
        if _od is not None:
            _od.discard(entity_id)
        if proactive_log:
            _LOGGER.info(
                "Smart plug: proactive off-peak turn-on for %s "
                "(onset permits)",
                entity_id,
            )
        # H2 fix (mirror of EV funnel): suppress ensure_on permit-edge
        # log when bypass_onset=True to avoid every-tick cache thrash
        # against interleaved gated calls. Drain-release / force-charge
        # already emit their own edge row.
        if not bypass_onset:
            _release_reason = (
                "must_start_by"
                if locals().get('must_start_by_reached')
                else "onset_permits"
            )
            _maybe_log_onset_edge(
                self, self.hass, entity_id, "plug", "ensure_on",
                "permit", _release_reason, onset_str, now,
            )
        return [{
            "service": "switch.turn_on",
            "target": switch_entity,
            "data": {},
        }]

    # ------------------------------------------------------------------
    # v4.7.6 helpers
    # ------------------------------------------------------------------

    def _self_modulates_for(self, plug_id: str) -> bool:
        """Return True when this plug is marked self-modulating (Option A)."""
        cfg = self._plug_config.get(plug_id, {})
        try:
            return bool(cfg.get("self_modulates", False))
        except Exception:  # pragma: no cover
            return False

    def _clear_pause_dispatch_state(self, plug_id: str) -> None:
        """v4.7.6 fix-up A-H2 / A-H3: unconditional wipe (cooldown / terminal)."""
        self._pause_dispatch_ts.pop(plug_id, None)
        self._observed_off_since_pause.pop(plug_id, None)
        self._dispatch_owners.pop(plug_id, None)

    def _claim_pause_dispatch_owner(self, plug_id: str, owner: str) -> None:
        owners = self._dispatch_owners.setdefault(plug_id, set())
        owners.add(owner)

    def _release_pause_dispatch_owner(self, plug_id: str, owner: str) -> None:
        """v4.7.6 fix-up A-H2 / A-H3 mirror: release `owner`; wipe only if empty."""
        owners = self._dispatch_owners.get(plug_id)
        if owners is None:
            self._pause_dispatch_ts.pop(plug_id, None)
            self._observed_off_since_pause.pop(plug_id, None)
            return
        owners.discard(owner)
        if not owners:
            self._dispatch_owners.pop(plug_id, None)
            self._pause_dispatch_ts.pop(plug_id, None)
            self._observed_off_since_pause.pop(plug_id, None)

    # v4.7.6 fix-up B-H1 / C-M1: `update_plug_config` was dead code — no
    # production caller. The canonical config-update path is HA's options-flow
    # reload which rebuilds SmartPlugController from scratch.

    def determine_actions(
        self,
        tou_period: str,
        force_charge_active: bool = False,
        grid_charge_on: bool = False,
        must_start_by_min: int | None = None,
        tou_engine: Any = None,
    ) -> list[dict[str, Any]]:
        """Determine smart plug actions based on TOU period.

        v3 (funnel) — `must_start_by_min` threaded from the coord call
        site (energy.py :6155) so the plug tier's onset funnel can
        compute the same must-start-by backstop as the drain-release
        path. Mirrors the salvage's `determine_battery_drain_actions`
        kwarg. The plug has NO coord ref (no `attach_coord`), hence
        the explicit arg.


        v4.2.21: Pauses on peak AND mid_peak (was peak only).

        D4 (post-plan operator addition, 2026-07-13): off_peak branch is
        now an **ensure-on with precedence pre-check**, mirroring EVPool
        `determine_actions` (energy_pool.py:528-636). Prior behavior only
        resumed plugs in `_paused_by_us`; a plug that was off at boot,
        manually turned off, or plugged in late never got started. Live
        incident 2026-07-13: operator manually flipped socket_2 at 01:04
        because URA would not re-enable it. Same guard precedence as
        EVSE: carry-over guards (drain/fill/load-shed/TOU-us) win;
        force-charge is its own escape hatch; if no guard fires, ensure
        the plug is ON and claim the proactive-offpeak hold.

        Args:
            tou_period: current TOU period ("peak", "mid_peak",
                "off_peak", or unknown).
            force_charge_active: True when EVPool's admin force-charge
                override is currently open. When True, plug proactive-on
                is skipped (force-charge is authorized by its own path).
            tou_engine: the coordinator's TOURateEngine, used to rank
                ``tou_period`` (pause above the season's bottom rate).
                None → the legacy peak/mid_peak literal.
        """
        # WIGTON-EVSE-EVIQO-1 (Table B per-owner gate): no rate plan → this
        # owner emits nothing and books no pause/claim it never made.
        if getattr(self, "_actuation_permitted", True) is False:
            return []
        actions: list[dict[str, Any]] = []
        # EC leftovers D4: rank the PASSED period (`tou_engine` threaded by
        # the coordinator; None → literal peak/mid_peak fallback).
        from .energy_tou import above_bottom_rate, season_at
        _above_bottom = above_bottom_rate(
            tou_engine, season_at(tou_engine, _dt_util_now_or_none()),
            tou_period,
        )

        for entity_id in self._plugs:
            state = self.hass.states.get(entity_id)
            if state is None:
                continue

            if _above_bottom:
                # Clear any stale proactive-offpeak hold — set is
                # off-peak-intent only. Mirrors EVSE cleanup at line ~505.
                self._proactive_offpeak_holds.discard(entity_id)
                # B-LOW-1 fix-up: don't issue a cosmetic re-pause when
                # load-shed already claims the plug (device is already off).
                if (
                    state.state == "on"
                    and entity_id not in self._paused_by_us
                    and entity_id not in self._paused_by_load_shed
                ):
                    actions.append({
                        "service": "switch.turn_off",
                        "target": entity_id,
                        "data": {},
                    })
                    self._paused_by_us.add(entity_id)
                    _LOGGER.info("Smart plug: pausing %s (%s)", entity_id, tou_period)
            elif tou_period == "off_peak":
                # D4: ensure-on with precedence pre-check.
                # (a) Carry-over guards (battery protections) win — drop
                # TOU bookkeeping and clear any stale proactive-offpeak
                # hold, but do NOT turn the plug back on. Mirrors EVSE
                # off_peak branch at energy_pool.py:558-570.
                if (
                    entity_id in self._paused_by_battery_drain
                    or entity_id in self._paused_by_fill_priority
                    or entity_id in self._paused_by_load_shed
                ):
                    self._paused_by_us.discard(entity_id)
                    self._proactive_offpeak_holds.discard(entity_id)
                    _LOGGER.debug(
                        "Smart plug: %s carry-over guard holds off_peak — "
                        "no ensure-on",
                        entity_id,
                    )
                    continue
                # Fix 6d (A-LOW-1): breaker-safety cede for L1 parity
                # with EVSE (energy_pool.py:572-601). When the battery is
                # commanding (or the live grid switch shows)
                # `charge_from_grid=True`, do NOT ensure-on the plug —
                # the grid is already pulling significant load; adding a
                # plug now is the compound-load breaker condition. If
                # the plug is currently ON, command it OFF.
                # Operator principle: L1 behaves like L2.
                if grid_charge_on:
                    self._proactive_offpeak_holds.discard(entity_id)
                    if state.state == "on":
                        actions.append({
                            "service": "switch.turn_off",
                            "target": entity_id,
                            "data": {},
                        })
                        _LOGGER.info(
                            "Smart plug %s paused (breaker-safety: "
                            "grid charge active)",
                            entity_id,
                        )
                    continue

                # (b) Force-charge is its own escape hatch — skip the
                # proactive-on claim so hold-set cleanly reflects only
                # TOU-driven holds.
                if force_charge_active:
                    self._proactive_offpeak_holds.discard(entity_id)
                    continue
                # (c) Ensure-on — re-issue turn_on idempotently each tick
                # (Bug Class #43 — intent-state). If user manually
                # disables the plug mid-off-peak, next tick re-enforces.
                # v3 (funnel P0-#2) — routed through `_charge_on_or_defer`.
                if state.state == "on":
                    _od = getattr(self, "_onset_deferred", None)
                    if _od is not None:
                        _od.discard(entity_id)
                elif _soc_untrusted_start_refused(
                    self, entity_id, "plug", "offpeak_ensure_on",
                ):
                    pass  # untrusted SOC: re-issued next off-peak tick
                else:
                    _now_local = _dt_util_now_or_none()
                    actions.extend(self._charge_on_or_defer(
                        entity_id,
                        entity_id,
                        _now_local,
                        getattr(self, "_ev_charge_onset_enabled", False),
                        getattr(self, "_ev_charge_onset_time", None),
                        must_start_by_min,
                        proactive_log=True,
                    ))
                # (d) Claim the hold; drop legacy TOU bookkeeping.
                self._proactive_offpeak_holds.add(entity_id)
                self._paused_by_us.discard(entity_id)
            else:
                # Unknown/empty TOU period — safe no-op (do not
                # proactively turn-on or pause). Mirrors EVSE B-LOW-2.
                if entity_id in self._paused_by_us:
                    # Preserve prior legacy behavior for the unknown-period
                    # case: if we had paused it, drop bookkeeping (no
                    # turn-on issued, matches EVSE guarded no-op).
                    self._paused_by_us.discard(entity_id)

        return actions

    # ------------------------------------------------------------------
    # D1 mirror — release-only paths for the smart-plug tier.
    # ------------------------------------------------------------------

    def release_all_tou(
        self, grid_charge_on: bool = False,
    ) -> list[dict[str, Any]]:
        """Drain `_paused_by_us` when the EV TOU toggle is OFF (plug tier).

        Mirrors `EVPool.release_all_tou`. Cross-owner deferral matches
        the plug off_peak branch above.

        Review-D M1 (EC degraded-data p1): ``grid_charge_on`` is the same
        tick signal L2 cedes on (`grid_charge_intent`). While it is True
        the release is DEFERRED — membership kept, no turn_on — so a plug
        never resumes in a tick where charge-from-grid is on / dispatched.
        """
        actions: list[dict[str, Any]] = []
        if grid_charge_on:
            _LOGGER.debug(
                "Plug release_all_tou: deferred (breaker-safety: grid charge on)",
            )
            return actions
        for entity_id in list(self._paused_by_us):
            self._paused_by_us.discard(entity_id)
            self._proactive_offpeak_holds.discard(entity_id)
            if (
                entity_id in self._paused_by_battery_drain
                or entity_id in self._paused_by_fill_priority
                or entity_id in self._paused_by_load_shed
            ):
                _LOGGER.debug(
                    "Plug release_all_tou: %s dropped TOU membership; "
                    "another owner still holds device",
                    entity_id,
                )
                continue
            state = self.hass.states.get(entity_id)
            if state is None:
                continue
            if state.state != "on" and _soc_untrusted_start_refused(
                self, entity_id, "plug", "release_all_tou",
            ):
                self._paused_by_us.add(entity_id)  # untrusted SOC: keep claim
                continue
            if state.state != "on":
                actions.append({
                    "service": "switch.turn_on",
                    "target": entity_id,
                    "data": {},
                })
                _LOGGER.info(
                    "Plug release_all_tou: releasing %s (TOU toggle OFF)",
                    entity_id,
                )
        # Fix 6e (A-LOW-2) mirror: plug tier — drop all proactive holds.
        self._proactive_offpeak_holds.clear()
        return actions

    def release_all_fill_priority(
        self, grid_charge_on: bool = False,
    ) -> list[dict[str, Any]]:
        """Drain `_paused_by_fill_priority` when excess-solar toggle is OFF.

        Review-D M1: deferred (membership kept, no turn_on) while
        ``grid_charge_on`` — L1 cedes on the same signal as L2.
        """
        actions: list[dict[str, Any]] = []
        # EV-FILL-PRIORITY-SOC-CHATTER-1 D4 mirror: BEFORE the grid-charge
        # early return so the latch never survives a toggle-OFF.
        self._recently_released_by_fill_priority.clear()
        if grid_charge_on:
            _LOGGER.debug(
                "Plug release_all_fill_priority: deferred (breaker-safety: "
                "grid charge on)",
            )
            return actions
        for entity_id in list(self._paused_by_fill_priority):
            self._paused_by_fill_priority.discard(entity_id)
            if (
                entity_id in self._paused_by_battery_drain
                or entity_id in self._paused_by_load_shed
                # Fix 4 (A-MED-1) mirror: plug tier — TOU-owner defers.
                or entity_id in self._paused_by_us
            ):
                _LOGGER.debug(
                    "Plug release_all_fill_priority: %s dropped fill-priority "
                    "membership; another owner still holds device",
                    entity_id,
                )
                continue
            state = self.hass.states.get(entity_id)
            if state is None:
                continue
            if state.state != "on" and _soc_untrusted_start_refused(
                self, entity_id, "plug", "release_all_fill_priority",
            ):
                # untrusted SOC: keep claim
                self._paused_by_fill_priority.add(entity_id)
                continue
            if state.state != "on":
                actions.append({
                    "service": "switch.turn_on",
                    "target": entity_id,
                    "data": {},
                })
                _LOGGER.info(
                    "Plug release_all_fill_priority: releasing %s "
                    "(excess-solar toggle OFF)",
                    entity_id,
                )
        return actions

    def prune_removed_plugs(self) -> None:
        """Drop hold-set membership for plug entity_ids no longer
        configured. Mirrors EVPool prune (see `_prune_removed_evses`).

        Fix 5 (A-MED-3 / C-LOW-1): called from `__init__` (mirrors
        EVPool.__init__:279) so options-flow reload paths that rebuild
        SmartPlugController from scratch get clean owner-sets. The prior
        docstring claimed a caller in EnergyCoordinator that did not
        exist — the method was dead code. Idempotent.
        """
        current = set(self._plugs)
        # Phase-2 refactor: enumeration derived from PLUG_REGISTRY.
        # Tier-1 follow-up cycle: `_load_shed_was_on_at_shed` (plug
        # tier) is now a prune participant, so the dict pass below is
        # non-empty. Remaining plug-tier bookkeeping dicts stay
        # non-participants (parity gap tracked for phase-4).
        for decl in PLUG_REGISTRY.iter_prune_sets():
            owner_set: set = getattr(self, decl.attr)
            for eid in list(owner_set):
                if eid not in current:
                    owner_set.discard(eid)
        for decl in PLUG_REGISTRY.iter_prune_dicts():
            owner_dict: dict = getattr(self, decl.attr)
            for eid in list(owner_dict.keys()):
                if eid not in current:
                    owner_dict.pop(eid, None)
        # v3 (funnel) — prune onset-deferred set (defensive getattr).
        _od = getattr(self, "_onset_deferred", None)
        if _od is not None:
            for eid in list(_od):
                if eid not in current:
                    _od.discard(eid)
        # EV-FILL-PRIORITY-SOC-CHATTER-1 mirror: prune the plug re-pause latch.
        _fp_latch = getattr(self, "_recently_released_by_fill_priority", None)
        if _fp_latch is not None:
            for eid in list(_fp_latch):
                if eid not in current:
                    _fp_latch.pop(eid, None)

    def determine_battery_drain_actions(
        self,
        battery_power_w: float | None,
        battery_soc: float | None,
        soc_threshold: int,
        reserve_soc: int | None = None,
        force_charge_active: bool = False,
        solar_replenishing: bool = False,
        is_offpeak: bool = False,
        dp_forcing: bool = False,
        now_local: "datetime | None" = None,
        must_start_by_min: int | None = None,
        battery_power_unknown: bool = False,
        grid_charge_on: bool = False,
    ) -> list[dict[str, Any]]:
        """Pause smart plugs draining the home battery. Resume on recovery.

        Review-D M1: while ``grid_charge_on`` (the L2 `grid_charge_intent`
        signal) a due resume is HELD — membership kept, no turn_on.

        ENVOY-PRODUCTION-STALE-1 D4-D mirror (clean-core fix-up 3): see
        EVSE variant. Load-bearing gate on `battery_ok` HOLDS the pause
        across a blind CT; daytime_release / overnight_release continue
        to fire on their own conditions. Arming gap accepted; carded
        ENVOY-DRAIN-ARM-STALE-CT-1.

        EV charge-start dead-band fix (parity with EV path): `reserve_soc` is
        the **effective release floor** F = max(static reserve_soc,
        current_offpeak_drain_target()); `solar_replenishing` gates the
        high-SOC `soc_recovered` release (pre-existing L1/L2 gap from
        `energy.py:2941-2947` where the kwarg defaulted to False). Release-side
        sticky at floor prevents 1-tick oscillation. See the EV docstring
        for the full rationale.

        v4.7.6 D1 mirror: hybrid self_modulates, idempotent re-pause, refined
        battery_out_of_capacity gate, observed-off / grace-window state.

        v4.7.6 fix-up A-H1: when `force_charge_active` is True (admin override
        on EVPool), drain is bypassed for all plugs and any current
        `_paused_by_battery_drain` membership is released. Precedence:
        Force-Charge > all URA pause rules.
        """
        # WIGTON-EVSE-EVIQO-1 (Table B per-owner gate): a battery owner —
        # needs a battery AND a rate plan; else no command, no bookkeeping.
        if (
            getattr(self, "_actuation_permitted", True) is False
            or getattr(self, "_battery_configured", True) is False
        ):
            return []
        actions: list[dict[str, Any]] = []
        now = _time.monotonic()

        battery_discharging = (
            battery_power_w is not None and battery_power_w < -100
        )
        soc_low = (
            battery_soc is not None and battery_soc < soc_threshold
        )

        for entity_id in self._plugs:
            state = self.hass.states.get(entity_id)
            if state is None:
                continue
            # v4.7.6 fix-up A-H1: Force-Charge bypasses plug drain entirely.
            if force_charge_active:
                if entity_id in self._paused_by_battery_drain:
                    self._paused_by_battery_drain.discard(entity_id)
                    self._release_pause_dispatch_owner(entity_id, "battery_drain")
                    _LOGGER.info(
                        "Smart plug battery drain: %s cleared — force-charge override active",
                        entity_id,
                    )
                continue
            is_on = state.state == "on"

            # State-update: mark observed_off once we read off after dispatch
            if (
                entity_id in self._paused_by_battery_drain
                and not is_on
                and self._observed_off_since_pause.get(entity_id) is False
            ):
                self._observed_off_since_pause[entity_id] = True

            self_modulates = self._self_modulates_for(entity_id)

            # Cooldown check (Option B only)
            cooldown_expiry = self._battery_drain_cooldown.get(entity_id)
            if cooldown_expiry is not None:
                if now < cooldown_expiry:
                    continue
                self._battery_drain_cooldown.pop(entity_id, None)

            # Hybrid manual-override branch
            if not self_modulates and entity_id in self._paused_by_battery_drain and is_on:
                dispatch_ts = self._pause_dispatch_ts.get(entity_id)
                observed_off = self._observed_off_since_pause.get(entity_id, False)
                grace_expired = (
                    dispatch_ts is not None
                    and (now - dispatch_ts) > EV_PAUSE_DISPATCH_GRACE_SECONDS
                )
                if observed_off and grace_expired:
                    self._paused_by_battery_drain.discard(entity_id)
                    self._battery_drain_cooldown[entity_id] = now + EV_BATTERY_DRAIN_COOLDOWN_SECONDS
                    # v4.7.6 fix-up A-H2 mirror: release drain claim only.
                    self._release_pause_dispatch_owner(entity_id, "battery_drain")
                    _LOGGER.info(
                        "Smart plug battery drain: %s manually turned on — cooldown %ds",
                        entity_id, EV_BATTERY_DRAIN_COOLDOWN_SECONDS,
                    )
                    continue
                _LOGGER.debug(
                    "Smart plug battery drain: %s is_on while paused — "
                    "observed_off=%s grace_expired=%s — falling through",
                    entity_id, observed_off, grace_expired,
                )

            # EV dead-band fix-up (Fix 3): BAND the sticky F−2 ≤ SOC ≤ F+2,
            # and (Fix 2) only during off_peak. Mirrors the EV path above.
            in_sticky_band = (
                is_offpeak
                and battery_soc is not None
                and reserve_soc is not None
                and (reserve_soc - 2) <= battery_soc <= (reserve_soc + 2)
            )
            if (
                in_sticky_band
                and is_on
                and battery_discharging
                and soc_low
                and not getattr(self, "_deadband_sticky_logged", False)
            ):
                _LOGGER.info(
                    "Smart plug drain sticky: suppressing re-pause of %s at "
                    "floor (SOC=%.0f%%, F=%d%%, band=F±2, is_offpeak=True)",
                    entity_id, battery_soc, reserve_soc,
                )
                self._deadband_sticky_logged = True

            if is_on and battery_discharging and soc_low and not in_sticky_band:
                # v4.7.6 D1: idempotent re-pause every tick
                actions.append({
                    "service": "switch.turn_off",
                    "target": entity_id,
                    "data": {},
                })
                self._paused_by_battery_drain.add(entity_id)
                # evse-charge-onset Rev 6 — no session-anchor stamp.
                self._pause_dispatch_ts[entity_id] = now
                self._observed_off_since_pause[entity_id] = False
                # v4.7.6 fix-up A-H2 mirror: claim drain ownership.
                self._claim_pause_dispatch_owner(entity_id, "battery_drain")
                _LOGGER.info(
                    "Smart plug battery drain: pausing %s (SOC=%.0f%% < %d%%)",
                    entity_id, battery_soc, soc_threshold,
                )
            elif entity_id in self._paused_by_battery_drain:
                # ENVOY-PRODUCTION-STALE-1 D4-D LOAD-BEARING GATE. Under a
                # blind CT (`battery_power_w = None → battery_discharging = False`),
                # the pre-fix `battery_ok = not battery_discharging` returned
                # True → `battery_out_of_capacity` fired at reserve+2 →
                # existing drain pause DROPPED → real still-discharging
                # battery got drained further via EV load. Fix: `battery_ok`
                # is False under unknown → HOLD the pause. `daytime_release`
                # (soc_recovered, no CT dependency) still evaluates.
                battery_ok = (not battery_discharging) and not battery_power_unknown
                battery_out_of_capacity = (
                    battery_ok
                    and battery_soc is not None
                    and reserve_soc is not None
                    and battery_soc <= reserve_soc + 2
                )
                # evse-offpeak-fill-release D2 (parity with EV path): solar-gate
                # the high-SOC release so an overnight no-solar high-SOC battery
                # is NOT drained into the plug load — reserve-only release at
                # night (see the EV docstring for the full rationale).
                soc_recovered = (
                    solar_replenishing
                    and battery_soc is not None
                    and battery_soc >= soc_threshold + 5
                )

                # evse-charge-onset Rev 6 mirror of EV site. The plug
                # tier has NO DP participation, so `dp_forcing` on this
                # call is always False — the `must_start_by_reached`
                # backstop inside `_evaluate_onset_gate` is what gives
                # the operator's real L1 charger (plug-tier `socket_1`/
                # `socket_2` on the Moes multi-plug) a hard 03:00
                # safety release. Same structural split as EV site.
                _now_local = now_local if now_local is not None else _dt_util_now_or_none()
                onset_permits, must_start_by_reached = _evaluate_onset_gate(
                    _now_local,
                    self._ev_charge_onset_enabled,
                    self._ev_charge_onset_time,
                    _DEFAULT_ONSET_MAX_HOLD_H,
                    must_start_by_min,
                )
                daytime_release = soc_recovered
                overnight_release = battery_out_of_capacity and (
                    onset_permits or dp_forcing or must_start_by_reached
                )
                # v3 fix-up D-MED-2 — when the OVERNIGHT leg is held by
                # onset (battery_out_of_capacity True but gate refused)
                # AND the daytime leg is not firing, mark the deferral
                # so `binary_sensor.ura_ev_charge_onset_active` reflects
                # the drain-site hold too. Daytime leg is INTENTIONALLY
                # ungated (baseline preservation); do not gate it.
                if (battery_out_of_capacity
                        and not overnight_release
                        and not daytime_release):
                    if not hasattr(self, "_onset_deferred"):
                        self._onset_deferred = set()
                    self._onset_deferred.add(entity_id)
                    _maybe_log_onset_edge(
                        self, self.hass, entity_id, "plug", "drain_release",
                        "hold", "gate_refused",
                        self._ev_charge_onset_time, _now_local,
                    )
                elif overnight_release or daytime_release:
                    _rel = ("must_start_by" if must_start_by_reached
                            else ("dp_forcing" if dp_forcing
                                  else ("onset_permits" if onset_permits
                                        else "soc_recovered")))
                    _maybe_log_onset_edge(
                        self, self.hass, entity_id, "plug", "drain_release",
                        "permit", _rel,
                        self._ev_charge_onset_time, _now_local,
                    )
                if daytime_release or overnight_release:
                    # Don't resume if TOU pause or fill-priority is active.
                    # v4.7.6 fix-up A-H2 mirror: release drain claim only.
                    # load-shedding-correctness D1: also defer to load_shed.
                    if (
                        entity_id in self._paused_by_us
                        or entity_id in self._paused_by_fill_priority
                        or entity_id in self._paused_by_load_shed
                    ):
                        self._paused_by_battery_drain.discard(entity_id)
                        self._release_pause_dispatch_owner(
                            entity_id, "battery_drain",
                        )
                        _LOGGER.info(
                            "Smart plug battery drain: clearing for %s (other pause active)",
                            entity_id,
                        )
                        continue
                    if grid_charge_on and not is_on:
                        # Review-D M1 — breaker-safety: hold the pause.
                        _LOGGER.info(
                            "Smart plug battery drain: resume of %s held "
                            "(grid charge on)", entity_id,
                        )
                        continue
                    # Should-start-by deadline start: EXEMPT (ruling 10-04).
                    _sr_path = (
                        "should_start_by"
                        if (overnight_release
                            and (must_start_by_reached or dp_forcing))
                        else "drain_release"
                    )
                    if not is_on and _soc_untrusted_start_refused(
                        self, entity_id, "plug", _sr_path,
                    ):
                        continue  # untrusted SOC: keep drain claim
                    if not is_on:
                        # v3 (funnel P0-#5) — route via funnel (inline
                        # gate already ran; bypass_onset=True).
                        actions.extend(self._charge_on_or_defer(
                            entity_id, entity_id, _now_local,
                            self._ev_charge_onset_enabled,
                            self._ev_charge_onset_time,
                            must_start_by_min,
                            bypass_onset=True,
                        ))
                        # Rev 6 distinct reason log (A-LOW fix).
                        if daytime_release:
                            reason = "SOC recovered (daytime solar)"
                        elif must_start_by_reached:
                            reason = "must-start-by backstop (L1)"
                        elif onset_permits:
                            reason = "onset window permits (overnight)"
                        else:
                            reason = "battery out of capacity"  # unreachable
                        _LOGGER.info("Smart plug battery drain: resuming %s (%s)", entity_id, reason)
                    self._paused_by_battery_drain.discard(entity_id)
                    self._release_pause_dispatch_owner(entity_id, "battery_drain")

        # evse-charge-onset Rev 6 — no session-close bookkeeping.
        return actions

    def determine_fill_priority_actions(
        self,
        soc: float | None,
        remaining_forecast_kwh: float | None,
        tou_period: str,
        soc_threshold: int,
        excess_solar_kwh_threshold: float,
        safety_margin_kwh: float = DEFAULT_FILL_PRIORITY_SAFETY_MARGIN_KWH,
        force_charge_active: bool = False,
        peak_ahead: bool | None = None,
        is_daylight: bool | None = None,
        must_start_by_min: int | None = None,
        grid_charge_on: bool = False,
    ) -> list[dict[str, Any]]:
        """Mirror of EVPool.determine_fill_priority_actions for L1 plugs (D2).

        Review-D M1: while ``grid_charge_on`` a due resume is HELD
        (membership kept, no turn_on) — L1 cedes on the L2 signal.

        v4.7.6 fix-up A-H1: when `force_charge_active` is True, fill-priority
        is bypassed for all plugs and any current membership is released.
        v4.7.6 fix-up A-L4: forecast_decayed boundary is `<=` (close edge).

        evse-offpeak-fill-release D1 (parity with the EV path): day/night-aware
        release. `peak`/`off_peak` → inert (release). `mid_peak` → hold only if
        `peak_ahead`; release post-peak. TIME-anchored — see the EV docstring.
        """
        # WIGTON-EVSE-EVIQO-1 (Table B per-owner gate): a battery owner —
        # needs a battery AND a rate plan; else no command, no bookkeeping.
        if (
            getattr(self, "_actuation_permitted", True) is False
            or getattr(self, "_battery_configured", True) is False
        ):
            return []
        actions: list[dict[str, Any]] = []
        now = _time.monotonic()

        forecast_healthy = (
            remaining_forecast_kwh is not None
            and remaining_forecast_kwh >= excess_solar_kwh_threshold
        )
        # v4.7.6 fix-up A-L4: include boundary so the edge doesn't strand.
        forecast_decayed = (
            remaining_forecast_kwh is not None
            and remaining_forecast_kwh <= (
                excess_solar_kwh_threshold - safety_margin_kwh
            )
        )
        self._fill_priority_solar_ok = bool(forecast_healthy)

        # evse-offpeak-fill-release D1 + fill-priority-daylight-restoration D1:
        # fill-priority inert outside daytime-pre-peak (mirror of EV path).
        # off_peak: inert at night; NOT inert in daylight (restore daytime
        # battery-first hold). is_daylight None (helper raised / legacy harness)
        # → preserve v5.5.5 always-inert. A sun.sun outage does NOT produce None
        # here — `_daylight_bounds` substitutes the 07:00/19:00 fallback
        # envelope and returns True/False; None only escapes on a genuine
        # exception in the caller.
        off_peak_inert = tou_period == "off_peak" and (is_daylight is not True)
        fill_priority_inert = (
            tou_period == "peak"
            or off_peak_inert
            or (tou_period == "mid_peak" and peak_ahead is False)
        )
        if fill_priority_inert:
            # v4.7.6 fix-up A-M4 mirror: release ownership too.
            for plug_id in list(self._paused_by_fill_priority):
                self._paused_by_fill_priority.discard(plug_id)
                self._release_pause_dispatch_owner(plug_id, "fill_priority")
            # EV-FILL-PRIORITY-SOC-CHATTER-1 D1 mirror: daily latch discharge.
            for plug_id in list(self._recently_released_by_fill_priority):
                self._recently_released_by_fill_priority.pop(plug_id, None)
            return actions

        # EV-FILL-PRIORITY-SOC-CHATTER-1 D5 mirror: below-floor sweep (sole
        # floor authority); band read at CALL time from the module attribute
        # (no kwarg on the plug tier — production never overrides it; C-L1).
        _band = _energy_const.DEFAULT_FILL_PRIORITY_REPAUSE_HYSTERESIS_PCT
        effective_floor = max(0, soc_threshold - _band)
        for plug_id in list(self._recently_released_by_fill_priority):
            if soc is not None and soc < effective_floor:
                self._recently_released_by_fill_priority.pop(plug_id, None)
            # Review D-L1 mirror: threshold change discharges the latch.
            elif (self._recently_released_by_fill_priority.get(plug_id)
                  != soc_threshold):
                self._recently_released_by_fill_priority.pop(plug_id, None)

        pause_conditions = (
            soc is not None and soc < soc_threshold and forecast_healthy
        )
        resume_soc_met = soc is not None and soc >= soc_threshold

        for entity_id in self._plugs:
            # EV-FILL-PRIORITY-SOC-CHATTER-1 D2 mirror: peer steal → drop latch.
            if entity_id in self._recently_released_by_fill_priority and (
                entity_id in self._paused_by_us
                or entity_id in self._paused_by_battery_drain
                or entity_id in self._paused_by_load_shed
                # Review A-HIGH-1: ensure-on's own claim is not a steal.
            ):
                self._recently_released_by_fill_priority.pop(entity_id, None)
            state = self.hass.states.get(entity_id)
            if state is None:
                continue
            # v4.7.6 fix-up A-H1: Force-Charge bypasses plug fill-priority.
            if force_charge_active:
                # EV-FILL-PRIORITY-SOC-CHATTER-1 D3 mirror: unconditional.
                self._recently_released_by_fill_priority.pop(entity_id, None)
                if entity_id in self._paused_by_fill_priority:
                    self._paused_by_fill_priority.discard(entity_id)
                    self._release_pause_dispatch_owner(entity_id, "fill_priority")
                    _LOGGER.info(
                        "Smart plug fill-priority: %s cleared — force-charge override active",
                        entity_id,
                    )
                continue
            is_on = state.state == "on"

            if (
                entity_id in self._paused_by_fill_priority
                and not is_on
                and self._observed_off_since_pause.get(entity_id) is False
            ):
                self._observed_off_since_pause[entity_id] = True

            self_modulates = self._self_modulates_for(entity_id)

            if not self_modulates and entity_id in self._paused_by_fill_priority and is_on:
                dispatch_ts = self._pause_dispatch_ts.get(entity_id)
                observed_off = self._observed_off_since_pause.get(entity_id, False)
                grace_expired = (
                    dispatch_ts is not None
                    and (now - dispatch_ts) > EV_PAUSE_DISPATCH_GRACE_SECONDS
                )
                if observed_off and grace_expired:
                    self._paused_by_fill_priority.discard(entity_id)
                    # v4.7.6 fix-up A-H3 mirror: release FP claim only.
                    self._release_pause_dispatch_owner(entity_id, "fill_priority")
                    _LOGGER.info(
                        "Smart plug fill-priority: %s turned on manually — releasing",
                        entity_id,
                    )
                    continue

            # EV-FILL-PRIORITY-SOC-CHATTER-1 mirror: pause gate ONLY.
            if entity_id in self._recently_released_by_fill_priority:
                pause_this_tick = False
            else:
                pause_this_tick = pause_conditions
            if pause_this_tick and is_on:
                actions.append({
                    "service": "switch.turn_off",
                    "target": entity_id,
                    "data": {},
                })
                self._paused_by_fill_priority.add(entity_id)
                self._pause_dispatch_ts[entity_id] = now
                self._observed_off_since_pause[entity_id] = False
                # v4.7.6 fix-up A-H3 mirror: claim FP ownership.
                self._claim_pause_dispatch_owner(entity_id, "fill_priority")
                _LOGGER.info(
                    "Smart plug fill-priority: pausing %s "
                    "(SOC=%.0f%% < %d%%, remaining=%.1f kWh >= %.1f)",
                    entity_id,
                    soc if soc is not None else -1,
                    soc_threshold,
                    remaining_forecast_kwh if remaining_forecast_kwh is not None else -1,
                    excess_solar_kwh_threshold,
                )
            elif entity_id in self._paused_by_fill_priority:
                if resume_soc_met or forecast_decayed:
                    # load-shedding-correctness D1: defer to load_shed too.
                    if (
                        entity_id in self._paused_by_us
                        or entity_id in self._paused_by_battery_drain
                        or entity_id in self._paused_by_load_shed
                    ):
                        self._paused_by_fill_priority.discard(entity_id)
                        # v4.7.6 fix-up A-H3 mirror: release FP claim only.
                        self._release_pause_dispatch_owner(
                            entity_id, "fill_priority",
                        )
                        continue
                    if grid_charge_on and not is_on:
                        # Review-D M1 — breaker-safety: hold the pause.
                        _LOGGER.info(
                            "Smart plug fill-priority: resume of %s held "
                            "(grid charge on)", entity_id,
                        )
                        continue
                    if not is_on and _soc_untrusted_start_refused(
                        self, entity_id, "plug", "fill_priority_release",
                    ):
                        continue  # untrusted SOC: keep FP claim
                    if not is_on:
                        # v3 fix-up D-HIGH-2 (plug tier) — route through funnel.
                        _now_local = _dt_util_now_or_none()
                        actions.extend(self._charge_on_or_defer(
                            entity_id,
                            entity_id,
                            _now_local,
                            getattr(self, "_ev_charge_onset_enabled", False),
                            getattr(self, "_ev_charge_onset_time", None),
                            must_start_by_min,
                        ))
                        reason = (
                            "SOC reached fill target"
                            if resume_soc_met else "forecast decayed"
                        )
                        _LOGGER.info(
                            "Smart plug fill-priority: resuming %s (%s)", entity_id, reason,
                        )
                    # EV-FILL-PRIORITY-SOC-CHATTER-1 producer mirror.
                    if resume_soc_met:
                        # Value = threshold latched under (Review D-L1).
                        self._recently_released_by_fill_priority[entity_id] = (
                            soc_threshold
                        )
                    self._paused_by_fill_priority.discard(entity_id)
                    self._release_pause_dispatch_owner(entity_id, "fill_priority")

        return actions

    def get_status(
        self,
        fill_priority_target_soc: int | None = None,
    ) -> dict[str, Any]:
        """Return smart plug status with v4.7.6 D6.3 peer-shape entries.

        Returns a base dict plus per-plug `plug_entries` keyed by entity_id
        (the EVPool.get_status() merge consumer uses these as peer keys).

        v4.7.6 fix-up A-M2 / A-L3: precedence order matches EVPool —
        fill_priority > drain > TOU > activity. Target SOC is included in
        the fill-priority human message when supplied (peer format with EV).
        """
        from homeassistant.util import dt as dt_util
        now_mono = _time.monotonic()
        now_local = dt_util.now()

        # v4.7.6 fix-up C-H1 / A-L3 mirror.
        target_pct = (
            int(fill_priority_target_soc)
            if fill_priority_target_soc is not None else None
        )
        target_str = f"{target_pct}%" if target_pct is not None else "configured target"
        fp_msg = f"holding for battery fill (target {target_str}, solar healthy)"

        plug_entries: dict[str, dict[str, Any]] = {}
        pause_reason_human: dict[str, str] = {}
        evse_config: dict[str, dict[str, Any]] = {}
        pause_dispatch_state: dict[str, dict[str, Any]] = {}

        # EV-L1-CHARGING-STATUS-1 D1: one circuit read per call (not per
        # socket). Non-numeric / NaN / inf = unavailable: no charging, 0 W,
        # never the 1440 W fallback.
        _circuit_eid = self._l1_circuit_entity
        _circuit_w = (
            _read_circuit_w(self.hass.states.get(_circuit_eid))
            if _circuit_eid else None
        )
        _circuit_drawing = self._l1_circuit_above_threshold(_circuit_w)
        _attributed_to: str | None = None

        for entity_id in self._plugs:
            state = self.hass.states.get(entity_id)
            is_on = state is not None and state.state == "on"
            # EV-SENSOR-CLEANUP-1 (2026-08-16, AUDIT_ev_sensor_surface.md
            # §Q3): per-plug optional `power_entity` in plug_config. When
            # configured (e.g. Emporia garage-circuit sensor for the Moes
            # L1 plug, which has no native power sensing), read live
            # measured power and mark power_source="sensor". Falls back
            # to L1_ESTIMATED_POWER_W switch-status estimate when the
            # entity is missing, unavailable, or non-numeric — preserves
            # v4.7.6 D6.3 behavior when unconfigured.
            _plug_cfg_early = self._plug_config.get(entity_id, {})
            _configured_power_entity = _plug_cfg_early.get("power_entity")
            _measured_power: float | None = None
            _power_source = "switch_status"
            if _configured_power_entity:
                try:
                    _p_state = self.hass.states.get(_configured_power_entity)
                    if (
                        _p_state is not None
                        and _p_state.state not in ("unknown", "unavailable", "", None)
                    ):
                        _measured_power = float(_p_state.state)
                        _power_source = "sensor"
                except (TypeError, ValueError, AttributeError):
                    _measured_power = None
            if _measured_power is not None:
                estimated_power = _measured_power if is_on else 0
            else:
                # Per D6.3: power falls back to L1_ESTIMATED_POWER_W
                estimated_power = L1_ESTIMATED_POWER_W if is_on else 0
            paused = (
                entity_id in self._paused_by_battery_drain
                or entity_id in self._paused_by_fill_priority
                or entity_id in self._paused_by_us
            )
            # v4.7.6 fix-up C-M5: `charging` heuristic for L1 plugs.
            # Default (legacy): `is_on AND not paused`. This wrongly reports
            # `charging: True` for an always-on plug serving a non-charging
            # load (lamp, fridge). Per-plug opt-out via `assume_charging_when_on`
            # in plug_config — when set to False, the plug never renders
            # `charging: True` from switch state alone (no power sensor is
            # configured per L1 plug today, so power-based derivation isn't
            # available). When set to False and is_on, `energy_status` becomes
            # "idle" instead of "charging" — communicates the limitation
            # without surfacing a false-charging claim.
            plug_cfg = self._plug_config.get(entity_id, {})
            assume_charging_when_on = bool(
                plug_cfg.get("assume_charging_when_on", True)
            )
            charging = is_on and not paused and assume_charging_when_on
            # v4.7.6 fix-up A-M2: precedence aligned with EVPool —
            # fill_priority > drain > TOU > activity.
            # Phase-2 refactor: precedence + tokens + strings derived
            # from PLUG_REGISTRY.iter_classifier(). Byte-identical order.
            _matched = None
            for _decl in PLUG_REGISTRY.iter_classifier():
                if entity_id in getattr(self, _decl.attr):
                    _matched = _decl
                    break
            if _circuit_eid:
                # EV-L1-CHARGING-STATUS-1 D1: circuit draw attributed exactly
                # once, to the first on + unpaused socket.
                _power_source = (
                    "circuit" if _circuit_w is not None else "circuit_unavailable"
                )
                if (
                    _circuit_drawing
                    and _attributed_to is None
                    and is_on
                    and not paused
                    and _matched is None
                ):
                    _attributed_to = entity_id
                    charging = True
                    estimated_power = _circuit_w - self._l1_circuit_base_w
                else:
                    charging = False
                    estimated_power = 0
            if _matched is not None:
                energy_status = _matched.reason_token
                if _matched.dynamic_reason is not None:
                    pause_reason_human[entity_id] = _matched.dynamic_reason(
                        {"fp_msg": fp_msg},
                    )
                else:
                    pause_reason_human[entity_id] = _matched.reason_human
            elif charging:
                energy_status = "charging"
                pause_reason_human[entity_id] = "charging"
            elif is_on:
                energy_status = "idle"
                pause_reason_human[entity_id] = "idle"
            else:
                energy_status = "off"
                pause_reason_human[entity_id] = "off"

            plug_entries[entity_id] = {
                "is_on": is_on,
                "power": estimated_power,
                "status": "on" if is_on else "off",
                "charging": bool(charging),
                "power_source": _power_source,
                "energy_status": energy_status,
            }
            explicit = "self_modulates" in self._plug_config.get(entity_id, {})
            evse_config[entity_id] = {
                "self_modulates": self._self_modulates_for(entity_id),
                "source": "explicit" if explicit else "default",
            }
            ts_mono = self._pause_dispatch_ts.get(entity_id)
            if ts_mono is not None:
                delta = ts_mono - now_mono
                last_dispatch_local = now_local + timedelta(seconds=delta)
                grace_expiry_local = (
                    last_dispatch_local + timedelta(seconds=EV_PAUSE_DISPATCH_GRACE_SECONDS)
                )
                pause_dispatch_state[entity_id] = {
                    "last_dispatch": last_dispatch_local.strftime("%H:%M:%S"),
                    "observed_off": bool(self._observed_off_since_pause.get(entity_id, False)),
                    "grace_expires": grace_expiry_local.strftime("%H:%M:%S"),
                }

        result = {
            "configured_plugs": len(self._plugs),
            "paused_by_energy": list(self._paused_by_us),
            "paused_by_battery_drain": list(self._paused_by_battery_drain),
            "paused_by_fill_priority": list(self._paused_by_fill_priority),
            "fill_priority_solar_ok": bool(self._fill_priority_solar_ok),
            "plug_entries": plug_entries,
            "pause_reason_human": pause_reason_human,
            "evse_config": evse_config,
            "pause_dispatch_state": pause_dispatch_state,
        }
        if _circuit_eid:
            _now = _dt_util_now_or_none()
            # No raw reading_w (recorder churn, plan Rev 2 MEDIUM-2).
            result["l1_circuit"] = {
                "entity": _circuit_eid,
                "threshold_w": self._l1_draw_threshold_w,
                "base_w": self._l1_circuit_base_w,
                "drawing": bool(_circuit_drawing and _attributed_to is not None),
                "attributed_to": _attributed_to,
                "last_drawing_at": (
                    self._l1_last_drawing_at.isoformat()
                    if self._l1_last_drawing_at else None
                ),
                "unavailable_since": (
                    self._l1_unavailable_since.isoformat()
                    if self._l1_unavailable_since else None
                ),
                "draw_transitions_today": (
                    self._l1_transitions
                    if _now is not None
                    and self._l1_transitions_day == _now.date() else 0
                ),
            }
        return result

    @property
    def l1_circuit_entity(self) -> str | None:
        """The configured L1 circuit power sensor, or None."""
        return self._l1_circuit_entity

    def l1_net_watts(self) -> float | None:
        """Circuit power above the base load, or None when unreadable/unset."""
        if not self._l1_circuit_entity:
            return None
        watts = _read_circuit_w(self.hass.states.get(self._l1_circuit_entity))
        return None if watts is None else max(watts - self._l1_circuit_base_w, 0.0)

    def _l1_circuit_above_threshold(self, watts: float | None) -> bool:
        """True when the circuit reading means a car is drawing."""
        return (
            watts is not None
            and watts >= self._l1_draw_threshold_w
            and watts - self._l1_circuit_base_w > 0
        )

    def _l1_any_socket_on(self) -> bool:
        return any(
            (st := self.hass.states.get(eid)) is not None and st.state == "on"
            for eid in self._plugs
        )

    def note_l1_circuit_state(self, state: Any, now: datetime) -> None:
        """D3: update the self-check stamps from one circuit reading.

        Called at setup and by the circuit sensor's state-change listener.
        ``last_drawing_at`` moves only when drawing starts or stops, so the
        attribute does not write a recorder row every minute of a charge.
        """
        watts = _read_circuit_w(state)
        if watts is None:
            if self._l1_unavailable_since is None:
                self._l1_unavailable_since = now
            return
        self._l1_unavailable_since = None
        self._l1_unavailable_paged = False
        drawing = (
            self._l1_circuit_above_threshold(watts) and self._l1_any_socket_on()
        )
        previous, self._l1_was_drawing = self._l1_was_drawing, drawing
        if drawing == previous or (previous is None and not drawing):
            return
        self._l1_last_drawing_at = now
        if previous is None:
            return  # first reading after a restart, not a transition
        if self._l1_transitions_day != now.date():
            self._l1_transitions_day = now.date()
            self._l1_transitions = 0
        self._l1_transitions += 1

    def take_l1_unavailable_page(self, now: datetime) -> bool:
        """True once per outage, after an hour unreadable with a socket on."""
        if (
            self._l1_unavailable_since is None
            or self._l1_unavailable_paged
            or (now - self._l1_unavailable_since).total_seconds()
            < L1_CIRCUIT_UNAVAILABLE_PAGE_S
            or not self._l1_any_socket_on()
        ):
            return False
        self._l1_unavailable_paged = True
        return True


# ============================================================================
# SolarFollowController (D1) — EVSE amp modulation per measured export
# See docs/planning/PLANNING_evse_solar_follow_amps.md.
# ============================================================================

import json as _sf_json  # noqa: E402
import time as _sf_time  # noqa: E402

from .energy_const import (  # noqa: E402
    SOLAR_FOLLOW_MIN_AMPS,
    SOLAR_FOLLOW_MAX_AMPS,
    SOLAR_FOLLOW_RESTORE_AMPS,
    SOLAR_FOLLOW_PHASES,
    SOLAR_FOLLOW_CAPTURE_SANITY_A,
    SOLAR_FOLLOW_DEADBAND_A,
    SOLAR_FOLLOW_UP_STEP_A,
    SOLAR_FOLLOW_UP_MIN_TICKS,
    SOLAR_FOLLOW_TICK_S,
    SOLAR_FOLLOW_VERIFY_S,
    SOLAR_FOLLOW_MAX_WRITES_PER_HOUR,
    SOLAR_FOLLOW_STALE_GRACE_S,
    SOLAR_FOLLOW_BLIND_EXIT_S,
    SOLAR_POWER_FRESH_S,
    SOLAR_FOLLOW_GRID_FRESH_S,
    SOLAR_FOLLOW_STALE_HOLD_MAX_TICKS,
    SOLAR_FOLLOW_IDLE_DERESERVE_TICKS,
    CONF_ENERGY_SOLAR_NAMEPLATE_W,
    DEFAULT_ENERGY_SOLAR_NAMEPLATE_W,
    DP_L1_RATE_THRESHOLD_KW,
)


_KV_ORIGINAL_AMPS = "solar_follow_original_amps_v1"
_KV_TOUCHED = "solar_follow_touched_v1"


class SolarFollowController:
    """Modulate EVSE current limits to track measured solar export.

    Scope: amp modulation ONLY inside an active excess-solar session.
    Session start/stop is owned by ``EVChargerController.determine_excess_solar_actions``.
    See planning doc §4 for the falsifiable invariants (INV-SF-1..10) and §5
    for the per-tick control law.
    """

    # WIGTON-EVSE-EVIQO-1 D2: pushed by EnergyCoordinator._apply_charger_only_profile.
    # False = rate plan `none` (or `rate_file` with no usable file): this
    # owner emits no rate-driven command. Class defaults = pre-cycle behaviour.
    _actuation_permitted: bool = True
    _battery_configured: bool = True

    def __init__(
        self,
        hass,
        coord,
        ev,
        db,
        grid_primary_entity,
        grid_fallback_entity,
    ):
        self.hass = hass
        self._coord = coord
        self._ev = ev
        self._db = db
        self._grid_primary = grid_primary_entity
        self._grid_fallback = grid_fallback_entity
        self._up_min_ticks = SOLAR_FOLLOW_UP_MIN_TICKS
        self._original_amps = {}
        self._up_streak = {}
        self._writes = {}
        self._last_commanded = {}
        self._pending_verify = {}
        self._blind_since = None
        self._was_enabled = True
        self._touched = set()
        self._entity_warned = set()
        self._last_surplus_kw = None
        self._last_grid_source = "unknown"
        self._last_state = {}
        # CF-9 fix-up: default False so a restore-timeout (async_restore
        # never runs → default stays) still lets the boot backstop fire on
        # the first tick. Previous default True + restore-set-False meant a
        # 15s wait_for timeout stranded the backstop off for the session.
        self._did_boot_reconcile = False
        # CF-2 fix-up: reentrancy guard on _tick. async_track_time_interval
        # does not await the prior invocation; a >60 s tick could overlap
        # itself and double-capture / halve the confirm gate.
        self._tick_in_flight = False
        # CF-5 fix-up: per-EVSE consecutive stale-power tick counter to
        # bound the HOLD (see SOLAR_FOLLOW_STALE_HOLD_MAX_TICKS).
        self._stale_ticks = {}
        # EVSE-SOLAR-IDLE-DERESERVE-1: per-bay counter of consecutive ticks
        # in which the bay was `eligible` but not `drawing` and not in
        # `stale_power`. When it crosses SOLAR_FOLLOW_IDLE_DERESERVE_TICKS
        # the bay's MIN-amp reservation is dropped from parked_w so a
        # charging sibling gets the surplus. Lifecycle mirrors _stale_ticks;
        # also cleared on claim-loss (see prune site) so a re-claimed bay
        # gets a fresh observation window before being de-reserved.
        self._notdraw_ticks: dict[str, int] = {}
        # CF-13 fix-up: latch to suppress the every-tick blind-exit WARN.
        self._blind_exit_logged = False

    # -- helpers (§5.1) --------------------------------------------------
    def _limit_entity(self, evse_id):
        cfg = self._ev._evse.get(evse_id, {})  # noqa: SLF001
        ent = cfg.get("current_limit")
        if not ent:
            if evse_id not in self._entity_warned:
                _LOGGER.warning(
                    "solar-follow: EVSE %s has no current_limit entity", evse_id,
                )
                self._entity_warned.add(evse_id)
            return None
        return ent

    def _read_amps(self, entity):
        st = self.hass.states.get(entity)
        if st is None or st.state in ("unknown", "unavailable", None):
            return None
        try:
            return float(st.state)
        except (ValueError, TypeError):
            return None

    async def _write_amps(self, entity, amps):
        if getattr(self, "_actuation_permitted", True) is False:
            # WIGTON-EVSE-EVIQO-1 Table B: every current-limit write (restore
            # :_restore_pass, follow :_tick_body, boot reconcile) goes through
            # here and bypasses `_execute_service_action`, so this is the gate.
            _LOGGER.debug(
                "solar-follow: current-limit write to %s dropped "
                "(rate plan none)", entity,
            )
            return
        await self.hass.services.async_call(
            "number", "set_value",
            {"entity_id": entity, "value": float(int(amps))},
            blocking=False,
        )

    def _budget_allows(self, evse_id):
        now = _sf_time.monotonic()
        stamps = self._writes.setdefault(evse_id, [])
        cutoff = now - 3600.0
        stamps[:] = [s for s in stamps if s >= cutoff]
        return len(stamps) < SOLAR_FOLLOW_MAX_WRITES_PER_HOUR

    def _stamp_write(self, evse_id):
        self._writes.setdefault(evse_id, []).append(_sf_time.monotonic())

    def _nameplate_w(self):
        cfg = getattr(self._coord, "_entity_config", None) or {}
        try:
            raw = cfg.get(CONF_ENERGY_SOLAR_NAMEPLATE_W)
            if raw is None:
                return float(DEFAULT_ENERGY_SOLAR_NAMEPLATE_W)
            return float(raw)
        except (TypeError, ValueError):
            return float(DEFAULT_ENERGY_SOLAR_NAMEPLATE_W)

    # -- grid read (§5.3) — INV-SF-10 last_reported gate --------------
    def _read_grid_watts(self):
        primary = self._read_one_grid(self._grid_primary)
        if primary[0] is not None:
            return (primary[0], "primary")
        fallback = self._read_one_grid(self._grid_fallback)
        if fallback[0] is not None:
            if primary[1] == "stale":
                return (fallback[0], "primary_stale->fallback")
            return (fallback[0], "fallback")
        if primary[1] == "stale" or fallback[1] == "stale":
            return (None, "stale")
        return (None, "blind")

    def _read_one_grid(self, entity):
        if not entity:
            return (None, "absent")
        try:
            st = self.hass.states.get(entity)
        except Exception:  # noqa: BLE001
            return (None, "unavailable")
        if st is None or st.state in ("unknown", "unavailable", None):
            return (None, "unavailable")
        uom = ""
        try:
            uom = (st.attributes or {}).get("unit_of_measurement", "") or ""
        except Exception:  # noqa: BLE001
            uom = ""
        try:
            value = float(st.state)
        except (ValueError, TypeError):
            return (None, "non_numeric")
        if uom in ("W", "", None):
            watts = value
        elif uom in ("kW", "kw"):
            watts = value * 1000.0
        else:
            return (None, "bad_unit")
        # INV-SF-10: last_reported freshness.
        # CF-8 fix-up: reject a naive datetime rather than stamping UTC.
        # `x.replace(tzinfo=utc)` on a naive LOCAL stamp read the stamp as
        # UTC (+18000s in CDT) which permanently inflated the age →
        # feature inert. Treat missing OR naive as stale (fail closed).
        try:
            lr = getattr(st, "last_reported", None)
            if lr is None or getattr(lr, "tzinfo", None) is None:
                return (None, "stale")
            from datetime import datetime as _dt, timezone as _tz
            now_utc = _dt.now(_tz.utc)
            age = (now_utc - lr).total_seconds()
            if age > SOLAR_FOLLOW_GRID_FRESH_S:
                return (None, "stale")
        except Exception:  # noqa: BLE001
            return (None, "stale")
        return (watts, "")

    # -- own-limit release under rate plan `none` (WIGTON-EVSE-EVIQO-1) --
    async def release_own_limits_no_rate_plan(self):
        """Fix-up (Review B #2): under rate plan `none` `_write_amps` drops
        every write, so a bay URA throttled before (`_original_amps`,
        restored from the DB, or a `_touched` bay left below the sanity
        floor) would stay throttled forever. Put each back ONCE with a raw
        call (URA undoing its own write, not a rate decision; the gate in
        `_write_amps` stays closed), then drop the bookkeeping. A failed
        write keeps the entry for the next tick. Returns the entities
        written. No-op when actuation is permitted, at a battery house (a
        `rate_file` that failed closed while the battery strategy runs; the
        saved value then waits for the plan to come back) or in observation
        mode.
        """
        if getattr(self, "_actuation_permitted", True) is not False:
            return []
        if getattr(self, "_battery_configured", True) is not False:
            return []
        try:
            if self._coord._observation_mode:  # noqa: SLF001
                return []
        except Exception:  # noqa: BLE001
            pass
        written = []
        mutated = False
        todo = {k: float(v) for k, v in self._original_amps.items()}
        for evse_id in list(self._touched):
            if evse_id in todo:
                continue
            entity = self._limit_entity(evse_id)
            a = self._read_amps(entity) if entity else None
            if entity is None or (a is not None and a >= SOLAR_FOLLOW_CAPTURE_SANITY_A):
                self._touched.discard(evse_id)
                mutated = True
                continue
            if a is None:
                continue  # unreadable — retry next tick
            todo[evse_id] = float(SOLAR_FOLLOW_RESTORE_AMPS)
        for evse_id, amps in todo.items():
            entity = self._limit_entity(evse_id)
            if entity is None:
                self._original_amps.pop(evse_id, None)
                self._touched.discard(evse_id)
                mutated = True
                continue
            try:
                await self.hass.services.async_call(
                    "number", "set_value",
                    {"entity_id": entity, "value": float(int(amps))},
                    blocking=False,
                )
            except Exception:  # noqa: BLE001
                _LOGGER.warning(
                    "solar-follow: own-limit release of %s raised — retry "
                    "next tick", entity, exc_info=True,
                )
                continue
            self._original_amps.pop(evse_id, None)
            self._touched.discard(evse_id)
            self._last_commanded[evse_id] = float(int(amps))
            self._last_state[evse_id] = "restored"
            mutated = True
            written.append(entity)
            _LOGGER.info(
                "solar-follow: released URA's own throttle on %s → %d A "
                "(no rate plan)", entity, int(amps),
            )
        if mutated:
            await self._persist()
        return written

    # -- restore pass (§5.2 step 1) ------------------------------------
    async def _restore_pass(self):
        # CF-1 fix-up (CONVERGENT ×3): write FIRST, pop ONLY on success.
        # Previously popping before the awaited _write_amps meant a
        # transient write failure permanently lost the saved value and
        # stranded the bay at the throttled amps forever.
        if not self._original_amps:
            return
        mutated = False
        for evse_id in list(self._original_amps):
            try:
                if self._ev._stronger_peer_holds(evse_id) or evse_id in self._ev._paused_by_dp:  # noqa: SLF001
                    continue
            except Exception:  # noqa: BLE001
                continue
            if evse_id in self._ev._excess_solar_active:  # noqa: SLF001
                continue
            entity = self._limit_entity(evse_id)
            saved = self._original_amps.get(evse_id)
            if entity is None or saved is None:
                # Unresolvable — drop and continue.
                self._original_amps.pop(evse_id, None)
                mutated = True
                continue
            try:
                await self._write_amps(entity, saved)
            except Exception:  # noqa: BLE001
                # DO NOT pop — leave for the next tick's retry.
                _LOGGER.debug(
                    "solar-follow restore write raised — retaining %s for retry",
                    evse_id, exc_info=True,
                )
                continue
            # Success — safe to pop.
            self._original_amps.pop(evse_id, None)
            mutated = True
            self._last_commanded[evse_id] = float(saved)
            self._last_state[evse_id] = "restored"
            _LOGGER.info(
                "solar-follow: restored %s current_limit → %s A",
                evse_id, int(saved),
            )
        if mutated:
            await self._persist()

    # -- persistence (§5.7) -------------------------------------------
    async def _persist(self):
        if self._db is None:
            return
        try:
            await self._db.save_energy_state(
                _KV_ORIGINAL_AMPS,
                _sf_json.dumps({k: float(v) for k, v in self._original_amps.items()}),
            )
            await self._db.save_energy_state(
                _KV_TOUCHED, _sf_json.dumps(sorted(self._touched)),
            )
        except Exception:  # noqa: BLE001
            _LOGGER.debug("solar-follow persist raised", exc_info=True)

    async def async_restore(self):
        """Restore persisted state at boot (BEFORE the timer registers)."""
        if self._db is None:
            self._did_boot_reconcile = False
            return
        try:
            raw = await self._db.restore_energy_state_with_age(
                _KV_ORIGINAL_AMPS, max_age_hours=10,
            )
            if raw:
                try:
                    payload = _sf_json.loads(raw)
                except (ValueError, TypeError):
                    payload = None
                if isinstance(payload, dict):
                    self._original_amps = {
                        str(k): float(v) for k, v in payload.items()
                    }
        except Exception:  # noqa: BLE001
            _LOGGER.debug("solar-follow original_amps restore raised", exc_info=True)
        try:
            raw = await self._db.restore_energy_state_with_age(
                _KV_TOUCHED, max_age_hours=None,
            )
            if raw:
                try:
                    ids = _sf_json.loads(raw)
                except (ValueError, TypeError):
                    ids = None
                if isinstance(ids, list):
                    self._touched = {str(x) for x in ids}
        except Exception:  # noqa: BLE001
            _LOGGER.debug("solar-follow touched restore raised", exc_info=True)
        self._did_boot_reconcile = False

    # -- write-verify (§5.8) ------------------------------------------
    def _schedule_verify(self, evse_id, entity, commanded):
        from homeassistant.helpers.event import async_call_later

        async def _delayed(_now):
            self._pending_verify.pop(evse_id, None)
            try:
                observed = self._read_amps(entity)
                if observed is not None and abs(observed - commanded) >= 1:
                    _LOGGER.warning(
                        "solar-follow: %s verify mismatch cmd=%s obs=%s",
                        evse_id, commanded, observed,
                    )
            except Exception:  # noqa: BLE001
                _LOGGER.debug("solar-follow verify raised", exc_info=True)

        prev = self._pending_verify.pop(evse_id, None)
        if prev is not None:
            try:
                prev()
            except Exception:  # noqa: BLE001
                pass
        self._pending_verify[evse_id] = async_call_later(
            self.hass, SOLAR_FOLLOW_VERIFY_S, _delayed,
        )

    def cancel_all(self):
        """Cancel all outstanding verify handles (EC teardown path)."""
        for evse_id, handle in list(self._pending_verify.items()):
            try:
                handle()
            except Exception:  # noqa: BLE001
                pass
            self._pending_verify.pop(evse_id, None)

    # -- per-tick control law (§5.2) ---------------------------------
    async def _tick(self, _now=None):
        # CF-2 fix-up: reentrancy guard. async_track_time_interval will
        # fire concurrently if a prior tick has not returned; suppress and
        # log-once — a double-tick would double-capture and halve the
        # confirm gate.
        # EC-SHUTDOWN-SAVE-AFTER-WRITER-CLOSED-1: no actuation after the EC
        # Stage-1 stop job (a tick already scheduled may still fire).
        if getattr(self, "_stopped", False) is True:
            return
        if self._tick_in_flight:
            _LOGGER.debug("solar-follow tick reentry suppressed")
            return
        self._tick_in_flight = True
        try:
            await self._tick_body()
        finally:
            self._tick_in_flight = False

    async def _tick_body(self):
        # SELF-PRUNE first — used by every downstream path (also cancels
        # verify handles for departed bays; CF-12).
        try:
            known = set(self._ev._evse)  # noqa: SLF001
        except Exception:  # noqa: BLE001
            known = set()
        for d in (self._original_amps, self._up_streak, self._writes,
                  self._last_commanded, self._last_state):
            for gone in [k for k in d if k not in known]:
                d.pop(gone, None)
        # CF-12 fix-up: cancel pending verify handles before dropping the
        # dict entry (Bug Class #38: untracked-async-handle leak).
        for gone in [k for k in self._pending_verify if k not in known]:
            try:
                h = self._pending_verify.pop(gone, None)
                if h is not None:
                    h()
            except Exception:  # noqa: BLE001
                pass
        self._touched &= known
        # CF-5 fix-up: also prune stale-tick counter.
        for gone in [k for k in self._stale_ticks if k not in known]:
            self._stale_ticks.pop(gone, None)
        # EVSE-SOLAR-IDLE-DERESERVE-1 (A-MED-1 / B-MED-2 fix-up): clear the
        # idle counter for bays that (a) have no limit entity, OR (b) are
        # not currently claimed via _excess_solar_active. This runs BEFORE
        # the disabled/blind/nameplate early returns, so a bay that
        # de-claims (peak-drop) and re-claims arrives with a FRESH counter
        # and gets a full observation window before being de-reserved.
        try:
            _active_now = self._ev._excess_solar_active  # noqa: SLF001
        except Exception:  # noqa: BLE001
            _active_now = set()
        for gone in [
            k for k in list(self._notdraw_ticks)
            if k not in known or k not in _active_now
        ]:
            self._notdraw_ticks.pop(gone, None)

        # WIGTON-EVSE-EVIQO-1 fix-up (Review B #2): under rate plan `none`
        # every limit write is dropped, so the restore pass / boot reconcile
        # would pop their bookkeeping as "success" while the bay stays
        # throttled. Hand back URA's own throttle once, then do nothing.
        if getattr(self, "_actuation_permitted", True) is False:
            await self.release_own_limits_no_rate_plan()
            return

        # CF-4(c) fix-up: run boot reconciliation BEFORE the enabled gate.
        # Previous order returned on the disabled path before the backstop
        # could run, so a bay stranded at 6A after a >10h outage stayed
        # stranded whenever the master switch was off at boot.
        if not self._did_boot_reconcile:
            await self._boot_reconcile()
            # CF-4(b) fix-up: latch only when _touched is fully drained.
            # A bay whose limit entity was unavailable at boot took the
            # skip path — unconditionally latching stranded it at 6A
            # forever. Retry on subsequent ticks until fully drained.
            if not self._touched:
                self._did_boot_reconcile = True

        # 0. GATING (INV-SF-9).
        try:
            enabled = (
                self._coord._excess_solar_enabled  # noqa: SLF001
                and not self._coord._observation_mode  # noqa: SLF001
            )
        except Exception:  # noqa: BLE001
            enabled = False
        if not enabled:
            # CF-3 fix-up: keep attempting restore while disabled AND
            # _original_amps non-empty. A peer holding a bay on the
            # single disable-edge tick previously stranded it forever;
            # now the restore is deferred, not dropped.
            if self._was_enabled or self._original_amps:
                await self._restore_pass()
                self._was_enabled = False
            return
        self._was_enabled = True

        try:
            active = self._ev._excess_solar_active  # noqa: SLF001
        except Exception:  # noqa: BLE001
            active = set()
        if not active and not self._original_amps:
            return

        # 1. RESTORE.
        await self._restore_pass()

        # 2. GRID READ.
        grid_w, source = self._read_grid_watts()
        self._last_grid_source = source
        if grid_w is None:
            await self._handle_blind()
            return
        if self._blind_since is not None:
            _LOGGER.info("solar-follow: grid source recovered (%s)", source)
            self._blind_since = None
            self._blind_exit_logged = False  # CF-13 reset latch

        # 3. ELIGIBLE / DRAWING / STALE_POWER (INV-SF-4).
        eligible = []
        drawing = []
        stale_power = set()
        states_this_tick = {}
        for evse_id in list(active):
            try:
                if self._ev._stronger_peer_holds(evse_id) or evse_id in self._ev._paused_by_dp:  # noqa: SLF001
                    continue
            except Exception:  # noqa: BLE001
                continue
            try:
                state = self._ev._get_evse_state(evse_id)  # noqa: SLF001
            except Exception:  # noqa: BLE001
                continue
            if state.get("power_source") != "sensor":
                continue
            power_ent = self._ev._evse.get(evse_id, {}).get("power")  # noqa: SLF001
            if not power_ent:
                continue
            pst = self.hass.states.get(power_ent)
            if pst is None or pst.state in ("unknown", "unavailable", None):
                continue
            try:
                float(pst.state)
            except (ValueError, TypeError):
                continue
            eligible.append(evse_id)
            # CF-7 fix-up: stash the state dict so add_back (below) does
            # NOT re-call _get_evse_state — a re-read could straddle a
            # power sensor going unavailable and re-hit the v4.2.19
            # fabricated-7600W fallback, inflating S.
            states_this_tick[evse_id] = state
            if state.get("charging"):
                # CF-8 fix-up: fail CLOSED (STALE_POWER) on missing OR
                # naive last_updated, and reject a naive stamp instead of
                # `x.replace(tzinfo=utc)`-stamping it (naive-local read as
                # UTC = permanently stale in CDT).
                try:
                    from datetime import datetime as _dt, timezone as _tz
                    lu = getattr(pst, "last_updated", None)
                    if lu is None or getattr(lu, "tzinfo", None) is None:
                        stale_power.add(evse_id)
                    else:
                        now_utc = _dt.now(_tz.utc)
                        age = (now_utc - lu).total_seconds()
                        if age <= SOLAR_POWER_FRESH_S:
                            drawing.append(evse_id)
                        else:
                            stale_power.add(evse_id)
                except Exception:  # noqa: BLE001
                    stale_power.add(evse_id)

        # CF-5 fix-up: bound the STALE_POWER hold. After
        # SOLAR_FOLLOW_STALE_HOLD_MAX_TICKS consecutive stale-power ticks
        # the bay stops being HELD at current amps and is demoted to
        # non-drawing (targets MIN below). Guards against a wedged Emporia
        # pinning 48A at peak tariff.
        for eid in list(stale_power):
            self._stale_ticks[eid] = self._stale_ticks.get(eid, 0) + 1
            if self._stale_ticks[eid] >= SOLAR_FOLLOW_STALE_HOLD_MAX_TICKS:
                stale_power.discard(eid)
                _LOGGER.warning(
                    "solar-follow: %s stale-power hold exceeded (%d ticks); "
                    "demoting to non-drawing (target MIN)",
                    eid, self._stale_ticks[eid],
                )
        # Reset counter for bays that recovered.
        for eid in list(self._stale_ticks):
            if eid not in stale_power:
                self._stale_ticks.pop(eid, None)

        # 4. S_eligible + nameplate sanity clamp.
        # CF-7 fix-up: reuse the stashed state dict, do NOT re-call
        # _get_evse_state (would risk a mid-tick unavailable → 7600W
        # fabricated fallback that inflates S).
        add_back = 0.0
        for eid in drawing:
            try:
                add_back += float(states_this_tick.get(eid, {}).get("power", 0.0))
            except (TypeError, ValueError):
                pass
        s_eligible = -float(grid_w) + add_back
        nameplate = self._nameplate_w()
        # CF-6 fix-up: sanity-clamp against -grid_W ALONE (exclude
        # add_back). Battery discharge into DRAWING bays inflates
        # add_back at peak; comparing (add_back + -grid) to a solar
        # nameplate false-trips and kills modulation exactly at peak.
        if nameplate and (-float(grid_w)) > nameplate * 1.15:
            _LOGGER.warning(
                "solar-follow: implausible surplus %.0fW > 1.15*nameplate", -float(grid_w),
            )
            self._last_surplus_kw = None
            await self._handle_blind()
            return
        self._last_surplus_kw = s_eligible / 1000.0

        # 5. ALLOCATE — parked-floor NET first (INV-SF-4).
        # CF-11 fix-up: PHASES was missing from parked_w; broke INV-SF-4
        # at PHASES=2. Include it for symmetry with a_total's divisor.
        n_eligible = len(eligible)
        n_drawing = len(drawing)
        # EVSE-SOLAR-IDLE-DERESERVE-1 (D1): update per-bay idle counter.
        # A bay counts as idle only if it is `eligible` AND not `drawing`
        # AND not in `stale_power` — a stale-power bay keeps its
        # reservation (dead sensor ≠ finished car).
        eligible_set = set(eligible)
        drawing_set = set(drawing)
        for eid in eligible_set:
            if eid not in drawing_set and eid not in stale_power:
                self._notdraw_ticks[eid] = self._notdraw_ticks.get(eid, 0) + 1
            else:
                self._notdraw_ticks.pop(eid, None)
        # Prune counters for bays no longer eligible this tick.
        for eid in list(self._notdraw_ticks):
            if eid not in eligible_set:
                self._notdraw_ticks.pop(eid, None)
        # EVSE-SOLAR-IDLE-DERESERVE-1 (D2): drop MIN reservation for bays
        # idle beyond the threshold. INV-IDLE-3: NO discard from
        # _excess_solar_active, NO switch.turn_off — only the parked_w
        # arithmetic changes.
        long_idle = {
            eid for eid in eligible_set
            if self._notdraw_ticks.get(eid, 0) >= SOLAR_FOLLOW_IDLE_DERESERVE_TICKS
        }
        n_reserved = n_eligible - n_drawing - len(long_idle)
        if n_reserved < 0:  # defensive; long_idle ⊆ (eligible − drawing).
            n_reserved = 0
        parked_w = n_reserved * SOLAR_FOLLOW_MIN_AMPS * 240 * SOLAR_FOLLOW_PHASES
        allocatable_w = max(0.0, s_eligible - parked_w)
        a_total = int(allocatable_w // (240 * SOLAR_FOLLOW_PHASES))
        n_denom = max(1, n_drawing)
        raw = a_total // n_denom
        a_per_drawing = max(SOLAR_FOLLOW_MIN_AMPS, min(SOLAR_FOLLOW_MAX_AMPS, raw))

        # 6. PER-EVSE WRITE.
        for evse_id in eligible:
            entity = self._limit_entity(evse_id)
            if entity is None:
                continue
            a_current = self._read_amps(entity)
            if a_current is None:
                self._up_streak[evse_id] = 0
                continue
            if evse_id not in self._original_amps:
                if a_current >= SOLAR_FOLLOW_CAPTURE_SANITY_A:
                    self._original_amps[evse_id] = float(a_current)
                else:
                    _LOGGER.warning(
                        "solar-follow: capture %s reads %.0fA < sanity; "
                        "capturing RESTORE=%d",
                        evse_id, a_current, SOLAR_FOLLOW_RESTORE_AMPS,
                    )
                    self._original_amps[evse_id] = float(SOLAR_FOLLOW_RESTORE_AMPS)
                self._touched.add(evse_id)
                await self._persist()
            if evse_id in stale_power:
                self._last_state[evse_id] = "hold_stale"
                continue
            if evse_id in drawing:
                a_target = a_per_drawing
            else:
                a_target = SOLAR_FOLLOW_MIN_AMPS
            if a_target > a_current:  # INV-SF-5 up-gate.
                self._up_streak[evse_id] = self._up_streak.get(evse_id, 0) + 1
                if self._up_streak[evse_id] < self._up_min_ticks:
                    self._last_state[evse_id] = "up_gated"
                    continue
                a_target = min(a_target, a_current + SOLAR_FOLLOW_UP_STEP_A)
            else:
                self._up_streak[evse_id] = 0
            if abs(a_target - a_current) < SOLAR_FOLLOW_DEADBAND_A:
                self._last_state[evse_id] = "deadband"
                continue
            if not self._budget_allows(evse_id):
                self._last_state[evse_id] = "budget"
                continue
            try:
                if self._ev._stronger_peer_holds(evse_id) or evse_id in self._ev._paused_by_dp:  # noqa: SLF001
                    self._last_state[evse_id] = "yielded"
                    continue
            except Exception:  # noqa: BLE001
                continue
            try:
                await self._write_amps(entity, a_target)
            except Exception:  # noqa: BLE001
                _LOGGER.debug("solar-follow write raised", exc_info=True)
                continue
            self._stamp_write(evse_id)
            self._last_commanded[evse_id] = float(a_target)
            self._last_state[evse_id] = "writing"
            self._schedule_verify(evse_id, entity, a_target)

    async def _handle_blind(self):
        # CF-13 fix-up: latch the blind-exit WARNING so it does not
        # re-emit every tick after 900s. Reset the latch when the source
        # recovers (see grid-recovery branch in _tick_body).
        now = _sf_time.monotonic()
        if self._blind_since is None:
            self._blind_since = now
            self._blind_exit_logged = False
            return
        elapsed = now - self._blind_since
        if elapsed >= SOLAR_FOLLOW_BLIND_EXIT_S:
            if not self._blind_exit_logged:
                _LOGGER.warning(
                    "solar-follow: %ds blind — restore + quiet", int(elapsed),
                )
                self._blind_exit_logged = True
                await self._restore_pass()
        elif elapsed >= SOLAR_FOLLOW_STALE_GRACE_S:
            _LOGGER.warning("solar-follow: blind for %ds", int(elapsed))
        for eid in list(self._last_state):
            self._last_state[eid] = "blind"

    async def _boot_reconcile(self):
        """D1.6 un-throttle backstop.

        CF-4(a) fix-up: this is the ONLY write path with no peer/DP guard;
        without it the backstop could write 48A into a load-shed-suppressed
        bay (INV-SF-7 violation). Now guarded by _stronger_peer_holds and
        _paused_by_dp — held bays are SKIPPED (not discarded) so the next
        tick retries once the hold clears.

        CF-1 / CF-4(b) fix-up: discard only after a SUCCESSFUL write (or
        after establishing the bay is already above the sanity floor / not
        in _touched-scope). A held bay or a bay whose limit reads None
        (entity unavailable at boot) is skipped, not discarded — the tick
        loop retries next round via the un-latched _did_boot_reconcile.

        CF-15 fix-up: only persist when we actually mutated _touched.
        """
        try:
            active = self._ev._excess_solar_active  # noqa: SLF001
        except Exception:  # noqa: BLE001
            active = set()
        mutated = False
        for evse_id in list(self._touched):
            if evse_id in active:
                # Session took it back — nothing for the backstop to do.
                self._touched.discard(evse_id)
                mutated = True
                continue
            # CF-4(a) fix-up: peer/DP guard on the backstop write path.
            try:
                if self._ev._stronger_peer_holds(evse_id) or evse_id in self._ev._paused_by_dp:  # noqa: SLF001
                    # SKIP (do NOT discard) — retry next tick.
                    continue
            except Exception:  # noqa: BLE001
                continue
            entity = self._limit_entity(evse_id)
            if entity is None:
                self._touched.discard(evse_id)
                mutated = True
                continue
            a = self._read_amps(entity)
            if a is None:
                # CF-4(b): entity unavailable at boot — retry next tick,
                # do NOT discard.
                continue
            if a < SOLAR_FOLLOW_CAPTURE_SANITY_A:
                try:
                    await self._write_amps(entity, SOLAR_FOLLOW_RESTORE_AMPS)
                except Exception:  # noqa: BLE001
                    # CF-1: write failed → retain _touched for retry.
                    _LOGGER.debug(
                        "solar-follow boot-reconcile write raised — retaining %s",
                        evse_id, exc_info=True,
                    )
                    continue
                self._last_commanded[evse_id] = float(SOLAR_FOLLOW_RESTORE_AMPS)
                _LOGGER.info(
                    "solar-follow boot-reconcile: %s %.0fA < %d → %d",
                    evse_id, a, SOLAR_FOLLOW_CAPTURE_SANITY_A,
                    SOLAR_FOLLOW_RESTORE_AMPS,
                )
            # Above sanity floor OR write succeeded — safe to discard.
            self._touched.discard(evse_id)
            mutated = True
        # CF-15: only persist when _touched actually changed.
        if mutated:
            await self._persist()

    # -- observability (§6) -------------------------------------------
    def get_status(self):
        # CF-14 fix-up: only consider bays that D1 actively commanded
        # THIS tick (state in {"writing","deadband","up_gated","yielded",
        # "hold_stale","budget"}). A bay whose last_commanded holds the
        # 48A restore/boot value from a prior session must not report
        # "below DP L1 threshold" — that would falsely accuse D1 of
        # throttling something it isn't managing right now. Returns None
        # when there is no active-session bay to report on.
        _ACTIVE = {"writing", "deadband", "up_gated", "yielded",
                   "hold_stale", "budget"}
        active_bays = [
            eid for eid, st in self._last_state.items() if st in _ACTIVE
        ]
        if not active_bays:
            below_dp = None
        else:
            below_dp = any(
                self._last_commanded.get(eid, 0.0) * 240 * SOLAR_FOLLOW_PHASES
                <= DP_L1_RATE_THRESHOLD_KW * 1000
                for eid in active_bays
                if eid in self._last_commanded
            ) if any(eid in self._last_commanded for eid in active_bays) else None
        return {
            "solar_follow_surplus_kw": self._last_surplus_kw,
            "solar_follow_original_amps": dict(self._original_amps),
            "solar_follow_state": dict(self._last_state),
            "solar_follow_blind_since": self._blind_since,
            "solar_follow_grid_source": self._last_grid_source,
            "solar_follow_below_dp_l1_threshold": below_dp,
            # DRAIN-TARGET-DAY-STALENESS-1 D7 dep: expose commanded amps
            # so downstream `per_bay_state` on ev_charging_status can
            # discriminate throttled (<48A) vs charging (48A / nameplate).
            "solar_follow_last_commanded": dict(self._last_commanded),
        }
